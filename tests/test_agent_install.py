#!/usr/bin/env python3
"""rem setup --agent generic --file 的测试：写进指定的指令文件、登记位置、自检、卸载。

所有目录都指向临时目录。
"""
import unittest

from test_doctor import DoctorCase

BEGIN, END = "<!-- remembrance:begin -->", "<!-- remembrance:end -->"


class GenericCase(DoctorCase):
    def setUp(self):
        super().setUp()
        self.work = self.home / "proj"
        self.work.mkdir()
        self.target = self.work / "AGENTS.md"

    def setup_file(self, *extra, target=None, cwd=None):
        return self.run_rem("setup", "--agent", "generic", "--file", str(target or self.target), *extra, cwd=cwd)


class GenericFile(GenericCase):
    def test_writes_block_into_a_new_file_and_registers_it(self):
        r = self.setup_file()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        text = self.target.read_text(encoding="utf-8")
        self.assertIn(BEGIN, text)
        self.assertIn(END, text)
        self.assertIn("办公画像", text)
        self.assertNotIn("{rem}", text)
        self.assertEqual((self.home / "agents").read_text(encoding="utf-8").split(), [str(self.target)])
        self.assertIn(str(self.target), r.stdout)

    def test_existing_content_is_kept(self):
        self.target.write_text("# 我的规矩\n\n- 不许动这一行\n", encoding="utf-8")
        self.setup_file()
        text = self.target.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# 我的规矩\n\n- 不许动这一行\n"))
        self.assertIn(BEGIN, text)

    def test_running_twice_keeps_one_block_and_one_registration(self):
        self.target.write_text("原来的内容\n", encoding="utf-8")
        self.setup_file()
        once = self.target.read_text(encoding="utf-8")
        self.setup_file()
        self.assertEqual(self.target.read_text(encoding="utf-8"), once)
        self.assertEqual(once.count(BEGIN), 1)
        self.assertEqual(len((self.home / "agents").read_text(encoding="utf-8").split()), 1)

    def test_stale_block_is_replaced(self):
        self.target.write_text(f"前面\n\n{BEGIN}\n旧的说明\n{END}\n\n后面\n", encoding="utf-8")
        self.setup_file()
        text = self.target.read_text(encoding="utf-8")
        self.assertNotIn("旧的说明", text)
        self.assertIn("前面", text)
        self.assertIn("后面", text)
        self.assertEqual(text.count(BEGIN), 1)

    def test_print_changes_nothing(self):
        r = self.setup_file("--print")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.home / "agents").exists())
        self.assertIn(str(self.target), r.stdout)
        self.assertIn(BEGIN, r.stdout)

    def test_relative_path_is_registered_as_absolute(self):
        r = self.setup_file(target="AGENTS.md", cwd=str(self.work))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(self.target.exists())
        line = (self.home / "agents").read_text(encoding="utf-8").strip()
        self.assertTrue(line.startswith("/"), line)
        self.assertTrue(line.endswith("proj/AGENTS.md"), line)

    def test_directory_is_refused(self):
        r = self.setup_file(target=self.work)
        self.assertEqual(r.returncode, 2)
        self.assertIn("目录", r.stderr)
        self.assertFalse((self.home / "agents").exists())

    def test_file_without_generic_is_refused(self):
        r = self.run_rem("setup", "--file", str(self.target))
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.target.exists())
        self.assertFalse((self.claude / "CLAUDE.md").exists())

    def test_without_file_only_prints_and_mentions_file(self):
        r = self.run_rem("setup", "--agent", "generic")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--file", r.stdout)
        self.assertFalse((self.home / "agents").exists())

    def test_two_files_are_both_registered(self):
        other = self.work / "OTHER.md"
        self.setup_file()
        self.setup_file(target=other)
        self.assertEqual((self.home / "agents").read_text(encoding="utf-8").split(), [str(self.target), str(other)])

    def test_uninstall_removes_the_block_and_keeps_the_rest(self):
        self.target.write_text("# 我的规矩\n", encoding="utf-8")
        self.setup_file()
        r = self.run_rem("uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.target.read_text(encoding="utf-8").strip(), "# 我的规矩")
        self.assertFalse((self.home / "agents").exists())
        self.assertIn(str(self.target), r.stdout)

    def test_uninstall_deletes_a_file_that_only_held_our_block(self):
        self.setup_file()
        self.run_rem("uninstall")
        self.assertFalse(self.target.exists())

    def test_uninstall_survives_a_registered_file_that_is_gone(self):
        self.setup_file()
        self.target.unlink()
        r = self.run_rem("uninstall")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.home / "agents").exists())


class GenericDoctor(GenericCase):
    def test_doctor_is_clean_with_only_a_generic_agent(self):
        self.claude.mkdir()                      # 机器上有 Claude Code，但没接入它
        self.setup_file()
        r = self.doctor()
        self.assertIn("接入段是最新的", r.stdout)
        self.assertIn(str(self.target), r.stdout)
        self.assertNotIn("Skill 没装", r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_doctor_reports_a_stale_block(self):
        self.setup_file()
        self.target.write_text(self.target.read_text(encoding="utf-8").replace("办公画像", "别的东西"), encoding="utf-8")
        r = self.doctor()
        self.assertIn("过期了", r.stdout)
        self.assertIn("--file", r.stdout)
        self.assertEqual(r.returncode, 1)

    def test_doctor_reports_a_missing_block_and_a_missing_file(self):
        self.setup_file()
        self.target.write_text("被别人整个改写了\n", encoding="utf-8")
        self.assertIn("没有接入的那一段", self.doctor().stdout)
        self.target.unlink()
        self.assertIn("不见了", self.doctor().stdout)

    def test_doctor_without_registration_only_mentions_the_option(self):
        r = self.doctor()
        self.assertIn("没有登记别的 agent", r.stdout)

    def test_claude_code_is_still_checked_once_it_was_set_up(self):
        self.run_setup()
        self.setup_file()
        (self.claude / "skills" / "remembrance" / "SKILL.md").unlink()
        self.assertIn("Skill 没装", self.doctor().stdout)


if __name__ == "__main__":
    unittest.main()
