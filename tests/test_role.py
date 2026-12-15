#!/usr/bin/env python3
"""“角色”这一层（rem role / --role / REM_ROLE / applies 里的 role=）的测试。只用假数据（tests/fixture.py）。

运行：python3 -m unittest tests/test_role.py -v
角色名用“公司”（按 project=shop-web,shop-api 判断）和“个人”（按 path=/home/me/side 判断）。
"""
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem import Base, REM, REPO  # noqa: E402

WORK = "/home/me/src/shop-web"
SIDE = "/home/me/side/blog"
UNSORTED = ("当前角色：还没归类。这个目录不属于任何已登记的角色；碰到账号、提交、汇报对象这类因身份而不同的事，"
            "先问用户它算哪个角色，他答了用 role set 记下。")
SHOW_LINE = "角色：这是“{}”角色下的做法；和通用的说法不一样时，在这个角色下以它为准。"

CO_KEY = "corp-commit-author"
CO = ["--key", CO_KEY, "--kind", "rule", "--subject", "git",
      "--summary", "公司仓库提交：作者填工作账号",
      "--body", "当在公司仓库里做 git 提交时，我把作者名和邮箱设成工作账号的。",
      "--why", "公司审计按工作账号统计", "--applies", "role=公司",
      "--quote", "公司的仓库提交都用工作账号", "--by", "test"]
ME_KEY = "side-push-remote"
ME = ["--key", ME_KEY, "--kind", "rule", "--subject", "git",
      "--summary", "个人项目推送：推到自己的 Gitea",
      "--body", "当个人项目的代码要推送时，我推到自己家里的 Gitea，不推到公司的服务器。",
      "--why", "个人项目不能出现在公司的代码托管上", "--applies", "role=个人",
      "--quote", "自己的项目推到我家里那台 Gitea", "--by", "test"]


