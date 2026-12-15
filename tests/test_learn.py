#!/usr/bin/env python3
"""“学到的经验带把握”（rem learn / confirm / learned / faded）的测试。只用假数据（tests/fixture.py）。

运行：python3 -m unittest tests/test_learn.py -v
时间靠环境变量 REM_NOW 往后拨，用来测淡出。
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_rem import Base, REM, REPO  # noqa: E402

T0 = "2027-01-01T00:00:00"
DAY30 = "2027-01-31T00:00:00"
DAY40 = "2027-02-10T00:00:00"

KEY = "shop-api-migration-note"
BODY = "当给 shop-api 加数据库迁移脚本时，我在脚本开头注释里写清回滚步骤。"
SUMMARY = "shop-api 写迁移脚本：注释里写回滚步骤"
LEARN = ["--key", KEY, "--subject", "shop-api", "--summary", SUMMARY, "--body", BODY,
         "--why", "上次回滚时找不到步骤", "--by", "test"]

KEY2 = "shop-web-font-check"
BODY2 = "当调整 shop-web 的字体时，我在三种浏览器里各截一张图核对。"
LEARN2 = ["--key", KEY2, "--subject", "shop-web", "--summary", "调字体：三种浏览器各截图核对",
          "--body", BODY2, "--by", "test"]

ONCE = "把握：不足。只见过他这么做 1 次，很可能只是那次的安排；照着做之前问他一句，比做错了让他来纠正省事。"


def many(n):
    return (f"把握：不足。这是我从他的做法里总结的，见过 {n} 次，还没问过他，不一定是他的习惯；"
            "照着做之前问他一句，比做错了让他来纠正省事。")


class LearnBase(Base):
    def run_wp(self, *args, host=None, cwd=None, ok=True, at=T0):
        env = dict(os.environ, PYTHONPATH=str(REPO), REM_HOME=str(self.home), REM_HOST=host or self.host,
                   REM_OS="linux", REM_CWD=cwd or self.cwd, REM_NOW=at)
        env.pop("REM_REMOTE", None)
        r = subprocess.run([*REM, *args], capture_output=True, text=True, env=env)
        if ok:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def learn(self, *extra, args=LEARN, ev="2027-01-01 他让我给迁移脚本补了回滚注释", **kw):
        return self.run_wp("learn", *args, "--evidence", ev, *extra, **kw)

    def exists(self, key):
        return (self.home / "export" / "entries" / f"{key}.json").exists()

    def show(self, key, at=T0):
        return self.run_wp("recall", "--key", key, at=at).stdout


class Learn(LearnBase):
    def test_new_learned_entry(self):
        r = self.learn()
        self.assertIn("已学到", r.stdout)
        self.assertIn(KEY, r.stdout)
        e = self.entry(KEY)
        self.assertEqual(e["origin"], "learned")
        self.assertEqual(e["kind"], "rule")
        self.assertIn("回滚注释", e["quote"])
        self.assertEqual(self.history(KEY)[-1]["action"], "create")

    def test_learning_again_counts(self):
        self.learn()
        r = self.learn(ev="2027-01-02 又补了一次", at="2027-01-02T00:00:00")
        self.assertIn("又见到一次", r.stdout)
        self.assertIn("共 2 次", r.stdout)
        h = self.history(KEY)[-1]
        self.assertEqual(h["action"], "seen")
        self.assertIn("又补了一次", h["note"])
        r = self.learn(ev="第三次", at="2027-01-03T00:00:00")
        self.assertIn("共 3 次", r.stdout)

    def test_cannot_change_a_users_entry(self):
        args = ["--key", "report-short", "--subject", "通用", "--summary", "x",
                "--body", "当向我汇报时，我写得很长。", "--by", "test"]
        r = self.learn(args=args, ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("learn 不能改", r.stderr)
        self.assertEqual(self.entry("report-short")["origin"], "user")

    def test_different_body_on_learned_key_is_refused(self):
        self.learn()
        args = [a if a != BODY else "当给 shop-api 加数据库迁移脚本时，我另写一份回滚文档。" for a in LEARN]
        r = self.learn(args=args, ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.entry(KEY)["body"], BODY)

    def test_same_body_as_users_entry_needs_no_learning(self):
        body = self.entry("no-send-without-yes")["body"]
        args = ["--key", "send-preview-learned", "--subject", "通用", "--summary", "发消息前给他看",
                "--body", body, "--by", "test"]
        r = self.learn(args=args)
        self.assertIn("不用再学", r.stdout)
        self.assertIn("no-send-without-yes", r.stdout)
        self.assertFalse(self.exists("send-preview-learned"))

    def test_same_body_as_learned_entry_under_new_key_is_seen(self):
        self.learn()
        args = [a if a != KEY else "shop-api-migration-other" for a in LEARN]
        r = self.learn(args=args, ev="换了个键", at="2027-01-02T00:00:00")
        self.assertIn(KEY, r.stdout)
        self.assertFalse(self.exists("shop-api-migration-other"))
        self.assertEqual(self.history(KEY)[-1]["action"], "seen")

    def test_related_is_stopped_with_3_and_new_lets_it_in(self):
        args = ["--key", "report-conclusion-learned", "--subject", "通用", "--summary", "汇报时先说结论",
                "--body", "当向我汇报时，我先给结论，再说细节。", "--by", "test"]
        r = self.learn(args=args, ok=False)
        self.assertEqual(r.returncode, 3)
        self.assertIn("report-short", r.stdout)
        self.assertFalse(self.exists("report-conclusion-learned"))
        self.learn("--new", args=args)
        self.assertEqual(self.entry("report-conclusion-learned")["origin"], "learned")

    def test_evidence_is_required(self):
        r = self.learn(ev=" ", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.exists(KEY))
        r = self.run_wp("learn", *LEARN, ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(self.exists(KEY))


class Confirm(LearnBase):
    def test_confirm_promotes(self):
        self.learn()
        r = self.run_wp("confirm", KEY, "--quote", "2027-01-05 他说：可以，以后都这样", "--by", "test",
                        at="2027-01-05T00:00:00")
        self.assertIn("已确认", r.stdout)
        e = self.entry(KEY)
        self.assertEqual(e["origin"], "approved")
        self.assertIn("以后都这样", e["quote"])
        h = self.history(KEY)[-1]
        self.assertEqual(h["action"], "confirm")

    def test_confirm_refuses_users_entry(self):
        r = self.run_wp("confirm", "report-short", "--quote", "可以", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("不是学到的", r.stderr)

    def test_confirm_refuses_missing_entry(self):
        r = self.run_wp("confirm", "no-such-key", "--quote", "可以", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)

    def test_confirm_refuses_retired_entry(self):
        self.learn()
        self.run_wp("retire", KEY, "--quote", "不要了", "--by", "test")
        r = self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)

    def test_confirm_needs_quote(self):
        self.learn()
        r = self.run_wp("confirm", KEY, "--quote", " ", "--by", "test", ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.entry(KEY)["origin"], "learned")

    def test_confirm_twice_is_refused(self):
        self.learn()
        self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test")
        r = self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test", ok=False)
        self.assertEqual(r.returncode, 2)
        self.assertIn("不是学到的", r.stderr)

    def test_revert_after_confirm_goes_back_to_learned(self):
        self.learn()
        self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test")
        self.run_wp("revert", KEY, "--reason", "确认错了", "--by", "test")
        self.assertEqual(self.entry(KEY)["origin"], "learned")
        self.assertIn(ONCE, self.show(KEY))


class Reading(LearnBase):
    def test_show_once(self):
        self.learn()
        out = self.show(KEY)
        self.assertIn(ONCE, out)
        self.assertIn("依据：2027-01-01 他让我给迁移脚本补了回滚注释", out)

    def test_show_many_uses_latest_evidence(self):
        self.learn()
        self.learn(ev="2027-01-02 第二次看到", at="2027-01-02T00:00:00")
        out = self.show(KEY, at="2027-01-02T00:00:00")
        self.assertIn(many(2), out)
        self.assertIn("依据：2027-01-02 第二次看到", out)
        self.assertNotIn(ONCE, out)

    def test_index_marks_unasked(self):
        self.learn()
        out = self.run_wp("index", "--full").stdout
        self.assertIn(KEY, out)
        self.assertIn("〔还没问过他〕", out)

    def test_confirmed_has_no_marks(self):
        self.learn()
        self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test")
        out = self.show(KEY)
        self.assertNotIn("把握：不足", out)
        self.assertNotIn("依据：", out)
        self.assertNotIn("〔还没问过他〕", self.run_wp("index", "--full").stdout)

    def test_users_entries_have_no_marks(self):
        out = self.show("report-short")
        self.assertNotIn("把握：", out)
        self.assertNotIn("〔还没问过他〕", self.run_wp("index", "--full").stdout)


class Fading(LearnBase):
    def test_day_30_still_there(self):
        self.learn()
        self.assertIn(KEY, self.run_wp("index", "--full", at=DAY30).stdout)
        self.assertIn(ONCE, self.show(KEY, at=DAY30))

    def test_day_40_faded(self):
        self.learn()
        out = self.run_wp("index", "--full", at=DAY40).stdout
        self.assertNotIn(KEY, out)
        self.assertIn("已不取用", out)
        self.assertIn("rem faded", out)
        self.assertNotIn(KEY, self.run_wp("recall", "shop-api", at=DAY40).stdout)
        # history 仍能看到
        self.assertEqual(self.run_wp("history", KEY, at=DAY40).returncode, 0)
        self.assertEqual(self.history(KEY)[0]["action"], "create")

    def test_no_faded_hint_when_none(self):
        self.learn()
        self.assertNotIn("rem faded", self.run_wp("index", at=DAY30).stdout)

    def test_seen_twice_survives_day_40(self):
        self.learn()
        self.learn(ev="同一天又见到", at=T0)
        self.assertIn(KEY, self.run_wp("index", "--full", at=DAY40).stdout)

    def test_faded_and_learned_lists(self):
        self.learn()
        self.learn(args=LEARN2, ev="2027-02-01 他截了三张图", at="2027-02-01T00:00:00")
        learned = self.run_wp("learned", at=DAY40).stdout
        self.assertIn(KEY, learned)
        self.assertIn(KEY2, learned)
        self.assertIn("见过 1 次", learned)
        self.assertIn("已不取用", learned)
        self.assertIn("先问", learned)
        faded = self.run_wp("faded", at=DAY40).stdout
        self.assertIn(KEY, faded)
        self.assertNotIn(KEY2, faded)
        self.assertIn("retire", faded)

    def test_faded_empty_says_none(self):
        self.learn()
        out = self.run_wp("faded", at=DAY30).stdout
        self.assertIn("没有", out)
        self.assertNotIn(KEY, out)

    def test_learn_again_rescues(self):
        self.learn()
        r = self.learn(ev="2027-02-10 又这么做了", at=DAY40)
        self.assertIn("又见到一次", r.stdout)
        self.assertIn(KEY, self.run_wp("index", "--full", at=DAY40).stdout)
        self.assertNotIn(KEY, self.run_wp("faded", at=DAY40).stdout)

    def test_confirmed_never_fades(self):
        self.learn()
        self.run_wp("confirm", KEY, "--quote", "可以", "--by", "test")
        self.assertIn(KEY, self.run_wp("index", "--full", at="2028-01-01T00:00:00").stdout)


class Other(LearnBase):
    def test_retire(self):
        self.learn()
        self.run_wp("retire", KEY, "--quote", "不要了", "--by", "test")
        self.assertNotIn(KEY, self.run_wp("index", "--all").stdout)
        self.assertNotIn(KEY, self.run_wp("learned").stdout)
        self.assertEqual(self.history(KEY)[-1]["action"], "retire")

    def test_rebuild_keeps_origin_and_count(self):
        self.learn()
        self.learn(ev="第二次", at="2027-01-02T00:00:00")
        self.run_wp("rebuild", "--force", at="2027-01-02T00:00:00")
        self.assertEqual(self.entry(KEY)["origin"], "learned")
        self.assertIn(many(2), self.show(KEY, at="2027-01-02T00:00:00"))
        self.assertIn("见过 2 次", self.run_wp("learned", at="2027-01-02T00:00:00").stdout)

    def test_schema_version_is_2(self):
        self.assertIn("数据结构版本 2", self.run_wp("--version").stdout)


class Promotion(LearnBase):
    """学到的经验后来被用户亲口说了，或者被停用过：审核时补的三条。"""

    SAVE = ["--key", KEY, "--kind", "rule", "--subject", "shop-api", "--summary", SUMMARY, "--body", BODY,
            "--why", "上次回滚时找不到步骤", "--by", "test"]

    def test_user_saying_it_makes_it_his(self):
        self.learn()
        r = self.run_wp("save", *self.SAVE, "--quote", "2027-01-03：迁移脚本开头都写上回滚步骤")
        self.assertIn("亲口说了", r.stdout)
        e = self.entry(KEY)
        self.assertEqual(e["origin"], "user")
        self.assertIn("都写上回滚步骤", e["quote"])
        self.assertEqual(self.history(KEY)[-1]["action"], "confirm")
        self.assertNotIn("把握：不足", self.show(KEY))

    def test_user_saying_it_under_another_key_promotes_the_learned_one(self):
        self.learn()
        args = list(self.SAVE)
        args[1] = "shop-api-rollback-comment"
        r = self.run_wp("save", *args, "--quote", "2027-01-03：迁移脚本开头都写上回滚步骤")
        self.assertIn(KEY, r.stdout)
        self.assertEqual(self.entry(KEY)["origin"], "user")
        self.assertFalse(self.exists("shop-api-rollback-comment"))

    def test_retired_experience_is_not_learned_back(self):
        self.learn()
        self.run_wp("retire", KEY, "--quote", "2027-01-02：不是，那次是特殊情况", "--by", "test")
        for key in (KEY, "shop-api-migration-note-again"):
            args = list(LEARN)
            args[1] = key
            r = self.learn(args=args, ok=False)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("停用过", r.stderr)
            self.assertIn("那次是特殊情况", r.stderr)
        self.assertEqual(self.history(KEY)[-1]["action"], "retire")

    def test_block_message_for_learn_does_not_talk_about_updating(self):
        near = ["--key", "shop-api-tests-elsewhere", "--subject", "shop-api", "--summary", "shop-api 的测试放到 devbox 上跑",
                "--body", "当要跑 shop-api 的测试时，我不在 laptop 上跑，而是放到 devbox 上跑并把结果贴回来。", "--by", "test"]
        r = self.learn(args=near, ok=False)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("不用再学", r.stdout)
        self.assertNotIn("就是更新它", r.stdout)


class ExistingBehaviour(LearnBase):
    def test_save_still_works(self):
        r = self.run_wp("save", "--key", "tables-max-4", "--kind", "rule", "--subject", "通用",
                        "--summary", "表格不超过 4 列", "--body", "当给他看表格时，我最多用 4 列。",
                        "--quote", "记住：表格不超过 4 列", "--by", "test")
        self.assertIn("已新增：tables-max-4", r.stdout)
        self.assertEqual(self.entry("tables-max-4")["origin"], "user")

    def test_observe_still_works(self):
        self.run_wp("observe", "--key", "devbox-ssh", "--body", "ssh -p 2203 dev@devbox.example.test",
                    "--evidence", "重连成功", "--by", "test")
        self.assertIn("2203", self.show("devbox-ssh"))
        self.assertNotIn("把握：", self.show("devbox-ssh"))

    def test_propose_still_pending(self):
        self.run_wp("propose", "--key", "tables-max-4", "--kind", "rule", "--subject", "通用",
                    "--summary", "表格不超过 4 列", "--body", "当给他看表格时，我最多用 4 列。",
                    "--reason", "观察到的", "--by", "test")
        self.assertFalse(self.exists("tables-max-4"))
        self.assertIn("1 条待审", self.run_wp("index").stdout)


if __name__ == "__main__":
    unittest.main()
