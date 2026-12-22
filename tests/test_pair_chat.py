"""Pair only the issuing conversation and the selected peer. All data is synthetic."""
import io
import json
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

from bridge import Bridge, Console, Gate
from pair_chat import identity, main, pair_here, status_here
from test_adapters import prompt, reply
from test_bridge import FakeClients


class IdentityTests(unittest.TestCase):
    def test_cli_requires_exactly_one_action(self):
        with patch("pair_chat.pair_here") as pair, patch("pair_chat.status_here") as status, \
                patch("sys.stderr", new_callable=io.StringIO):
            for args in ([], ["--status", "--target", "示例"], ["--status", "--source", "codex"]):
                with self.subTest(args=args), patch("sys.argv", ["pair_chat.py", *args]), \
                        self.assertRaises(SystemExit) as exc:
                    main()
                self.assertEqual(exc.exception.code, 2)
            pair.assert_not_called()
            status.assert_not_called()

    def test_each_app_provides_its_own_id(self):
        cid = str(UUID(int=50))
        self.assertEqual(identity({"CODEX_THREAD_ID": cid}), ("codex", cid))
        self.assertEqual(identity({"ANTIGRAVITY_CONVERSATION_ID": cid}), ("gemini", cid))

    def test_reject_ambiguous_missing_and_malformed_context(self):
        cid = str(UUID(int=51))
        for env in ({}, {"CODEX_THREAD_ID": cid, "ANTIGRAVITY_CONVERSATION_ID": cid},
                    {"CODEX_THREAD_ID": cid[:8]}, {"ANTIGRAVITY_CONVERSATION_ID": "bad-id"},
                    {"CODEX_THREAD_ID": ""}, {"AGY_CONVERSATION_ID": cid}):
            with self.subTest(env=env), self.assertRaises(Gate):
                identity(env)


class PairChatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.clients = FakeClients(self.folder)
        self.options = self.clients.options()
        self.clients.options = lambda: self.options
        self.c0, self.c1 = self.clients.ids["codex"]
        self.g0, self.g1 = self.clients.ids["gemini"]
        self.options["codex"][0]["title"] = "验证   方案 A"
        self.options["codex"][1]["title"] = "验证 方案 B"
        self.options["gemini"][0]["title"] = "  Synthetic   Example  "
        self.options["gemini"][1]["title"] = "Synthetic Example (copy)"
        self.bridge = Bridge(self.clients, self.folder)

    def pair(self, source, source_id, target):
        return self.bridge.change(dict(action="pair_chat", source=source, source_id=source_id, target=target))

    def assert_pair(self, result, codex, gemini, status="paired"):
        self.assertEqual(result["status"], status)
        self.assertEqual((result["codex_id"], result["gemini_id"]), (codex, gemini))
        p = next(p for p in self.bridge.pairs if p["codex_id"] == codex)
        self.assertTrue(result["name"].strip())
        self.assertEqual((p["name"], p["gemini_id"]), (result["name"], gemini))
        self.assertIs(p["chat_enabled"], True)
        self.assertEqual((p["limit"], p["count"], p["state"]), (10, 0, "ready"))
        self.assertFalse(self.clients.sent)

    def cli(self, env, *args):
        with patch("sys.argv",["pair_chat.py",*args]), patch("pair_chat.os",environ=env), \
             patch("sys.stdout",new_callable=io.StringIO) as output:
            main()
        return json.loads(output.getvalue())

    def test_agent_selects_inside_pair_over_cli_only_once(self):
        self.pair("codex",self.c0,self.g0)
        self.pair("codex",self.c1,self.g1)
        a,b = self.bridge.pairs
        self.bridge.change(dict(action="web_config",id=a["id"],web="1"*16))
        cx = {"CODEX_THREAD_ID":self.c0}
        ag = {"ANTIGRAVITY_CONVERSATION_ID":self.g0}
        with self.local_console():
            with self.assertRaises(SystemExit):
                self.cli(cx,"--recipients")
            self.bridge.change(dict(action="agent_routing",enabled=True))
            self.clients.append("codex",self.c0,prompt("codex","先讨论，别急着改代码和跑实验。"))
            targets = self.cli(cx,"--recipients")
            self.assertEqual(targets["routes"]["team"],["gemini","web"])
            self.assertEqual(targets["recipients"]["gemini"]["id"],self.g0)
            args = ["--send-to","team","--ticket",targets["ticket"],"--message","question"]
            for env in [ag,{"CODEX_THREAD_ID":self.c1}]:
                with self.assertRaises(SystemExit):
                    self.cli(env,*args)
            self.assertEqual(self.cli(cx,*args)["ids"],[self.g0,"1"*16])
            with self.assertRaises(SystemExit):
                self.cli(cx,*args)
            self.bridge.tick()
            self.assertEqual(len(self.clients.sent),1)
            self.assertEqual(a["work"]["question"],"question")
            self.bridge.change(dict(action="stop",id=a["id"]))
            with self.assertRaises(SystemExit):
                self.cli(cx,*args)
            self.clients.append("gemini",self.g0,prompt("gemini","举例说明，别急着改代码和跑实验。"))
            other = self.cli(ag,"--recipients")
            self.assertEqual(self.cli(ag,"--send-to","desktop","--ticket",other["ticket"],
                                      "--message","other")["ids"],[self.c0])
            self.bridge.tick()
            self.assertEqual(self.clients.sent[-1][:2],("codex",self.c0))
            self.assertEqual(b["count"],0)

    def test_agent_ticket_rebind_expiry_stop_and_web_only(self):
        self.pair("codex",self.c0,self.g0)
        a, = self.bridge.pairs
        self.bridge.change(dict(action="agent_routing",enabled=True))
        src = dict(source="codex",source_id=self.c0)
        def select():
            return self.bridge.change(dict(src,action="chat_recipients"))
        def send(ticket):
            return self.bridge.change(dict(src,action="chat_send",ticket=ticket,to="web",body="Q"))
        self.assertNotIn("web",select()["routes"])
        self.bridge.change(dict(action="web_config",id=a["id"],web="1"*16))
        ticket = select()["ticket"]
        self.bridge.change(dict(action="web_config",id=a["id"],web="2"*16))
        with self.assertRaises(Gate):
            send(ticket)
        ticket = select()["ticket"]
        with patch("bridge.time.monotonic",return_value=1e15),self.assertRaises(Gate):
            send(ticket)
        self.clients.append("codex",self.c0,prompt("codex","@双向桥 停止"))
        with self.assertRaises(Gate):
            send(ticket)
        self.clients.append("codex",self.c0,prompt("codex","听听其他意见"))
        with self.assertRaises(Gate):
            send(ticket)
        self.assertEqual(send(select()["ticket"])["ids"],["2"*16])
        self.bridge.tick()
        self.assertFalse(self.clients.sent)
        self.assertEqual(a["work"]["target"],"web")

    def test_agent_mode_ignores_natural_language_before_and_during_delivery(self):
        self.pair("codex",self.c0,self.g0)
        a, = self.bridge.pairs
        self.bridge.change(dict(action="web_config",id=a["id"],web="2"*16))
        self.bridge.change(dict(action="agent_routing",enabled=True))
        src = dict(source="codex",source_id=self.c0)
        def targets():
            return self.bridge.change(dict(action="chat_recipients",**src))
        self.clients.append("codex",self.c0,prompt("codex","先讨论，别急着改代码和跑实验。"))
        ticket = targets()["ticket"]
        for msg in ("我没限制转发，你重发一次三方讨论","文档例句：仅限本地","如何理解“不要发给网页”？"):
            self.clients.append("codex",self.c0,prompt("codex",msg))
            self.assertEqual(set(targets()["routes"]),{"web","team","desktop"})
        self.assertFalse(self.clients.sent)
        self.bridge.change(dict(src,action="chat_send",ticket=ticket,to="web",body="Q"))
        self.bridge.tick()
        token = a["work"]["token"]
        for h,cid in (("gemini",self.g0),("codex",self.c0)):
            self.clients.append(h,cid,prompt(h,"示例里写了只在本地处理"))
            self.bridge.tick()
            self.assertEqual(a["work"]["token"],token)
            self.assertNotIn("veto",a["work"])
        self.clients.append("gemini",self.g0,prompt("gemini","@Aridge stop"))
        self.bridge.tick()
        self.assertEqual(a["state"],"done")

    def test_agent_marker_survives_ordinary_negative_words_and_cancel_discards_ticket(self):
        self.pair("codex",self.c0,self.g0)
        a, = self.bridge.pairs
        self.bridge.change(dict(action="agent_routing",enabled=True))
        src = dict(source="codex",source_id=self.c0)
        ticket = self.bridge.change(dict(action="chat_recipients",**src))["ticket"]
        self.clients.append("codex",self.c0,{"type":"event_msg","payload":{"type":"turn_aborted"}})
        self.bridge.tick()
        self.clients.append("codex",self.c0,prompt("codex","先讨论，别急着改代码和跑实验。"))
        with self.assertRaises(Gate):
            self.bridge.change(dict(src,action="chat_send",ticket=ticket,to="desktop",body="stale"))
        self.clients.append("codex",self.c0,reply("codex","[[DUET Gemini]]\ncurrent"))
        self.bridge.tick()
        self.assertEqual(len(self.clients.sent),1)
        self.assertTrue(self.clients.sent[0][2].endswith("current"))

    def test_agent_directed_ignores_phrasing_and_never_drafts_or_guesses(self):
        self.pair("codex",self.c0,self.g0)
        a, = self.bridge.pairs
        self.bridge.change(dict(action="web_config",id=a["id"],web="3"*16))
        self.bridge.change(dict(action="agent_routing",enabled=True))
        self.bridge = Bridge(self.clients,self.folder)
        a, = self.bridge.pairs
        for msg,answer in [("请和对方讨论","ordinary answer"),("请三方讨论","[[DUET]]\nmissing"),
                           ("不要发给网页","我会在本地处理"),("@双向桥 停止","[[DUET App]]\nno")]:
            self.clients.append("codex",self.c0,prompt("codex",msg))
            self.clients.append("codex",self.c0,reply("codex",answer))
            self.bridge.tick()
            self.assertFalse(self.clients.sent)
            self.assertNotIn("work",a)
        self.clients.append("codex",self.c0,prompt("codex","我把材料整理好了"))
        self.clients.append("codex",self.c0,reply("codex","[[DUET Team]]\nquestion"))
        self.bridge.tick()
        self.assertEqual(a["work"]["question"],"question")
        self.assertEqual(len(self.clients.sent),1)

    def inline_pair(self):
        self.pair("codex", self.c0, self.g0)
        self.bridge.change(dict(action="agent_routing", enabled=True))
        self.clients.append("codex", self.c0, dict(type="event_msg", payload=dict(type="task_started", turn_id="t1")))
        self.clients.append("codex", self.c0, prompt("codex", "讨论"))
        return self.bridge.pairs[0]

    def inline_offer(self):
        p = self.inline_pair()
        src = dict(source="codex", source_id=self.c0)
        ticket = self.bridge.change(dict(src, action="chat_recipients"))["ticket"]
        result = self.bridge.change(dict(src, action="chat_send", inline=True, to="desktop",
                                         ticket=ticket, body="Q"))
        req = dict(src, action="chat_receive", receiver=result["receiver"])
        self.bridge.tick()
        self.clients.answer(0, "DONE", "answer")
        self.bridge.tick()
        return p, req, self.bridge.change(req)["ack"]

    def test_inline_cli_waits_for_antigravity_and_takes_long_reply_during_codex_turn(self):
        p = self.inline_pair()
        env = {"CODEX_THREAD_ID": self.c0}
        answer = "评议" * 30000
        def complete(_):
            self.clients.busy.add(self.g0)
            self.bridge.tick()
            self.assertFalse(self.clients.sent)
            self.clients.busy.clear()
            self.bridge.tick()
            self.clients.append("codex",self.c0,prompt("codex","用户补充"))
            self.clients.answer(0,"DONE",answer)
            self.bridge.tick()
            self.bridge.tick()
        with self.local_console(), patch("pair_chat.time.sleep", side_effect=complete), patch("sys.stderr",io.StringIO()):
            ticket = self.cli(env,"--recipients")["ticket"]
            result = self.cli(env,"--send-to","desktop","--ticket",ticket,"--message","Q")
        self.assertEqual((result["status"],result["body"]),("received",answer))
        self.assertEqual((p["state"],p["count"]),("done",2))
        self.assertEqual([h for h,_,_ in self.clients.sent], ["gemini"])
        self.assertEqual(sum(e["text"] == answer for e in self.bridge.public()["events"]), 1)

    def test_inline_only_bound_sender_can_confirm_and_retry_ack(self):
        p, req, ack = self.inline_offer()
        self.pair("codex", self.c1, self.g1)
        self.assertEqual(self.bridge.change(dict(req,source_id=self.c1))["status"],"detached")
        with self.assertRaises(Gate):
            self.bridge.change(dict(req,source="gemini",source_id=self.g0))
        with self.assertRaises(Gate):
            self.bridge.change(dict(req,ack="x"*32))
        self.assertNotIn(req["receiver"],json.dumps(self.bridge.public()))
        self.assertNotIn(ack,json.dumps(self.bridge.public()))
        self.assertEqual(self.bridge.change(dict(req,ack=ack))["status"],"received")
        self.bridge = Bridge(self.clients,self.folder)
        self.assertEqual(self.bridge.change(dict(req,ack=ack)),dict(status="received"))
        self.assertEqual(self.bridge.change(req)["status"],"detached")
        self.bridge.tick()
        self.assertEqual(len(self.clients.sent),1)

    def assert_queued_once(self, req, ack):
        for _ in range(3):
            self.bridge.tick()
        self.assertEqual(self.bridge.change(dict(req,ack=ack))["status"],"detached")
        self.assertEqual([h for h,_,_ in self.clients.sent],["gemini","codex"])
        self.assertTrue(self.clients.sent[-1][2].endswith("answer"))

    def test_inline_timeout_returns_via_queue_only_once(self):
        p, req, ack = self.inline_offer()
        self.bridge.receivers[p["id"]]["expires"] = 0
        self.assert_queued_once(req, ack)

    def test_inline_restart_before_confirmation_queues_once(self):
        p, req, ack = self.inline_offer()
        self.bridge = Bridge(self.clients,self.folder)
        self.assert_queued_once(req, ack)

    def test_inline_turn_change_does_not_deliver_into_new_tool(self):
        p, req, ack = self.inline_offer()
        self.clients.append("codex",self.c0,reply("codex","结束"))
        self.clients.append("codex",self.c0,dict(type="event_msg",payload=dict(type="task_started",turn_id="t2")))
        self.assertEqual(self.bridge.change(dict(req,ack=ack))["status"],"detached")
        self.assert_queued_once(req, ack)

    def test_inline_stop_with_pending_offer_never_queues(self):
        p, req, ack = self.inline_offer()
        self.bridge.change(dict(action="stop",id=p["id"]))
        self.assertEqual(self.bridge.change(dict(req,ack=ack))["status"],"detached")
        self.bridge.tick()
        self.assertEqual(len(self.clients.sent),1)

    def test_normalized_full_titles_pair_both_directions(self):
        self.assert_pair(self.pair("codex", self.c0, "  synthetic   EXAMPLE "), self.c0, self.g0)
        self.assert_pair(self.pair("gemini", self.g1, " 验证   方案 b  "), self.c1, self.g1)
        self.bridge.tick()
        self.assertEqual(len(self.bridge.pairs), 2)
        self.assertFalse(self.clients.sent)

    @contextmanager
    def local_console(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), Console) as server:
            import access
            server.keys = access.new_keys()
            server.bridge = self.bridge
            worker = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            worker.start()
            try:
                with patch("access.keys", return_value=server.keys), patch("pair_chat.ADDRESS", server.server_address), \
                        patch("bridge.AUTHORITY", "%s:%s" % server.server_address):
                    yield
            finally:
                server.shutdown()
                worker.join()

    def test_skill_to_local_console_without_live_apps(self):
        with self.local_console():
            codex = {"CODEX_THREAD_ID": self.c0}
            gemini = {"ANTIGRAVITY_CONVERSATION_ID": self.g1}
            self.assertEqual(pair_here(codex, "Synthetic")["status"], "choose")
            self.assertFalse(self.bridge.pairs)
            self.assert_pair(pair_here(codex, "Synthetic Example"), self.c0, self.g0)
            self.assert_pair(pair_here(gemini, "验证 方案 B"), self.c1, self.g1)
            self.assert_pair(pair_here(gemini, self.c1), self.c1, self.g1, "existing")
            with self.assertRaisesRegex(Gate, "已有配对"):
                pair_here(codex, self.g1)
            self.assertEqual(len(self.bridge.pairs), 2)
            self.assertFalse(self.clients.sent)

    def test_status_is_read_only_scoped_and_has_no_message_bodies(self):
        self.pair("codex", self.c0, self.g0)
        self.pair("gemini", self.g1, self.c1)
        a, b = self.bridge.pairs
        self.bridge.log(a, "codex", "私有内容甲", "已提交给 Gemini")
        sent_at = self.bridge.state["events"][0]["time"]
        self.bridge.log(b, "gemini", "私有内容乙", "已提交给 Codex")
        before = json.dumps(self.bridge.state)
        with self.local_console(), patch.object(self.bridge, "save") as save:
            report = status_here({"CODEX_THREAD_ID": self.c0})
            self.assertEqual(report, status_here({"ANTIGRAVITY_CONVERSATION_ID": self.g0}))
            self.assertEqual(report, {
                "status": "report", "state": a["state"], "detail": a["detail"],
                "count": 0, "chat_enabled": True,
                "recent": [{"time": sent_at, "source": "codex", "status": "已提交给 Gemini"}],
            })
            with patch("sys.argv", ["pair_chat.py", "--status"]), \
                    patch("pair_chat.os", environ={"ANTIGRAVITY_CONVERSATION_ID": self.g1}), \
                    patch("sys.stdout", new_callable=io.StringIO) as output:
                main()
            second = json.loads(output.getvalue())
            self.assertEqual(second, status_here({"CODEX_THREAD_ID": self.c1}))
            self.assertEqual([e["status"] for e in second["recent"]], ["已提交给 Codex"])
            save.assert_not_called()
        self.assertEqual(json.dumps(self.bridge.state), before)
        self.assertFalse(self.clients.sent)

    def test_unpaired_or_wrong_host_cannot_query_other_pair(self):
        self.pair("codex", self.c0, self.g0)
        with self.local_console(), patch.object(self.bridge, "save") as save:
            for source in (self.c1, self.g0):
                with self.subTest(source=source), self.assertRaises(Gate):
                    status_here({"CODEX_THREAD_ID": source})
            save.assert_not_called()
        self.assertEqual(len(self.bridge.pairs), 1)
        self.assertFalse(self.clients.sent)

    def test_duplicate_title_needs_choice_until_full_id_given(self):
        self.options["gemini"][1]["title"] = "synthetic example"
        result = self.pair("codex", self.c0, "Synthetic Example")
        self.assertEqual(result["status"], "choose")
        self.assertCountEqual(result["choices"], self.options["gemini"])
        self.assertFalse(self.bridge.pairs)
        self.assert_pair(self.pair("codex", self.c0, self.g1), self.c0, self.g1)

    def test_even_a_single_substring_match_requires_explicit_selection(self):
        for text, choices in (("copy", self.options["gemini"][1:]), ("Synthetic", self.options["gemini"])):
            with self.subTest(text=text):
                result = self.pair("codex", self.c0, text)
                self.assertEqual(result["status"], "choose")
                self.assertCountEqual(result["choices"], choices)
                self.assertFalse(self.bridge.pairs)
                self.assertFalse(self.clients.sent)

    def test_invalid_source_wrong_app_or_unknown_peer_never_pairs(self):
        absent = str(UUID(int=999))
        for host, cid, target in (("user", self.c0, self.g0), ("codex", "bad", self.g0),
                                  ("gemini", absent, self.c0), ("codex", self.g0, self.g1),
                                  ("codex", self.c0, absent), ("codex", self.c0, self.c1),
                                  ("codex", self.c0, self.g0[:-1]), ("codex", self.c0, None),
                                  ("gemini", self.g0, "无此标题"), ("codex", self.c0, "   ")):
            with self.subTest(host=host, cid=cid, target=target), self.assertRaises(Gate):
                self.pair(host, cid, target)
        self.assertFalse(self.bridge.pairs)
        self.assertFalse(self.clients.sent)

    def test_no_implicit_switch_from_either_side(self):
        self.pair("codex", self.c0, self.g0)
        original = self.bridge.public()["pairs"]
        for host, cid, target in (("codex", self.c0, self.g1), ("codex", self.c1, self.g0),
                                  ("gemini", self.g0, self.c1), ("gemini", self.g1, self.c0)):
            with self.subTest(host=host, cid=cid, target=target), self.assertRaises(Gate):
                self.pair(host, cid, target)
        self.assertEqual(self.bridge.public()["pairs"], original)
        self.assertFalse(self.clients.sent)

    def test_retry_does_not_reenable_disabled_listener_or_reset_custom_limit(self):
        self.bridge.change(dict(action="pair", codex_id=self.c0, gemini_id=self.g0,
                                name="已配对", chat_enabled=False, limit=4))
        original = self.bridge.public()["pairs"]
        result = self.pair("gemini", self.g0, self.c0)
        self.assertEqual(result["status"], "existing")
        self.assertEqual(self.bridge.public()["pairs"], original)
        self.assertFalse(self.clients.sent)

    def test_pairing_and_restart_skip_old_requests_from_both_apps(self):
        for host, cid in (("codex", self.c0), ("gemini", self.g0)):
            self.clients.append(host, cid, prompt(host, "@双向桥 请复核"))
            self.clients.append(host, cid, reply(host, "[[DUET]]\n旧消息"))
        self.pair("gemini", self.g0, self.c0)
        self.bridge.tick()
        self.bridge = Bridge(self.clients, self.folder)
        self.bridge.tick()
        self.assert_pair(self.pair("codex", self.c0, self.g0), self.c0, self.g0, "existing")
        self.assertEqual(len(self.bridge.pairs), 1)

    def test_retry_from_either_end_keeps_pair_and_pending_new_request(self):
        self.pair("codex", self.c0, self.g0)
        original_id = self.bridge.pairs[0]["id"]
        self.clients.append("gemini", self.g0, prompt("gemini", "你跟 Codex 聊聊"))
        self.clients.append("gemini", self.g0, reply("gemini", "[[DUET]]\n新请求"))
        self.assert_pair(self.pair("codex", self.c0, "Synthetic Example"), self.c0, self.g0, "existing")
        self.assert_pair(self.pair("gemini", self.g0, self.c0), self.c0, self.g0, "existing")
        self.assertEqual([p["id"] for p in self.bridge.pairs], [original_id])
        for _ in range(3):
            self.bridge.tick()
        self.assertEqual(len(self.clients.sent), 1)
        self.assertEqual(self.clients.sent[0][:2], ("codex", self.c0))
        self.assertTrue(self.clients.sent[0][2].endswith("新请求"))


if __name__ == "__main__":
    unittest.main()