class RoleBase(Base):
    def run_wp(self, *args, host=None, cwd=None, ok=True, role=None):
        env = dict(os.environ, PYTHONPATH=str(REPO), REM_HOME=str(self.home), REM_HOST=host or self.host,
                   REM_OS="linux", REM_CWD=cwd or self.cwd)
        env.pop("REM_REMOTE", None)
        env.pop("REM_ROLE", None)
        if role is not None:
            env["REM_ROLE"] = role
        r = subprocess.run([*REM, *args], capture_output=True, text=True, env=env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def set_role(self, name, *extra, quote="按这个分", ok=True):
        return self.run_wp("role", "set", name, *extra, "--quote", quote, "--by", "test", ok=ok)

    def two_roles(self):
        self.set_role("公司", "--when", "project=shop-web,shop-api", quote="shop 两个项目是公司的活")
        self.set_role("个人", "--when", "path=/home/me/side", quote="~/side 下面是我自己的项目")

    def with_branches(self):
        self.two_roles()
        self.run_wp("save", *CO)
        self.run_wp("save", *ME)

    def roles(self):
        f = self.home / "export" / "roles.jsonl"
        if not f.exists():
            return {}
        return {r["name"]: r for r in map(json.loads, filter(str.strip, f.read_text(encoding="utf-8").splitlines()))}

    def role_line(self, out):
        lines = out.splitlines()
        self.assertTrue(lines[1].startswith("当前环境") or lines[1].startswith("你指定的环境"), out)
        return lines[2]


class NoRoles(RoleBase):
    def test_index_has_no_role_line(self):
        self.assertNotIn("当前角色", self.run_wp("index").stdout)
        self.assertNotIn("当前角色", self.run_wp("index", cwd=WORK).stdout)

    def test_role_list_says_none_defined(self):
        self.assertIn("还没有定义角色。", self.run_wp("role").stdout)


class RoleSet(RoleBase):
    def test_new_role(self):
        r = self.set_role("公司", "--when", "project=shop-web,shop-api", quote="shop 两个项目是公司的活")
        self.assertIn("已设定角色", r.stdout)
        self.assertIn("公司", r.stdout)
        m = self.roles()["公司"]["match"]
        self.assertIn("project=", m)
        self.assertIn("shop-web", m)
        self.assertIn("shop-api", m)
        h = self.history("role:公司")[-1]
        self.assertEqual(h["action"], "role-set")
        self.assertIn("shop 两个项目是公司的活", h["note"])

    def test_when_replaces_only_when_asked(self):
        """已有条件的角色：--when 不会悄悄把原来的条件换掉，要加 --replace 才换。"""
        self.set_role("公司", "--when", "project=shop-web")
        r = self.run_wp("role", "set", "公司", "--when", "host=devbox", "--quote", "x", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("--add", r.stderr)
        self.assertIn("--replace", r.stderr)
        self.assertIn("shop-web", self.roles()["公司"]["match"])
        self.set_role("公司", "--when", "host=devbox", "--replace")
        m = self.roles()["公司"]["match"]
        self.assertIn("host=devbox", m)
        self.assertNotIn("shop-web", m)

    def test_same_when_again_is_fine(self):
        self.set_role("公司", "--when", "project=shop-web")
        self.set_role("公司", "--when", "project=shop-web")
        self.assertIn("shop-web", self.roles()["公司"]["match"])

    def test_add_merges(self):
        self.set_role("公司", "--when", "project=shop-web")
        self.set_role("公司", "--add", "project=shop-api,shop-web")
        m = self.roles()["公司"]["match"]
        self.assertIn("shop-api", m)
        self.assertEqual(m.count("shop-web"), 1)
        self.set_role("公司", "--add", "host=devbox")
        m = self.roles()["公司"]["match"]
        self.assertIn("host=devbox", m)
        self.assertIn("shop-api", m)

    def test_neither_keeps_match(self):
        self.set_role("公司", "--when", "project=shop-web")
        self.set_role("公司", quote="公司这个角色不变")
        self.assertIn("shop-web", self.roles()["公司"]["match"])

    def test_default_is_exclusive(self):
        self.two_roles()
        self.set_role("公司", "--default")
        self.assertTrue(self.roles()["公司"]["is_default"])
        self.set_role("个人", "--default")
        rs = self.roles()
        self.assertTrue(rs["个人"]["is_default"])
        self.assertFalse(rs["公司"]["is_default"])

    def test_quote_required(self):
        r = self.run_wp("role", "set", "公司", "--when", "project=shop-web", "--by", "test", ok=False)
        self.assertNotEqual(r.returncode, 0)
        r = self.set_role("公司", "--when", "project=shop-web", quote=" ", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("公司", self.roles())

    def test_bad_match_refused(self):
        r = self.set_role("公司", "--when", "where=office", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("公司", self.roles())


class Resolve(RoleBase):
    def test_by_project(self):
        self.two_roles()
        out = self.run_wp("index", cwd=WORK).stdout
        self.assertEqual(self.role_line(out), "当前角色：公司（依据：project=shop-web）")

    def test_by_path(self):
        self.two_roles()
        line = self.role_line(self.run_wp("index", cwd=SIDE).stdout)
        self.assertTrue(line.startswith("当前角色：个人（依据："), line)
        self.assertIn("path=", line)
        self.assertTrue(self.role_line(self.run_wp("index", cwd="/home/me/side").stdout)
                        .startswith("当前角色：个人（"))

    def test_path_is_case_insensitive(self):
        self.two_roles()
        self.assertTrue(self.role_line(self.run_wp("index", cwd="/HOME/Me/Side/x").stdout)
                        .startswith("当前角色：个人（"))

    def test_path_respects_directory_boundary(self):
        self.two_roles()
        self.assertEqual(self.role_line(self.run_wp("index", cwd="/home/me/sideways/x").stdout), UNSORTED)

    def test_by_host(self):
        self.set_role("公司", "--when", "host=devbox")
        out = self.run_wp("index", host="devbox").stdout
        self.assertEqual(self.role_line(out), "当前角色：公司（依据：host=devbox）")
        self.assertEqual(self.role_line(self.run_wp("index").stdout), UNSORTED)

    def test_two_match(self):
        self.set_role("公司", "--when", "project=shop-web")
        self.set_role("个人", "--when", "path=/home/me/src")
        line = self.role_line(self.run_wp("index", cwd=WORK).stdout)
        self.assertTrue(line.startswith("当前角色：定不下来，"), line)
        self.assertIn("公司", line)
        self.assertIn("个人", line)
        self.assertTrue(line.endswith("都对得上。先问用户。"), line)

    def test_default(self):
        self.two_roles()
        self.set_role("个人", "--default")
        self.assertEqual(self.role_line(self.run_wp("index").stdout), "当前角色：个人（依据：默认）")
        self.assertTrue(self.role_line(self.run_wp("index", cwd=WORK).stdout).startswith("当前角色：公司（"))

    def test_unsorted_without_default(self):
        self.two_roles()
        out = self.run_wp("index").stdout
        self.assertEqual(self.role_line(out), UNSORTED)

    def test_flag_overrides(self):
        self.two_roles()
        self.assertTrue(self.role_line(self.run_wp("index", "--role", "个人", cwd=WORK).stdout)
                        .startswith("当前角色：个人"))

    def test_env_overrides(self):
        self.two_roles()
        self.assertTrue(self.role_line(self.run_wp("index", cwd=WORK, role="个人").stdout)
                        .startswith("当前角色：个人"))

    def test_flag_beats_env(self):
        self.two_roles()
        self.assertTrue(self.role_line(self.run_wp("index", "--role", "公司", cwd=SIDE, role="个人").stdout)
                        .startswith("当前角色：公司"))

    def test_unknown_role_refused(self):
        self.two_roles()
        r = self.run_wp("index", "--role", "外包", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("没有这个角色", r.stderr)
        r = self.run_wp("index", role="外包", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("没有这个角色", r.stderr)
        r = self.run_wp("recall", "git", "--role", "外包", ok=False)
        self.assertEqual(r.returncode, 2)


class Branches(RoleBase):
    def test_entry_role_must_exist(self):
        r = self.run_wp("save", *CO, ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("没有这个角色", r.stderr)
        self.assertIn("role set", r.stderr)
        self.assertFalse((self.home / "export" / "entries" / f"{CO_KEY}.json").exists())

    def test_role_with_another_roles_project_is_refused(self):
        """只针对个人的做法，却又绑上公司的项目：这条在哪都用不上，拦住并说明只写 role= 就够了。"""
        self.two_roles()
        args = [a if a != "role=个人" else "role=个人 project=shop-web" for a in ME]
        r = self.run_wp("save", *args, ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("对不上", r.stderr)
        self.assertIn("只写 role=", r.stderr)
        self.assertFalse((self.home / "export" / "entries" / f"{ME_KEY}.json").exists())
        ok = [a if a != "role=公司" else "role=公司 project=shop-web" for a in CO]
        self.run_wp("save", *ok)

    def test_role_can_combine_with_other_dims(self):
        self.two_roles()
        args = [a if a != "role=公司" else "role=公司 host=laptop" for a in CO]
        self.run_wp("save", *args)
        self.assertIn("role=公司", self.entry(CO_KEY)["applies"])

    def test_scope_accepts_role(self):
        self.two_roles()
        self.run_wp("scope", "mr-reviewers-after-ci", "--applies", "role=公司", "--by", "test")
        self.assertIn("role=公司", self.entry("mr-reviewers-after-ci")["applies"])

    def test_index_section_for_current_role(self):
        self.with_branches()
        out = self.run_wp("index", cwd=WORK).stdout
        self.assertIn("## 当前角色：公司（1）", out)
        sec = out.split("## 当前角色：公司（1）", 1)[1].split("\n## ", 1)[0]
        self.assertIn(CO_KEY, sec)
        self.assertNotIn(ME_KEY, sec)
        # 在通用之后、其他主体之前
        self.assertLess(out.index("## 通用"), out.index("## 当前角色："))
        self.assertLess(out.index("## 当前角色："), out.index("## git"))
        # 在自己的主体下照常出现
        self.assertGreater(out.count(CO_KEY), 1)

    def test_no_section_without_role(self):
        self.with_branches()
        self.assertNotIn("## 当前角色", self.run_wp("index").stdout)

    def test_other_role_is_listed_as_reference_in_index(self):
        """别的角色的做法不藏：单列一节当参考，不混进当前角色那一节，也不算“为别的环境记的”。"""
        self.with_branches()
        out = self.run_wp("index", cwd=WORK).stdout
        self.assertIn("## 别的角色下的做法（参考，1）", out)
        sec = out.split("## 别的角色下的做法（参考，1）", 1)[1].split("\n## ", 1)[0]
        self.assertIn(ME_KEY, sec)
        self.assertNotIn(CO_KEY, sec)
        self.assertIn("可以参考，不要直接照搬", sec)
        self.assertIn("以当前的为准", sec)
        self.assertLess(out.index("## 当前角色："), out.index("## 别的角色下的做法"))
        self.assertNotIn("--role 个人", out)

    def test_other_role_is_shown_as_reference_in_recall(self):
        self.with_branches()
        out = self.run_wp("recall", "git", cwd=WORK).stdout
        self.assertIn(f"### {CO_KEY}", out)
        mine = out.split(f"### {ME_KEY}", 1)[1].split("###", 1)[0]
        self.assertIn("这是“个人”角色下的做法，现在是“公司”角色", mine)
        self.assertIn("可以参考，不要直接照搬", mine)
        self.assertIn("以当前的为准", mine)
        self.assertIn("--role 个人", mine)
        self.assertNotIn("⚠", mine)
        self.assertNotIn("在这个角色下以它为准", mine)

    def test_recall_with_role_flag_swaps_which_one_is_reference(self):
        self.with_branches()
        out = self.run_wp("recall", "git", "--role", "个人", cwd=WORK).stdout
        mine = out.split(f"### {ME_KEY}", 1)[1].split("###", 1)[0]
        self.assertIn("在这个角色下以它为准", mine)
        self.assertNotIn("不要直接照搬", mine)
        theirs = out.split(f"### {CO_KEY}", 1)[1].split("###", 1)[0]
        self.assertIn("这是“公司”角色下的做法，现在是“个人”角色", theirs)

    def test_without_a_role_every_branch_is_reference(self):
        self.with_branches()
        out = self.run_wp("index", cwd="/srv/elsewhere").stdout
        self.assertIn("## 各角色下的做法（参考，2）", out)
        self.assertNotIn("## 当前角色：", out)
        sec = out.split("## 各角色下的做法（参考，2）", 1)[1].split("\n## ", 1)[0]
        self.assertIn(CO_KEY, sec)
        self.assertIn(ME_KEY, sec)
        one = self.run_wp("recall", "--key", CO_KEY, cwd="/srv/elsewhere").stdout
        self.assertIn("现在的角色还没定下来", one)

    def test_other_role_on_another_machine_stays_hidden(self):
        """只有角色对不上才算参考；连机器都对不上的，照旧按“为别的环境记的”处理。"""
        self.with_branches()
        self.run_wp("scope", ME_KEY, "--applies", "role=个人 host=devbox", "--by", "test")
        out = self.run_wp("index", cwd=WORK).stdout
        self.assertNotIn("别的角色下的做法", out)
        self.assertNotIn(ME_KEY, out)

    def test_show_role_line(self):
        self.with_branches()
        out = self.run_wp("recall", "--key", CO_KEY, cwd=WORK).stdout
        lines = out.splitlines()
        i = next(n for n, x in enumerate(lines) if x.startswith("适用："))
        self.assertEqual(lines[i + 1], SHOW_LINE.format("公司"))

    def test_show_without_role_has_no_role_line(self):
        self.with_branches()
        self.assertNotIn("角色：这是", self.run_wp("recall", "--key", "devbox-ssh", cwd=WORK).stdout)


class RoleCommand(RoleBase):
    def test_list(self):
        self.with_branches()
        self.set_role("公司", "--default")
        out = self.run_wp("role", cwd=WORK).stdout
        idx = self.run_wp("index", cwd=WORK).stdout
        lines = out.splitlines()
        self.assertEqual(lines[0], self.role_line(idx))
        co = [x for x in lines[1:] if "公司" in x]
        me = [x for x in lines[1:] if "个人" in x]
        self.assertEqual(len(co), 1, out)
        self.assertEqual(len(me), 1, out)
        self.assertIn("shop-web", co[0])
        self.assertIn("/home/me/side", me[0])
        self.assertIn("1", co[0])
        self.assertIn("默认", co[0])
        self.assertNotIn("默认", me[0])

    def test_list_with_role_flag(self):
        self.two_roles()
        out = self.run_wp("role", "--role", "个人", cwd=WORK).stdout
        self.assertTrue(out.splitlines()[0].startswith("当前角色：个人"))

    def test_drop(self):
        self.two_roles()
        r = self.run_wp("role", "drop", "个人", "--quote", "不再分个人了", "--by", "test")
        self.assertIn("已删除角色", r.stdout)
        self.assertNotIn("个人", self.roles())
        h = self.history("role:个人")[-1]
        self.assertEqual(h["action"], "role-drop")
        self.assertIn("不再分个人了", h["note"])

    def test_drop_refused_while_entries_hang(self):
        self.with_branches()
        r = self.run_wp("role", "drop", "个人", "--quote", "不再分个人了", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn(ME_KEY, r.stdout + r.stderr)
        self.assertIn("个人", self.roles())


class Storage(RoleBase):
    def test_export_and_rebuild_keep_roles(self):
        self.two_roles()
        self.set_role("公司", "--default")
        self.run_wp("export")
        self.assertEqual(set(self.roles()), {"公司", "个人"})
        self.run_wp("rebuild", "--force")
        rs = self.roles()
        self.assertEqual(set(rs), {"公司", "个人"})
        self.assertTrue(rs["公司"]["is_default"])
        self.assertEqual(self.role_line(self.run_wp("index", cwd=SIDE).stdout)[:7], "当前角色：个人")
        self.assertEqual(self.role_line(self.run_wp("index").stdout), "当前角色：公司（依据：默认）")

    def test_schema_version_3(self):
        con = sqlite3.connect(str(self.home / "profile.sqlite"))
        self.assertEqual(con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "3")
        con.execute("DROP TABLE meta")
        con.execute("DROP TABLE IF EXISTS roles")
        con.commit()
        con.close()
        self.run_wp("index")
        con = sqlite3.connect(str(self.home / "profile.sqlite"))
        self.assertEqual(con.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0], "3")
        con.execute("SELECT name, match, is_default, quote, updated FROM roles")
        con.close()


if __name__ == "__main__":
    unittest.main()
