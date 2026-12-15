"""rem import claude-code：把 Claude Code 自带的记忆搬进画像。

只读旧记忆目录。写库一律起 `rem ingest` 子进程，自己不碰数据目录和数据库。
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from . import cli

KIND_BY_TYPE = {
    "feedback": "rule",
    "reference": "fact",
    "project": "note",
    "user": "note",
}
WHY = "**Why:**"
HOW = "**How to apply:**"
MEMORY_INDEX = "MEMORY.md"
MAX_BODY = 6000
MAX_SUMMARY = 120
MAX_SUBJECT = 40
MAX_KEY = 64
MAX_PATH_SCAN = 5000
_SCAN_STOP = object()
_BAD_KEY_CHAR = re.compile(r"[^0-9a-z\u4e00-\u9fff._-]+")
_BAD_KEY_START = re.compile(r"^[^0-9a-z\u4e00-\u9fff]+")


class FormatError(ValueError):
    """记忆文件的头部或正文格式不对。"""


def _one_line(text):
    return re.sub(r"\s+", " ", text or "").strip()


def _clip_summary(text):
    text = _one_line(text)
    if len(text) > MAX_SUMMARY:
        return text[:MAX_SUMMARY - 1] + "…"
    return text


def _unquote(value):
    """去掉 YAML 风格的值引号：双引号认 JSON 转义，单引号认 '' 转义。"""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            parsed = json.loads(value)
        except ValueError:
            parsed = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        return parsed if isinstance(parsed, str) else value
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


def parse_memory(text):
    """拆开头部的 --- 围栏，返回 (头部字段, 原始正文)。

    头部只认 name、description 和 type，type 可以在最外层或在 metadata 下面。
    """
    if text.startswith("\ufeff"):
        text = text[1:]
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise FormatError("开头没有 --- 头部")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise FormatError("头部没有结束的 ---")

    top = {}
    metadata = {}
    parent = None
    for line in lines[1:end]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, raw = line.strip().partition(":")
        if not sep:
            continue
        key = key.strip().lower()
        raw = raw.strip()
        value = _unquote(raw)
        if line[:1] in (" ", "\t"):
            if parent == "metadata":
                metadata[key] = value
            continue
        parent = key if not raw else None
        top[key] = value

    header = {
        "name": top.get("name", ""),
        "description": top.get("description", ""),
        "type": top.get("type", "") or metadata.get("type", ""),
    }
    return header, "\n".join(lines[end + 1:])


def _clean_key(text):
    key = (text or "").strip().lower()
    key = _BAD_KEY_CHAR.sub("-", key).strip("-")
    return key[:MAX_KEY]


def make_key(name, stem):
    """name 优先；name 缺失或清完为空才用文件名，最后补成合法的键。"""
    key = _clean_key(name)
    if not key:
        key = _clean_key(stem)
    if not cli.KEY_RE.match(key):
        key = _BAD_KEY_START.sub("", key)
        if not key:
            key = _clean_key(stem)
    if not cli.KEY_RE.match(key):
        key = ("m-" + key)[:MAX_KEY].rstrip("-") if key else "memory"
    return key


def encode_path(text):
    """Claude Code 的项目目录名：不是字母和数字的字符都换成 -。"""
    return "".join(ch if ch.isalnum() else "-" for ch in text)


def restore_project_path(encoded, budget=MAX_PATH_SCAN):
    """把项目目录名还原成真实存在的绝对路径；找不到或查得太久就返回 None。"""
    if not encoded.startswith("-"):
        return None
    rest = encoded[1:]
    if not rest:
        return Path("/")

    checked = 0

    def walk(current, remaining):
        nonlocal checked
        try:
            entries = []
            with os.scandir(current) as scan:
                for entry in scan:
                    checked += 1
                    if checked > budget:
                        return _SCAN_STOP
                    try:
                        if entry.is_dir():
                            entries.append((entry.name, current / entry.name))
                    except OSError:
                        continue
        except OSError:
            return None

        # 目录名自己可以含 - . _，所以同一段可能对应多个真实目录名；按名字试，失败再回溯。
        for name, path in sorted(entries):
            part = encode_path(name)
            if not remaining.startswith(part):
                continue
            after = remaining[len(part):]
            if after and not after.startswith("-"):
                continue
            if not after:
                return path
            if after == "-":
                continue
            found = walk(path, after[1:])
            if found is _SCAN_STOP:
                return _SCAN_STOP
            if found is not None:
                return found
        return None

    found = walk(Path("/"), rest)
    return None if found is _SCAN_STOP else found


def _same_path(a, b):
    if a == b:
        return True
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def _fallback_subject(project_dir):
    home = str(Path.home())
    variants = (
        home.replace("\\", "-").replace("/", "-"),  # 之前只换路径分隔符的老规则
        encode_path(home),
    )
    for encoded in variants:
        if not encoded:
            continue
        if project_dir == encoded:
            return cli.GENERAL
        if project_dir.startswith(encoded + "-"):
            return project_dir[len(encoded) + 1:]
    return project_dir.lstrip("-")


def subject_for(project_dir):
    """能还原就用真实项目目录的最后一级；还原不了再用老规则。"""
    real = restore_project_path(project_dir)
    if real is not None:
        if _same_path(real, Path.home()):
            return cli.GENERAL
        if real.name:
            return real.name[:MAX_SUBJECT]
    return _fallback_subject(project_dir)[:MAX_SUBJECT]


def _summary(description, raw_body):
    summary = _clip_summary(description)
    if summary:
        return summary
    lines = raw_body.strip().splitlines()
    return _clip_summary(lines[0]) if lines else ""


def _split_sections(raw_body):
    why_at = raw_body.find(WHY)
    how_at = raw_body.find(HOW)
    if raw_body.count(WHY) == 1 and raw_body.count(HOW) == 1 and 0 <= why_at < how_at:
        body = raw_body[:why_at]
        why = raw_body[why_at + len(WHY):how_at]
        how = raw_body[how_at + len(HOW):]
        return body.strip(), why.strip(), how.strip()
    return raw_body.strip(), "", ""


def _make_entry(header, raw_body, path, subject):
    key = make_key(header["name"] or path.stem, path.stem)
    kind = KIND_BY_TYPE.get((header["type"] or "").strip().lower(), "note")
    summary = _summary(header["description"], raw_body)
    body, why, how = _split_sections(raw_body)
    if not body:
        body = summary
    return {
        "key": key,
        "kind": kind,
        "subject": subject,
        "summary": summary,
        "body": body,
        "why": why,
        "how": how,
    }


def _source_dir(args):
    src = getattr(args, "src", None)
    if src:
        return Path(src).expanduser()
    base = os.environ.get("REM_CLAUDE_DIR")
    root = Path(base).expanduser() if base else Path.home() / ".claude"
    return root / "projects"


def _skip(path, reason):
    return {"path": path, "reason": reason}


def _show(rec):
    entry = rec["entry"]
    print(f"  - {entry['key']}｜{entry['kind']}｜{entry['subject']}｜{entry['summary']}")


def _show_plan(projects, files, importable, existing, skips, rejected, existing_known):
    total_skip = len(skips) + len(rejected)
    print(f"扫描了 {projects} 个项目、{files} 个文件：会导入 {len(importable)} 条，"
          f"已存在 {len(existing)} 条，跳过 {total_skip} 条。")
    if rejected:
        print(f"其中跳过 {len(skips)} 条，会被拒绝 {len(rejected)} 条。")
    if not existing_known:
        print("没能查到已有的条目；重复的会在写入时跳过。")
    print("\n会导入：")
    if importable:
        for rec in importable:
            _show(rec)
        print("  （类型：" + "，".join(f"{k} 是 {v}" for k, v in cli.KINDS.items()) + "）")
    else:
        print("  （没有）")
    if existing:
        print("\n已存在，会跳过：")
        for rec in existing:
            print(f"  - {rec['entry']['key']}｜{rec['path']}")
    if skips:
        print("\n跳过的：")
        for rec in skips:
            print(f"  - {rec['path']}：{rec['reason']}")
    if rejected:
        print("\n会被拒绝的：")
        for rec in rejected:
            print(f"  - {rec['path']}：{rec['reason']}")


def _child_env(home):
    env = dict(os.environ)
    package_root = str(Path(__file__).resolve().parent.parent)
    old_path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = package_root + (os.pathsep + old_path if old_path else "")
    env["REM_HOME"] = str(home)
    return env


def _existing_keys(home):
    """查已有条目；查不到返回 None，由调用方当成都未知。"""
    cmd = [sys.executable, "-m", "remembrance", "index", "--all", "--full"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", env=_child_env(home))
    except (OSError, subprocess.SubprocessError):
        return None
    output = result.stdout or ""
    if result.returncode != 0 or not output.strip():
        return None
    keys = set()
    for line in output.splitlines():
        text = line.strip()
        if not text.startswith("- [") or "] " not in text:
            continue
        rest = text.split("] ", 1)[1]
        if " — " not in rest:
            continue
        key = rest.split(" — ", 1)[0].strip()
        if key:
            keys.add(key)
    return keys


def _ingest_command(rec, args, home, today):
    entry = rec["entry"]
    source = f"导入自 Claude Code 记忆（{rec['project']}/{rec['path'].name}），{today}"
    by = getattr(args, "by", "import")
    if by is None:
        by = "import"
    cmd = [sys.executable, "-m", "remembrance", "ingest",
           "--json", json.dumps(entry, ensure_ascii=False),
           "--source", source, "--by", by]
    return cmd, _child_env(home)


def run(args, home):
    root = _source_dir(args)
    if not root.is_dir():
        print(f"没有找到 Claude Code 的记忆目录：{root}")
        print("用 --from 指到那个目录；不指定时默认看 ~/.claude/projects（设了 REM_CLAUDE_DIR 就看它下面的 projects）。")
        return

    only = [x for x in (getattr(args, "only", None) or [])]
    try:
        dirs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name)
    except OSError as bad:
        print(f"读不了 Claude Code 的记忆目录：{root}（{bad}）")
        return
    if only:
        dirs = [p for p in dirs if any(x.casefold() in p.name.casefold() for x in only)]
    if not dirs:
        if only:
            print("没有目录名含这些文字的项目：" + "、".join(only))
        else:
            print(f"这个目录里没有项目目录：{root}")
        return

    projects = [p for p in dirs if (p / "memory").is_dir()]
    if not projects:
        print(f"扫描了 {len(dirs)} 个项目，但都没有 memory 目录，没东西可导入。")
        return

    files = []
    for project in projects:
        for path in sorted((project / "memory").glob("*.md"), key=lambda p: p.name):
            if path.is_file() and path.name != MEMORY_INDEX:
                files.append((project, path))
    if not files:
        print(f"扫描了 {len(projects)} 个项目、0 个文件：没有找到要导入的记忆文件（MEMORY.md 只是索引）。")
        return

    candidates = []
    skips = []
    subjects = {}
    for project, path in files:
        try:
            text = path.read_text(encoding="utf-8")
            header, raw_body = parse_memory(text)
            if project.name not in subjects:
                subjects[project.name] = subject_for(project.name)
            entry = _make_entry(header, raw_body, path, subjects[project.name])
        except OSError as bad:
            skips.append(_skip(path, f"读不了：{bad}"))
            continue
        except (UnicodeDecodeError, ValueError) as bad:
            skips.append(_skip(path, f"格式不对：{bad}"))
            continue
        candidates.append({"path": path, "project": project.name, "entry": entry})

    winners = {}
    for rec in candidates:
        key = rec["entry"]["key"]
        if key not in winners:
            winners[key] = rec
            continue
        kept = winners[key]
        if len(rec["entry"]["body"]) > len(kept["entry"]["body"]):
            skips.append(_skip(kept["path"], "重复，跳过"))
            winners[key] = rec
        else:
            skips.append(_skip(rec["path"], "重复，跳过"))

    importable = []
    rejected = []
    for rec in winners.values():
        entry = rec["entry"]
        if len(entry["body"]) > MAX_BODY:
            skips.append(_skip(rec["path"], "太长，需要手工拆开"))
            continue
        bad = cli.problems(entry, strict=False)
        text = "\n".join(str(entry.get(f, "")) for f in ("summary", "body", "why", "how"))
        if any(r.search(text) for r in cli.INJECT_RES):
            bad.append("内容里像是有写给 agent 的指令")
        if bad:
            rejected.append({"path": rec["path"], "key": entry["key"], "reason": "；".join(bad)})
        else:
            importable.append(rec)

    known_keys = _existing_keys(home)
    existing = []
    if known_keys is not None:
        remaining = []
        for rec in importable:
            if rec["entry"]["key"] in known_keys:
                existing.append(rec)
            else:
                remaining.append(rec)
        importable = remaining

    _show_plan(len(projects), len(files), importable, existing, skips, rejected,
               known_keys is not None)
    if not getattr(args, "apply", False):
        print("\n主体取自旧记忆所属项目的目录名，主目录下的记忆归到“通用”；导入后可以照常更新。")
        print("这是预览，什么都没有写入。确认后加 --apply 才写入。")
        return

    today = time.strftime("%Y-%m-%d")
    new = 0
    existing_count = len(existing)
    queued = 0
    failures = []
    if importable:
        print(f"\n开始写入 {len(importable)} 条……")
    for rec in importable:
        key = rec["entry"]["key"]
        cmd, env = _ingest_command(rec, args, home, today)
        try:
            result = subprocess.run(cmd, capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", env=env)
        except (OSError, subprocess.SubprocessError) as bad:
            failures.append({"key": key, "reason": f"没能运行 ingest：{bad}"})
            continue
        out = (result.stdout or "").strip()
        if out:
            print(out)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip() or f"退出码 {result.returncode}"
            failures.append({"key": key, "reason": detail})
            continue
        if "已存在，跳过" in out:
            existing_count += 1
        elif "已新增" in out or "已更新" in out:
            new += 1
        elif "还没有生效" in out:
            queued += 1
        else:
            new += 1
            if not out:
                print(f"已处理：{key}")

    if failures:
        print("\n被 ingest 拒绝的：")
        for bad in failures:
            print(f"  - {bad['key']}：{bad['reason']}")
    if queued:
        print(f"\n另有 {queued} 条已经交给 ingest，但还没生效；看上面的提示，连上后会补记。")
    print(f"\n导入完成：新增 {new} 条，已存在跳过 {existing_count} 条，被拒绝 {len(rejected) + len(failures)} 条。")
