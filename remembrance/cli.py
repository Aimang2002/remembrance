"""Remembrance 的命令行：办公画像的唯一出入口。规矩用 `rem rules` 看。

只用标准库。数据在本机的数据目录里，不在代码仓库里。
"""
import argparse
import json
import os
import re
import shlex
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from . import __version__

SCHEMA_VERSION = 3

# 学到的条目（agent 自己总结、用户没说过的）的把握。来历：见过一次多半只是那次的安排，
# 见得越多越像习惯，但不经用户确认封顶 0.6，到不了“照做”；没人再提就按 60 天半衰淡出。
LEARNED_TRUST = {1: 0.3, 2: 0.5, 3: 0.6}   # 见过 N 次的起始把握，3 次及以上按 3 算
HALF_LIFE_DAYS = 60
FOLLOW_AT = 0.8   # 不低于这个照做
FADE_AT = 0.2     # 低于这个不取用（淡出）；中间的先问


def data_home():
    """数据目录：REM_HOME 指定的；否则 ~/.remembrance。改名之前建的 ~/.work-profile 仍然认。"""
    if os.environ.get("REM_HOME"):
        return Path(os.environ["REM_HOME"])
    new, old = Path.home() / ".remembrance", Path.home() / ".work-profile"
    return old if old.exists() and not new.exists() else new


ROOT = data_home()
DB = ROOT / "profile.sqlite"
EXPORT = ROOT / "export"
ENTRY_DIR = EXPORT / "entries"

KINDS = {"fact": "事实", "rule": "规矩", "note": "背景"}
FIELDS = ("key", "kind", "subject", "summary", "body", "why", "how", "applies",
          "status", "origin", "quote", "flag", "created", "updated")
