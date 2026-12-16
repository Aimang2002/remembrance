"""rem setup / rem uninstall：把 Remembrance 接到 agent 上，或者撤掉。只动自己写的东西，不碰数据。"""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCHER = HERE.parent / "rem"            # 从仓库直接用时的启动脚本；pip 安装的没有它
BEGIN, END = "<!-- remembrance:begin -->", "<!-- remembrance:end -->"
HOOK_EVENT = "SessionStart"
HOOK_MARK = "# remembrance"


class SettingsError(Exception):
    """settings.json 的形状没法安全地改。"""


def claude_dir():
    return Path(os.environ.get("REM_CLAUDE_DIR") or Path.home() / ".claude")


def bin_dir():
    return Path(os.environ.get("REM_BIN_DIR") or Path.home() / ".local" / "bin")


def on_path(directory):
    return str(directory) in os.environ.get("PATH", "").split(os.pathsep)


def ours(path):
    """PATH 上的这个 rem 是不是我们自己。"""
    try:
        return LAUNCHER.exists() and Path(path).resolve() == LAUNCHER.resolve()
    except OSError:
        return False


def command(link=False, dry=False):
    """agent 该用什么命令调用 rem。能用短的就用短的，否则给绝对路径。"""
    found = shutil.which("rem")
    if found and (ours(found) or not LAUNCHER.exists()):
        return "rem", None
    if LAUNCHER.exists():
        target = bin_dir() / "rem"
        if link and on_path(bin_dir()) and not target.exists() and not found:
            if not dry:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(LAUNCHER)
            return "rem", target
        return str(LAUNCHER), None
    return f"{sys.executable} -m remembrance", None


def render(name, rem):
    return (HERE / "templates" / name).read_text(encoding="utf-8").replace("{rem}", rem)


def hook_command(rem):
    return f"{rem} index {HOOK_MARK}"


def load_settings(path):
    """读 Claude Code 的设置。返回 (数据, 问题)；没有文件时数据是空对象。"""
    if not path.exists():
        return {}, None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as bad:
        return None, f"{path} 读不了（{bad}）"
    try:
        data = json.loads(text)
    except ValueError as bad:
        return None, f"{path} 不是合法的 JSON（{bad}）"
    if not isinstance(data, dict):
        return None, f"{path} 里应该是一个 JSON 对象"
    return data, None


def check_hook_shape(data, path):
    """只查要改的那两层；别的形状不动，也不因此拦下整个 setup。"""
    hooks = data.get("hooks")
    if hooks is not None and not isinstance(hooks, dict):
        raise SettingsError(f"{path} 里的 hooks 不是对象")
    if isinstance(hooks, dict):
        groups = hooks.get(HOOK_EVENT)
        if groups is not None and not isinstance(groups, list):
            raise SettingsError(f"{path} 里的 hooks.{HOOK_EVENT} 不是列表")


def our_hook(hook):
    return (isinstance(hook, dict) and isinstance(hook.get("command"), str)
            and hook["command"].rstrip().endswith(HOOK_MARK))


def merge_hook(data, command, add, path):
    """把我们的 SessionStart 钩子合并进设置。返回 added / updated / present / none。"""
    hooks = data.get("hooks")
    if hooks is None:
        if not add:
            return "none"
        hooks = data["hooks"] = {}
    elif not isinstance(hooks, dict):
        raise SettingsError(f"{path} 里的 hooks 不是对象")
    groups = hooks.get(HOOK_EVENT)
    if groups is None:
        if not add:
            return "none"
        groups = hooks[HOOK_EVENT] = []
    elif not isinstance(groups, list):
        raise SettingsError(f"{path} 里的 hooks.{HOOK_EVENT} 不是列表")
    found = changed = False
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
            continue
        for hook in group["hooks"]:
            if our_hook(hook):
                found = True
                if hook.get("command") != command:
                    hook["command"] = command
                    changed = True
    if found:
        return "updated" if changed else "present"
    if not add:
        return "none"
    groups.append({"hooks": [{"type": "command", "command": command}]})
    return "added"


def hook_json(command):
    return json.dumps({"hooks": {HOOK_EVENT: [{"hooks": [{"type": "command", "command": command}]}]}},
                      ensure_ascii=False, indent=2)


