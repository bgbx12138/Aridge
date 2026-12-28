"""Exercise the bridge with synthetic local transcripts, without launching either app."""
import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

from bridge import Bridge, Gate


class FakeClients:
    def __init__(self, folder):
        self.ids = {host: [str(UUID(int=i + n)) for i in range(2)]
                    for host, n in (("codex", 1), ("gemini", 3))}
        self.files = {(host, cid): folder / (cid + ".jsonl")
                      for host, ids in self.ids.items() for cid in ids}
        for path in self.files.values():
            path.touch()
        self.sent = []
        self.busy = set()
        self.delivery_error = None

    def options(self):
        # Titles deliberately collide. Only IDs distinguish the two pairs.
        return {host: [{"id": cid, "title": "同名会话"} for cid in ids]
                for host, ids in self.ids.items()}

    def path(self, host, cid):
        return self.files[host, cid]

    def idle(self, cid):
        return cid not in self.busy

    def append(self, host, cid, obj):
        with self.path(host, cid).open("a", encoding="utf-8") as log:
            log.write(json.dumps(obj, ensure_ascii=False) + "\n")

    def deliver(self, host, cid, text, *, selected=None):
        self.selected = selected
        self.sent.append((host, cid, text))
        if self.delivery_error is not None:
            raise self.delivery_error
        if host == "codex":
            entry = {"type": "response_item", "payload": {"type": "message", "role": "user",
                     "content": [{"type": "input_text", "text": text}]}}
        else:
            entry = {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": text}
        self.append(host, cid, entry)

    def answer(self, index, action, body):
        host, cid, message = self.sent[index]
        token = message.splitlines()[0].rsplit(" · ", 1)[1].removesuffix("】")
        text = f"[[{action} {token}]]\n{body}"
        if host == "codex":
            entry = {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": text}}
        else:
            entry = {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                     "model": "gemini-test", "content": text}
        self.append(host, cid, entry)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.clients = FakeClients(self.folder)
        self.bridge = Bridge(self.clients, self.folder)

    def pair(self, c=0, g=0):
        self.bridge.change(dict(action="pair", name=f"组{c}", limit=4,
                                codex_id=self.clients.ids["codex"][c], gemini_id=self.clients.ids["gemini"][g]))
        return self.bridge.pairs[-1]

    def start(self, p, first="codex", limit=4):
        self.bridge.change(dict(action="start", id=p["id"], first=first, task=p["name"], limit=limit))

    def act(self, p, action):
        self.bridge.change(dict(action=action, id=p["id"]))

    def test_simultaneous_pairs_route_both_directions_by_id(self):
        a, b = self.pair(), self.pair(1, 1)
        self.start(a)
        self.start(b, "gemini")
        self.bridge.tick()
        self.assertNotIn("work", self.bridge.public()["pairs"][0])
        self.clients.answer(1, "SEND", "乙回复")
        self.clients.answer(0, "SEND", "甲回复")
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual([(host, cid, msg.splitlines()[-1]) for host, cid, msg in self.clients.sent], [
            ("codex", a["codex_id"], a["name"]), ("gemini", b["gemini_id"], b["name"]),
            ("gemini", a["gemini_id"], "甲回复"), ("codex", b["codex_id"], "乙回复")])
        self.clients.answer(2, "DONE", "甲结束")
        self.bridge.tick()
        self.assertEqual((a["state"], b["state"]), ("done", "active"))
        self.act(a, "remove")
        self.assertEqual({e["pair_id"] for e in self.bridge.public()["events"]}, {b["id"]})

    def test_selector_survives_restart_and_is_scoped_by_id(self):
        a, b = self.pair(), self.pair(1, 1)
        self.bridge.observe_model(a["gemini_id"], "Gemini Helium Medium")
        self.bridge.observe_model(b["gemini_id"], "Gemini Helium High")
        self.bridge.observe_model("unpaired", "Gemini Neon Medium")
        self.bridge = Bridge(self.clients, self.folder)
        for pair, tier in ((a, "medium"), (b, "high")):
            self.start(pair, "gemini")
            self.bridge.tick()
            self.assertEqual(self.clients.selected, "gemini-helium-" + tier)
            self.act(pair, "stop")

    def test_new_selection_replaces_only_this_chats_model_before_delivery(self):
        a, b = self.pair(), self.pair(1, 1)
        cid = a["gemini_id"]
        self.bridge.observe_model(cid, "Gemini Neon Extra High")
        self.bridge.observe_model(b["gemini_id"], "Gemini Helium High")
        self.clients.append("gemini", cid, {"type": "USER_INPUT", "source": "USER_EXPLICIT",
                                            "content": "continue"})
        self.clients.busy.add(cid)
        self.start(a, "gemini")
        self.bridge.tick()
        self.assertFalse(self.clients.sent)
        self.bridge.observe_model(cid, "Gemini Neon Medium")
        self.clients.busy.clear()
        self.bridge.tick()
        self.assertEqual(self.clients.selected, "gemini-4-neon-medium")
        self.assertEqual(self.bridge.model_preview(b), "gemini-helium-high")
        self.act(a, "stop")
        self.bridge.observe_model(cid, "Gemini Helium Low")
        self.bridge = Bridge(self.clients, self.folder)
        self.start(a, "gemini")
        self.bridge.tick()
        self.assertEqual(self.clients.selected, "gemini-helium-low")

    def test_unknown_selector_blocks_previous_tier(self):
        p = self.pair()
        self.bridge.observe_model(p["gemini_id"], "Gemini Helium Medium")
        self.bridge.observe_model(p["gemini_id"], "Unknown High")
        self.start(p, "gemini")
        self.bridge.tick()
        self.assertEqual(p["state"], "error")
        self.assertFalse(self.clients.sent)

    def test_unknown_selector_can_be_learned_after_restart_from_same_chat(self):
        a, b = self.pair(), self.pair(1, 1)
        for pair in (a, b):
            self.bridge.observe_model(pair["gemini_id"], "Gemini Sample Extra High")
        self.assertIsNone(self.bridge.public()["pairs"][0]["gemini_model"])
        self.clients.append("gemini", a["gemini_id"], dict(
            type="PLANNER_RESPONSE", status="DONE", source="MODEL", model="gemini-7-sample-medium"))
        self.bridge = Bridge(self.clients, self.folder)
        first, second = self.bridge.public()["pairs"]
        self.assertEqual(first["gemini_model"], "gemini-7-sample-xhigh")
        self.assertIsNone(second["gemini_model"])

    def test_progress_on_numbered_turn_refreshes_inactivity_clock(self):
        p = self.pair()
        self.start(p, "codex")
        self.bridge.tick()
        self.bridge.tick()
        for _ in range(3):
            p["work"]["since"] -= 1650
            self.clients.append("codex", p["codex_id"], {"type":"event_msg","payload":{"type":"token_count"}})
            self.bridge.tick()
            self.assertEqual(p["state"], "active")
        self.clients.answer(0, "DONE", "完成")
        self.bridge.tick()
        self.assertEqual((p["state"],len(self.clients.sent)), ("done",1))

    def test_retire_legacy_pin(self):
        a = self.pair()
        self.bridge.pairs[0]["neon_medium"] = True
        self.bridge.save()
        reloaded = Bridge(self.clients, self.folder)
        self.assertNotIn("neon_medium", reloaded.pairs[0])
        self.assertEqual(a["id"], reloaded.pairs[0]["id"])

    def test_reject_duplicate_endpoint_until_unpaired(self):
        p = self.pair()
        for c, g in ((0, 0), (0, 1), (1, 0)):
            with self.subTest(c=c, g=g), self.assertRaises(Gate):
                self.pair(c, g)
        self.assertEqual(self.bridge.pairs, [p])
        self.act(p, "remove")
        self.assertEqual(self.pair(1, 0)["gemini_id"], p["gemini_id"])

    def test_pause_resume_and_stop_with_inflight_reply(self):
        p = self.pair()
        self.start(p)
        self.bridge.tick()
        self.act(p, "pause")
        self.clients.answer(0, "SEND", "稍后投递")
        self.bridge.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("paused", 1))
        self.act(p, "resume")
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual(len(self.clients.sent), 2)
        self.act(p, "stop")
        self.clients.answer(1, "SEND", "迟到回复")
        self.bridge.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("done", 2))
        self.assertNotIn("work", p)
        with self.assertRaises(Gate):
            self.act(p, "resume")

    def test_stop_all_cancels_active_and_paused_pairs(self):
        a, b = self.pair(), self.pair(1, 1)
        for p in (a, b):
            self.start(p)
        self.act(b, "pause")
        self.bridge.change({"action": "stop_all"})
        self.bridge.tick()
        self.assertEqual((a["state"], b["state"]), ("done", "done"))
        self.assertFalse(self.clients.sent)

    def test_limit_includes_first_delivery_even_if_last_reply_requests_send(self):
        p = self.pair()
        for value in (1, 41, True, 4.5):
            with self.subTest(value=value), self.assertRaises(Gate):
                self.start(p, limit=value)
        self.start(p, limit=2)
        self.bridge.tick()
        self.clients.answer(0, "SEND", "第二条")
        self.bridge.tick()
        self.bridge.tick()
        self.assertNotIn("[[SEND ", self.clients.sent[-1][2])
        self.clients.answer(1, "SEND", "不能送第三条")
        self.bridge.tick()
        self.bridge.tick()
        self.assertEqual((p["state"], p["count"], len(self.clients.sent)), ("done", 2, 2))

    def test_restart_recovers_only_the_acknowledged_reply_cursor(self):
        p = self.pair()
        self.start(p, "codex")
        self.bridge.tick()
        self.bridge.tick()
        self.assertTrue(p["work"]["seen"])
        self.clients.answer(0, "DONE", "已核实")
        restored = Bridge(self.clients, self.folder)
        restored.tick()
        self.assertEqual(restored.pairs[0]["state"], "done")
        self.assertEqual(len(self.clients.sent), 1)

    def test_restart_never_replays_active_or_paused_work(self):
        a, b = self.pair(), self.pair(1, 1)
        self.start(a)
        self.start(b)
        self.bridge.tick()
        self.act(b, "pause")
        self.clients.answer(0, "SEND", "重启时到达")
        restored = Bridge(self.clients, self.folder)
        restored.tick()
        for p in restored.pairs:
            self.assertEqual(p["state"], "error")
            self.assertNotIn("work", p)
        self.assertEqual(len(self.clients.sent), 2)

    def test_crash_during_delivery_does_not_replay_saved_intent(self):
        p = self.pair()
        self.start(p)
        self.clients.delivery_error = SystemExit("simulated crash")
        with self.assertRaises(SystemExit):
            self.bridge.tick()
        restored = Bridge(self.clients, self.folder)
        restored.tick()
        self.assertEqual(restored.pairs[0]["state"], "error")
        self.assertEqual(len(self.clients.sent), 1)

    def test_failed_delivery_stops_without_retry_or_leaking_exception_text(self):
        p = self.pair()
        self.start(p)
        self.clients.delivery_error = OSError("synthetic-sensitive-diagnostic")
        self.bridge.tick()
        self.clients.delivery_error = None
        self.bridge.tick()
        self.assertEqual((p["state"], p["count"], len(self.clients.sent)), ("error", 0, 1))
        self.assertNotIn("synthetic-sensitive-diagnostic", str(self.bridge.public()))
        with self.assertRaises(Gate):
            self.start(p)

    def test_expired_legacy_verification_removed_on_restart_without_losing_pair(self):
        p = self.pair()
        self.bridge.state["verification"] = {"at":0,"host":"old","settings":[0],"weekly":0,"hours":0}
        self.bridge.log(p, "system", "保留的记录", "已结束")
        self.bridge.save()
        self.bridge = Bridge(self.clients, self.folder)
        self.assertNotIn("verification", json.loads(self.bridge.file.read_bytes()))
        self.assertEqual(self.bridge.public()["events"][0]["text"], "保留的记录")
        self.start(p, "gemini")
        self.bridge.tick()
        self.assertEqual(self.clients.sent[0][:2], ("gemini", p["gemini_id"]))

    def test_no_account_data_needed_for_pause_resume_and_reply(self):
        p = self.pair()
        self.start(p)
        self.act(p, "pause")
        self.act(p, "resume")
        self.bridge.tick()
        self.clients.append("codex", p["codex_id"], {"type":"event_msg","payload":{"type":"token_count",
            "rate_limits":{"limit_id":"codex","primary":{"window_minutes":300,"used_percent":100}}}})
        self.clients.answer(0, "SEND", "第二条")
        self.bridge.tick()
        self.bridge.tick()
        self.assertIn("0%", self.bridge.public()["hosts"]["codex"]["quota"])
        self.assertEqual(self.clients.sent[1][0], "gemini")

    def test_legacy_verification_cannot_be_resubmitted(self):
        with self.assertRaises(Gate):
            self.bridge.change(dict(action="verify", confirmed=True))
        self.assertNotIn("verification", self.bridge.state)

    def test_delayed_receipt_is_not_a_wakeup_failure(self):
        p = self.pair()
        self.start(p, "codex")
        self.bridge.tick()
        key = ("codex", p["codex_id"])
        queued = self.clients.path(*key).read_bytes()
        self.clients.path(*key).write_bytes(b"")
        self.clients.append(*key, {"type":"event_msg", "payload":{"type":"task_started"}})
        p["work"]["since"] -= 88
        self.bridge.tick()
        self.assertIn("等待原对话收件回执", p["detail"])
        self.assertFalse(p["work"]["seen"])
        with self.clients.path(*key).open("ab") as f:
            f.write(queued)
        self.bridge.tick()
        self.assertTrue(p["work"]["seen"])
        self.assertEqual(len(self.clients.sent), 1)

    def test_busy_after_reservation_waits_only_for_bound_gemini(self):
        a,b = self.pair(),self.pair(1,1)
        self.start(a,"gemini")
        args = self.bridge.step(a)
        self.clients.busy.add(a["gemini_id"])
        self.bridge.deliver_one(a,*args)
        self.assertFalse(self.clients.sent)
        self.assertNotIn("token",a["work"])
        self.start(b,"gemini")
        self.bridge.tick()
        self.assertEqual([m[1] for m in self.clients.sent],[b["gemini_id"]])
        self.clients.busy.clear()
        self.bridge.tick()
        self.assertEqual([m[1] for m in self.clients.sent],[b["gemini_id"],a["gemini_id"]])

    def test_busy_wait_and_timeout_do_not_duplicate_delivery(self):
        p = self.pair()
        self.start(p, "gemini")
        self.clients.busy.add(p["gemini_id"])
        self.bridge.tick()
        self.assertFalse(self.clients.sent)
        self.clients.busy.clear()
        self.bridge.tick()
        self.bridge.tick()
        p["work"]["since"] -= 1801
        self.bridge.tick()
        self.assertEqual((p["state"], len(self.clients.sent)), ("error", 1))


if __name__ == "__main__":
    unittest.main()