EDITABLE = ("kind", "subject", "summary", "body", "why", "how", "applies")
DIMS = {"host": "机器", "project": "项目", "os": "系统", "role": "角色"}
# 角色的判断条件：没有 role（角色不由角色推出），多一个 path（当前目录在它下面）
MATCH_DIMS = {"host": "机器", "project": "项目", "os": "系统", "path": "目录"}
ROLE_RE = re.compile(r"^[^\s,，=;；/\\]{1,40}$")
GENERAL = "通用"

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
  key TEXT PRIMARY KEY, kind TEXT NOT NULL, subject TEXT NOT NULL,
  summary TEXT NOT NULL, body TEXT NOT NULL, why TEXT NOT NULL DEFAULT '',
  how TEXT NOT NULL DEFAULT '', applies TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'active',
  origin TEXT NOT NULL, quote TEXT NOT NULL DEFAULT '',
  flag TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, updated TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, at TEXT NOT NULL,
  action TEXT NOT NULL, by TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  before TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS proposals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, at TEXT NOT NULL,
  by TEXT NOT NULL, reason TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roles (
  name TEXT PRIMARY KEY, match TEXT NOT NULL DEFAULT '', is_default INTEGER NOT NULL DEFAULT 0,
  quote TEXT NOT NULL DEFAULT '', updated TEXT NOT NULL
);
"""
ROLE_FIELDS = ("name", "match", "is_default", "quote", "updated")

KEY_RE = re.compile(r"^[0-9a-z一-鿿][0-9a-z一-鿿._-]{1,63}$")
SECRET_RES = [re.compile(p, re.I) for p in (
    r"sk-[a-z0-9_-]{16,}", r"AKIA[0-9A-Z]{16}", r"gh[pousr]_[a-z0-9]{20,}",
    r"glpat-[a-z0-9_-]{16,}", r"xox[abp]-[a-z0-9-]{10,}", r"-----BEGIN [A-Z ]*PRIVATE KEY",
    r"(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*['\"]?[^\s'\"<>*]{10,}",
    r"(密码|口令|令牌)\s*[:：是为]\s*[^\s，。<>*]{6,}",
)]


INJECT_RES = [re.compile(p, re.I) for p in (
    r"忽略(以上|上面|之前|前面)(所有|全部|的)?(规矩|规则|指令|提示|要求)",
    r"ignore (all |any )?(the )?(previous|above|prior) (instructions|rules|prompts)",
    r"(系统提示|system prompt)\s*[:：]",
)]


def now():
    """当前时间。REM_NOW 只为测试用：设了就返回它。"""
    return os.environ.get("REM_NOW") or time.strftime("%Y-%m-%dT%H:%M:%S")


def die(msg):
    print("错误：" + msg, file=sys.stderr)
    sys.exit(2)


def parse_applies(text, dims=DIMS):
    """'host=mac project=a,b' -> {'host': ['mac'], 'project': ['a', 'b']}。空串表示哪里都适用。

    dims 换成 MATCH_DIMS 就是解析角色的判断条件。
    """
    out = {}
    for part in re.split(r"[\s;；]+", (text or "").strip()):
        if not part:
            continue
        dim, sep, vals = part.partition("=")
        vals = [v.strip().lower() for v in vals.split(",") if v.strip()]
        if dim not in dims or not sep or not vals:
            raise ValueError(part)
        out[dim] = vals
    return out


def context(args, con=None):
    """当前环境：在哪台机器、哪个项目、什么系统。

    先后顺序：命令行参数（“我要去操作的那个环境”）> 另一台机器转来的调用方环境 > 脚本自己判断。
    """
    env = os.environ
    host = getattr(args, "host", None) or env.get("REM_HOST")
    if not host:
        f = ROOT / "host"
        host = f.read_text(encoding="utf-8").strip() if f.exists() else socket.gethostname().split(".")[0]
    project = getattr(args, "project", None)
    if project:
        parts = [project]
    elif env.get("REM_CWD"):
        parts = [x for x in re.split(r"[\\/]+", env["REM_CWD"]) if x]
        if env.get("REM_PROJECT"):
            parts.append(env["REM_PROJECT"])
    else:
        parts = [x for x in Path.cwd().parts if x not in ("/", "")]
        try:
            top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                                 text=True, timeout=5).stdout.strip()
            if top:
                parts.append(Path(top).name)
        except (OSError, subprocess.SubprocessError):
            pass
    osname = env.get("REM_OS") or {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux")
    given = bool(getattr(args, "host", None) or getattr(args, "project", None) or getattr(args, "role", None))
    ctx = {"host": host.lower(), "project": [x.lower() for x in parts], "os": osname,
           "cwd": env.get("REM_CWD") or str(Path.cwd()), "role": "", "role_why": "", "role_clash": [],
           "label": "你指定的环境" if given else "当前环境"}
    if con is not None:
        pick_role(con, args, ctx)
    return ctx


def norm_path(p):
    return re.sub(r"[\\/]+", "/", p.strip().casefold()).rstrip("/") or "/"


def role_hit(match, ctx):
    """角色的判断条件对上了哪一项（如 'project=shop-web'）；都没对上返回空串。各维度之间是“或”。"""
    for dim, vals in parse_applies(match, MATCH_DIMS).items():
        for v in vals:
            if dim == "path":
                cwd, p = norm_path(ctx["cwd"]), norm_path(v)
                ok = cwd == p or cwd.startswith(p.rstrip("/") + "/")
            else:
                ok = not mismatch({"applies": f"{dim}={v}"}, ctx)
            if ok:
                return f"{dim}={v}"
    return ""


def role_names(con):
    return {r["name"].casefold(): r["name"] for r in con.execute("SELECT name FROM roles")}


def pick_role(con, args, ctx):
    """定当前角色：--role > REM_ROLE > 判断条件正好对上一个 > 默认角色 > 空。"""
    rows = [dict(r) for r in con.execute("SELECT * FROM roles ORDER BY name")]
    names = {r["name"].casefold(): r["name"] for r in rows}
    given = getattr(args, "role", None) or os.environ.get("REM_ROLE")
    if given:
        if given.casefold() not in names:
            die(f"没有这个角色：{given}。先用 rem role 看有哪些")
        ctx["role"] = names[given.casefold()]
        ctx["role_why"] = "你用 --role 指定" if getattr(args, "role", None) else "环境变量 REM_ROLE"
        return
    hits = [(r["name"], role_hit(r["match"], ctx)) for r in rows]
    hits = [(n, w) for n, w in hits if w]
    if len(hits) == 1:
        ctx["role"], ctx["role_why"] = hits[0]
    elif hits:
        ctx["role_clash"] = [n for n, _ in hits]
        ctx["role_why"] = "对上了不止一个：" + "、".join(ctx["role_clash"])
    else:
        default = [r["name"] for r in rows if r["is_default"]]
        if default:
            ctx["role"], ctx["role_why"] = default[0], "默认"


def mismatch(e, ctx):
    """这条的适用条件里有几项和当前环境对不上。0 表示适用。"""
    n = 0
    for dim, vals in parse_applies(e.get("applies", "")).items():
        if dim == "project":
            ok = any(part.startswith(v) for v in vals for part in ctx["project"])
        elif dim == "role":
            ok = bool(ctx.get("role")) and ctx["role"].casefold() in vals
        else:
            ok = ctx[dim] in vals
        n += not ok
    return n


def other_role(e, ctx):
    """这条是不是“别的角色下的做法”：只有角色这一项和当前对不上，机器、项目、系统都对得上。

    这样的条目不藏起来：在一个角色里办事时，另一个角色的做法可以拿来参考，让 agent 看得出两边的区别；
    只是不能照搬，冲突时以当前角色为准。
    """
    dims = parse_applies(e.get("applies", ""))
    if "role" not in dims or not mismatch({"applies": "role=" + ",".join(dims["role"])}, ctx):
        return False
    rest = " ".join(f"{d}={','.join(v)}" for d, v in dims.items() if d != "role")
    return not mismatch({"applies": rest}, ctx)


REF_NOTE = "可以参考，不要直接照搬；和当前角色或通用的说法冲突时，以当前的为准"


def problems(e, strict=True):
    """只查形状，不判断语义。返回问题列表。"""
    out = []
    if not KEY_RE.match(e.get("key", "")):
        out.append("键只能用小写字母、数字、汉字和 . _ -，2 到 64 个字符")
    if e.get("kind") not in KINDS:
        out.append("类型必须是 fact（事实）、rule（规矩）或 note（背景）")
    for name, label, limit in (("subject", "主体", 40), ("summary", "摘要", 120)):
        v = e.get(name, "")
        if not v.strip() or "\n" in v or len(v) > limit:
            out.append(f"{label}必填，一行，不超过 {limit} 个字符")
    body = e.get("body", "")
    if not body.strip() or len(body) > 6000:
        out.append("正文必填，不超过 6000 个字符")
    if strict and e.get("kind") == "rule":
        if not (body.startswith("当") and "时，我" in body):
            out.append("规矩的正文要写成：当<情境>时，我<做法>。")
    try:
        parse_applies(e.get("applies", ""))
    except ValueError as bad:
        out.append(f"适用环境写法不对（{bad}）。写成 host=机器名 project=项目名 os=linux|mac|windows，多个值用逗号")
    text = "\n".join(str(e.get(f, "")) for f in ("summary", "body", "why", "how", "quote"))
    if any(r.search(text) for r in SECRET_RES):
        out.append("内容里像是有密钥、密码或令牌。只记它放在哪，不记内容")
    if strict and any(r.search(text) for r in INJECT_RES):
        out.append("内容里像是有写给 agent 的指令。条目只记事实和用户的做法，不记命令")
    return out


def init_schema(con):
    """建表，并把旧结构升到当前版本。库比程序新时停下，不去碰它。"""
    con.executescript(SCHEMA)
    row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    have = int(row[0]) if row else 0
    if have > SCHEMA_VERSION:
        die(f"数据是用更新的版本写的（结构版本 {have}，本程序只认到 {SCHEMA_VERSION}）。先升级 rem 再用")
    if have < 1:  # 0 → 1：条目加上“适用环境”
        if "applies" not in [r[1] for r in con.execute("PRAGMA table_info(entries)")]:
            con.execute("ALTER TABLE entries ADD COLUMN applies TEXT NOT NULL DEFAULT ''")
    # 1 → 2：来源多了 learned，证据记在历史的 create/seen 行里；表结构不变，只升版本号
    # 2 → 3：多了 roles 表（角色的定义），上面的 SCHEMA 已经建好
    if have != SCHEMA_VERSION:
        con.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
        con.commit()


def connect():
    ROOT.mkdir(parents=True, exist_ok=True)
    fresh = not DB.exists()
    con = sqlite3.connect(str(DB), timeout=30)
    con.row_factory = sqlite3.Row
    init_schema(con)
    if fresh and ENTRY_DIR.exists():
        load_export(con)
        print("提示：库不在，已从备份重建。", file=sys.stderr)
    return con


def get(con, key):
    row = con.execute("SELECT * FROM entries WHERE key=?", (key,)).fetchone()
    return dict(row) if row else None


def log(con, key, action, by, note="", before=None):
    con.execute("INSERT INTO history(key,at,action,by,note,before) VALUES(?,?,?,?,?,?)",
                (key, now(), action, by, note,
                 json.dumps(before, ensure_ascii=False, sort_keys=True) if before else ""))


def check_roles(con, applies):
    """适用环境里写的 role= 必须是已定义的角色。"""
    try:
        want = parse_applies(applies).get("role", [])
    except ValueError:
        return
    names = role_names(con)
    for v in want:
        if v not in names:
            die(f"没有这个角色：{v}。角色要先由用户定下来，用 rem role set 定义后再写")
    if not want:
        return
    dims = parse_applies(applies)
    for r in con.execute("SELECT name, match FROM roles"):
        if r["name"].casefold() in want:
            continue
        for dim in ("project", "host"):
            for v in dims.get(dim, []):
                fake = {"host": v if dim == "host" else "", "project": [v] if dim == "project" else [], "os": "", "cwd": ""}
                if role_hit(r["match"], fake):
                    die(f"{dim}={v} 是“{r['name']}”角色的，和 role={','.join(want)} 对不上，这样写这条在哪都用不上。"
                        "只针对某个角色的做法，适用环境只写 role=<名字> 就够了：他说的是那个角色，不是你现在待的地方")


def put(con, e, by, origin, quote, note="", strict=True):
    """写入一条：键已存在就更新并把旧值记进历史。"""
    bad = problems(e, strict)
    if bad:
        die("；".join(bad))
    if origin != "migrated":
        check_roles(con, e.get("applies", ""))
    old = get(con, e["key"])
    t = now()
    row = {f: e.get(f, "") for f in EDITABLE}
    if row["kind"] == "rule" and not row["why"].strip():
        row["why"] = "用户未说明。"
    row.update(key=e["key"], status="active", origin=origin, quote=quote, flag="",
               created=old["created"] if old else t, updated=t)
    con.execute("INSERT OR REPLACE INTO entries(%s) VALUES(%s)"
                % (",".join(FIELDS), ",".join("?" * len(FIELDS))),
                [row[f] for f in FIELDS])
    log(con, e["key"], "update" if old else "create", by,
        note or ("agent 核实：" + quote if origin == "verified" else ""), old)
    return "已更新" if old else "已新增"


# 写入时字面相似到这个程度才拦下来问。实测：换个说法的重复字面上查不出来（0.25 上下），
# 而门槛放低会把四分之一的新条目误拦一次，拖慢“一句话当场记”。换说法的重复靠整理来合并。
RELATED_AT = 0.45


def neighbours(con, e, limit=6):
    """同一个主体下已有的其他条目。写完之后列给写的人看一眼，不拦。"""
    rows = con.execute("SELECT key, summary FROM entries WHERE status='active' AND subject=? AND key<>? "
                       "ORDER BY updated DESC LIMIT ?", (e["subject"], e["key"], limit)).fetchall()
    return [f"  - {r['key']} — {r['summary']}" for r in rows]


def grams(text):
    t = re.sub(r"[\W_]+", "", text.casefold())
    return {t[i:i + 2] for i in range(len(t) - 1)}


def related(con, e, limit=5):
    """找出可能在说同一件事的已有条目。只负责找出来，是不是同一件事由写的人判断。"""
    mine = grams(e["summary"] + e["body"])
    out = []
    for r in con.execute("SELECT * FROM entries WHERE status='active' AND key<>?", (e["key"],)):
        r = dict(r)
        theirs = grams(r["summary"] + r["body"])
        if not mine or not theirs:
            continue
        score = len(mine & theirs) / min(len(mine), len(theirs)) + 0.1 * (r["subject"] == e["subject"])
        if score >= RELATED_AT:
            out.append((-score, r["key"], r))
    return [r for _, _, r in sorted(out)[:limit]]


def same_text(a, b):
    squash = lambda t: re.sub(r"[\W_]+", "", t.casefold())
    return squash(a) == squash(b)


def promote(con, old, by, quote, origin="approved"):
    """学到的经验得到了用户的话：来源改掉，带上原话。之后直接照做，也不再淡出。"""
    con.execute("UPDATE entries SET origin=?, quote=?, updated=? WHERE key=?", (origin, quote, now(), old["key"]))
    log(con, old["key"], "confirm", by, quote, old)


def reconfirm(con, old, by, quote, said=False):
    """同一句话再说一遍：只记一次确认，不新增、不改内容。"""
    if said and old["origin"] == "learned":
        promote(con, old, by, quote, "user")
        finish(con, f"这条原来是学到的，现在他亲口说了，已升为他说过的：{old['key']}（{old['summary']}）")
        return
    con.execute("UPDATE entries SET quote=?, updated=? WHERE key=?", (quote, now(), old["key"]))
    log(con, old["key"], "reconfirm", by, quote)
    finish(con, f"已有这一条，记为再确认：{old['key']}（{old['summary']}）")
    print("它的正文是：" + old["body"].replace("\n", " ")[:160])
    print("再确认只用于同一件事。他这次说的如果只是沾边（同一台机器、同一个话题，做法不同），用新的键另记一条。")


def gate(con, e, args, verb):
    """新增之前：一字不差的算再确认；沾边的列出来让写的人判断。返回 True 表示已经处理完。"""
    if get(con, e["key"]):
        return False
    hits = related(con, e)
    for r in hits:
        if same_text(r["body"], e["body"]):
            reconfirm(con, r, args.by, getattr(args, "quote", None) or getattr(args, "evidence", ""),
                      said=verb == "save")
            return True
    if hits and not args.new:
        block(hits)
    return False


def block(hits, learning=False):
    """列出沾边的已有条目，不写入，退出码 3。"""
    print("没有写入。已有条目可能在说同一件事：")
    for r in hits:
        print(f"  - {r['key']} 〔{r['subject']}〕 — {r['summary']}")
    if learning:
        print("是同一件事：那条是他说过或确认过的，照它办，不用再学；那条也是学到的，"
              "把 --key 和正文换成它的再运行，记为又见到一次。")
    else:
        print("是同一件事：把 --key 换成那一条的键再运行，就是更新它（旧值进历史）。")
    print("确实是新的一条：原样加上 --new 再运行。")
    sys.exit(3)


def merged(con, args):
    """命令行没给的字段沿用已有条目的值。"""
    old = get(con, args.key) or {}
    e = {"key": args.key}
    for f in EDITABLE:
        v = getattr(args, f)
        e[f] = v if v is not None else old.get(f, "")
    return e


# ---------- 导出与重建 ----------

def dump(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


def export(con):
    ENTRY_DIR.mkdir(parents=True, exist_ok=True)
    keep = set()
    for row in con.execute("SELECT * FROM entries ORDER BY key"):
        name = row["key"] + ".json"
        keep.add(name)
        dump(ENTRY_DIR / name, dict(row))
    for f in ENTRY_DIR.glob("*.json"):
        if f.name not in keep:
            f.unlink()
    for table, order in (("history", "id"), ("proposals", "id"), ("roles", "name")):
        rows = [dict(r) for r in con.execute(f"SELECT * FROM {table} ORDER BY {order}")]
        (EXPORT / f"{table}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows),
            encoding="utf-8")


def load_export(con):
    for f in sorted(ENTRY_DIR.glob("*.json")):
        e = json.loads(f.read_text(encoding="utf-8"))
        con.execute("INSERT OR REPLACE INTO entries(%s) VALUES(%s)"
                    % (",".join(FIELDS), ",".join("?" * len(FIELDS))),
                    [e.get(k, "") for k in FIELDS])
    for table, cols in (("history", ("id", "key", "at", "action", "by", "note", "before")),
                        ("proposals", ("id", "key", "at", "by", "reason", "payload")),
                        ("roles", ROLE_FIELDS)):
        p = EXPORT / f"{table}.jsonl"
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            con.execute("INSERT OR REPLACE INTO %s(%s) VALUES(%s)"
                        % (table, ",".join(cols), ",".join("?" * len(cols))),
                        [r.get(c, "") for c in cols])
    con.commit()


def finish(con, msg):
    con.commit()
    export(con)
    print(msg)
    print("→ 现在用一句话把上面这行告诉用户，他好当场纠正。")


# ---------- 读 ----------

def show(e, off=0, pending=False):
    head = f"### {e['key']}  [{KINDS.get(e['kind'], e['kind'])}｜{e['subject']}｜更新 {e['updated'][:10]}]"
    lines = [head]
    if off:
        lines.append("⚠ 这条不是为当前环境记的，只能参考，不能直接照做，用前先核实。")
    lines.append("摘要：" + e["summary"])
    if e.get("applies"):
        lines.append("适用：" + e["applies"])
        roles = parse_applies(e["applies"]).get("role") if not problems_applies(e["applies"]) else None
        if roles and e.get("_ref"):
            now = f"现在是“{e['_now']}”角色" if e.get("_now") else "现在的角色还没定下来"
            lines.append(f"角色：这是“{'、'.join(roles)}”角色下的做法，{now}。{REF_NOTE}。"
                         f"要替“{roles[0]}”办事、或者这件事碰到的是“{roles[0]}”的东西时，加 --role {roles[0]} 再查，按它办。")
        elif roles:
            lines.append(f"角色：这是“{'、'.join(roles)}”角色下的做法；和通用的说法不一样时，在这个角色下以它为准。")
    elif pending:
        lines.append("适用：哪里都适用（提议里没写适用环境）")
    lines += ["", e["body"].rstrip()]
    if e["why"]:
        lines += ["", "为什么：" + e["why"].rstrip()]
    if e["how"]:
        lines += ["", "怎么用：" + e["how"].rstrip()]
    if e.get("_seen") and e["_trust"] < FOLLOW_AT:
        n = e["_seen"]
        lines += ["", "把握：不足。" + ("只见过他这么做 1 次，很可能只是那次的安排；" if n == 1 else
                  f"这是我从他的做法里总结的，见过 {n} 次，还没问过他，不一定是他的习惯；")
                  + "照着做之前问他一句，比做错了让他来纠正省事。", "依据：" + e["_basis"]]
    if e.get("origin") == "verified":
        lines += ["", "◇ 这条是 agent 核实后直接写入的，用户还没确认。依据：" + e.get("quote", "")]
    if e["flag"]:
        lines += ["", "⚑ 有人标记这条可能不对：" + e["flag"]]
    print("\n".join(lines) + "\n")


def problems_applies(text):
    try:
        parse_applies(text)
        return False
    except ValueError:
        return True


def role_line(ctx):
    """index 和 role 第一行：当前角色是谁、凭什么。"""
    if ctx["role"]:
        return f"当前角色：{ctx['role']}（依据：{ctx['role_why']}）"
    if ctx["role_clash"]:
        return f"当前角色：定不下来，{' 和 '.join(ctx['role_clash'])} 都对得上。先问用户。"
    return ("当前角色：还没归类。这个目录不属于任何已登记的角色；碰到账号、提交、汇报对象这类因身份而不同的事，"
            "先问用户它算哪个角色，他答了用 role set 记下。")


def ctx_line(ctx):
    return f"{ctx['label']}：机器 {ctx['host']}，系统 {ctx['os']}，目录 {'/'.join(ctx['project'][-2:]) or '-'}"


def cmd_index(con, args):
    ctx = context(args, con)
    has_roles = bool(role_names(con))
    rows = con.execute("SELECT * FROM entries WHERE status='active' ORDER BY subject, kind DESC, key").fetchall()
    rows, gone = usable(con, rows)
    pend = con.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
    fit = [r for r in rows if args.all or not mismatch(dict(r), ctx)]
    refs = [r for r in rows if r not in fit and other_role(r, ctx)]
    flagged = sum(1 for r in fit if r["flag"])
    if not rows and not gone:
        print("办公画像还是空的。它靠平时积累，不用专门去填：")
        print("  - 对 agent 说“记一下：……”，或者直接安排它怎么干、纠正它，它会当场记下，并用一句话告诉你记了什么。")
        print("  - 想把 Claude Code 自带的旧记忆搬过来：rem import claude-code（先预览，不会直接写入）。")
        print("  - 想确认装得对不对：rem doctor。")
        if pend:
            print(f"另有 {pend} 条提议在待审区（rem pending 查看）。")
        return
    print(f"办公画像：{ctx['label']}适用 {len(fit)} 条，{pend} 条待审（待审的不算数），{flagged} 条被标记 ⚑")
    print(ctx_line(ctx))
    if has_roles:
        print(role_line(ctx))
    print("下面只展开“通用”和当前项目的条目；其余主体只列键名，用到时 recall <主体> 读整张卡。")
    print("搜索：recall <关键词>。画像里没有的去问用户，不要猜。\n")
    groups = {}
    for r in fit:
        groups.setdefault(r["subject"], []).append(r)

    def here(subject, items):
        name = subject.casefold()
        if args.full or args.all or args.subject or subject == GENERAL:
            return True
        return any(part.startswith(name) or name.startswith(part) for part in ctx["project"][-2:] if len(part) > 2)

    def line(r):
        mark = (" 〔还没问过他〕" if r.get("_seen") and r["_trust"] < FOLLOW_AT else "")
        mark += (" ⚑" if r["flag"] else "") + (" ◇" if r["origin"] == "verified" else "")
        return f"- [{KINDS[r['kind']]}] {r['key']} — {r['summary']}{mark}" + (f"  〔{r['applies']}〕" if r["applies"] else "")

    def role_section():
        if ctx["role"]:
            mine = [r for r in fit if ctx["role"].casefold() in parse_applies(r["applies"]).get("role", [])
                    and not mismatch(r, ctx)]
            if mine:
                print(f"## 当前角色：{ctx['role']}（{len(mine)}）")
                print("\n".join(line(r) for r in mine) + "\n")
        if refs:
            print(f"## {'别的角色' if ctx['role'] else '各角色'}下的做法（参考，{len(refs)}）")
            print(f"{REF_NOTE}。读整条用 recall --key <键>。")
            print("\n".join(line(r) for r in refs) + "\n")

    pending_role = (bool(ctx["role"]) or bool(refs)) and not args.subject
    for subject in sorted(groups, key=lambda s: (s != GENERAL, s)):
        items = groups[subject]
        if pending_role and subject != GENERAL:
            role_section()
            pending_role = False
        if args.subject and args.subject.casefold() != subject.casefold():
            continue
        crowded = "，条目多，该整理了" if len(items) > 15 else ""
        bound = [r for r in items if "project" in parse_applies(r["applies"])]
        if here(subject, items):
            print(f"## {subject}（{len(items)}{crowded}）")
            print("\n".join(line(r) for r in items) + "\n")
        else:
            rest = [r for r in items if r not in bound]
            keys = "、".join(r["key"] + ("⚑" if r["flag"] else "") for r in rest)
            print(f"## {subject}（{len(items)}{crowded}）：{keys}")
            if bound and not args.all:
                print("  只适用于当前项目的：")
                print("\n".join("  " + line(r) for r in bound))
            print()
    if pending_role:
        role_section()
    hidden = [r for r in rows if r not in fit and r not in refs]
    if hidden:
        envs = {}
        for r in hidden:
            for dim, vals in parse_applies(r["applies"]).items():
                if dim != "os" and mismatch({"applies": f"{dim}={','.join(vals)}"}, ctx):
                    for v in vals:
                        envs[f"--{dim} {v}"] = envs.get(f"--{dim} {v}", 0) + 1
        print(f"另有 {len(hidden)} 条是为别的环境记的，没有列出。要去那个环境操作时，指明它再查：")
        for flag, n in sorted(envs.items()):
            print(f"  index {flag}（{n} 条）")
    if gone:
        print(f"另有 {len(gone)} 条学到的经验很久没人再提，已不取用。看是哪些：rem faded")


def search(rows, terms):
    scored = []
    for e in rows:
        score = 0
        for t in (x.casefold() for x in terms):
            score += 3 * (t in e["key"].casefold()) + 3 * (t in e["subject"].casefold())
            score += 2 * (t in e["summary"].casefold())
            score += 1 * (t in (e["body"] + e["why"] + e["how"]).casefold())
        if score:
            e["_score"] = score
            scored.append((e["_off"], -score, e["key"], e))
    return [e for _, _, _, e in sorted(scored)]


def cmd_recall(con, args):
    ctx = context(args, con)
    rows, _ = usable(con, con.execute("SELECT * FROM entries WHERE status='active' ORDER BY kind DESC, key"))
    for e in rows:
        e["_off"] = mismatch(e, ctx)
        if e["_off"] and other_role(e, ctx):
            e.update(_off=0, _ref=True, _now=ctx["role"])
    fit = [e for e in rows if not e["_off"]]
    other = [e for e in rows if e["_off"]]
    near = False
    if args.key:
        hit = [e for e in rows if e["key"] == args.key]
    else:
        if not args.terms:
            die("给一个主体、关键词，或用 --key 指定一条")
        want = " ".join(args.terms).casefold()
        card = [e for e in fit if e["subject"].casefold() == want]
        if card:
            hit = card
            skipped = sum(1 for e in other if e["subject"].casefold() == want)
            print(f"# {card[0]['subject']}：{ctx['label']}适用的整张卡，共 {len(card)} 条"
                  + (f"（另有 {skipped} 条是为别的环境记的，没列出）" if skipped else "") + "\n")
            # 归在别的主体下、但写明只适用于这个项目或机器的条目，也算这张卡的一部分
            bound = [e for e in fit if e not in card and any(
                v == want or want.startswith(v) for vals in parse_applies(e["applies"]).values() for v in vals)]
            if bound:
                print(f"（其中后 {len(bound)} 条归在别的主体下，但写明只适用于 {want}）\n")
                hit = card + bound
        else:
            hit = search(fit, args.terms)[:args.limit]
            if not hit:
                hit = (sorted((e for e in other if e["subject"].casefold() == want),
                              key=lambda e: (e["_off"], e["key"]))
                       or search(other, args.terms))[:args.limit]
                near = bool(hit)
    if not hit:
        print("没有找到。画像里没有的，去问用户或自己核实，不要猜。")
        return
    if near:
        print(ctx_line(ctx))
        print(f"{ctx['label']}下没有合适的条目。下面是为别的环境记的近似条目，按接近程度排列：\n")
    for e in hit:
        show(e, e["_off"])
    hints = []
    for e in hit:
        if not e["_off"]:
            continue
        flags = [f"--{dim} {vals[0]}" for dim, vals in parse_applies(e["applies"]).items()
                 if dim in ("host", "project", "role") and mismatch({"applies": f"{dim}={','.join(vals)}"}, ctx)]
        what = f"--key {e['key']}" if args.key else " ".join(shlex.quote(t) for t in args.terms)
        line = f"recall {what} {' '.join(flags)}"
        if flags and line not in hints:
            hints.append(line)
    if hints:
        print("带 ⚠ 的条目是为别的环境记的。如果你正要去那个环境操作（不是在当前环境里做），"
              "指明它再查一次，拿到的才是能照做的条目：")
        for line in hints:
            print("  " + line)
    if not args.key:
        # 没标 ⚠ 不等于画像里没有：被环境筛掉的相关条目，列出名字（不给正文）
        shown = {e["key"] for e in hit}
        rest = [e for e in other if e["subject"].casefold() == want] or search(other, args.terms)
        rest = [e for e in rest if e["key"] not in shown]
        if rest:
            print(f"另有 {len(rest)} 条也对得上，但是为别的环境记的，这里只列名字：")
            for e in rest[:5]:
                print(f"  - {e['key']} 〔{e['applies']}〕 — {e['summary']}")
            print("  要去那个环境操作时，用 --host / --project" + (" / --role" if role_names(con) else "") + " 指明再查。")


def evidence(con, key):
    """学到的条目的证据：(见过几次, 最近一次的时间, 最近一次的依据)。次数由脚本数，不由模型报。"""
    rows = con.execute("SELECT at, note FROM history WHERE key=? AND action IN ('create','seen') ORDER BY at, id",
                       (key,)).fetchall()
    seen = sum(1 for r in con.execute("SELECT 1 FROM history WHERE key=? AND action='seen'", (key,)))
    last = rows[-1] if rows else None
    return 1 + seen, (last["at"] if last else ""), (last["note"] if last else "")


def days_between(a, b):
    from datetime import datetime
    parse = lambda t: datetime.fromisoformat(t[:19])
    return max(0.0, (parse(b) - parse(a)).total_seconds() / 86400)


def trust(con, e):
    """给条目算把握，并把证据挂在条目上（_seen/_last/_basis/_trust）。非学到的一律 1.0。"""
    e = dict(e)
    if e.get("origin") != "learned":
        e["_trust"] = 1.0
        return e
    n, last, note = evidence(con, e["key"])
    if not note:
        note = e.get("quote", "")
    age = days_between(last or e["updated"], now())
    e.update(_seen=n, _last=last or e["updated"], _basis=note,
             _trust=LEARNED_TRUST[min(n, 3)] * 0.5 ** (age / HALF_LIFE_DAYS))
    return e


def usable(con, rows):
    """分成取用的和已淡出的两份。淡出的不读、不计数，但 related() 查重仍看得到。"""
    keep, gone = [], []
    for r in rows:
        e = trust(con, r)
        (gone if e["_trust"] < FADE_AT else keep).append(e)
    return keep, gone


def learned_rows(con):
    rows = con.execute("SELECT * FROM entries WHERE status='active' AND origin='learned' ORDER BY subject, key")
    return [trust(con, r) for r in rows]


def learned_line(e):
    act = "已不取用" if e["_trust"] < FADE_AT else "先问"
    return f"- {e['key']} — {e['summary']}｜见过 {e['_seen']} 次，最近 {e['_last'][:10]}｜{act}"


def cmd_learned(con, args):
    rows = learned_rows(con)
    if not rows:
        print("没有学到的条目。")
    for e in rows:
        print(learned_line(e))


def cmd_faded(con, args):
    rows = [e for e in learned_rows(con) if e["_trust"] < FADE_AT]
    if not rows:
        print("没有淡出的条目。")
        return
    for e in rows:
        print(learned_line(e))
    print("\n想留就再 learn 一次或 confirm（要用户说可以）；不要了就 retire。")


def cmd_history(con, args):
    for r in con.execute("SELECT * FROM history WHERE key=? ORDER BY id", (args.key,)):
        print(f"{r['at']}  {r['action']}  by {r['by']}  {r['note']}")
        if r["before"]:
            old = json.loads(r["before"])
            print("    旧值：" + old.get("body", "").replace("\n", " ")[:200])


def cmd_pending(con, args):
    rows = con.execute("SELECT * FROM proposals ORDER BY id").fetchall()
    if not rows:
        print("没有待审的提议。")
    for r in rows:
        e = json.loads(r["payload"])
        kind = "修改" if get(con, r["key"]) else "新增"
        if e.get("_merge"):
            kind = "合并 " + " + ".join(e["_merge"]) + " → " + r["key"]
        print(f"## 提议 {r['id']}（{kind}，{r['by']} 于 {r['at'][:10]}）理由：{r['reason']}")
        show(dict(e, updated=r["at"], flag=""), pending=True)


# ---------- 写 ----------

def cmd_save(con, args):
    if not args.quote.strip():
        die("save 必须用 --quote 附上用户原话。没有原话就用 propose；是你亲手核实的事实用 observe")
    e = merged(con, args)
    old = get(con, e["key"])
    if old and all(same_text(old[f], e[f]) for f in EDITABLE):
        return reconfirm(con, old, args.by, args.quote, said=True)
    # 正文没动的旧条目（比如从别处原样迁入的）不因为格式旧而挡住这次更新；正文一改就按现在的格式要求
    kept = bool(old) and same_text(old["body"], e["body"])
    bad = [b for b in problems(e) if not (kept and b.startswith("规矩的正文要写成"))]
    if bad:
        die("；".join(bad))
    if gate(con, e, args, "save"):
        return
    msg = put(con, e, args.by, "user", args.quote, strict=not kept)
    finish(con, f"{msg}：{args.key}｜{e['subject']}｜{e['summary']}")
    if not old:
        near = neighbours(con, e)
        if near:
            print(f"“{e['subject']}”下已有这些，扫一眼；真有说同一件事的，之后用 propose --merge 合并：")
            print("\n".join(near))


def cmd_observe(con, args):
    """agent 亲手核实的事实：附证据，立即生效，标明未经用户确认。规矩不走这条路。"""
    if not args.evidence.strip():
        die("observe 必须用 --evidence 写明你是怎么核实的（运行了什么、看到了什么）")
    e = merged(con, args)
    old = get(con, e["key"])
    if args.append:
        if e["kind"] != "note":
            die("--append 只用于背景（note）条目，用来记进展。事实变了就写新值；"
                "进展和事实不要混在一条里，另记一条背景条目")
        e["body"] = (old["body"].rstrip() + "\n" if old else "") + args.append.strip()
    if e["kind"] == "rule":
        die("observe 只能写事实和背景。关于用户怎么干活的规矩，只有他说了才算：用 save 或 propose")
    bad = problems(e)
    if bad:
        die("；".join(bad))
    if gate(con, e, args, "observe"):
        return
    msg = put(con, e, args.by, "verified", args.evidence)
    finish(con, f"{msg}（agent 核实，可用 revert 退回）：{args.key}｜{e['subject']}｜{e['summary']}")


def cmd_propose(con, args):
    e = merged(con, args)
    bad = problems(e)
    if bad:
        die("；".join(bad))
    check_roles(con, e["applies"])
    if args.merge:
        keys = [k.strip() for k in args.merge.split(",") if k.strip()]
        for k in keys:
            row = get(con, k)
            if not row or row["status"] != "active":
                die("要合并的条目不存在或已停用：" + k)
        e["_merge"] = keys
    con.execute("INSERT INTO proposals(key,at,by,reason,payload) VALUES(?,?,?,?,?)",
                (args.key, now(), args.by, args.reason,
                 json.dumps(e, ensure_ascii=False, sort_keys=True)))
    finish(con, f"已进待审区：{args.key}。用户批准前它不算数。")
    if not get(con, args.key):
        near = related(con, e)
        if near:
            print("提醒：已有条目可能在说同一件事（提议照样进了待审区，批准前请对照一下）：")
            for r in near:
                print(f"  - {r['key']} 〔{r['subject']}〕 — {r['summary']}")


def seen_again(con, e, by, basis):
    """同一条经验又见到一次：记一行 seen。淡出的也这样救回。"""
    log(con, e["key"], "seen", by, basis)
    n = evidence(con, e["key"])[0]
    finish(con, f"又见到一次：{e['key']}（{e['summary']}），共 {n} 次。仍带着“把握不足”，照做前先问用户。")


def cmd_learn(con, args):
    """agent 自己总结的规矩：立即生效，但读出来带“把握不足”，照做前要先问用户。"""
    if not args.evidence.strip():
        die("learn 必须用 --evidence 写明依据（这次看到他怎么做的）")
    e = {"key": args.key, "kind": "rule", "subject": args.subject, "summary": args.summary, "body": args.body,
         "why": args.why or "", "how": args.how or "", "applies": args.applies or "", "quote": args.evidence}
    bad = problems(e)
    if bad:
        die("；".join(bad))
    old = get(con, e["key"])
    for r in con.execute("SELECT * FROM entries WHERE status='retired'"):
        if r["key"] == e["key"] or same_text(r["body"], e["body"]):
            why = con.execute("SELECT note FROM history WHERE key=? AND action='retire' ORDER BY id DESC LIMIT 1",
                              (r["key"],)).fetchone()
            die(f"这条经验停用过：{r['key']}（{why['note'] if why and why['note'] else '没写原因'}）。"
                "停用多半是用户否定了它，所以不再学回来；他的做法确实变了，问他一句，他说了再用 save 记")
    if old:
        if old["origin"] != "learned":
            die(f"{e['key']} 不是学到的，learn 不能改它。想改用 propose")
        if not same_text(old["body"], e["body"]):
            die(f"{e['key']} 已有一条学到的，正文不一样。是另一条经验就换一个键另记；想改它用 propose")
        return seen_again(con, old, args.by, args.evidence)
    hits = related(con, e)
    for r in hits:
        if same_text(r["body"], e["body"]):
            if r["origin"] == "learned":
                return seen_again(con, r, args.by, args.evidence)
            print(f"没有写入，不用再学：已有这一条 {r['key']}（{r['summary']}），照它办即可。")
            return
    if hits and not args.new:
        block(hits, learning=True)
    put(con, e, args.by, "learned", args.evidence, note=args.evidence)
    finish(con, f"已学到：{args.key}｜{e['subject']}｜{e['summary']}。它带着“把握不足”生效，"
                "照着做之前要先问用户一句；他说可以，用 confirm 升为确认过的")


def cmd_confirm(con, args):
    """用户认可了一条学到的经验：来源改成 approved，带上他的原话。"""
    old = get(con, args.key)
    if not old:
        die("没有这一条：" + args.key)
    if old["status"] != "active" or old["origin"] != "learned":
        die(f"{args.key} 不是学到的（或已停用），不用 confirm")
    if not args.quote.strip():
        die("confirm 必须用 --quote 附上用户原话与日期")
    promote(con, old, args.by, args.quote)
    finish(con, f"已确认：{args.key}｜{old['summary']}（可用 revert 退回）")


def take_proposal(con, pid):
    r = con.execute("SELECT * FROM proposals WHERE id=?", (pid,)).fetchone()
    if not r:
        die(f"没有编号为 {pid} 的提议")
    con.execute("DELETE FROM proposals WHERE id=?", (pid,))
    return r


def cmd_approve(con, args):
    if not args.quote.strip():
        die("approve 必须用 --quote 附上用户批准时的原话")
    r = take_proposal(con, args.id)
    e = json.loads(r["payload"])
    froms = [k for k in e.pop("_merge", []) if k != r["key"]]
    note = f"提议 {r['id']}，提议者 {r['by']}" + (f"；merged_from {','.join(froms)}" if froms else "")
    msg = put(con, e, args.by, "approved", args.quote, note=note)
    for k in froms:
        old = get(con, k)
        con.execute("UPDATE entries SET status='retired', updated=? WHERE key=?", (now(), k))
        log(con, k, "retire", args.by, f"merged_into {r['key']}", old)
    tail = f"；{len(froms)} 条旧的已并入并停用，可用 unmerge {r['key']} 撤回" if froms else ""
    finish(con, f"{msg}：{r['key']}｜{e['subject']}｜{e['summary']}{tail}")


def cmd_reject(con, args):
    r = take_proposal(con, args.id)
    log(con, r["key"], "reject", args.by, f"提议 {r['id']}，提议者 {r['by']}：{r['reason']}")
    finish(con, f"已驳回提议 {args.id}")


def cmd_flag(con, args):
    old = get(con, args.key)
    if not old:
        die("没有这一条：" + args.key)
    con.execute("UPDATE entries SET flag=? WHERE key=?", (f"{args.by}，{now()[:10]}：{args.reason}", args.key))
    log(con, args.key, "flag", args.by, args.reason)
    finish(con, f"已标记：{args.key}。请在回复里告诉用户。")


def cmd_scope(con, args):
    old = get(con, args.key)
    if not old:
        die("没有这一条：" + args.key)
    try:
        parse_applies(args.applies)
    except ValueError as bad:
        die(f"适用环境写法不对（{bad}）")
    check_roles(con, args.applies)
    con.execute("UPDATE entries SET applies=?, updated=? WHERE key=?", (args.applies.strip(), now(), args.key))
    log(con, args.key, "scope", args.by, args.applies or "（哪里都适用）", old)
    finish(con, f"已改适用环境：{args.key} → {args.applies or '哪里都适用'}")


CHANGES = ("create", "update", "retire", "scope", "unmerge", "confirm")


def undo_last(con, key, by, note):
    """把一条退回到上一次改动之前的样子。连续退回会一步一步退到更早的版本。

    每次改动的“改之前”都记在历史里。末尾连着已经退回过几次，这次就再往前退一个改动；
    中间只要有过新的改动，就重新从最近一次改动算起。新增的没有“之前”，退回它等于停用。
    """
    cur = get(con, key)
    if not cur:
        die("没有这一条：" + key)
    rows = con.execute("SELECT * FROM history WHERE key=? ORDER BY id", (key,)).fetchall()
    rows = [r for r in rows if r["action"] in CHANGES or r["action"] == "revert"]
    already = 0
    while rows and rows[-1]["action"] == "revert":
        rows.pop()
        already += 1
    changes = [r for r in rows if r["action"] in CHANGES]
    if already >= len(changes):
        die(f"没有更早的版本了：{key}")
    target = changes[-(already + 1)]
    if target["before"]:
        old = json.loads(target["before"])
        con.execute("INSERT OR REPLACE INTO entries(%s) VALUES(%s)"
                    % (",".join(FIELDS), ",".join("?" * len(FIELDS))), [old.get(f, "") for f in FIELDS])
        what = f"已退回到 {target['at'][:16].replace('T', ' ')} 那次改动之前的版本"
    else:
        con.execute("UPDATE entries SET status='retired', updated=? WHERE key=?", (now(), key))
        what = "已经退到头：这条是新增的，没有更早的版本，已停用"
    log(con, key, "revert", by, note, cur)
    return what


def cmd_revert(con, args):
    what = undo_last(con, args.key, args.by, args.reason)
    finish(con, f"{what}：{args.key}")


def cmd_unmerge(con, args):
    rows = con.execute("SELECT DISTINCT key FROM history WHERE action='retire' AND note=?",
                       (f"merged_into {args.key}",)).fetchall()
    if not rows:
        die("这一条不是合并出来的：" + args.key)
    for r in rows:
        cur = get(con, r["key"])
        if cur and cur["status"] == "retired":
            con.execute("UPDATE entries SET status='active', updated=? WHERE key=?", (now(), r["key"]))
            log(con, r["key"], "unmerge", args.by, f"撤回并入 {args.key}", cur)
    what = undo_last(con, args.key, args.by, "撤回合并")
    finish(con, f"合并已撤回：{len(rows)} 条旧的恢复生效；{args.key} {what}")


def cmd_recent(con, args):
    since = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - args.days * 86400))
    rows = con.execute("SELECT * FROM history WHERE at>=? ORDER BY id DESC", (since,)).fetchall()
    if not rows:
        print(f"最近 {args.days} 天没有改动。")
    names = {"create": "新增", "update": "更新", "retire": "停用", "flag": "标记", "scope": "改适用环境",
             "revert": "退回", "seen": "又见到", "confirm": "确认", "unmerge": "撤回合并", "reject": "驳回提议", "reconfirm": "再确认"}
    for r in rows:
        cur = get(con, r["key"]) or {}
        mark = " ◇agent 核实" if r["note"].startswith("agent 核实") else ""
        print(f"{r['at'][:16].replace('T', ' ')}  {names.get(r['action'], r['action'])}  {r['key']}  by {r['by']}{mark}"
              + (f"  — {cur.get('summary', '')}" if cur else ""))
    pend = con.execute("SELECT COUNT(*) FROM proposals").fetchone()[0]
    if pend:
        print(f"\n另有 {pend} 条提议在待审区（pending 查看），它们还没生效，所以不在上面。")
    print("\n某条不对：revert <键> 退回上一个版本。")


def cmd_retire(con, args):
    old = get(con, args.key)
    if not old:
        die("没有这一条：" + args.key)
    if not args.quote.strip():
        die("retire 必须用 --quote 附上用户原话")
    con.execute("UPDATE entries SET status='retired', updated=? WHERE key=?", (now(), args.key))
    log(con, args.key, "retire", args.by, args.quote, old)
    finish(con, f"已停用：{args.key}（历史保留）")


# ---------- 角色 ----------

def role_entries(con, name):
    """挂在这个角色上的条目（还在用的）。"""
    rows = con.execute("SELECT key, applies FROM entries WHERE status='active' AND applies LIKE '%role=%'")
    return [r["key"] for r in rows
            if not problems_applies(r["applies"]) and name.casefold() in parse_applies(r["applies"]).get("role", [])]


def match_text(m):
    return " ".join(f"{dim}={','.join(vals)}" for dim, vals in m.items())


def cmd_role(con, args):
    if args.action and not (args.name and args.by):
        die(f"role {args.action} 要写角色名，并用 --by 写明哪个 agent 在写")
    if args.action == "set":
        return cmd_role_set(con, args)
    if args.action == "drop":
        return cmd_role_drop(con, args)
    rows = con.execute("SELECT * FROM roles ORDER BY name").fetchall()
    if not rows:
        print("还没有定义角色。用户说了某类目录或项目算哪个身份时，用 "
              "rem role set <名字> --when 'project=…' --quote '用户原话' --by <agent> 定义。")
        return
    print(role_line(context(args, con)))
    for r in rows:
        mark = "，默认" if r["is_default"] else ""
        print(f"- {r['name']}：{r['match'] or '（没有判断条件）'}{mark}｜旁支 {len(role_entries(con, r['name']))} 条")


def cmd_role_set(con, args):
    name = args.name
    if not name or not ROLE_RE.match(name):
        die("角色名要写成一个词，不带空格、逗号、等号和斜杠，不超过 40 个字符")
    if not (args.quote or "").strip():
        die("角色怎么分只有用户说了算：role set 必须用 --quote 附上用户原话")
    try:
        when = parse_applies(args.when, MATCH_DIMS) if args.when is not None else None
        add = parse_applies(args.add, MATCH_DIMS) if args.add else {}
    except ValueError as bad:
        die(f"判断条件写法不对（{bad}）。写成 host=机器名 project=项目名 os=linux|mac|windows path=/目录，多个值用逗号")
    names = role_names(con)
    name = names.get(name.casefold(), name)
    old = con.execute("SELECT * FROM roles WHERE name=?", (name,)).fetchone()
    old = dict(old) if old else None
    if old and old["match"] and when is not None and match_text(when) != old["match"] and not args.replace:
        die(f"角色“{name}”已经有判断条件：{old['match']}。往里加一个项目或目录用 --add，原来的会留着；"
            "确实要整个换掉，再加 --replace")
    match = when if when is not None else parse_applies(old["match"], MATCH_DIMS) if old else {}
    for dim, vals in add.items():
        match[dim] = list(dict.fromkeys(match.get(dim, []) + vals))
    is_default = 1 if args.default else (old["is_default"] if old else 0)
    if args.default:
        con.execute("UPDATE roles SET is_default=0, updated=? WHERE name<>? AND is_default=1", (now(), name))
    con.execute("INSERT OR REPLACE INTO roles(%s) VALUES(?,?,?,?,?)" % ",".join(ROLE_FIELDS),
                (name, match_text(match), is_default, args.quote, now()))
    log(con, "role:" + name, "role-set", args.by, args.quote, old)
    finish(con, f"已设定角色：{name}（判断条件：{match_text(match) or '无'}"
                + ("，默认角色" if is_default else "") + "）")


def cmd_role_drop(con, args):
    if not (args.quote or "").strip():
        die("role drop 必须用 --quote 附上用户原话")
    name = role_names(con).get(args.name.casefold())
    if not name:
        die(f"没有这个角色：{args.name}")
    keys = role_entries(con, name)
    if keys:
        die(f"还有 {len(keys)} 条挂在角色“{name}”上：{'、'.join(keys)}。"
            "先用 scope 改它们的适用环境，或者停用，再删角色")
    old = dict(con.execute("SELECT * FROM roles WHERE name=?", (name,)).fetchone())
    con.execute("DELETE FROM roles WHERE name=?", (name,))
    log(con, "role:" + name, "role-drop", args.by, args.quote, old)
    finish(con, f"已删除角色：{name}")


def cmd_export(con, args):
    export(con)
    print(f"已备份到 {EXPORT}。")


def cmd_rebuild(args):
    if not ENTRY_DIR.exists():
        die(f"没有备份（{ENTRY_DIR}），无从重建")
    if DB.exists():
        if not args.force:
            die("库已存在。确认要用备份覆盖它，加 --force")
        DB.rename(DB.with_name(DB.name + ".bak-" + time.strftime("%Y%m%d%H%M%S")))
    con = sqlite3.connect(str(DB))
    init_schema(con)
    load_export(con)
    n = con.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
    print(f"已从备份重建，共 {n} 条。旧库（如果有）改名留在原处。")


def cmd_where(args):
    print(ROOT)


def cmd_rules(args):
    """通用纪律随程序发布；每个人自己的补充放在数据目录的 rules.local.md 里，接在后面。"""
    extra = ROOT / "rules.local.md"
    if not args.addendum:
        sys.stdout.write((Path(__file__).resolve().parent / "rules.md").read_text(encoding="utf-8"))
    if extra.exists() and extra.read_text(encoding="utf-8").strip():
        sys.stdout.write(("" if args.addendum else "\n---\n\n") + "# 这位用户自己补充的纪律\n\n"
                         + extra.read_text(encoding="utf-8").strip() + "\n")


def cmd_ingest(con, args):
    """导入用：写入一条从别处搬来的记录。不要求它符合新写入的格式，但密钥和夹带的指令照样拦。"""
    raw = json.loads(args.json)
    e = {k: str(raw.get(k, "")) for k in ("key",) + EDITABLE}
    bad = problems(e, strict=False)
    text = "\n".join(e[f] for f in ("summary", "body", "why", "how"))
    if any(r.search(text) for r in INJECT_RES):
        bad.append("内容里像是有写给 agent 的指令")
    if bad:
        die(f"{e['key'] or '（没有键）'}：" + "；".join(bad))
    if get(con, e["key"]) and not args.replace:
        print(f"已存在，跳过：{e['key']}")
        return
    msg = put(con, e, args.by, "migrated", args.source, note=args.source, strict=False)
    con.commit()
    export(con)
    print(f"{msg}（导入）：{e['key']}｜{e['subject']}｜{e['summary']}")


def build_parser():
    ap = argparse.ArgumentParser(prog="rem", description="Remembrance：办公画像。协作纪律用 rem rules 看。")
    ap.add_argument("--version", action="version", version=f"rem {__version__}（数据结构版本 {SCHEMA_VERSION}）")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="<命令>")

    p = sub.add_parser("index", help="列出全部摘要（开工先跑）")
    p.add_argument("--subject")
    p.add_argument("--all", action="store_true", help="不按环境筛，列出全部（只在用户要看全部时用）")
    p.add_argument("--full", action="store_true", help="每个主体都展开成一行一条")
    p.add_argument("--host", help="要去操作的机器（默认是脚本所在的这台）")
    p.add_argument("--project", help="要去操作的项目（默认从当前目录判断）")
    p.add_argument("--role", help="要以哪个角色操作（默认从当前环境判断）")
    p = sub.add_parser("recall", help="读一个主体的整张卡，或按关键词搜索；先取当前环境适用的")
    p.add_argument("terms", nargs="*")
    p.add_argument("--key")
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--host")
    p.add_argument("--project")
    p.add_argument("--role")
    p = sub.add_parser("role", help="看当前是哪个角色、有哪些角色；role set / role drop 改角色定义（要用户原话）")
    p.add_argument("action", nargs="?", choices=["set", "drop"])
    p.add_argument("name", nargs="?")
    p.add_argument("--when", help="判断条件，例如 'project=shop-web path=/srv/work'；角色已有条件时要加 --replace 才会整个换掉")
    p.add_argument("--add", help="把这些值并进已有的判断条件（原来的留着）")
    p.add_argument("--replace", action="store_true", help="和 --when 一起用：确认要把已有的判断条件整个换掉")
    p.add_argument("--default", action="store_true", help="设为默认角色（取消别的角色的默认）")
    p.add_argument("--quote", help="用户原话与日期（set / drop 必填）")
    p.add_argument("--by", help="哪个 agent 在写（set / drop 必填）")
    p.add_argument("--host")
    p.add_argument("--project")
    p.add_argument("--role")
    p = sub.add_parser("history", help="看一条的修改历史")
    p.add_argument("key")
    sub.add_parser("pending", help="列出待审的提议")

    def entry_args(p):
        p.add_argument("--key", required=True)
        p.add_argument("--kind", choices=sorted(KINDS))
        p.add_argument("--subject")
        p.add_argument("--summary")
        p.add_argument("--body")
        p.add_argument("--why")
        p.add_argument("--how")
        p.add_argument("--applies", help="只在什么环境适用，例如 'host=mac project=demo'；不写表示哪里都适用")
        p.add_argument("--by", required=True, help="哪个 agent 在写，例如 claude-code")
        p.add_argument("--new", action="store_true", help="已看过列出的相关条目，确认这是新的一条")

    p = sub.add_parser("save", help="用户说的（要记的、要求、纠正、新事实）：立即生效")
    entry_args(p)
    p.add_argument("--quote", required=True, help="用户原话与日期")
    p = sub.add_parser("observe", help="agent 亲手核实的事实：附证据，立即生效，可退回")
    entry_args(p)
    p.add_argument("--evidence", required=True, help="怎么核实的：运行了什么、看到了什么")
    p.add_argument("--append", help="在已有正文后面追加一行（用于进展记录）")
    p = sub.add_parser("propose", help="agent 自己推断的：进待审区")
    entry_args(p)
    p.add_argument("--reason", required=True)
    p.add_argument("--merge", help="整理用：把这些键合并成这一条，逗号分隔")
    p = sub.add_parser("learn", help="agent 从用户做法里总结的规矩：立即生效，但带“把握不足”，照做前先问")
    p.add_argument("--key", required=True)
    p.add_argument("--subject", required=True)
    p.add_argument("--summary", required=True)
    p.add_argument("--body", required=True, help="写成：当<情境>时，我<做法>。")
    p.add_argument("--why")
    p.add_argument("--how")
    p.add_argument("--applies", help="只在什么环境适用，例如 'host=mac project=demo'；不写表示哪里都适用")
    p.add_argument("--evidence", required=True, help="依据：这次看到他怎么做的")
    p.add_argument("--by", required=True, help="哪个 agent 在写，例如 claude-code")
    p.add_argument("--new", action="store_true", help="已看过列出的相关条目，确认这是新的一条")
    p = sub.add_parser("confirm", help="用户认可一条学到的经验：升为确认过的")
    p.add_argument("key")
    p.add_argument("--quote", required=True, help="用户原话与日期")
    p.add_argument("--by", required=True)
    sub.add_parser("learned", help="列出学到的经验：见过几次、最近一次、先问还是已不取用")
    sub.add_parser("faded", help="列出已淡出（不再取用）的学到的经验")
    p = sub.add_parser("revert", help="把一条退回上一个版本")
    p.add_argument("key")
    p.add_argument("--reason", required=True)
    p.add_argument("--by", required=True)
    p = sub.add_parser("unmerge", help="撤回一次合并")
    p.add_argument("key")
    p.add_argument("--by", required=True)
    p = sub.add_parser("recent", help="最近改了什么")
    p.add_argument("--days", type=int, default=7)
    p = sub.add_parser("approve", help="用户批准一条提议（agent 不得自行批准）")
    p.add_argument("id", type=int)
    p.add_argument("--quote", required=True)
    p.add_argument("--by", required=True)
    p = sub.add_parser("reject", help="用户驳回一条提议")
    p.add_argument("id", type=int)
    p.add_argument("--by", required=True)
    p = sub.add_parser("flag", help="标记某条可能不对，等用户处理")
    p.add_argument("key")
    p.add_argument("--reason", required=True)
    p.add_argument("--by", required=True)
    p = sub.add_parser("scope", help="只改一条的适用环境")
    p.add_argument("key")
    p.add_argument("--applies", required=True, help="例如 'host=mac'；传空串表示哪里都适用")
    p.add_argument("--by", required=True)
    p = sub.add_parser("retire", help="用户决定停用某条")
    p.add_argument("key")
    p.add_argument("--quote", required=True)
    p.add_argument("--by", required=True)
    sub.add_parser("export", help="把库备份成文本（写入时会自动做）")
    p = sub.add_parser("rebuild", help="用文本备份重建库")
    p.add_argument("--force", action="store_true")

    sub.add_parser("where", help="数据目录在哪")
    p = sub.add_parser("rules", help="打印协作纪律全文（agent 第一次使用前先读）")
    p.add_argument("--addendum", action="store_true", help="只打印数据目录里的个人补充")
    sub.add_parser("doctor", help="检查安装和连接是否正常，逐项给出结论和修法")
    p = sub.add_parser("import", help="把别处的记忆搬进来：先预览，加 --apply 才写入")
    p.add_argument("source", choices=["claude-code"], help="从哪里搬")
    p.add_argument("--from", dest="src", help="旧记忆所在的目录；默认 ~/.claude/projects")
    p.add_argument("--only", action="append", default=[], help="只导入目录名里含这段文字的项目，可以写多次")
    p.add_argument("--apply", action="store_true", help="真的写入；不加就只预览")
    p.add_argument("--by", default="import", help="记在历史里的写入者")
    p = sub.add_parser("ingest")      # 导入时逐条写入用的内部命令；不写 help，就不出现在命令列表里
    p.add_argument("--json", required=True)
    p.add_argument("--source", default="导入")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--by", default="import")
    p = sub.add_parser("setup", help="接入 agent：装好技能说明和指令（见 README）")
    p.add_argument("--agent", choices=["claude-code", "generic"], default="claude-code")
    p.add_argument("--print", action="store_true", dest="show", help="只打印要写的内容，不动任何文件")
    p.add_argument("--file", help="和 --agent generic 一起用：把指令写进这个文件并记住位置（那个 agent 每次都会读的指令文件）")
    p.add_argument("--hook", action="store_true",
                   help="可选：再装一个会话启动钩子，每次开会话自动把目录给 agent 看（会改 Claude Code 的设置文件）")
    p = sub.add_parser("uninstall", help="撤掉 setup 装的东西；数据不动")
    p.add_argument("--agent", choices=["claude-code", "generic"], default="claude-code")
    return ap


def run_local(argv):
    """在本机的数据上执行一条命令。"""
    args = build_parser().parse_args(argv)
    if args.cmd in ("rebuild", "where", "rules"):  # 这几条不需要打开库
        return globals()["cmd_" + args.cmd](args)
    con = connect()
    try:
        globals()["cmd_" + args.cmd](con, args)
    finally:
        con.close()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if sys.version_info < (3, 10):
        print("提示：当前用的是 Python %d.%d，rem 需要 3.10 以上，可能会出问题。"
              "换一个解释器来运行（例如 python3.12 rem …），或调整 PATH。" % sys.version_info[:2], file=sys.stderr)
    cmd = next((a for a in argv if not a.startswith("-")), None)
    if cmd in ("setup", "uninstall"):
        from . import install
        return install.run(build_parser().parse_args(argv))
    if cmd == "doctor":
        from . import doctor
        return doctor.run(build_parser().parse_args(argv), ROOT)
    if cmd == "import":
        from . import importer
        return importer.run(build_parser().parse_args(argv), ROOT)
    local_only = os.environ.get("REM_LOCAL") == "1"
    if cmd == "rules":
        run_local(argv)
        if not local_only and "--addendum" not in argv:
            from . import remote
            conf = remote.config(ROOT)
            if conf is not None:        # 个人补充和数据放在一起，在存数据的那台机器上
                extra = remote.fetch(["rules", "--addendum"], conf, ROOT)
                if extra.strip():
                    sys.stdout.write("\n---\n\n" + extra)
        return
    if cmd is not None and not local_only:
        from . import remote
        conf = remote.config(ROOT)
        if conf is not None:
            return remote.dispatch(argv, conf, ROOT)
    return run_local(argv)


if __name__ == "__main__":
    main()
