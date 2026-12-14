"""rem setup / rem uninstall：把追忆接到 agent 上，或者撤掉。只动自己写的东西，不碰数据。"""
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCHER = HERE.parent / "rem"            # 从仓库直接用时的启动脚本；pip 安装的没有它
BEGIN, END = "<!-- remembrance:begin -->", "<!-- remembrance:end -->"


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


def without_block(text):
    if BEGIN in text and END in text:
        head, _, rest = text.partition(BEGIN)
        return (head.rstrip() + "\n\n" + rest.partition(END)[2].lstrip()).strip() + "\n" if (head + rest.partition(END)[2]).strip() else ""
    return text


def run(args):
    from .cli import ROOT
    if args.cmd == "uninstall":
        return uninstall(ROOT)
    if args.agent == "generic":
        rem, linked = command(link=not args.show, dry=args.show)
        print("把下面这段放进那个 agent 每次都会读的指令文件里（比如它的 AGENTS.md）：\n")
        print(render("agents-snippet.md", rem))
        return
    rem, linked = command(link=True, dry=args.show)
    skill = claude_dir() / "skills" / "remembrance" / "SKILL.md"
    memo = claude_dir() / "CLAUDE.md"
    block = BEGIN + "\n" + render("claude-snippet.md", rem).strip() + "\n" + END + "\n"
    old = memo.read_text(encoding="utf-8") if memo.exists() else ""
    new = (without_block(old).rstrip() + "\n\n" + block).lstrip()
    if args.show:
        print(f"会写 {skill}：\n\n{render('SKILL.md', rem)}\n会在 {memo} 里加上（或替换）这一段：\n\n{block}")
        if linked:
            print(f"会建立链接 {linked} → {LAUNCHER}")
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text(render("SKILL.md", rem), encoding="utf-8")
    memo.parent.mkdir(parents=True, exist_ok=True)
    memo.write_text(new, encoding="utf-8")
    print(f"已接入 Claude Code。agent 用的命令：{rem}")
    print(f"  Skill：{skill}")
    print(f"  指令：{memo}（{BEGIN} 和 {END} 之间的那一段）")
    if linked:
        print(f"  链接：{linked} → {LAUNCHER}")
    print(f"  数据目录：{ROOT}")
    print("新开的会话生效。撤掉用 rem uninstall，数据不会动。")


def uninstall(root):
    done = []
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
        else:
            memo.unlink()
        done.append(f"去掉了 {memo} 里的那一段")
    link = bin_dir() / "rem"
    if link.is_symlink() and ours(link):
        link.unlink()
        done.append(f"删掉了链接：{link}")
    print("\n".join(done) if done else "没有发现 setup 装过的东西。")
    print(f"数据没有动，还在 {root}。")
