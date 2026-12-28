"""In-chat collaboration with synthetic user turns and two same-titled pairs."""
import hashlib
import tempfile
import unittest
from unittest.mock import patch
import time
from datetime import datetime, timezone
from pathlib import Path

from bridge import Bridge, Gate, RESTART_STOP
from adapters import MODEL_REQUIRED
from chat_start import intent, draft_signal
from test_adapters import prompt, reply
from test_bridge import FakeClients


class ChatTests(unittest.TestCase):
    def test_model_recovered_on_upgrade_status_then_one_fresh_send(self):
        p = self.pair()
        self.bridge.state["agent_routing"] = True
        self.bridge.finish(p, "error", MODEL_REQUIRED)
        p.update(selector="Gemini Neon Extra High", selected_at="2025-01-01 12:00:00")
        self.bridge.save()
        self.bridge = Bridge(self.clients, self.folder)
        source = dict(source="codex", source_id=p["codex_id"])
        for _ in range(2):
            result = self.bridge.change(dict(source, action="chat_status"))
            self.assertEqual(result["state"], "ready")
            self.assertEqual(result["gemini_model"], "gemini-4-neon-xhigh")
            self.assertEqual(result["selected_at"], p["selected_at"])
            self.assertEqual([e["status"] for e in result["recent"][:2]], ["模型已识别", "已停止"])
        self.tick()
        self.assertFalse(self.clients.sent)
        ticket = self.bridge.change(dict(source, action="chat_recipients"))["ticket"]
        request = dict(source, action="chat_send", ticket=ticket, to="desktop", body="new request")
        self.assertEqual(self.bridge.change(request)["status"], "accepted")
        self.tick()
        self.assertEqual(self.clients.selected, "gemini-4-neon-xhigh")
        self.assertEqual(self.clients.sent[0][:2], ("gemini", p["gemini_id"]))
        with self.assertRaises(Gate):
            self.bridge.change(request)
        self.assertEqual(len(self.clients.sent), 1)

    def test_new_selector_resolves_only_a_confirmed_model_preflight_failure(self):
        a, b = self.pair(), self.pair(1)
        self.bridge.finish(a, "error", MODEL_REQUIRED)
        self.bridge.finish(b, "error", "未取得 Gemini 投递回执，不重发")
        self.bridge.observe_model(a["gemini_id"], "?")
        self.assertEqual(a["state"], "error")
        for p in (a, b):
            self.bridge.observe_model(p["gemini_id"], "Gemini Helium Medium")
        self.assertEqual((a["state"], b["state"]), ("ready", "error"))
        self.tick()
        self.assertFalse(self.clients.sent)

    def test_english_web_requests_never_use_desktop_fallback(self):
        for message in ("Ask Gemini Web to review this", "Have all three discuss it"):
            mode = intent("codex", message)
            self.assertEqual(mode, "external")
            self.assertEqual(draft_signal("codex", mode, "[[DUET Gemini]]\nwrong route")[0], "blocked")
        self.assertEqual(draft_signal("codex", mode, "[[DUET Team]]\nreview"), ("team", "review"))
        self.assertIsNone(intent("codex", "Link the Gemini Web chat named Paper review"))
        self.assertIsNone(intent("codex", "Pair this with Project review in Antigravity"))
        self.assertEqual(intent("codex", "@Aridge stop"), "stop")

    def test_restore_interrupted_receipt_only_for_exact_original_message(self):
        p = self.pair()
        self.turn("codex", "跟他讨论一下", "[[DUET Gemini]]\n给对方的消息")
        self.tick()
        self.clients.answer(0, "SEND", "回复正文")
        self.tick()
        self.assertTrue(p["work"]["seen"])
        token = p["work"]["token"]
        self.bridge.finish(p, "error", RESTART_STOP)
        self.bridge.save()
        self.bridge = Bridge(self.clients, self.folder)
        action = dict(action="restore_receipt", id=p["id"])
        with self.assertRaises(Gate):
            self.bridge.change(dict(action, token="wrong-token"))
        with self.assertRaises(Gate):
            self.bridge.change(dict(action, token="0"*12 if token != "0"*12 else "1"*12))
        self.bridge.change(dict(action, token=token))
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.clients.answer(1, "DONE", "原轮收尾")
        self.tick()
        self.assertEqual(self.bridge.pairs[0]["state"], "done")
        self.assertEqual(len(self.clients.sent), 2)

    def steering(self, p, messages, marker="Team", turn="current"):
        def add(row):
            self.clients.append("codex",p["codex_id"],row)
            self.bridge.tick()
        add({"type":"event_msg","payload":{"type":"task_started","turn_id":turn}})
        for message in messages:
            add(prompt("codex",message))
        final = reply("codex",f"[[DUET {marker}]]\nonly the new draft")
        final["payload"]["turn_id"] = turn
        add(final)

    def test_team_survives_neutral_steering_in_one_codex_turn(self):
        p = self.pair()
        self.bridge.change(dict(action="web_config",id=p["id"],web="1"*16))
        self.steering(p,["继续","查完请三方讨论一下","研究完关闭标签页",
                         "Chrome 不能缩小以后操作吗？","打开的资料已经保存了"])
        self.tick()
        self.assertEqual(len(self.clients.sent),1)
        self.assertEqual(p["work"]["question"],"only the new draft")
        self.assertEqual(self.clients.sent[0][1],p["gemini_id"])

    def test_same_turn_audience_changes_and_cancellation(self):
        p = self.pair()
        self.bridge.change(dict(action="web_config",id=p["id"],web="1"*16))
        for n, msg in enumerate(["不要发了","只在本地","只问 Antigravity","改成只问 Gemini App",
                                 "先等等","你自己处理","换个话题","@双向桥 停止"]):
            self.steering(p,["请三方讨论",msg,"资料已经保存了"],turn=str(n))
            self.assertFalse(self.clients.sent,msg)
            self.assertNotEqual(p["state"],"active",msg)
        self.steering(p,["请三方讨论","改成只问 Gemini App","还有一份补充材料"],"App")
        self.assertEqual(p["work"]["target"],"web")
        self.assertFalse(self.clients.sent)

    def test_busy_gemini_receipt_does_not_consume_reply(self):
        p = self.pair()
        self.turn("codex","请和对方讨论","[[DUET Gemini]]\nquestion")
        self.bridge.tick()
        self.clients.busy.add(p["gemini_id"])
        self.clients.answer(0,"DONE","response")
        self.tick()
        self.assertTrue(p["work"]["seen"])
        self.assertEqual(len(self.clients.sent),1)
        self.assertFalse(self.bridge.delivery_status(p)["warning"])
        self.clients.busy.clear()
        self.tick()
        self.assertEqual(len(self.clients.sent),2)
        self.assertTrue(self.clients.sent[1][2].endswith("response"))
        self.assertEqual(sum(e["status"]=="Gemini 已收到" for e in self.bridge.state["events"]),1)

    def test_long_turn_does_not_lose_its_draft(self):
        p = self.pair()
        self.bridge.observe_model(p["gemini_id"], "Gemini Helium Extra High")
        self.clients.append("codex", p["codex_id"], {"type":"event_msg", "payload":{
            "type":"task_started", "turn_id":"current"}})
        self.turn("codex", "请对方复核方案")
        self.tick()
        with patch("chat_start.time.monotonic", return_value=time.monotonic()+2169):
            self.tick()
            for turn in ("other", "current"):
                msg = reply("codex", "[[DUET Gemini]]\n" + turn)
                msg["payload"]["turn_id"] = turn
                self.clients.append("codex", p["codex_id"], msg)
                self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertTrue(self.clients.sent[0][2].endswith("current"))
        self.assertEqual(self.clients.selected, "gemini-helium-xhigh")

    def test_explicit_recovery_verifies_latest_turn_and_delivers_once(self):
        p = self.pair()
        self.turn("gemini", "测试", "就绪")
        turn = "01234567-1234-4321-abcd-012345678901"
        self.clients.append("codex", p["codex_id"], {"type":"event_msg", "payload":{
            "type":"task_started", "turn_id":turn}})
        self.turn("codex", "请对方复核")
        msg = reply("codex", "[[DUET Gemini]]\n原稿")
        msg["payload"]["turn_id"] = turn
        self.clients.append("codex", p["codex_id"], msg)
        self.bridge = Bridge(self.clients, self.folder)
        d = dict(action="recover_codex", id=p["id"], turn_id=turn, codex_id=p["codex_id"],
                 gemini_id=p["gemini_id"], sha256="wrong")
        with self.assertRaisesRegex(Gate, "原稿"):
            self.bridge.change(d)
        d["sha256"] = hashlib.sha256(msg["payload"]["last_agent_message"].encode()).hexdigest()
        self.bridge.change(d)
        self.tick()
        self.assertTrue(self.clients.sent[0][2].endswith("原稿"))
        self.bridge.change({"id":p["id"], "action":"pause"})
        self.clients.answer(0, "SEND", "意见")
        self.bridge = Bridge(self.clients, self.folder)
        self.tick()
        self.assertEqual(self.bridge.pairs[0]["state"], "paused")
        self.assertEqual(len(self.clients.sent), 1)
        self.bridge.change({"id":p["id"], "action":"resume"})
        self.tick()
        self.assertTrue(self.clients.sent[1][2].endswith("意见"))
        self.clients.answer(1, "DONE", "完成")
        self.tick()
        with self.assertRaisesRegex(Gate, "已补送"):
            self.bridge.change(d)
        self.assertEqual(len(self.clients.sent), 2)

    def test_aborted_or_superseded_request_does_not_authorize_later_draft(self):
        p = self.pair()
        self.turn("codex", "请对方复核")
        self.tick()
        self.clients.append("codex", p["codex_id"], {"type":"event_msg", "payload":{
            "type":"task_started", "turn_id":"next"}})
        msg = reply("codex", "[[DUET Gemini]]\n迟到的稿件")
        msg["payload"]["turn_id"] = "next"
        self.clients.append("codex", p["codex_id"], msg)
        self.tick()
        self.assertFalse(self.clients.sent)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.clients = FakeClients(self.folder)
        self.bridge = Bridge(self.clients, self.folder)

    def pair(self, index=0, enabled=True, limit=6):
        self.bridge.change(dict(action="pair", name=f"测试组{index}", limit=limit,
                                codex_id=self.clients.ids["codex"][index],
                                gemini_id=self.clients.ids["gemini"][index],
                                chat_enabled=enabled))
        return self.bridge.pairs[-1]

    def toggle(self, p, enabled):
        self.bridge.change(dict(action="chat_mode", id=p["id"], chat_enabled=enabled))

    def tick(self):
        for _ in range(3):
            self.bridge.tick()

    def turn(self, host, text, answer=None, index=0):
        cid = self.clients.ids[host][index]
        self.clients.append(host, cid, prompt(host, text))
        if answer is not None:
            self.clients.append(host, cid, reply(host, answer))

    def test_new_request_after_restart_and_over_twelve_hours_needs_no_console(self):
        p = self.pair()
        self.turn("codex", "你跟 Gemini 聊聊", "[[DUET]]\n过期消息")
        self.bridge = Bridge(self.clients, self.folder)
        with patch("bridge.time.time", return_value=time.time() + 48 * 3600):
            self.tick()
            self.assertFalse(self.clients.sent)
            self.turn("codex", "你跟 Gemini 聊聊", "[[DUET]]\n新请求")
            self.tick()
        self.assertEqual(self.clients.sent[0][:2], ("gemini", p["gemini_id"]))
        self.assertTrue(self.clients.sent[0][2].endswith("新请求"))

    def test_codex_to_gemini_done_returns_to_codex_once(self):
        p = self.pair()
        self.turn("codex", "你和 Gemini 讨论一下这个方案", "[[DUET]]\n请比较两种方案")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        target, cid, text = self.clients.sent[0]
        self.assertEqual((target, cid), ("gemini", p["gemini_id"]))
        self.assertIn("Codex → Gemini", text)
        self.assertTrue(text.endswith("请比较两种方案"))
        self.assertNotIn("你和 Gemini 讨论一下这个方案", text)
        self.clients.answer(0, "DONE", "建议第二种方案")
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        target, cid, text = self.clients.sent[1]
        self.assertEqual((target, cid), ("codex", p["codex_id"]))
        self.assertIn("建议第二种方案", text)
        self.clients.answer(1, "DONE", "已整理")
        self.tick()
        self.assertEqual((len(self.clients.sent), p["state"]), (2, "done"))

    def test_gemini_to_codex(self):
        p = self.pair()
        self.turn("gemini", "你跟 Codex 聊聊", "[[DUET]]\n请复核分母")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        target, cid, text = self.clients.sent[0]
        self.assertEqual((target, cid), ("codex", p["codex_id"]))
        self.assertIn("Gemini → Codex", text)
        self.assertTrue(text.endswith("请复核分母"))
        self.clients.answer(0, "DONE", "单位不统一")
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.assertEqual(self.clients.sent[1][:2], ("gemini", p["gemini_id"]))
        self.assertIn("单位不统一", self.clients.sent[1][2])
        self.clients.answer(1, "DONE", "已校正")
        self.tick()
        self.assertEqual((len(self.clients.sent), p["state"]), (2, "done"))

    def test_unmarked_answer_requests_local_draft_only(self):
        p = self.pair()
        self.turn("codex", "@双向桥 请复核，内部备注甲", "原始答复乙")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertEqual(self.clients.sent[0][:2], ("codex", p["codex_id"]))
        self.assertIn("[[SEND ", self.clients.sent[0][2])
        self.clients.answer(0, "SEND", "请检查量纲")
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        host, cid, body = self.clients.sent[1]
        self.assertEqual((host, cid), ("gemini", p["gemini_id"]))
        self.assertTrue(body.endswith("请检查量纲"))
        self.assertNotIn("内部备注甲", body)
        self.assertNotIn("原始答复乙", body)

    def test_two_message_limit_excludes_local_drafting_prompt(self):
        p = self.pair(limit=2)
        self.turn("codex", "你和 Gemini 讨论一下这个方案", "本地初评")
        self.tick()
        self.assertEqual((len(self.clients.sent), p["count"]), (1, 0))
        self.clients.answer(0, "SEND", "请评估方案")
        self.tick()
        self.assertEqual((len(self.clients.sent), p["count"]), (2, 1))
        self.clients.answer(1, "DONE", "建议修改采样方式")
        self.tick()
        self.assertEqual([sent[:2] for sent in self.clients.sent],
                         [("codex", p["codex_id"]), ("gemini", p["gemini_id"]), ("codex", p["codex_id"])])
        self.assertIn("建议修改采样方式", self.clients.sent[2][2])
        self.clients.answer(2, "DONE", "收到意见")
        self.tick()
        self.assertEqual((len(self.clients.sent), p["count"], p["state"]), (3, 2, "done"))

    def test_no_trigger_on_negation_quote_or_ordinary_message(self):
        self.pair()
        for host, text in (("codex", "不要和 Gemini 讨论一下这个方案"),
                           ("codex", "@双向桥 配对 Antigravity 的「示范」"),
                           ("gemini", "请跟 Codex 聊天窗口建立连接"),
                           ("gemini", "你不用跟 Codex 聊聊"),
                           ("codex", "“你和 Gemini 讨论一下这个方案”是什么意思？"),
                           ("gemini", "> @双向桥 请复核"),
                           ("codex", "Gemini 和 Codex 有什么区别？"),
                           ("gemini", "帮我写个摘要")):
            with self.subTest(text=text):
                self.turn(host, text, "[[DUET]]\n不应送出")
                self.tick()
                self.assertFalse(self.clients.sent)

    def test_reject_examples_negation_and_questions_about_commands(self):
        for text in ("@双向桥 不要转发", "@双向桥 停止后会怎样？",
                     "    你和 Gemini 讨论一下这个方案", "    @双向桥 请复核",
                     "你和 Gemini 讨论过的办法有什么问题"):
            with self.subTest(text=text):
                self.assertIsNone(intent("codex", text))

    def test_pasted_file_request_excludes_metadata(self):
        self.pair()
        prefix = "\n# Files pasted by the user:\n\n## @双向桥 请讨论.txt\n"
        boundary = "\n## My request:\n"
        for suffix in ("", boundary, boundary+"别发给他", boundary+"说明"+boundary+"请讨论"):
            self.turn("codex", prefix+suffix, "[[DUET Gemini]]\n不应投递")
            self.tick()
            self.assertFalse(self.clients.sent)
        self.turn("codex", (prefix+boundary+"然后你用双向桥多跟它聊聊\n").replace("\n","\r\n"),
                  "[[DUET Gemini]]\n仅发模型正文")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertTrue(self.clients.sent[0][2].endswith("仅发模型正文"))
        self.assertNotIn(".txt", self.clients.sent[0][2])

    def test_generic_partner_name_uses_only_the_bound_peer(self):
        p = self.pair()
        self.turn("codex", "你可以跟另外一个聊", "[[DUET]]\n协作请求")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertEqual(self.clients.sent[0][:2], ("gemini", p["gemini_id"]))
        self.assertTrue(self.clients.sent[0][2].endswith("协作请求"))

    def test_model_addressed_draft_does_not_need_a_user_keyword(self):
        for source, target, label, text in (
            ("codex", "gemini", "Gemini", "先识别新规则、判断范围和影响。多跟 Antigravity 讨论。"),
            ("codex", "gemini", "Gemini", "比较两个方案的区别和成本，再跟对面沟通。"),
            ("gemini", "codex", "Codex", "核实类别和数量，再跟 Codex 讨论。"),
            ("codex", "gemini", "Gemini", "好，照刚才说的办。"),
            ("gemini", "codex", "Codex", "I'd like a second opinion on that."),
            ("codex", "gemini", "Gemini", "能不能听听他的看法？先不要改代码。"),
            ("codex", "gemini", "Gemini", "“两种算法有什么区别？”这个问题也请他看看。"),
        ):
            with self.subTest(text=text):
                p = self.pair()
                before = len(self.clients.sent)
                self.turn(source, text, f"[[DUET {label}]]\n仅发这段")
                self.tick()
                self.assertEqual(len(self.clients.sent), before + 1)
                host, cid, msg = self.clients.sent[-1]
                self.assertEqual((host, cid), (target, p[target + "_id"]))
                self.assertTrue(msg.endswith("仅发这段"))
                self.assertNotIn(text, msg)
                self.bridge.change(dict(action="stop", id=p["id"]))
                self.bridge.change(dict(action="remove", id=p["id"]))

    def test_veto_or_wrong_target_reports_no_delivery_without_storing_body(self):
        p = self.pair()
        for text, label in (("别发给他了", "Gemini"), ("那你就开始讨论吧", "Codex"),
                            ("先识别和分类，别再找 Gemini 讨论了", "Gemini"),
                            ("继续检查，这部分别发给他", "Gemini"),
                            ("你真的发过去了吗", "Gemini"), ("先等一下", "Gemini"),
                            ("Please don't send this to anyone.", "Gemini"),
                            ("“跟他聊聊”是什么意思？", "Gemini")):
            with self.subTest(text=text):
                self.turn("codex", text, f"[[DUET {label}]]\n敏感草稿")
                self.tick()
                self.assertFalse(self.clients.sent)
                self.assertEqual(self.bridge.state["events"][0]["status"], "Codex 未发送")
                self.assertNotIn("敏感草稿", str(self.bridge.state))
                self.assertTrue(p["chat_enabled"])
        self.turn("codex", "开工", "[[DUET Gemini]]\n允许的消息")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)

    def test_receipt_requires_matching_target_record_and_is_logged_once(self):
        p = self.pair()
        self.turn("codex", "好，按照刚才的约定来", "[[DUET Gemini]]\n正文")
        self.bridge.tick()
        def statuses():
            result = self.bridge.change(dict(action="chat_status", source="codex", source_id=p["codex_id"]))
            return [row["status"] for row in result["recent"]]
        self.assertIn("已提交给 Gemini", statuses())
        self.assertNotIn("Gemini 已收到", statuses())
        self.tick()
        self.tick()
        self.assertEqual(statuses().count("Gemini 已收到"), 1)

    def test_legacy_retry_needs_fresh_draft_and_does_not_replay_old_text(self):
        for request in ("重新发", "把刚才的消息再发一遍", "请重发刚才的消息"):
            with self.subTest(request=request):
                p = self.pair()
                before = len(self.clients.sent)
                for question in ("你真的发过去了吗", "不要重发", "如果重发会怎样？", "再发一次了吗"):
                    self.turn("codex", question, "[[DUET]]\n旧正文")
                    self.tick()
                self.turn("codex", request)
                self.tick()
                self.assertEqual(len(self.clients.sent), before)
                self.clients.append("codex", p["codex_id"], reply("codex", "[[DUET]]\n新正文"))
                self.tick()
                self.assertEqual(len(self.clients.sent), before + 1)
                self.assertTrue(self.clients.sent[-1][2].endswith("新正文"))
                self.bridge.change(dict(action="stop", id=p["id"]))
                self.bridge.change(dict(action="remove", id=p["id"]))

    def test_followup_with_marked_draft_round_trips_once_in_both_directions(self):
        p = self.pair()
        body = "讨论提纲。" * 465 + "请复核。"
        for host, peer in (("codex", "gemini"), ("gemini", "codex")):
            with self.subTest(origin=host):
                start = len(self.clients.sent)
                text = "那你就开始讨论吧\n"
                if host == "gemini":
                    text = "<USER_REQUEST>\n" + text + "</USER_REQUEST>"
                self.turn(host, text)
                self.tick()
                self.assertEqual(len(self.clients.sent), start)
                self.clients.append(host, p[host + "_id"], reply(host, "[[DUET]]\n" + body))
                self.tick()
                self.assertEqual(len(self.clients.sent), start + 1)
                outbound = self.clients.sent[start]
                self.assertEqual(outbound[:2], (peer, p[peer + "_id"]))
                self.assertTrue(outbound[2].endswith(body))
                self.assertNotIn("那你就开始讨论吧", outbound[2])
                self.clients.answer(start, "DONE", "已复核")
                self.tick()
                self.assertEqual(len(self.clients.sent), start + 2)
                inbound = self.clients.sent[start + 1]
                self.assertEqual(inbound[:2], (host, p[host + "_id"]))
                self.assertTrue(inbound[2].endswith("已复核"))
                self.clients.answer(start + 1, "DONE", "已汇总")
                self.tick()
                self.assertEqual((len(self.clients.sent), p["state"]), (start + 2, "done"))

    def test_followup_without_a_marked_body_never_requests_local_drafting(self):
        self.pair()
        for answer in ("普通回复", "[[DUET]]\n", "说明\n[[DUET]]\n示范"):
            with self.subTest(answer=answer):
                self.turn("codex", "那你就开始讨论吧", answer)
                self.tick()
                self.assertFalse(self.clients.sent)

    def test_followup_needs_user_intent_even_with_a_marked_reply(self):
        self.pair()
        for text in ("那你就别开始讨论吧", "“那你就开始讨论吧”", "现在开始讨论吗？", "开始整理文档吧"):
            with self.subTest(text=text):
                self.turn("gemini", text, "[[DUET]]\n不应投递")
                self.tick()
                self.assertFalse(self.clients.sent)

    def test_followup_cannot_use_a_draft_from_another_pair_or_superseded_turn(self):
        p = self.pair()
        other = self.pair(1)
        draft = reply("codex", "[[DUET]]\n不应投递")
        self.turn("codex", "那你就开始讨论吧")
        self.tick()
        self.clients.append("codex", other["codex_id"], draft)
        self.tick()
        self.assertFalse(self.clients.sent)
        self.clients.append("codex", p["codex_id"], {"type": "event_msg", "payload": {"type": "turn_aborted"}})
        self.clients.append("codex", p["codex_id"], draft)
        self.tick()
        self.assertFalse(self.clients.sent)
        self.turn("codex", "那你就开始讨论吧")
        self.tick()
        self.turn("codex", "先等一下")
        self.clients.append("codex", p["codex_id"], draft)
        self.tick()
        self.assertFalse(self.clients.sent)

    def test_history_before_pairing_or_while_disabled_stays_local(self):
        self.turn("gemini", "你跟 Codex 聊聊", "[[DUET]]\n历史消息")
        p = self.pair()
        self.tick()
        self.assertFalse(self.clients.sent)
        self.toggle(p, False)
        self.turn("codex", "@双向桥 请复核", "[[DUET]]\n未开启时的消息")
        self.tick()
        self.toggle(p, True)
        self.tick()
        self.assertFalse(self.clients.sent)
        self.turn("codex", "@双向桥 请复核", "[[DUET]]\n新消息")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertTrue(self.clients.sent[0][2].endswith("新消息"))

    def test_request_needs_a_reply_from_the_same_model_and_conversation(self):
        p = self.pair()
        self.turn("codex", "你和 Gemini 讨论一下这个方案")
        self.clients.append("codex", self.clients.ids["codex"][1], reply("codex", "[[DUET]]\n其他会话"))
        self.clients.append("gemini", p["gemini_id"], reply("gemini", "[[DUET]]\n对端消息"))
        self.tick()
        self.assertFalse(self.clients.sent)
        self.clients.append("codex", p["codex_id"], reply("codex", "[[DUET]]\n指定会话"))
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertTrue(self.clients.sent[0][2].endswith("指定会话"))

    def test_aborted_turn_and_wrong_model_cannot_start_a_session(self):
        p = self.pair()
        self.turn("codex", "@双向桥 请复核")
        self.clients.append("codex", p["codex_id"], {"type": "event_msg", "payload": {"type": "turn_aborted"}})
        self.clients.append("codex", p["codex_id"], reply("codex", "[[DUET]]\n已取消"))
        self.tick()
        self.assertFalse(self.clients.sent)
        self.turn("gemini", "<USER_REQUEST>\n你跟 Codex 聊聊\n</USER_REQUEST>")
        other_model = dict(reply("gemini", "[[DUET]]\n其他模型"), model="other-model")
        self.clients.append("gemini", p["gemini_id"], other_model)
        self.tick()
        self.assertFalse(self.clients.sent)

    def test_usage_limit_then_new_request_with_expired_send(self):
        p = self.pair()
        self.turn("codex", "请对方检查", "[[DUET Gemini]]\n测试")
        self.tick()
        self.clients.answer(0, "SEND", "请确认")
        self.tick()
        token = self.clients.sent[1][2].splitlines()[0].rsplit(" · ", 1)[1][:-1]
        failure = reply("codex", "")
        failure["payload"]["error"] = {"message": "You’ve hit your usage limit. private"}
        self.clients.append("codex", p["codex_id"], failure)
        self.tick()
        self.assertEqual(p["state"], "error")
        self.assertIn("上限", p["detail"])
        self.assertNotIn("private", str(self.bridge.public()))
        self.turn("codex", "继续", f"[[DONE {token}]]\n迟到的收尾")
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.turn("codex", "继续做，多跟antigravity交流", f"[[SEND {token}]]\n失效稿")
        self.tick()
        self.assertEqual(self.clients.sent[2][0], "codex")
        self.assertNotIn("失效稿", self.clients.sent[2][2])
        self.clients.answer(2, "SEND", "新稿")
        self.tick()
        self.assertEqual(len(self.clients.sent), 4)
        self.assertEqual(self.clients.sent[3][0], "gemini")
        self.assertTrue(self.clients.sent[3][2].endswith("新稿"))

    def test_rollover_reads_first_turn_without_replaying_copied_history(self):
        p = self.pair()
        key = ("codex", p["codex_id"])
        tail = self.bridge.listeners[p["id"]]["codex"]
        start = time.time()
        def append(row, seconds):
            row["timestamp"] = datetime.fromtimestamp(start + seconds, timezone.utc).isoformat()
            self.clients.append(*key, row)
        for i in range(12):
            self.clients.files[key] = self.folder / f"new-{i}.jsonl"
            append(prompt("codex", "旧请求"), i*4-2)
            append(reply("codex", "[[DUET Gemini]]\n旧稿"), i*4-1)
            tail.next_check = 0
            self.tick()
            self.assertEqual(len(self.clients.sent), i)
            append(prompt("codex", "请他讨论"), i*4+1)
            if i % 2:
                self.tick()
                self.clients.files[key] = self.folder / f"split-{i}.jsonl"
                tail.next_check = 0
            append(reply("codex", f"[[DUET Gemini]]\n新稿{i}"), i*4+2)
            self.tick()
            self.assertEqual(len(self.clients.sent), i+1)
            self.assertTrue(self.clients.sent[-1][2].endswith(f"新稿{i}"))
            self.bridge.change(dict(action="stop", id=p["id"]))

    def test_rollover_when_awaiting_codex_receipt_or_reply(self):
        for i in range(2):
            p = self.pair(index=i)
            key = ("codex", p["codex_id"])
            self.turn("gemini", "请他讨论", "[[DUET Codex]]\n问题", index=i)
            self.bridge.tick()
            if i:
                self.bridge.tick()
            self.clients.files[key] = self.folder / f"new-{i}.jsonl"
            if not i:
                self.clients.append(*key, prompt("codex", self.clients.sent[-1][2]))
            self.clients.answer(len(self.clients.sent)-1, "DONE", "收尾")
            self.tick()
            self.assertEqual(self.clients.sent[-1][0], "gemini")
            self.assertTrue(self.clients.sent[-1][2].endswith("收尾"))
            self.assertEqual(len(self.clients.sent), 2*(i+1))
            self.bridge.change(dict(action="stop", id=p["id"]))

    def test_interjection_during_codex_summary_keeps_done_and_next_round(self):
        p = self.pair()
        self.turn("codex", "请他复核方案", "[[DUET Gemini]]\n请复核方案")
        self.tick()
        self.clients.answer(0, "DONE", "建议先比较两种方法")
        self.tick()
        self.assertEqual(self.clients.sent[1][:2], ("codex", p["codex_id"]))

        note = "我插句话，之前的方法效果也很好，能考虑别的改进方向吗？"
        self.turn("codex", note)
        self.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("active", 2))
        self.clients.answer(1, "DONE", "已综合两方意见")
        self.tick()
        self.assertEqual((p["state"], p["count"], len(self.clients.sent)), ("done", 2, 2))
        self.assertNotIn(note, str(self.bridge.public()))
        self.assertTrue(p["chat_enabled"])

        self.turn("codex", "继续深入", "[[DUET Gemini]]\n请再检查新假设")
        self.tick()
        self.assertEqual((p["state"], p["count"], len(self.clients.sent)), ("active", 1, 3))
        self.assertEqual(self.clients.sent[2][:2], ("gemini", p["gemini_id"]))
        self.assertTrue(self.clients.sent[2][2].endswith("请再检查新假设"))

    def test_failed_round_accepts_only_fresh_requests_and_never_replays(self):
        p = self.pair()
        self.turn("codex", "和 Gemini 讨论一下", "[[DUET Gemini]]\n旧提纲")
        self.tick()
        p["work"]["since"] -= 1801
        self.tick()
        self.assertEqual(p["state"], "error")
        self.clients.answer(0, "SEND", "迟到的回信")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.turn("codex", "继续深入", "[[DUET Gemini]]\n新提纲")
        self.tick()
        self.assertEqual((p["state"], len(self.clients.sent), p["count"]), ("active", 2, 1))
        self.assertTrue(self.clients.sent[1][2].endswith("新提纲"))
        self.assertNotIn("旧提纲", self.clients.sent[1][2])

    def test_inflight_user_text_bypasses_launch_intent_on_both_sides(self):
        p = self.pair()
        self.turn("codex", "开工", "[[DUET Gemini]]\n请复核方案")
        self.tick()
        with patch("chat_start.intent", side_effect=AssertionError("unexpected launch check")):
            self.turn("codex", "我补充几句，你继续。")
            self.turn("gemini", "你和 Codex 讨论一下我的补充意见。")
            self.tick()
            self.assertEqual((p["state"], len(self.clients.sent)), ("active", 1))
        self.clients.answer(0, "SEND", "按原编号继续")
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.assertTrue(self.clients.sent[1][2].endswith("按原编号继续"))

    def test_interjection_only_forwards_numbered_model_reply_on_either_side(self):
        p = self.pair()
        self.turn("codex", "问问他", "[[DUET Gemini]]\n请复核")
        self.tick()
        for index, (host, peer) in enumerate((("gemini", "codex"), ("codex", "gemini"))):
            with self.subTest(host=host):
                note = "补充一个本地细节，编号为备忘甲" + str(index)
                self.turn(host, f"<USER_REQUEST>\n{note}\n</USER_REQUEST>" if host == "gemini" else note)
                self.tick()
                self.assertEqual((p["state"], len(self.clients.sent)), ("active", index + 1))
                body = "模型独立整理的意见" + str(index)
                self.clients.answer(index, "SEND", body)
                self.tick()
                self.assertEqual(len(self.clients.sent), index + 2)
                self.assertEqual(self.clients.sent[-1][:2], (peer, p[peer + "_id"]))
                self.assertTrue(self.clients.sent[-1][2].endswith(body))
                self.assertNotIn(note, str(self.clients.sent))
                self.assertNotIn(note, str(self.bridge.public()))

    def test_natural_language_pause_is_left_to_the_receiving_model(self):
        p = self.pair()
        self.turn("gemini", "请他检查", "[[DUET Codex]]\n请检查")
        self.tick()
        self.clients.answer(0, "SEND", "请确认使用哪个版本")
        self.tick()
        self.turn("gemini", "<USER_REQUEST>\n暂停，我要先检查\n</USER_REQUEST>")
        self.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("active", 2))
        self.clients.answer(1, "DONE", "等你确认后再继续")
        self.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("done", 2))
        self.assertNotIn("暂停，我要先检查", str(self.bridge.public()))

    def test_explicit_stop_at_recipient_blocks_late_reply_and_allows_new_request(self):
        p = self.pair()
        self.turn("codex", "开始讨论吧", "[[DUET Gemini]]\n第一个问题")
        self.tick()
        for index, (host, peer, label) in enumerate((
                ("gemini", "codex", "Codex"), ("codex", "gemini", "Gemini"))):
            with self.subTest(host=host):
                self.turn(host, "<USER_REQUEST>\n@双向桥 停止\n</USER_REQUEST>" if host == "gemini"
                          else "@双向桥 停止")
                self.tick()
                self.assertEqual(p["state"], "done")
                self.assertTrue(p["chat_enabled"])
                self.clients.answer(index, "SEND", "迟到的旧回复")
                self.tick()
                self.assertEqual(len(self.clients.sent), index + 1)
                self.turn(host, "现在可以继续了", f"[[DUET {label}]]\n只发新的请求")
                self.tick()
                self.assertEqual(len(self.clients.sent), index + 2)
                self.assertEqual(self.clients.sent[-1][:2], (peer, p[peer + "_id"]))
                self.assertTrue(self.clients.sent[-1][2].endswith("只发新的请求"))
                self.assertNotIn("迟到的旧回复", str(self.clients.sent))

    def test_stop_from_origin_discards_late_partner_reply(self):
        p = self.pair()
        self.turn("codex", "@双向桥 请复核", "[[DUET]]\n问题")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.turn("codex", "@双向桥 停止")
        self.tick()
        self.assertEqual(p["state"], "done")
        self.clients.answer(0, "SEND", "迟到的回信")
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)

    def test_identical_titles_do_not_mix_pairs_or_enable_other_pair(self):
        a, b = self.pair(), self.pair(1, enabled=False)
        self.turn("codex", "@双向桥 请复核", "[[DUET]]\n只给甲组")
        self.turn("gemini", "你跟 Codex 聊聊", "[[DUET]]\n乙组未启用", index=1)
        self.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertEqual(self.clients.sent[0][:2], ("gemini", a["gemini_id"]))
        self.toggle(b, True)
        self.turn("gemini", "你跟 Codex 聊聊", "[[DUET]]\n只给乙组", index=1)
        self.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.assertEqual(self.clients.sent[1][:2], ("codex", b["codex_id"]))
        self.assertTrue(self.clients.sent[1][2].endswith("只给乙组"))
        self.turn("gemini", "@双向桥 停止", index=1)
        self.tick()
        self.assertEqual((a["state"], b["state"]), ("active", "done"))


if __name__ == "__main__":
    unittest.main()
