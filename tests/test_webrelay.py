"""Local fixtures only. No clients or Chrome connections."""

import json
import os
import shutil
import webrelay
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import time
from bridge import Bridge, Gate
from test_bridge import FakeClients
from test_adapters import prompt, reply
from webrelay import web_request
from wake import pending, quiet

CID = "0123456789abcdef"


class WebTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.c = FakeClients(self.root)
        self.b = Bridge(self.c, self.root)
        for i in range(2):
            self.b.change(
                dict(
                    action="pair",
                    name=str(i),
                    chat_enabled=True,
                    limit=4,
                    codex_id=self.c.ids["codex"][i],
                    gemini_id=self.c.ids["gemini"][i],
                )
            )
        self.p, self.other = self.b.pairs
        self.do("web_config", web="https://gemini.google.com/app/" + CID, model="Neon")

    def do(self, a, **data):
        return self.b.change(dict(action=a, id=self.p["id"], **data))

    def turn(self, host, answer, user="请找 Gemini App 讨论"):
        cid = self.p[host + "_id"]
        self.c.append(host, cid, prompt(host, user))
        self.c.append(host, cid, reply(host, answer))
        self.b.tick()

    def job(self):
        return web_request(self.b, dict(op="poll"))["jobs"][0]

    def op(self, name, **data):
        job = self.job()
        return web_request(self.b, dict(dict(op=name, id=CID, token=job["token"], model="Neon"), **data))

    def title_lookup(self, title, rows, partial=False):
        with patch.object(self.b.catalog, "read", return_value=dict(rows=rows, partial=partial)):
            return self.b.change(
                dict(action="web_here", source="codex", source_id=self.p["codex_id"], web_title=title)
            )

    def test_history_probe_requires_receipt_and_keeps_original_deadline(self):
        self.turn("codex", "[[DUET App]]\nquestion")
        self.op("claim")
        self.op("submitted")
        with self.assertRaises(Gate):
            self.op("inspect")
        self.op("progress", seen=True, issue="stalled")
        original = self.p["work"]["since"]
        self.assertNotIn("inspect", self.job())
        with patch("webrelay.time.time", return_value=time.time()+13):
            self.assertTrue(self.job()["inspect"])
            with self.assertRaises(Gate):
                self.op("inspect",id="f"*16)
            self.assertEqual(self.op("inspect"),{"ok":True,"model":"Neon"})
            with self.assertRaises(Gate):
                self.op("inspect")
            self.b = Bridge(self.c,self.root)
            self.p = self.b.pairs[0]
            self.assertNotIn("inspect",self.job())
            self.assertEqual(original,self.p["work"]["since"])
            with self.assertRaises(Gate):
                self.op("claim")
            token = self.job()["token"]
            self.op("reply", reply=f"[[DONE {token}]]\nrecovered", history=True)
            self.b.tick()
        self.assertEqual(len(self.c.sent),1)
        self.assertTrue(self.c.sent[0][2].endswith("recovered"))
        self.assertFalse(web_request(self.b,dict(op="poll"))["jobs"])

    def test_history_failure_is_visible_and_never_resubmits(self):
        self.turn("codex", "[[DUET App]]\nquestion")
        self.op("claim")
        self.op("progress", seen=True)
        with patch("webrelay.time.time", return_value=time.time()+92):
            self.op("inspect")
            self.op("inspect_wait",issue="unconfirmed")
            self.op("progress",seen=True)
            self.assertEqual(self.b.delivery_status(self.p)["warning"],"unconfirmed")
            self.assertEqual(self.p["count"],1)
            with self.assertRaises(Gate):
                self.op("claim")
            self.op("reply",reply="[[DONE 000000000000]]\nwrong",history=True)
            self.assertEqual(self.p["state"],"error")
            self.assertFalse(self.c.sent)

    def test_silent_hidden_page_and_pause(self):
        self.turn("codex", "[[DUET App]]\nquestion")
        self.op("claim")
        self.op("progress", seen=True)
        with patch("webrelay.time.time", return_value=time.time()+92):
            self.assertTrue(self.job()["inspect"])
            self.do("pause")
            self.assertEqual(web_request(self.b,dict(op="poll"))["jobs"],[])

    def test_exact_title_and_preserve_model(self):
        row = dict(id=CID, title="Gemini  测试")
        receipt = self.title_lookup("gemini 测试", [row])
        self.assertEqual(receipt["status"], "configured")
        self.assertEqual(self.p["web_model"], "Neon")
        self.assertEqual(self.p["web_title"], row["title"])
        self.assertFalse(self.c.sent)
        self.do("web_config", web="off")
        self.assertNotIn("web_title", self.p)
        self.assertNotIn("web_id", self.other)

    def test_duplicate_incomplete_and_missing_never_rebind(self):
        a = dict(id="c" * 16, title="Alpha")
        b = dict(id="b" * 16, title="ALPHA")
        original = self.p.copy()
        for needle, rows, partial in (("Alpha", [a, b], False), ("Al", [a], False), ("Alpha", [a], True)):
            self.assertEqual(self.title_lookup(needle, rows, partial)["status"], "choose")
        with self.assertRaises(Gate):
            self.title_lookup("unrelated", [a])
        self.assertEqual(original, self.p)
        self.assertFalse(self.c.sent)

    def test_catalog_scoped_late_result_and_lock(self):
        with self.b.lock:
            web_request(self.b, dict(op="poll", version="0.5.0"))
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.do, "web_config", web_title="title")
            for _ in range(100):
                with self.b.lock:
                    token = web_request(self.b, dict(op="poll", version="0.5.0")).get("catalog")
                if token:
                    break
                time.sleep(0.01)
            self.assertTrue(token)
            data = dict(op="catalog", token=token, rows=[dict(id="c" * 16, title="title")], partial=False)
            with self.b.lock:
                with self.assertRaises(Gate):
                    web_request(self.b, dict(data, token="bad"))
                with self.assertRaises(Gate):
                    web_request(self.b, dict(data, rows=[dict(id="oops", title="title")]))
                self.do("web_config", model="follow")
                web_request(self.b, data)
                with self.assertRaises(Gate):
                    web_request(self.b, data)
            with self.assertRaises(Gate):
                future.result(timeout=2)
        self.assertIsNone(self.b.catalog.pending)
        self.assertEqual(self.p["web_id"], CID)
        self.assertNotIn("catalog", self.b.public())

    def test_offline_and_old_extension(self):
        with self.assertRaises(Gate):
            self.do("web_config", web_title="title")
        with self.b.lock:
            web_request(self.b, dict(op="poll", version="0.4.2"))
        with self.assertRaises(Gate):
            self.do("web_config", web_title="title")
        self.assertEqual(self.p["web_id"], CID)

    def test_team_original_chat(self):
        self.turn("codex", "[[DUET Team]]\n试题", "三方一起讨论试题")
        self.assertEqual(self.c.sent[0][:2], ("gemini", self.p["gemini_id"]))
        self.c.answer(0, "DONE", "独立意见")
        self.b.tick()
        self.b.tick()
        j = self.job()
        self.assertNotIn("text", j)
        self.assertIn("独立意见", self.op("claim")["text"])
        self.op("submitted")
        self.op("progress", seen=True)
        self.op("reply", reply=f"[[DONE {j['token']}]]\n复核意见")
        self.b.tick()
        self.assertEqual(self.c.sent[1][:2], ("codex", self.p["codex_id"]))
        self.assertIn("复核意见", self.c.sent[1][2])
        self.c.answer(1, "DONE", "汇总")
        self.b.tick()
        self.assertEqual((self.p["state"], self.p["count"]), ("done", 3))
        self.assertEqual(self.other["count"], 0)

    def test_app_from_antigravity_no_codex(self):
        self.turn("gemini", "[[DUET App]]\n仅给网页")
        self.assertFalse(self.c.sent)
        self.op("claim")
        self.op("reply", reply="[[DONE " + self.job()["token"] + "]]\n回复")
        self.b.tick()
        self.assertEqual(self.c.sent[0][0], "gemini")
        self.c.answer(0, "DONE", "完成")
        self.b.tick()
        self.assertEqual(self.p["state"], "done")

    def test_no_duplicate_on_restart_and_pause(self):
        self.do("start", first="web", task="test", limit=3)
        self.b.tick()
        self.op("open")
        with self.assertRaises(Gate):
            self.op("open")
        for fields in [dict(id="f" * 16), dict(token="f" * 12), dict(model="wrong")]:
            with self.assertRaises(Gate):
                self.op("claim", **fields)
        self.op("claim")
        self.do("pause")
        self.assertFalse(web_request(self.b, dict(op="poll"))["jobs"])
        self.b = Bridge(self.c, self.root)
        self.p = self.b.pairs[0]
        self.do("resume")
        with self.assertRaises(Gate):
            self.op("claim")
        self.op("submitted")
        self.op("submitted")
        self.assertEqual(self.p["count"], 1)
        self.op("reply", reply="[[DONE 000000000000]]\n错误")
        self.assertEqual(self.p["state"], "error")
        self.assertFalse(self.c.sent)

    def test_isolation(self):
        for bad in ("https://gemini.google.com/share/" + CID, "https://other.example/app/" + CID, "short"):
            with self.assertRaises(Gate):
                self.do("web_config", web=bad)
        with self.assertRaises(Gate):
            self.b.change(dict(action="web_here", source="codex", source_id=self.other["codex_id"], web=CID))
        self.do("web_config", model="follow")
        self.assertEqual(self.p["web_model"], "")
        self.do("web_config", web="off")
        self.turn("codex", "[[DUET App]]\n不要发给别处")
        self.assertFalse(self.c.sent)
        self.assertTrue(self.p["chat_enabled"])

    def test_legacy_two_party(self):
        self.turn("codex", "[[DUET Gemini]]\n双向", "找 Gemini 讨论")
        self.assertEqual(self.c.sent[0][0], "gemini")
        self.assertFalse(web_request(self.b, dict(op="poll"))["jobs"])

    def test_wake_only_quiet_matching_single_item(self):
        f = self.root / "log"

        def record(t):
            with f.open("a") as out:
                out.write(json.dumps(dict(type="event_msg", payload=dict(type=t))) + "\n")

        record("task_complete")
        old = f.stat().st_size
        self.assertTrue(quiet(f, old))
        record("task_started")
        self.assertFalse(quiet(f, old))
        self.assertFalse(quiet(f, f.stat().st_size))
        with sqlite3.connect(self.root / "queue_1.sqlite") as db:
            db.execute("CREATE TABLE queued_items (id TEXT,thread_id TEXT)")
            db.execute("INSERT INTO queued_items VALUES ('x','a')")
            db.commit()
            self.assertTrue(pending(self.root, "a", "x"))
            self.assertFalse(pending(self.root, "b", "x"))
            db.execute("INSERT INTO queued_items VALUES ('y','a')")
            db.commit()
            self.assertFalse(pending(self.root, "a", "x"))
        db.close()


class ExtensionUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.c = FakeClients(self.root)
        self.b = Bridge(self.c, self.root)
        self.installed = self.root / "ThreadDuet/Chrome"
        shutil.copytree(self.b.web_update.package, self.installed)
        self.target = self.b.web_update.target
        self.assertTrue(self.target)

    def poll(self, version="0.7.0.1", ready=True):
        with self.b.lock:
            return web_request(self.b, dict(op="poll", version=version, reloadReady=ready)).get("reload")

    def test_once_across_restart_and_confirm_on_heartbeat(self):
        self.assertEqual(self.poll(), self.target)
        self.assertIsNone(self.poll())
        self.assertEqual(self.b.public()["web_update"], "reloading")
        self.b.web_update.started -= 46
        self.assertEqual(self.b.public()["web_update"], "failed")
        self.b = Bridge(self.c, self.root)
        self.assertIsNone(self.poll())
        self.assertEqual(self.b.public()["web_update"], "failed")
        self.assertIsNone(self.poll(self.target))
        self.assertEqual(self.b.public()["web_update"], "")

    def test_no_downgrade_or_malformed_version(self):
        for v in (self.target, self.target+".0", "0.10.0", "2.1", "", "1a", 1, "00.1", "0.0",
                  "65536.1", "1.2.3.4.5"):
            self.assertIsNone(self.poll(v))
        self.assertFalse(list(self.root.glob("*.once")))
        self.assertGreater(webrelay.version_key("0.10"), webrelay.version_key("0.9.99"))
        self.assertEqual(webrelay.version_key("1"), webrelay.version_key("1.0.0.0"))

    def test_legacy_worker_requires_manual_bootstrap(self):
        result = web_request(self.b, dict(op="poll",version="0.7.0"))
        self.assertNotIn("reload", result)
        self.assertEqual(self.b.public()["web_update"], "manual")
        self.assertIsNone(self.poll(ready=False))
        self.assertEqual(self.poll(), self.target)

    def test_wait_for_each_busy_condition(self):
        self.b.catalog.pending = {"token": "catalog"}
        self.assertIsNone(self.poll())
        self.b.catalog.pending = None
        self.b.inflight.add("test")
        self.assertIsNone(self.poll())
        self.b.inflight.clear()
        for state in ("active","paused"):
            self.b.pairs.append({"state":state, "work":{"target":"codex"}})
            self.assertIsNone(self.poll())
            self.assertEqual(self.b.web_update.status(), "waiting")
            self.b.pairs.pop()
        self.assertEqual(self.poll(), self.target)

    def test_missing_or_incomplete_copy(self):
        for name in ("worker.js","manifest.json"):
            f = self.installed / name
            data = f.read_bytes()
            f.unlink()
            self.assertIsNone(self.poll())
            f.write_bytes(b"partial")
            self.assertIsNone(self.poll())
            self.assertEqual(self.b.public()["web_update"], "files")
            f.write_bytes(data)
        self.assertEqual(self.poll(), self.target)

    def test_parallel_polls_only_one_grant(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            grants = list(pool.map(lambda _: self.poll(), range(24)))
        self.assertEqual(grants.count(self.target), 1)


if __name__ == "__main__":
    unittest.main()
