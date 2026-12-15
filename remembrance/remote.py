"""数据放在另一台机器上时：把命令经 SSH 交给那台机器，并带上调用方的环境。

本机的数据目录里放一个 remote 文件，一行一项：
    ssh=用户@机器
    port=22            （可选）
    command=rem        （可选：那台机器上怎么运行 rem，默认就是 rem）
    host=笔记本        （可选：本机在画像里叫什么，默认取主机名）

连不上时：读命令改读本机的只读副本并说明；写命令暂存在本机，下次连上自动补记。
"""
import json
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

READS = {"index", "recall", "pending", "history", "recent", "where", "learned", "faded"}
MIRROR_MAX_AGE = 600  # 秒


def config(home):
    path = Path(os.environ.get("REM_REMOTE") or home / "remote")
    if not path.exists():
        return None
    conf = {"_path": str(path)}
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.strip().startswith("#"):
            conf[key.strip()] = value.strip()
    if "ssh" not in conf:
        sys.exit(f"错误：{path} 里没有写 ssh=用户@机器")
    return conf


def caller_env(conf, home):
    """调用方的环境：那台机器按它来筛选条目，而不是按它自己的。"""
    host = os.environ.get("REM_HOST") or conf.get("host")
    if not host:
        f = home / "host"
        host = f.read_text(encoding="utf-8").strip() if f.exists() else socket.gethostname().split(".")[0]
    env = {"REM_LOCAL": "1", "REM_HOST": host,
           "REM_OS": {"darwin": "mac", "win32": "windows"}.get(sys.platform, "linux"),
           "REM_CWD": str(Path.cwd())}
    if os.environ.get("REM_ROLE"):
        env["REM_ROLE"] = os.environ["REM_ROLE"]
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, timeout=5).stdout.strip()
        if top:
            env["REM_PROJECT"] = Path(top).name
    except (OSError, subprocess.SubprocessError):
        pass
    return env


def ssh_options(conf):
    sock = Path.home() / ".ssh" / "cm"
    sock.mkdir(parents=True, exist_ok=True)
    opts = ["-o", "ControlMaster=auto", "-o", f"ControlPath={sock}/%r@%h-%p",
            "-o", "ControlPersist=4h", "-o", "ConnectTimeout=15"]
    if conf.get("port"):
        opts += ["-p", conf["port"]]
    return opts


def fetch(argv, conf, home):
    """在存数据的机器上跑一条只读命令，把输出拿回来。连不上或出错就返回空串，不打断调用方。"""
    env = caller_env(conf, home)
    line = " ".join(f"{k}={shlex.quote(v)}" for k, v in env.items()) + " " + conf.get("command", "rem")
    line += " " + " ".join(shlex.quote(a) for a in argv)
    try:
        r = subprocess.run(["ssh"] + ssh_options(conf) + [conf["ssh"], line], text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def dispatch(argv, conf, home):
    env = caller_env(conf, home)
    opts = ssh_options(conf)
    command = conf.get("command", "rem")

    def remote(args, envs, capture=True):
        line = " ".join(f"{k}={shlex.quote(v)}" for k, v in envs.items()) + " " + command
        line += " " + " ".join(shlex.quote(a) for a in args)
        return subprocess.run(["ssh"] + opts + [conf["ssh"], line], text=True,
                              stdout=subprocess.PIPE if capture else None)

    mirror, outbox = home / "mirror", home / "outbox.jsonl"

    def refresh_mirror(force=False):
        """把那台机器上的文本备份同步一份到本机，只在连不上时拿来读。"""
        stamp = mirror / "synced"
        if not force and stamp.exists() and time.time() - stamp.stat().st_mtime < MIRROR_MAX_AGE:
            return
        where = remote(["where"], env)
        if where.returncode != 0 or not where.stdout.strip():
            return
        src = where.stdout.strip().splitlines()[-1].rstrip("/") + "/export/"
        (mirror / "export").mkdir(parents=True, exist_ok=True)
        r = subprocess.run(["rsync", "-a", "--delete", "-e", "ssh " + " ".join(shlex.quote(o) for o in opts),
                            f"{conf['ssh']}:{src}", str(mirror / "export") + "/"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0:
            for f in mirror.glob("profile.sqlite*"):
                f.unlink()
            stamp.write_text(time.strftime("%Y-%m-%d %H:%M"), encoding="utf-8")

    def replay():
        """连上之后，把断线期间暂存的写入按顺序补上。返回 False 表示还是连不上。"""
        if not outbox.exists():
            return True
        items = [json.loads(x) for x in outbox.read_text(encoding="utf-8").splitlines() if x.strip()]
        left = []
        for n, it in enumerate(items):
            r = remote(it["argv"], it["env"])
            if r.returncode == 255:
                left = items[n:]
                break
            first = (r.stdout.splitlines() or [""])[0]
            if r.returncode == 0:
                print(f"（补记了断线时暂存的一条，暂存于 {it['at']}）{first}")
            else:
                print(f"⚠ 断线时暂存的一条没能补记（暂存于 {it['at']}），需要处理后重新运行：\n  rem "
                      + " ".join(shlex.quote(a) for a in it["argv"]) + "\n" + r.stdout)
        if left:
            outbox.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in left), encoding="utf-8")
        else:
            outbox.unlink()
        return not left

    words = [a for a in argv if not a.startswith("-")]
    reading = (words[:1] or [""])[0] in READS or (words[:1] == ["role"] and words[1:2] not in (["set"], ["drop"]))
    online = replay()
    r = remote(argv, env) if online else None
    if r is not None and r.returncode != 255:
        sys.stdout.write(r.stdout)
        sys.stdout.flush()
        if r.returncode == 0:
            refresh_mirror(force=not reading)
        sys.exit(r.returncode)

    # ---- 连不上 ----
    if not reading:
        home.mkdir(parents=True, exist_ok=True)
        with outbox.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": argv, "env": env, "at": time.strftime("%Y-%m-%d %H:%M")},
                               ensure_ascii=False) + "\n")
        print("⚠ 连不上存放画像数据的机器，这一条还没有生效。已暂存在本机，下次连上时会自动补记。\n"
              "→ 把这句话告诉用户。不要改用别的办法写。")
        sys.exit(0)
    if not (mirror / "export" / "entries").exists():
        print("错误：连不上存放画像数据的机器，本机也没有可读的副本。把这句话告诉用户，不要凭印象办事。",
              file=sys.stderr)
        sys.exit(255)
    when = (mirror / "synced").read_text(encoding="utf-8") if (mirror / "synced").exists() else "未知时间"
    waiting = len(outbox.read_text(encoding="utf-8").splitlines()) if outbox.exists() else 0
    print(f"⚠ 连不上存放画像数据的机器。下面读的是本机 {when} 同步的副本，之后的改动不在里面"
          + (f"；另有 {waiting} 条写入暂存着没生效" if waiting else "") + "。照它办事时要告诉用户。\n")
    sys.stdout.flush()
    local = dict(os.environ, **env)
    local["REM_HOME"] = str(mirror)
    package_parent = str(Path(__file__).resolve().parent.parent)
    local["PYTHONPATH"] = package_parent + os.pathsep + local.get("PYTHONPATH", "")
    sys.exit(subprocess.call([sys.executable, "-m", "remembrance"] + argv, env=local))