def write_settings(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def remove_hooks(data):
    """删掉所有命令以 # remembrance 结尾的钩子，并清理因此变空的外壳。返回删掉的个数。"""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return 0
    removed = 0
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept = []
        event_removed = 0
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept.append(group)
                continue
            inner = group["hooks"]
            rest = [hook for hook in inner if not our_hook(hook)]
            if len(rest) == len(inner):
                kept.append(group)
                continue
            event_removed += len(inner) - len(rest)
            if rest:
                group["hooks"] = rest
                kept.append(group)
            # 一个钩子都不剩的组，整个去掉
        if event_removed:
            removed += event_removed
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
    if removed and not hooks:
        del data["hooks"]
    return removed


def without_block(text):
    if BEGIN in text and END in text:
        head, _, rest = text.partition(BEGIN)
        return (head.rstrip() + "\n\n" + rest.partition(END)[2].lstrip()).strip() + "\n" if (head + rest.partition(END)[2]).strip() else ""
    return text


def with_block(old, block):
    return (without_block(old).rstrip() + "\n\n" + block).lstrip()


def registry(root):
    """登记 --agent generic --file 写过哪些指令文件：一行一个绝对路径。只是本机的安装记录，不是画像数据。"""
    return Path(root) / "agents"


def registered(root):
    path = registry(root)
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return []
    return [Path(line.strip()) for line in lines if line.strip()]


def register(root, target):
    paths = registered(root)
    if target not in paths:
        paths.append(target)
        Path(root).mkdir(parents=True, exist_ok=True)
        registry(root).write_text("".join(f"{p}\n" for p in paths), encoding="utf-8")


def generic_block(rem):
    return BEGIN + "\n" + render("agents-snippet.md", rem).strip() + "\n" + END + "\n"


def setup_generic(args, root, hook_wanted):
    rem, linked = command(link=not args.show, dry=args.show)
    hook_note = "提示：会话启动钩子只支持 Claude Code，--agent generic 不加钩子。其余照常。"
    if not args.file:
        print("把下面这段放进那个 agent 每次都会读的指令文件里（比如它的 AGENTS.md）：\n")
        print(render("agents-snippet.md", rem))
        print("想让 rem 替你写进去并记住位置（之后 doctor 能检查、uninstall 能撤掉），"
              "加 --file <那个指令文件的路径>。")
        if hook_wanted:
            print(hook_note)
        return
    target = Path(args.file).expanduser()
    target = target if target.is_absolute() else Path.cwd() / target
    target = Path(os.path.abspath(target))
    if target.is_dir():
        print(f"错误：{target} 是个目录。--file 要给指令文件本身的路径。没有改动任何文件。", file=sys.stderr)
        sys.exit(2)
    try:
        old = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeError) as bad:
        print(f"错误：{target} 读不了（{bad}）。没有改动任何文件。", file=sys.stderr)
        sys.exit(2)
    block = generic_block(rem)
    state = "新建这个文件并写入" if not target.exists() else ("替换其中上次写的那一段" if BEGIN in old and END in old else "在末尾加上")
    if args.show:
        print(f"会在 {target} 里{state}：\n\n{block}")
        if old.strip():
            print("文件里别的内容不动。")
        print(f"会把这个位置登记在 {registry(root)}，之后 doctor 检查它、uninstall 撤掉它。")
        if hook_wanted:
            print(hook_note)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(with_block(old, block), encoding="utf-8")
    register(root, target)
    print(f"已接入。agent 用的命令：{rem}")
    print(f"  指令：{target}（{BEGIN} 和 {END} 之间的那一段；文件里别的内容没动）")
    print(f"  已登记这个位置：{registry(root)}")
    if linked:
        print(f"  链接：{linked} → {LAUNCHER}")
    print(f"  数据目录：{root}")
    print(f"新开的会话生效。撤掉用 {rem} uninstall，数据不会动。")
    if hook_wanted:
        print(hook_note)


