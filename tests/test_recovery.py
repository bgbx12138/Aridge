"""Fault injection on synthetic pairs only. Never use a real account."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor

from adapters import Clients, Gate, NotStarted, Unconfirmed
from bridge import Bridge
from test_bridge import FakeClients
from webrelay import web_request


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.c = FakeClients(self.dir)
        self.c.home = self.dir
        self.b = Bridge(self.c, self.dir)
        self.b.change(dict(action="pair", name="QA", limit=4, chat_enabled=True,
                           codex_id=self.c.ids["codex"][0], gemini_id=self.c.ids["gemini"][0]))
        self.p = self.b.pairs[0]
        self.act("web_config", web="2"*16)

    def restart(self):
        self.b = Bridge(self.c, self.dir)
        self.p = self.b.pairs[0]

    def act(self, action, **kw):
        self.b.change(dict(action=action, id=self.p["id"], **kw))

    def web(self, op, **kw):
        with self.b.lock:
            return web_request(self.b, dict(op=op, **kw))

    def prepare(self):
        self.act("start", first="web", task="test", limit=3)
        self.b.tick()
        job, = self.web("poll")["jobs"]
        fields = dict(id=job["id"], token=job["token"], model="Test")
        self.web("claim", **fields)
        self.web("submitted", **fields)
        return fields

    def reply(self, body="outcome"):
        fields = self.prepare()
        reply = "[[DONE " + fields["token"] + "]]\n" + body
        self.web("reply", reply=reply, **fields)
        with self.assertRaises(Gate):
            self.web("reply", reply=reply, **fields)
        self.assertEqual(self.p["count"], 1)
        self.assertEqual(self.p["work"]["text"], "原任务\ntest\n\nGemini App 的回复\n"+body)

    def complete(self, body="outcome"):
        self.assertEqual(len(self.c.sent), 1)
        self.assertTrue(self.c.sent[0][2].endswith(body))
        self.c.answer(0, "DONE", "OK")
        self.b.tick()
        self.assertEqual((self.p["state"], self.p["count"]), ("done", 2))
        self.restart()
        self.b.tick()
        self.assertEqual(len(self.c.sent), 1)
        self.assertEqual(sum(e["status"]=="已提交给 Codex" for e in self.b.state["events"]), 1)

    def test_restart_before_dispatch_concurrent_ticks(self):
        self.reply()
        self.restart()
        with ThreadPoolExecutor(12) as pool:
            list(pool.map(lambda _: self.b.tick(), range(32)))
        self.complete()

    def test_lost_cli_ack_reconciles_using_received_message(self):
        self.reply()
        deliver = self.c.deliver
        def lost(*args):
            deliver(*args)
            raise Unconfirmed("lost")
        with patch.object(self.c, "deliver", side_effect=lost):
            self.b.tick()
        self.assertEqual(self.p["count"], 1)
        self.restart()
        self.b.tick()
        self.assertTrue(self.p["work"]["seen"])
        self.complete()

    def test_crash_after_launch_before_submission_save(self):
        self.reply()
        deliver = self.c.deliver
        def crash(*args):
            deliver(*args)
            raise SystemExit("power loss")
        with patch.object(self.c, "deliver", side_effect=crash), self.assertRaises(SystemExit):
            self.b.tick()
        self.restart()
        self.b.tick()
        self.complete()

    def test_crash_after_submission_before_receive(self):
        self.reply()
        self.b.tick()
        self.restart()
        self.b.tick()
        self.complete()

    def test_only_failed_launch_can_retry(self):
        self.reply()
        with patch.object(self.c, "deliver", side_effect=NotStarted("exe missing")) as cli:
            self.b.tick()
            self.b.tick()
            self.assertEqual(cli.call_count, 1)
        self.restart()
        self.p["work"]["retry_at"] = 0
        self.b.tick()
        self.complete()

    def test_paused_and_stopped_retries_do_not_send(self):
        self.reply()
        with patch.object(self.c, "deliver", side_effect=NotStarted("missing")):
            self.b.tick()
        self.act("pause")
        self.restart()
        self.p["work"]["retry_at"] = 0
        self.b.tick()
        self.assertFalse(self.c.sent)
        self.act("stop")
        self.restart()
        self.b.tick()
        self.assertFalse(self.c.sent)

    def test_route_changed_on_disk(self):
        self.reply()
        self.p["codex_id"] = self.c.ids["codex"][1]
        self.b.save()
        self.restart()
        self.b.tick()
        self.assertEqual(self.p["state"],"error")
        self.assertFalse(self.c.sent)

    def test_uncertain_result_never_requeues_even_after_timeout(self):
        self.reply()
        self.c.delivery_error = Unconfirmed("no receipt")
        self.b.tick()
        self.restart()
        for _ in range(5):
            self.b.tick()
        self.p["work"]["since"] -= 1801
        self.b.tick()
        self.assertEqual(len(self.c.sent), 1)
        self.assertEqual(self.p["state"],"error")
        self.assertTrue(any(e["status"]=="回信留存，未确认投递" and e["text"].endswith("outcome")
                            for e in self.b.state["events"]))

    def test_queue_lookup_recovers_only_matching_existing_item(self):
        self.reply()
        self.c.delivery_error = Unconfirmed("lost receipt")
        self.b.tick()
        self.restart()
        w = self.p["work"]
        w["since"] -= 5
        host, cid, message = self.c.sent[0]
        self.assertEqual(host, "codex")
        db = sqlite3.connect(self.dir / "queue_1.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE queued_items(id TEXT, thread_id TEXT, payload_json TEXT)")
        db.execute("INSERT INTO queued_items VALUES(?,?,?)", ("bad", cid, json.dumps(["quoted "+message])))
        db.commit()
        self.b.tick()
        self.assertNotIn("queue_id",w)
        db.execute("DELETE FROM queued_items")
        db.execute("INSERT INTO queued_items VALUES(?,?,?)", ("match", cid, json.dumps({"text":message})))
        db.commit()
        w["check_queue_at"]=0
        self.b.tick()
        self.assertEqual(w["queue_id"], "match")
        self.assertEqual(self.p["count"], 2)
        self.assertEqual(len(self.c.sent), 1)
        self.assertFalse(w["seen"])

    def test_only_one_readback_after_missing_web_tab(self):
        f = self.prepare()
        self.web("readback", **f)
        self.restart()
        for op in ("claim","open","readback"):
            with self.assertRaises(Gate):
                self.web(op, **f)
        self.web("reply", reply="[[DONE "+f["token"]+"]]\noutcome", **f)
        self.b.tick()
        self.complete()

    def test_actual_missing_executable_is_safe_to_retry(self):
        client = Clients(dict(home=str(self.dir), exe="missing.exe", agent=str(self.dir/"missing.exe")))
        with self.assertRaises(NotStarted):
            client.deliver("gemini", self.p["gemini_id"], "test", selected="gemini-test")

    def test_timeout_after_launch_is_never_retryable(self):
        import subprocess
        client = Clients(dict(home=str(self.dir), exe="missing.exe", agent="fake.exe"))
        with patch("adapters.subprocess.Popen") as run:
            run.return_value.communicate.side_effect = [subprocess.TimeoutExpired("fake",30),("","")]
            with self.assertRaises(Unconfirmed):
                client.deliver("gemini", self.p["gemini_id"], "test", selected="gemini-test")
            run.return_value.kill.assert_called_once()
            run.assert_called_once()

    def test_reverse_desktop_reply(self):
        self.act("start", first="codex", task="question", limit=3)
        self.b.tick()
        self.c.answer(0, "SEND", "handoff")
        self.b.tick()
        self.restart()
        with patch.object(self.c, "idle", side_effect=sqlite3.OperationalError("busy")):
            self.b.tick()
        self.assertEqual(len(self.c.sent),1)
        self.p["work"]["retry_at"] = 0
        self.b.tick()
        self.assertEqual(len(self.c.sent),2)
        self.assertEqual(self.c.sent[1][0],"gemini")
        self.assertTrue(self.c.sent[1][2].endswith("handoff"))
        self.c.answer(1,"DONE","finished")
        self.b.tick()
        self.assertEqual(self.p["state"],"done")
