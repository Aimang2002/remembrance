"""rem doctor：检查安装、数据位置和 Claude Code 接入是否正常，逐项给出结论和修法。"""
import json
import shutil
import sqlite3
import sys
from pathlib import Path

from . import __version__, cli, install, remote


class Report:
    """收集检查结果。一项正常或有问题各算一项；可选项没装不计数。"""

    def __init__(self):
        self.ok = 0
        self.bad = 0

    def good(self, text):
        print("✓ " + text)
        self.ok += 1

    def problem(self, text, fix):
        print("✗ " + text)
        print("  修法：" + fix)
        self.bad += 1

    def skip(self, text):
        print("– " + text)


def check_version(report):
    py = "%d.%d.%d" % sys.version_info[:3]
    label = f"程序版本 rem {__version__}，Python {py}"
    if sys.version_info < (3, 10):
        report.problem(label + "（低于 3.10）", "升级到 Python 3.10 或更新版本")
    else:
        report.good(label)


def open_read_only(db):
    """只读打开库；检查不能改数据。"""
    return sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)


def schema_version(con):
    try:
        row = con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return 0
        raise
    if not row:
        return 0
    try:
        return int(row[0])
    except (TypeError, ValueError):
        return 0


def active_count(con):
    try:
        return con.execute("SELECT COUNT(*) FROM entries WHERE status='active'").fetchone()[0]
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc).lower():
            return 0
        raise


def check_local_data(report, home):
    db = home / "profile.sqlite"
    if not db.exists():
        report.good(f"数据目录 {home}：profile.sqlite 还没建，还是空的")
        return
    try:
        con = open_read_only(db)
    except (sqlite3.Error, OSError) as exc:
        report.problem(f"数据目录 {home}：profile.sqlite 打不开（{exc}）",
                       "先备份这个文件，再用 rem rebuild --force 从文本备份重建")
        return
    try:
        version = schema_version(con)
        count = active_count(con)
    except sqlite3.Error as exc:
        report.problem(f"数据目录 {home}：profile.sqlite 读不了（{exc}）",
                       "先备份这个文件，再用 rem rebuild --force 从文本备份重建")
        return
    finally:
        con.close()
    if version > cli.SCHEMA_VERSION:
        report.problem(
            f"数据目录 {home}：profile.sqlite 在，{count} 条生效，但结构版本 {version} 比程序支持的 {cli.SCHEMA_VERSION} 新",
            "先升级 rem（这份数据是用更新的版本写的）")
    else:
        report.good(f"数据目录 {home}：profile.sqlite 在，{count} 条生效")


def check_mirror(report, home):
    stamp = home / "mirror" / "synced"
    if not stamp.exists():
        report.skip("本机只读副本：还没有副本")
        return
    try:
        when = stamp.read_text(encoding="utf-8").strip() or "未知时间"
    except (OSError, UnicodeError) as exc:
        report.problem(f"本机只读副本的同步时间读不出来（{stamp}）：{exc}",
                       "检查文件权限，或连上时再运行一次 rem 让它重新同步")
        return
    report.good(f"本机只读副本：同步时间 {when}（{stamp}）")


def check_outbox(report, home):
    outbox = home / "outbox.jsonl"
    try:
        if outbox.exists():
            count = sum(1 for line in outbox.read_text(encoding="utf-8").splitlines() if line.strip())
        else:
            count = 0
    except (OSError, UnicodeError) as exc:
        report.problem(f"暂存的写入读不出来（{outbox}）：{exc}",
                       "检查文件权限；不要删，连上后会自动补记")
        return
    if count:
        report.good(f"暂存的写入：{count} 条（{outbox}，连上后会自动补记）")
    else:
        report.good(f"暂存的写入：0 条（{outbox}）")


def check_remote_data(report, conf, home):
    ssh = conf.get("ssh", "")
    try:
        out = remote.fetch(["where"], conf, home)
    except Exception as exc:
        report.problem(f"数据在另一台机器（{ssh}）：连接检查出错（{exc}）",
                       "检查 remote 文件和网络：确认 remote 里的 ssh= 写对了，并且能 ssh 登录那台机器")
    else:
        if out.strip():
            where = out.strip().splitlines()[-1].strip()
            report.good(f"数据在另一台机器（{ssh}）：连得上，数据目录 {where}")
        else:
            report.problem(f"数据在另一台机器（{ssh}）：连不上",
                           "检查 remote 文件和网络：确认数据目录里的 remote 写对了，并且能 ssh 登录那台机器")


def read_config(home):
    """返回 (conf, 错误说明)。remote 文件写错了也只当成一项问题，不退出。"""
    try:
        return remote.config(home), None
    except SystemExit:
        return None, "remote 文件写错了：要有一行 ssh=用户@机器"
    except Exception as exc:
        return None, f"读不了 remote 文件（{exc}）"


def check_command(report):
    path = shutil.which("rem")
    if not path:
        report.problem("PATH 上没有找到命令 rem", "在代码仓库目录里运行 ./rem setup，或把 rem 所在的目录加进 PATH")
        return
    if install.ours(path):
        report.good(f"命令 rem：{path}（本仓库的启动脚本）")
    else:
        report.good(f"命令 rem：{path}（pip 安装的命令，不是本仓库的启动脚本）")