def run(args):
    from .cli import ROOT
    if args.cmd == "uninstall":
        return uninstall(ROOT)
    hook_wanted = bool(getattr(args, "hook", False))
    if args.agent == "generic":
        return setup_generic(args, ROOT, hook_wanted)
    if getattr(args, "file", None):
        print("错误：--file 只和 --agent generic 一起用；Claude Code 的位置是固定的，不用指定。没有改动任何文件。",
              file=sys.stderr)
        sys.exit(2)
    settings = claude_dir() / "settings.json"
    data, problem = load_settings(settings)
    # 要装钩子时，先确认设置文件能安全地改，再动任何文件（包括链接和技能说明）。
    if hook_wanted and problem:
        print(f"错误：{problem}。没有改动任何文件。", file=sys.stderr)
        sys.exit(2)
    if hook_wanted:
        try:
            check_hook_shape(data, settings)
        except SettingsError as bad:
            print(f"错误：{bad}。没有改动任何文件。", file=sys.stderr)
            sys.exit(2)
    rem, linked = command(link=True, dry=args.show)
    hook_cmd = hook_command(rem)
    hook_problem = problem
    action = None
    if not hook_problem:
        try:
            action = merge_hook(data, hook_cmd, hook_wanted, settings)
        except SettingsError as bad:
            hook_problem = str(bad)
    skill = claude_dir() / "skills" / "remembrance" / "SKILL.md"
    memo = claude_dir() / "CLAUDE.md"
    block = BEGIN + "\n" + render("claude-snippet.md", rem).strip() + "\n" + END + "\n"
    old = memo.read_text(encoding="utf-8") if memo.exists() else ""
    new = with_block(old, block)
    if args.show:
        print(f"会写 {skill}：\n\n{render('SKILL.md', rem)}\n会在 {memo} 里加上（或替换）这一段：\n\n{block}")
        if hook_wanted:
            print(f"会在 {settings} 里加上（或更新）这个 {HOOK_EVENT} 钩子：\n\n{hook_json(hook_cmd)}")
        elif action == "updated":
            print(f"会更新 {settings} 里的 {HOOK_EVENT} 钩子命令为：{hook_cmd}")
        if hook_problem:
            print(f"提示：{hook_problem}，跳过钩子这一步，没有动它。")
        if linked:
            print(f"会建立链接 {linked} → {LAUNCHER}")
        if not linked and rem != "rem":
            print(f"不会建 rem 这个短命令；指令里用的是完整路径 {rem}")
        print(f"数据目录是 {ROOT}（不存在时会新建，里面的数据不动）")
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(render("SKILL.md", rem), encoding="utf-8")
    memo.parent.mkdir(parents=True, exist_ok=True)
    memo.write_text(new, encoding="utf-8")
    if action in ("added", "updated"):
        write_settings(settings, data)
    hook_line = None
    if hook_problem:
        pass
    elif hook_wanted:
        if action == "added":
            hook_line = f"  钩子：{settings}（已装上 {HOOK_EVENT} 钩子）"
        elif action == "updated":
            hook_line = f"  钩子：{settings}（{HOOK_EVENT} 钩子已更新）"
        else:
            hook_line = f"  钩子：{settings}（{HOOK_EVENT} 钩子已经装好）"
    elif action == "updated":
        hook_line = f"  钩子：{settings}（{HOOK_EVENT} 钩子的命令已更新）"
    print(f"已接入 Claude Code。agent 用的命令：{rem}")
    print(f"  Skill：{skill}")
    print(f"  指令：{memo}（{BEGIN} 和 {END} 之间的那一段）")
    if hook_line:
        print(hook_line)
    if linked:
        print(f"  链接：{linked} → {LAUNCHER}")
    elif rem != "rem":
        why = "PATH 上已经有别的 rem" if shutil.which("rem") else f"{bin_dir()} 不在 PATH 里"
        print(f"  没有建 rem 这个短命令（{why}）。写给 agent 的指令里用的是上面那个完整路径，一样能用；")
        print(f"  你自己在终端里也请用它，或者在代码仓库目录里用 ./rem。")
    print(f"  数据目录：{ROOT}")
    print(f"新开的会话生效。撤掉用 {rem} uninstall，数据不会动。")
    if hook_problem:
        print(f"提示：{hook_problem}，跳过钩子这一步，没有动它。")


def uninstall(root):
    done = []
    notes = []
    skill_dir = claude_dir() / "skills" / "remembrance"
    if (skill_dir / "SKILL.md").exists():
        (skill_dir / "SKILL.md").unlink()
        if not any(skill_dir.iterdir()):
            skill_dir.rmdir()
        done.append(f"删掉了 Skill：{skill_dir}")
    memo = claude_dir() / "CLAUDE.md"
    if memo.exists() and BEGIN in memo.read_text(encoding="utf-8"):
        rest = without_block(memo.read_text(encoding="utf-8"))
        if rest.strip():
            memo.write_text(rest, encoding="utf-8")
            done.append(f"去掉了 {memo} 里的那一段")
        else:
            memo.unlink()
            done.append(f"去掉了 {memo} 里的那一段（文件里没别的了，文件也删了）")
    link = bin_dir() / "rem"
    if link.is_symlink() and ours(link):
        link.unlink()
        done.append(f"删掉了链接：{link}")
    settings = claude_dir() / "settings.json"
    data, problem = load_settings(settings)
    if problem:
        notes.append(f"提示：{problem}，跳过钩子这一步，没有动它。")
    else:
        removed = remove_hooks(data)
        if removed:
            if data:
                write_settings(settings, data)
                done.append(f"删掉了钩子：{settings}（{removed} 个）")
            else:
                settings.unlink()
                done.append(f"删掉了钩子：{settings}（文件里没别的了，设置文件也删了）")
    for target in registered(root):
        try:
            text = target.read_text(encoding="utf-8") if target.exists() else ""
        except (OSError, UnicodeError) as bad:
            notes.append(f"提示：{target} 读不了（{bad}），没有动它；里面那一段请手动删。")
            continue
        if BEGIN in text and END in text:
            rest = without_block(text)
            if rest.strip():
                target.write_text(rest, encoding="utf-8")
                done.append(f"去掉了 {target} 里的那一段")
            else:
                target.unlink()
                done.append(f"去掉了 {target} 里的那一段（文件里没别的了，文件也删了）")
    if registry(root).exists():
        registry(root).unlink()
    print("\n".join(done) if done else "没有发现 setup 装过的东西。")
    for note in notes:
        print(note)
    print(f"数据没有动，还在 {root}。")
