"""End-to-end review routing with synthetic, same-titled chats and no client access."""
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from bridge import Bridge, Gate
from webrelay import web_request
from test_adapters import prompt, reply
from test_bridge import FakeClients


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.c = FakeClients(self.root)
        self.b = Bridge(self.c, self.root)
        for i in range(2):
            self.b.change(dict(action="pair", name="group", limit=4, chat_enabled=True,
                               codex_id=self.c.ids["codex"][i], gemini_id=self.c.ids["gemini"][i]))
        self.p = self.b.pairs[0]
        self.act("web_config", web="1"*16)

    def act(self, op, **kw):
        return self.b.change(dict(action=op, id=self.p["id"], **kw))

    def enable(self):
        self.act("review_mode", web_id=self.p["web_id"], auto_review=True)

    def prompt(self, host, user, draft):
        cid = self.p[host + "_id"]
        self.c.append(host, cid, prompt(host, user))
        self.c.append(host, cid, reply(host, draft))

    def start(self, host="codex", user="请与对方讨论"):
        dest = "Gemini" if host == "codex" else "Codex"
        self.prompt(host, user, f"[[DUET {dest}]]\nDESKTOP-ONLY")
        self.b.tick()

    def answer(self, action, text):
        self.c.answer(-1, action, text)
        self.b.tick()
        self.b.tick()

    def web(self, op, **kw):
        with self.b.lock:
            return web_request(self.b, dict(op=op, **kw))

    def jobs(self):
        return self.web("poll", version="0.7.2")["jobs"]

    def route(self, host, recipient):
        self.enable()
        self.start(host)
        self.assertIn("[[REVIEW ", self.c.sent[0][2])
        parent = self.p["work"]["token"]
        self.answer("REVIEW", "Only this summary")
        job, = self.jobs()
        self.assertEqual(self.p["work"]["parent"], parent)
        self.assertNotEqual(job["token"], parent)
        kw = dict(id=job["id"], token=job["token"], model="Example")
        text = self.web("claim", **kw)["text"]
        self.assertNotIn("DESKTOP-ONLY", text)
        self.assertNotIn(parent, text)
        self.assertTrue(text.endswith("Only this summary"))
        self.assertIn("不能访问本地项目", text)
        self.web("reply", reply=f"[[DONE {job['token']}]]\nOUTSIDE", **kw)
        self.b.tick()
        self.assertEqual(self.c.sent[-1][0], recipient)
        self.assertNotIn("[[REVIEW ", self.c.sent[-1][2])
        self.answer("DONE", "SYNTHESIS")
        self.assertEqual(self.c.sent[-1][:2], (host, self.p[host+"_id"]))
        self.assertTrue(self.c.sent[-1][2].endswith("SYNTHESIS"))
        self.assertNotIn("OUTSIDE", self.c.sent[-1][2])
        self.answer("DONE", "Done")
        self.assertEqual((self.p["state"], self.p["count"]), ("done", 4))
        self.assertEqual(self.b.pairs[1]["count"], 0)
        self.assertTrue(self.p["auto_review"])
        self.assertNotIn("review_used", self.p)

    def test_codex_to_antigravity_with_optional_review(self):
        self.route("codex", "gemini")

    def test_antigravity_to_codex_with_optional_review(self):
        self.route("gemini", "codex")

    def test_legacy_unsent_web_draft_restores_the_same_question_once(self):
        self.prompt("codex","请三方讨论","[[DUET Team]]\nQUESTION")
        self.b.tick()
        self.answer("DONE", "FIRST")
        job, = self.jobs()
        kw = dict(id=job["id"], token=job["token"], model="Example")
        original = self.web("claim", **kw)["text"]
        self.web("fail", issue="草稿、网页或模型校验失败，未点发送", **kw)
        self.assertEqual(self.p["state"], "error")
        args = {k:self.p[k] for k in ("codex_id","gemini_id","web_id")}
        args.update(token=job["token"],failed_at=self.b.state["events"][0]["time"])
        self.web("poll", version="0.8.1")
        with self.assertRaises(Gate):
            self.act("recover_web_draft",**dict(args,web_id="2"*16))
        self.act("recover_web_draft",**args)
        with self.assertRaises(Gate):
            self.act("recover_web_draft",**args)
        current, = self.jobs()
        self.assertTrue(current["resume"])
        self.assertEqual(self.web("claim", **kw)["text"], original)
        self.web("reply", reply="[[DONE "+job["token"]+"]]\nWEB", **kw)
        self.b.tick()
        self.assertEqual([h for h,_,_ in self.c.sent],["gemini","codex"])
        self.assertIn("FIRST",self.c.sent[-1][2])
        self.answer("DONE","END")
        self.assertEqual(self.p["count"],3)

    def test_checkpoints_warn_without_inventing_receipts(self):
        self.act("start",first="web",task="question",limit=3)
        self.b.tick()
        self.assertIn("离线",self.b.delivery_status(self.p)["warning"])
        job, = self.jobs()
        args = dict(id=job["id"],token=job["token"],model="Example")
        self.web("claim",**args)
        self.web("progress",issue="等待网页收件记录，不会重发",**args)
        self.assertFalse(self.b.delivery_status(self.p)["warning"])
        self.p["work"]["claim_at"] -= 16
        self.b.tick()
        self.b.tick()
        self.assertIn("点击结果未知", self.b.public()["pairs"][0]["warning"])
        self.assertEqual(self.p["count"],0)
        self.assertEqual(sum(e["status"]=="阶段异常" and "点击结果未知" in e["text"]
                             for e in self.b.state["events"]),1)
        self.web("submitted",**args)
        self.web("progress",issue="等待网页收件记录，不会重发",**args)
        self.assertFalse(self.b.delivery_status(self.p)["warning"])
        self.p["work"]["clicked_at"] -= 41
        self.b.tick()
        self.assertIn("尚未核实",self.b.delivery_status(self.p)["warning"])
        self.assertFalse(any(e["status"]=="Gemini App 已收到" for e in self.b.state["events"]))
        self.web("progress",seen=True,**args)
        self.assertFalse(self.b.delivery_status(self.p)["warning"])
        self.web("progress",seen=True,issue="wrong header",**args)
        self.assertEqual(self.b.delivery_status(self.p)["warning"],"wrong header")
        self.web("progress",seen=True,**args)
        self.assertFalse(self.b.delivery_status(self.p)["warning"])
        self.web("reply",reply="[[DONE "+job["token"]+"]]\nOK",**args)
        self.assertIn("Codex",self.b.delivery_status(self.p)["stage"])
        self.b.tick()
        self.assertEqual(len(self.c.sent),1)

    def test_only_current_unclicked_attempt_can_retry(self):
        self.act("start",first="web",task="question",limit=3)
        self.b.tick()
        j, = self.jobs()
        kw = dict(id=j["id"],token=j["token"],model="Example")
        one = self.web("claim",**kw)
        for args in (dict(attempt=one["attempt"],clicked=True),dict(clicked=False,attempt="old")):
            with self.assertRaises(Gate):
                self.web("defer",**kw,**args)
        defer = dict(attempt=one["attempt"],clicked=False,filled=True,issue="busy")
        self.web("defer",**kw,**defer)
        self.b = Bridge(self.c,self.root)
        self.p = self.b.pairs[0]
        j, = self.jobs()
        self.assertTrue(j["hold"])
        with self.assertRaises(Gate):
            self.web("claim",**dict(kw,model="Other"))
        two = self.web("claim",**kw)
        self.assertEqual(one["text"],two["text"])
        with self.assertRaises(Gate):
            self.web("defer",**kw,**defer)
        self.web("defer",**kw,**dict(defer, attempt=two["attempt"]))
        self.web("progress",seen=True,**kw)
        with self.assertRaises(Gate):
            self.web("claim",**kw)
        self.web("reply",reply="[[DONE "+j["token"]+"]]\nOK",**kw)
        self.b.tick()
        self.assertEqual(len(self.c.sent),1)
        self.assertEqual(self.p["count"],2)

    def test_default_closed_and_forged_review_denied(self):
        self.start()
        self.assertNotIn("[[REVIEW ", self.c.sent[-1][2])
        self.answer("REVIEW", "not allowed")
        self.assertFalse(self.jobs())
        self.assertEqual(self.p["state"], "error")

    def test_resume_allows_one_more_open_only_before_claim(self):
        self.enable()
        self.start()
        self.answer("REVIEW", "summary")
        job, = self.jobs()
        kw = dict(id=job["id"], token=job["token"], model="Example")
        self.web("open", **kw)
        self.act("pause")
        self.assertFalse(self.jobs())
        self.b = Bridge(self.c, self.root)
        self.p = self.b.pairs[0]
        self.act("resume")
        self.assertEqual(self.jobs(), [job])
        self.web("open", **kw)
        with self.assertRaises(Gate):
            self.web("open", **kw)
        self.assertTrue(self.web("claim", **kw)["text"].endswith("summary"))
        for phase in ("claimed", "submitted", "seen"):
            if phase == "submitted":
                self.web("submitted", **kw)
            elif phase == "seen":
                self.web("progress", seen=True, **kw)
            self.act("pause")
            self.act("resume")
            current, = self.jobs()
            self.assertEqual((current["phase"], current["opened"]), (phase, True))
            with self.assertRaises(Gate):
                self.web("open", **kw)
            with self.assertRaises(Gate):
                self.web("claim", **kw)
        self.web("reply", reply=f"[[DONE {job['token']}]]\nREVIEWED", **kw)
        self.b.tick()
        self.assertEqual(self.p["count"], 3)

    def test_old_oversize_team_reply_is_read_only_and_recovered_once(self):
        question, first, answer = "Q"*542, "A"*1350, "完整回信"*3200
        self.prompt("codex", "请三方讨论", "[[DUET Team]]\n"+question)
        self.b.tick()
        self.answer("DONE", first)
        job, = self.jobs()
        kw = dict(id=job["id"], token=job["token"], model="Neon")
        self.web("claim", **kw)
        self.web("submitted", **kw)
        self.web("progress", seen=True, **kw)
        self.b.finish(self.p, "error", "网页回复超过 1800 字，未截断发送")
        self.b.save()
        self.b = Bridge(self.c, self.root)
        self.p = self.b.pairs[0]
        args = {k: self.p[k] for k in ("web_id","codex_id","gemini_id")}
        args.update(token=job["token"])
        for key in args:
            with self.assertRaises(Gate):
                self.act("recover_web_reply", **dict(args, **{key: "0"*12}))
        self.act("recover_web_reply", **args)
        recovered, = self.jobs()
        self.assertEqual(recovered["phase"], "seen")
        self.assertEqual(recovered["token"], job["token"])
        for op in ("claim","open"):
            with self.assertRaises(Gate):
                self.web(op, **kw)
        reply = f"[[DONE {job['token']}]]\n"+answer
        self.web("reply", reply=reply, **kw)
        with self.assertRaises(Gate):
            self.web("reply", reply=reply, **kw)
        self.b.tick()
        self.assertEqual(len(self.c.sent), 2)
        self.assertEqual(self.c.sent[-1][0], "codex")
        for part in (question, first, answer):
            self.assertIn(part, self.c.sent[-1][2])
        self.answer("DONE","OK")
        with self.assertRaises(Gate):
            self.act("recover_web_reply", **args)

    def test_long_desktop_text_uses_local_file_then_cleans_up(self):
        body = '🌊"测试\\'*19000
        self.prompt("codex","请和对方讨论", "[[DUET Gemini]]\n"+body)
        self.b.tick()
        path, = self.root.glob("body-*.txt")
        self.assertEqual(path.read_bytes(), body.encode())
        self.assertIn(str(path), self.c.sent[-1][2])
        self.assertNotIn(body, self.c.sent[-1][2])
        self.answer("DONE", "收到")
        self.assertFalse(path.exists())
        self.assertTrue(any(e["text"]==body for e in self.b.state["events"]))

    def test_long_web_opinion_and_summary(self):
        self.enable()
        self.start()
        summary = "问题"*5100
        self.answer("REVIEW", summary)
        job, = self.jobs()
        kw = dict(id=job["id"], token=job["token"], model="Example")
        text = self.web("claim", **kw)["text"]
        self.assertTrue(text.endswith(summary))
        reply = "网页意见"*3500
        self.web("reply", reply=f"[[DONE {job['token']}]]\n"+reply, **kw)
        self.b.tick()
        self.assertTrue(self.c.sent[-1][2].endswith(reply))
        self.answer("DONE", "综合")
        self.answer("DONE", "完成")
        self.assertEqual(self.p["state"], "done")

    def test_no_review_needed(self):
        self.enable()
        self.start()
        self.answer("DONE", "local opinion")
        self.answer("DONE", "done")
        self.assertEqual(self.p["count"], 2)
        self.assertFalse(self.jobs())

    def test_rebinding_and_insufficient_budget(self):
        with self.assertRaises(Gate):
            self.act("review_mode", auto_review=True, limit=3, web_id="1"*16)
        self.enable()
        self.act("web_config", web="2"*16)
        self.assertFalse(self.p["auto_review"])
        with self.assertRaises(Gate):
            self.act("review_mode", auto_review=True, web_id="1"*16)

    def test_chat_scope_and_incorrect_markers(self):
        self.enable()
        for user, marker in (("仅供本机查看", "App"), ("Only ask Gemini Web", "Team"),
                             ("只发给 Gemini App", "Team"), ("Local only", "Gemini"),
                             ("和对方讨论", "App"), ("只问 Antigravity", "App")):
            self.prompt("codex", user, f"[[DUET {marker}]]\nprivate")
            self.b.tick()
            self.assertFalse(self.c.sent, user)
            self.assertFalse(self.jobs(), user)
        self.start(user="本次只和 Antigravity 讨论")
        self.assertNotIn("[[REVIEW ", self.c.sent[0][2])

    def test_interruption_denies_pending_review(self):
        self.enable()
        self.start()
        self.c.append("codex", self.p["codex_id"], prompt("codex", "不要问网页"))
        self.answer("REVIEW", "new")
        self.assertFalse(self.jobs())
        self.assertIn("独立回答", self.c.sent[-1][2])

    def test_paused_review_survives_long_restart_and_timeout(self):
        self.enable()
        self.start()
        self.answer("REVIEW", "summary")
        token = self.jobs()[0]["token"]
        self.act("pause")
        self.p["work"]["since"] -= 2000
        self.p["paused_at"] -= 2000
        self.b.save()
        self.b = Bridge(self.c, self.root)
        self.p = self.b.pairs[0]
        self.act("resume")
        self.assertEqual(self.jobs()[0]["token"], token)
        self.p["work"]["since"] -= 1801
        self.b.tick()
        self.b.tick()
        self.assertFalse(self.jobs())
        self.assertIn("未取得有效答复", self.c.sent[-1][2])
        self.answer("REVIEW", "recursive")
        self.assertFalse(self.jobs())
        self.assertEqual(self.p["state"], "error")

    def test_stop_rejects_late_return(self):
        self.enable()
        self.start()
        self.answer("REVIEW", "summary")
        j = self.jobs()[0]
        kw = dict(id=j["id"], token=j["token"], model="Example")
        self.web("claim", **kw)
        self.act("stop")
        with self.assertRaises(Gate):
            self.web("reply", reply=f"[[DONE {j['token']}]]\nlate", **kw)
        self.assertEqual(len(self.c.sent), 1)

    def test_conflict_keeps_launch_armed(self):
        self.prompt("codex", "ask", "[[DUET Gemini]]\nA")
        self.prompt("gemini", "ask", "[[DUET Codex]]\nB")
        self.b.tick()
        self.assertFalse(self.c.sent)
        self.start()
        self.assertEqual(len(self.c.sent), 1)

    def test_corrupt_primary_recovers_and_blocks_replay(self):
        self.start()
        self.b.file.write_bytes(b'{')
        self.b = Bridge(self.c, self.root)
        self.b.tick()
        self.assertEqual(len(self.b.pairs), 2)
        self.assertFalse(self.b.pairs[0]["chat_enabled"])
        self.assertEqual(len(self.c.sent), 1)
        self.assertEqual(next(self.root.glob("state.invalid-*")).read_bytes(), b'{')

    def test_stalled_call_does_not_hold_up_stop(self):
        entered, release = threading.Event(), threading.Event()
        def stalled(*args, **kwargs):
            entered.set()
            release.wait(3)
        with patch.object(self.c, "deliver", stalled):
            self.prompt("codex", "ask", "[[DUET Gemini]]\nA")
            self.b.tick(wait=False)
            self.assertTrue(entered.wait(1))
            try:
                before = time.monotonic()
                self.act("stop")
                self.assertLess(time.monotonic()-before, 1)
            finally:
                release.set()
            for _ in range(100):
                if not self.b.inflight:
                    break
                time.sleep(.01)
            self.assertFalse(self.b.inflight)
            self.assertEqual(self.p["state"], "done")
