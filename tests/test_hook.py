#!/usr/bin/env python3
"""rem setup --hook / uninstall 的回归测试：只动我们的钩子，别的东西原样保留。"""
import json
import os
import subprocess
import unittest

from test_rem import Base, REM, REPO


def commands(settings):
    """把 settings 里所有 SessionStart / 其他事件的钩子命令都取出来。"""
    out = []
    hooks = settings.get("hooks")
    if not isinstance(hooks, dict):
        return out
    for groups in hooks.values():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                continue
            for hook in group["hooks"]:
                if isinstance(hook, dict):
                    out.append(hook.get("command"))
    return out


class Hook(Base):
    """会话启动钩子是可选项：装上、更新、撤掉，都不伤别人的设置。"""

    def setUp(self):
        super().setUp()
        self.claude = self.home / "claude"
        self.bin = self.home / "bin"
        self.bin.mkdir()
        self.settings = self.claude / "settings.json"
        self.env = dict(os.environ, PYTHONPATH=str(REPO), REM_HOME=str(self.home / "data"),
                        REM_CLAUDE_DIR=str(self.claude), REM_BIN_DIR=str(self.bin),
                        PATH=str(self.bin) + os.pathsep + "/usr/bin:/bin")

    def rem(self, *args, ok=True):
        r = subprocess.run([*REM, *args], capture_output=True, text=True, env=self.env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def load(self):
        return json.loads(self.settings.read_text(encoding="utf-8"))

    def our_commands(self, settings=None):
        data = self.load() if settings is None else settings
        return [c for c in commands(data) if isinstance(c, str) and c.endswith("# remembrance")]

    def write_settings(self, data):
        self.claude.mkdir(parents=True, exist_ok=True)
        self.settings.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_setup_without_hook_does_not_create_settings(self):
        self.rem("setup")
        self.assertFalse(self.settings.exists())

    def test_setup_without_hook_keeps_existing_settings(self):
        text = '{"主题": "深色"}\n'
        self.claude.mkdir()
        self.settings.write_text(text, encoding="utf-8")
        out = self.rem("setup").stdout
        self.assertEqual(self.settings.read_text(encoding="utf-8"), text)
        self.assertNotIn("钩子", out)

    def test_setup_hook_creates_settings_with_expected_structure(self):
        out = self.rem("setup", "--hook").stdout
        self.assertTrue(self.settings.exists())
        self.assertEqual(self.load(), {"hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "rem index # remembrance"}]}]}})
        self.assertIn(str(self.settings), out)
        self.assertIn("钩子", out)

    def test_existing_settings_and_hooks_are_preserved(self):
        groups = [{"matcher": "existing", "hooks": [{"type": "command", "command": "echo keep"}]}]
        pre = [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo pre"}]}]
        self.write_settings({
            "主题": "深色",
            "permissions": {"allow": ["Read"]},
            "hooks": {"SessionStart": groups, "PreToolUse": pre},
        })
        self.rem("setup", "--hook")
        data = self.load()
        self.assertEqual(data["主题"], "深色")
        self.assertEqual(data["permissions"], {"allow": ["Read"]})
        self.assertEqual(data["hooks"]["PreToolUse"], pre)
        session = data["hooks"]["SessionStart"]
        self.assertEqual(session[0], groups[0])                  # 原来的 SessionStart 钩子还在
        self.assertEqual(sum(c == "rem index # remembrance" for c in commands(data)), 1)
        text = self.settings.read_text(encoding="utf-8")
        self.assertIn("深色", text)
        self.assertNotIn("\\u", text)

    def test_running_setup_hook_twice_does_not_add_a_second(self):
        self.rem("setup", "--hook")
        self.rem("setup", "--hook")
        self.assertEqual(len(self.our_commands()), 1)

    def test_setup_hook_updates_a_stale_command(self):
        self.write_settings({"theme": "dark", "hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "/old/bin/rem index # remembrance"}]}]}})
        self.rem("setup", "--hook")
        data = self.load()
        self.assertEqual(self.our_commands(data), ["rem index # remembrance"])
        self.assertEqual(data["theme"], "dark")

    def test_setup_without_hook_updates_a_stale_existing_command(self):
        self.write_settings({"theme": "dark", "hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "/old/bin/rem index # remembrance"}]}]}})
        out = self.rem("setup").stdout
        data = self.load()
        self.assertEqual(self.our_commands(data), ["rem index # remembrance"])
        self.assertEqual(data["theme"], "dark")
        self.assertIn(str(self.settings), out)
        self.assertIn("钩子", out)

    def test_print_hook_changes_nothing(self):
        out = self.rem("setup", "--print", "--hook").stdout
        self.assertIn(str(self.settings), out)
        self.assertIn("SessionStart", out)
        self.assertIn("rem index # remembrance", out)
        self.assertFalse(self.claude.exists())
        self.assertFalse(self.bin.joinpath("rem").exists())

        original = '{"主题": "深色", "theme": "dark"}\n'
        self.claude.mkdir()
        self.settings.write_text(original, encoding="utf-8")
        self.rem("setup", "--print", "--hook")
        self.assertEqual(self.settings.read_text(encoding="utf-8"), original)
        self.assertFalse((self.claude / "skills").exists())

    def test_uninstall_removes_only_ours_and_cleans_empty_containers(self):
        self.write_settings({
            "主题": "深色",
            "hooks": {
                "SessionStart": [
                    {"hooks": [{"type": "command", "command": "rem index # remembrance"}]},
                    {"hooks": [{"type": "command", "command": "echo keep"}]},
                ],
                "PreToolUse": [
                    {"hooks": [
                        {"type": "command", "command": "/old/rem index # remembrance"},
                        {"type": "command", "command": "echo pre"},
                    ]},
                ],
                "Stop": [
                    {"hooks": [{"type": "command", "command": "rem index # remembrance"}]},
                ],
            },
        })
        out = self.rem("uninstall").stdout
        data = self.load()
        self.assertEqual(data["主题"], "深色")
        self.assertEqual(len(data["hooks"]["SessionStart"]), 1)
        self.assertEqual(commands({"hooks": {"SessionStart": data["hooks"]["SessionStart"]}}), ["echo keep"])
        self.assertEqual(commands({"hooks": {"PreToolUse": data["hooks"]["PreToolUse"]}}), ["echo pre"])
        self.assertNotIn("Stop", data["hooks"])
        self.assertEqual(self.our_commands(data), [])
        self.assertIn(str(self.settings), out)
        self.assertIn("钩子", out)

    def test_uninstall_removes_hooks_key_when_it_becomes_empty(self):
        self.write_settings({"theme": "dark", "hooks": {"SessionStart": [
            {"hooks": [{"type": "command", "command": "rem index # remembrance"}]}]}})
        self.rem("uninstall")
        self.assertEqual(self.load(), {"theme": "dark"})
        self.assertTrue(self.settings.exists())

    def test_uninstall_deletes_settings_when_only_our_hook_is_there(self):
        self.rem("setup", "--hook")
        self.assertTrue(self.settings.exists())
        out = self.rem("uninstall").stdout
        self.assertFalse(self.settings.exists())
        self.assertIn(str(self.settings), out)
        self.assertIn("钩子", out)

    def test_bad_json_blocks_setup_hook_before_any_write(self):
        bad = '{"hooks": '
        self.claude.mkdir()
        self.settings.write_text(bad, encoding="utf-8")
        memo = self.claude / "CLAUDE.md"
        memo.write_text("# 我自己的规矩\n", encoding="utf-8")
        r = self.rem("setup", "--hook", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(str(self.settings), r.stderr)
        self.assertIn("JSON", r.stderr)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), bad)
        self.assertFalse((self.claude / "skills").exists())
        self.assertFalse((self.bin / "rem").exists())
        self.assertEqual(memo.read_text(encoding="utf-8"), "# 我自己的规矩\n")

    def test_bad_json_only_skips_the_hook_step(self):
        bad = '{"hooks": '
        self.claude.mkdir()
        self.settings.write_text(bad, encoding="utf-8")
        r = self.rem("setup")
        self.assertIn("跳过钩子这一步", r.stdout)
        self.assertIn(str(self.settings), r.stdout)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), bad)
        self.assertTrue((self.claude / "skills" / "remembrance" / "SKILL.md").exists())
        self.assertIn("<!-- remembrance:begin -->", (self.claude / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_uninstall_with_bad_json_still_removes_everything_else(self):
        bad = '{"hooks": '
        self.rem("setup")
        self.claude.joinpath("settings.json").write_text(bad, encoding="utf-8")
        r = self.rem("uninstall")
        self.assertIn("跳过钩子这一步", r.stdout)
        self.assertIn(str(self.settings), r.stdout)
        self.assertEqual(self.settings.read_text(encoding="utf-8"), bad)
        self.assertFalse((self.claude / "skills" / "remembrance").exists())
        memo = self.claude / "CLAUDE.md"
        self.assertFalse(memo.exists() and "<!-- remembrance:begin -->" in memo.read_text(encoding="utf-8"))

    def test_generic_agent_says_hooks_are_claude_code_only(self):
        out = self.rem("setup", "--agent", "generic", "--print", "--hook").stdout
        self.assertIn("只支持 Claude Code", out)
        self.assertIn("AGENTS.md", out)
        self.assertIn("index", out)
        self.assertFalse(self.settings.exists())

    def test_settings_use_two_space_indent_and_end_with_newline(self):
        self.write_settings({"主题": "深色"})
        self.rem("setup", "--hook")
        text = self.settings.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("\n"))
        self.assertIn('\n  "主题": "深色"', text)
        self.assertIn('\n  "hooks": {', text)
        self.assertIn('\n    "SessionStart": [', text)
        self.assertNotIn("\\u", text)


if __name__ == "__main__":
    unittest.main(verbosity=1)