def extract_block(text):
    """取 CLAUDE.md 里 BEGIN 到 END 之间的内容；没有完整的一段就返回 None。"""
    start = text.find(install.BEGIN)
    if start == -1:
        return None
    end = text.find(install.END, start + len(install.BEGIN))
    if end == -1:
        return None
    return text[start + len(install.BEGIN):end].strip()


def hook_installed(claude):
    settings = claude / "settings.json"
    if not settings.exists():
        return False
    try:
        data = json.loads(settings.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(data, dict):
        return False
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return False
    starts = hooks.get("SessionStart")
    if not isinstance(starts, list):
        return False
    for group in starts:
        if not isinstance(group, dict):
            continue
        items = group.get("hooks")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            command = item.get("command")
            if isinstance(command, str) and command.rstrip().endswith("# remembrance"):
                return True
    return False


def check_agents(report, home):
    """--agent generic --file 登记过的指令文件：还在不在、那一段是不是最新的。"""
    targets = install.registered(home)
    if not targets:
        report.skip("没有登记别的 agent 的指令文件（可选）：rem setup --agent generic --file <路径>")
        return
    expected = install.render("agents-snippet.md", install.command()[0]).strip()
    for target in targets:
        fix = f"rem setup --agent generic --file {target}（不再用这个 agent 了就运行 rem uninstall 后重新接入要用的）"
        if not target.exists():
            report.problem(f"登记过的指令文件不见了：{target}", fix)
            continue
        try:
            block = extract_block(target.read_text(encoding="utf-8"))
        except (OSError, UnicodeError) as exc:
            report.problem(f"登记过的指令文件读不了（{target}）：{exc}", "检查文件权限")
            continue
        if block is None:
            report.problem(f"指令文件里没有接入的那一段：{target}", fix)
        elif block == expected:
            report.good(f"指令文件里的接入段是最新的（{target}）")
        else:
            report.problem(f"指令文件里接入的那一段过期了：{target}", fix)


def check_claude(report, home):
    claude = install.claude_dir()
    if not claude.is_dir():
        report.skip("没有发现 Claude Code")
        return
    rem = install.command()[0]
    skill = claude / "skills" / "remembrance" / "SKILL.md"
    memo_has = False
    try:
        memo_has = install.BEGIN in (claude / "CLAUDE.md").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        pass
    if install.registered(home) and not skill.exists() and not memo_has:
        report.skip("Claude Code 没有接入（可选，已接入别的 agent）：rem setup")
        return
    if not skill.exists():
        report.problem(f"Claude Code 的 Skill 没装：{skill}", "rem setup")
    else:
        try:
            actual = skill.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            report.problem(f"Claude Code 的 Skill 读不了（{skill}）：{exc}",
                           "检查文件权限，或重新运行 rem setup")
        else:
            if actual == install.render("SKILL.md", rem):
                report.good(f"Claude Code 的 Skill 是最新的（{skill}）")
            else:
                report.problem(f"Claude Code 的 Skill 过期了：{skill}", "rem setup")
    memo = claude / "CLAUDE.md"
    expected = install.render("claude-snippet.md", rem).strip()
    if not memo.exists():
        report.problem(f"Claude Code 的 CLAUDE.md 里没有接入的那一段：{memo}", "rem setup")
    else:
        try:
            text = memo.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            report.problem(f"Claude Code 的 CLAUDE.md 读不了（{memo}）：{exc}",
                           "检查文件权限，或重新运行 rem setup")
        else:
            block = extract_block(text)
            if block is None:
                report.problem(f"Claude Code 的 CLAUDE.md 里没有接入的那一段：{memo}", "rem setup")
            elif block == expected:
                report.good(f"Claude Code 的 CLAUDE.md 接入段是最新的（{memo}）")
            else:
                report.problem(f"Claude Code 的 CLAUDE.md 里接入的那一段过期了：{memo}", "rem setup")
    if hook_installed(claude):
        report.good("会话启动钩子已装")
    else:
        report.skip("没装（可选）：rem setup --hook")


def guard(report, label, action):
    """某一项自己抛异常，也只记成这一项的问题，不影响后面的检查。"""
    try:
        action()
    except Exception as exc:
        report.problem(f"{label}检查出错：{exc}", "把这句报错告诉用户；先不要绕过 rem 去手动改数据")


def run(args, home):
    home = Path(home)
    report = Report()
    guard(report, "程序版本", lambda: check_version(report))
    conf, config_problem = read_config(home)
    if config_problem:
        report.problem(config_problem,
                       "检查数据目录里的 remote 文件：至少写一行 ssh=用户@机器；port 和 command 可选")
    elif conf is None:
        guard(report, "数据目录", lambda: check_local_data(report, home))
        report.skip("没有配置另一台机器，数据在本机")
    else:
        guard(report, "另一台机器", lambda: check_remote_data(report, conf, home))
        guard(report, "本机只读副本", lambda: check_mirror(report, home))
        guard(report, "暂存写入", lambda: check_outbox(report, home))
    guard(report, "命令", lambda: check_command(report))
    guard(report, "Claude Code", lambda: check_claude(report, home))
    guard(report, "别的 agent", lambda: check_agents(report, home))
    print()
    print(f"总结：{report.ok} 项正常，{report.bad} 项有问题。")
    if report.bad:
        sys.exit(1)
    return 0
