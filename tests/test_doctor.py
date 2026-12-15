#!/usr/bin/env python3
"""rem doctor 的测试：安装、数据位置、远程连接和 Claude Code 接入。

只用 tests/fixture.py 里的假数据，所有目录都指向临时目录。
"""
import json
import os
import shlex
import sqlite3
import subprocess
import sys
import unittest

from test_rem import Base, REM, REPO


class DoctorCase(Base):
    def setUp(self):
        super().setUp()
        self.claude = self.home / "claude"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.env = self.env_for(self.home, self.claude, self.bin, str(self.bin))

    @staticmethod
    def env_for(home, claude, bin_dir, path):
        env = dict(os.environ, PYTHONPATH=str(REPO), REM_HOME=str(home),
                   REM_CLAUDE_DIR=str(claude), REM_BIN_DIR=str(bin_dir),
                   PATH=path, HOME=str(home))
        for key in ("REM_REMOTE", "REM_LOCAL", "REM_CWD", "REM_OS"):
            env.pop(key, None)
        env["REM_HOST"] = "laptop"
        return env

    def run_rem(self, *args, env=None, cwd=None):
        return subprocess.run([*REM, *args], capture_output=True, text=True,
                              env=env or self.env, cwd=cwd)

    def run_setup(self, env=None):
        r = self.run_rem("setup", env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def doctor(self, env=None):
        return self.run_rem("doctor", env=env)


class Checks(DoctorCase):
    def test_nothing_installed_has_a_problem_and_exits_1(self):
        empty = self.home / "empty"
        env = self.env_for(empty, self.claude, self.bin, str(self.bin))
        r = self.doctor(env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("✗", r.stdout)
        self.assertIn("还是空的", r.stdout)
        self.assertIn("没有找到命令 rem", r.stdout)
        self.assertIn("rem setup", r.stdout)
        self.assertIn("没有发现 Claude Code", r.stdout)
        self.assertIn("1 项有问题", r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(empty.exists())

    def test_after_setup_everything_is_good(self):
        self.run_setup()
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("✗", r.stdout)
        self.assertIn("0 项有问题", r.stdout)
        self.assertIn("16 条生效", r.stdout)
        self.assertIn("本仓库的启动脚本", r.stdout)
        self.assertIn("Skill 是最新的", r.stdout)
        self.assertIn("CLAUDE.md 接入段是最新的", r.stdout)
        self.assertIn("没装（可选）：rem setup --hook", r.stdout)

    def test_modified_skill_is_reported_as_stale(self):
        self.run_setup()
        skill = self.claude / "skills" / "remembrance" / "SKILL.md"
        skill.write_text(skill.read_text(encoding="utf-8") + "\n改过了。\n", encoding="utf-8")
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        stale = [line for line in r.stdout.splitlines() if "过期了" in line]
        self.assertTrue(stale and stale[0].startswith("✗ "), r.stdout)
        self.assertIn("Skill", stale[0])
        self.assertIn("修法：rem setup", r.stdout)

    def test_modified_claude_block_is_reported_as_stale(self):
        self.run_setup()
        memo = self.claude / "CLAUDE.md"
        text = memo.read_text(encoding="utf-8")
        self.assertIn("rem index", text)
        memo.write_text(text.replace("rem index", "rem list", 1), encoding="utf-8")
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        stale = [line for line in r.stdout.splitlines() if "过期了" in line]
        self.assertTrue(stale and stale[0].startswith("✗ "), r.stdout)
        self.assertIn("CLAUDE.md", stale[0])

    def test_newer_schema_is_a_problem_and_the_database_is_left_alone(self):
        self.run_setup()
        db = self.home / "profile.sqlite"
        con = sqlite3.connect(str(db))
        con.execute("UPDATE meta SET value='99' WHERE key='schema_version'")
        con.commit()
        con.close()
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        data = next(line for line in r.stdout.splitlines() if "结构版本" in line)
        self.assertTrue(data.startswith("✗ "), r.stdout)
        self.assertIn("99", data)
        self.assertIn("16 条生效", data)
        self.assertIn("升级 rem", r.stdout)
        con = sqlite3.connect(str(db))
        self.assertEqual(con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "99")
        con.close()

    def test_broken_settings_json_does_not_crash(self):
        self.run_setup()
        (self.claude / "settings.json").write_text("{不是合法的 JSON", encoding="utf-8")
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertIn("没装（可选）：rem setup --hook", r.stdout)

    def test_session_start_hook_is_detected(self):
        self.run_setup()
        settings = {"hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "rem rules # remembrance"}]}
        ]}}
        (self.claude / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("会话启动钩子已装", r.stdout)
        self.assertNotIn("没装（可选）", r.stdout)

    def test_corrupt_database_is_reported_without_crashing(self):
        (self.home / "profile.sqlite").write_bytes(b"not a sqlite database")
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("profile.sqlite", r.stdout)
        self.assertIn("✗", r.stdout)
        self.assertNotIn("Traceback", r.stderr)


class RemoteDoctor(DoctorCase):
    """用一个假的 ssh 把命令在本机的“远端目录”里执行。"""

    def setUp(self):
        super().setUp()
        self.local = self.home / "local"
        self.local.mkdir()
        self.shim = self.local / "shim"
        self.shim.mkdir()
        self.down = self.local / "down"
        ssh = self.shim / "ssh"
        ssh.write_text(f'''#!/bin/sh
[ -e "{self.down}" ] && exit 255
while [ $# -gt 0 ]; do
  case "$1" in
    -o|-p|-l) shift 2 ;;
    -*) shift ;;
    *) shift; break ;;
  esac
done
exec /bin/sh -c "$*"
''', encoding="utf-8")
        ssh.chmod(0o755)
        self.remote_claude = self.local / "claude"
        self.remote_bin = self.local / "bin"
        self.remote_bin.mkdir()
        command = (f"REM_HOME={shlex.quote(str(self.home))} "
                   f"{shlex.quote(sys.executable)} {shlex.quote(str(REPO / 'rem'))}")
        (self.local / "remote").write_text(
            f"ssh=someone@far\ncommand={command}\nhost=laptop\n", encoding="utf-8")
        self.env = self.env_for(self.local, self.remote_claude, self.remote_bin,
                                os.pathsep.join([str(self.shim), str(self.remote_bin)]))

    def test_remote_reachable_shows_the_other_machines_data_dir(self):
        self.run_setup()
        (self.local / "mirror").mkdir()
        (self.local / "mirror" / "synced").write_text("2026-12-14 09:30", encoding="utf-8")
        r = self.doctor()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("✗", r.stdout)
        self.assertIn("连得上", r.stdout)
        self.assertIn(f"数据目录 {self.home}", r.stdout)
        self.assertIn("同步时间 2026-12-14 09:30", r.stdout)
        self.assertIn("暂存的写入：0 条", r.stdout)

    def test_remote_unreachable_reports_pending_writes(self):
        self.run_setup()
        self.down.write_text("", encoding="utf-8")
        r = self.run_rem("flag", "devbox-ssh", "--reason", "断线时记的", "--by", "t",
                         cwd=str(self.local))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        outbox = self.local / "outbox.jsonl"
        self.assertEqual(len(outbox.read_text(encoding="utf-8").splitlines()), 1)
        r = self.doctor()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("连不上", r.stdout)
        self.assertIn("检查 remote 文件和网络", r.stdout)
        self.assertIn("暂存的写入：1 条", r.stdout)
        self.assertIn("连上后会自动补记", r.stdout)
        self.assertIn("还没有副本", r.stdout)
        self.assertTrue(outbox.exists())


if __name__ == "__main__":
    unittest.main(verbosity=1)
