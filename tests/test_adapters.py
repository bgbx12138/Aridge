"""Local fixtures only. No app, account, or user transcript is needed."""
import json
import os
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

from adapters import Gate, quota_text, Clients, envelope, parse_answer, read_new, selector_model


TOKEN = "0123456789abcdef"
SEND = f"[[SEND {TOKEN}]]"
DONE = f"[[DONE {TOKEN}]]"


def prompt(target, text):
    if target == "gemini":
        return {"type": "USER_INPUT", "source": "USER_EXPLICIT", "content": text}
    return {"type": "response_item", "payload": {
        "type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}}


def reply(target, text):
    if target == "gemini":
        return {"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE",
                "model": "gemini-test", "content": text}
    return {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": text}}


def record(event):
    return (json.dumps(event, ensure_ascii=False) + "\r\n").encode("utf-8")


class ProtocolTests(unittest.TestCase):
    def test_source_target_and_last_turn(self):
        for target, source, label in (("codex", "gemini", "Gemini → Codex"),
                                      ("gemini", "codex", "Codex → Gemini"),
                                      ("codex", "user", "用户 → Codex")):
            with self.subTest(target=target, source=source):
                msg = envelope(target, source, TOKEN, "  示例\n第二行  ")
                self.assertEqual(msg.splitlines()[0], f"【双向桥 · 来自 {label} · {TOKEN}】")
                self.assertTrue(msg.endswith("\n示例\n第二行"))
                self.assertIn(SEND, msg)
                last = envelope(target, source, TOKEN, "收尾", last=True)
                self.assertIn(DONE, last)
                self.assertNotIn(SEND, last)

    def test_parse_control_line(self):
        self.assertEqual(parse_answer(SEND + "\r\n 答复\n二 ", TOKEN), ("send", "答复\n二"))
        self.assertEqual(parse_answer(DONE + "\n已完成", TOKEN), ("done", "已完成"))
        self.assertEqual(parse_answer(DONE, TOKEN)[0], "done")
        for text in ("普通回复", "[[SEND stale]]\n答案", "[[DONE stale]]",
                     "示例\n" + SEND + "\n示例", SEND + " 额外文字\n示例", "~~~\n" + SEND + "\n~~~"):
            with self.subTest(text=text):
                self.assertIsNone(parse_answer(text, TOKEN))

    def test_body_validity_and_long_unicode(self):
        body = "测🌊" * 50000
        self.assertTrue(envelope("codex", "gemini", TOKEN, body).endswith(body))
        self.assertEqual(parse_answer(SEND + "\n" + body, TOKEN), ("send", body))
        for text in ("", " \r\n", "\0text"):
            with self.subTest(length=len(text)):
                with self.assertRaises(Gate):
                    envelope("gemini", "codex", TOKEN, text)
                with self.assertRaises(Gate):
                    parse_answer(SEND + "\n" + text, TOKEN)
        self.assertEqual(parse_answer(DONE + "\n" + body, TOKEN), ("done", body))

    def test_learn_model_stem_and_tier_without_guessing_between_versions(self):
        self.assertEqual(selector_model("Gemini Helium Extra High", ()), "gemini-helium-xhigh")
        models = {"gemini-7-sample-medium"}
        self.assertEqual(selector_model("Gemini Sample High", models), "gemini-7-sample-high")
        models.add("gemini-8-sample-low")
        self.assertIsNone(selector_model("Gemini Sample High", models))
        self.assertIsNone(selector_model("Gemini Unknown High", models))


@unittest.skipUnless(os.name == "nt", "Windows accessibility helper")
class ModelReaderTests(unittest.TestCase):
    def test_localized_model_buttons_through_reader_and_selector(self):
        framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319"
        source = Path(__file__).resolve().parents[1] / "ModelReader.cs"
        cases = [
            ("选择模型，当前：Gemini Neon 极高", "gemini-4-neon-xhigh"),
            ("选择模型，当前：Gemini Neon 极高. 适用于 /btw 和此轮次之后发送的消息", "gemini-4-neon-xhigh"),
            ("选择模型，当前：Gemini Neon 中。 适用于 /btw 和此轮次之后发送的消息", "gemini-4-neon-medium"),
            ("选择模型，当前：Gemini Neon 高. 适用于此轮次之后发送的消息", "gemini-4-neon-high"),
            ("选择模型，当前：Gemini Neon 中", "gemini-4-neon-medium"),
            ("选择模型，当前：Gemini Helium 高。适用于所有对话", "gemini-helium-high"),
            ("选择模型, 当前: Gemini Carbon 低", "gemini-4-carbon-low"),
            ("选择模型，当前：Gemini Hydrogen 中等", "gemini-4-hydrogen-tiered-medium"),
            ("Select model, current: Gemini Helium Extra High. Applies to this chat", "gemini-helium-xhigh"),
            ("选择模型，当前：Gemini Neon High", "gemini-4-neon-high"),
            ("选择模型，当前：Gemini Neon 未知", "?"),
            ("Gemini Neon 极高", None),
            ("切换模型设置", None),
        ]
        with tempfile.TemporaryDirectory() as folder:
            probe = Path(folder) / "Probe.cs"
            probe.write_text('''using System;
class Probe {
    static void Main() {
        Console.InputEncoding = new System.Text.UTF8Encoding(false);
        string line;
        while ((line = Console.ReadLine()) != null)
            Console.WriteLine(ModelReader.ModelLabel(line) ?? "<ignore>");
    }
}''', encoding="utf8")
            exe = probe.with_suffix(".exe")
            refs = ["/r:" + str(framework / "WPF" / (name + ".dll"))
                    for name in ("UIAutomationClient", "UIAutomationTypes", "WindowsBase")]
            subprocess.run([str(framework / "csc.exe"), "/nologo", "/codepage:65001",
                            "/main:Probe", "/out:" + str(exe), *refs, str(source), str(probe)],
                           check=True, timeout=30)
            output = subprocess.check_output([str(exe)], timeout=10,
                input="\n".join(name for name, _ in cases).encode()).decode("ascii").splitlines()
        self.assertEqual(len(output), len(cases))
        for (name, expected), label in zip(cases, output):
            with self.subTest(button=name):
                if expected in (None, "?"):
                    self.assertEqual(label, expected or "<ignore>")
                else:
                    self.assertEqual(selector_model(label, ()), expected)


class TranscriptTests(unittest.TestCase):
    def test_shortened_response_uses_full_matching_step_and_checks_model(self):
        full = reply("gemini", SEND + "\n" + "甲"*4927)
        full.update(step_index=73, created_at="2026-12-20T04:38:11Z")
        compact = dict(full, content=SEND + "\n甲<truncated 14775 bytes>甲", truncated_fields=["content"])
        self.path.write_bytes(record(compact))
        path = self.path.with_name("transcript_full.jsonl")
        for item in (dict(full, step_index=74), dict(full, model="gemini-other"), dict(full, content="wrong")):
            path.write_bytes(record(item))
            with self.assertRaises(Gate):
                read_new(self.path, 0, "gemini", TOKEN, True)
        path.write_bytes(record(full))
        self.assertEqual(read_new(self.path, 0, "gemini", TOKEN, True)[2], ("send", "甲"*4927))
        with self.assertRaisesRegex(Gate, "实际档位"):
            read_new(self.path, 0, "gemini", TOKEN, True, expected_model="gemini-other")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Match Clients.path even when Windows TEMP uses a short name or junction.
        self.path = Path(tmp.name).resolve(strict=True) / "events.jsonl"

    def write(self, *events):
        return self.path.write_bytes(b"".join(map(record, events)))

    def test_only_new_matched_turn_returned_once(self):
        for target in ("codex", "gemini"):
            with self.subTest(target=target):
                start = prompt(target, envelope(target, "user", TOKEN, "开始"))
                history = record(start) + record(reply(target, SEND + "\n历史回复"))
                stale = record(reply(target, DONE + "\n无关任务结束"))
                end = self.path.write_bytes(history + stale + record(start)
                                            + record(reply(target, SEND + "\n本轮回复")))
                self.assertEqual(read_new(self.path, len(history), target, TOKEN, False),
                                 (end, True, ("send", "本轮回复")))
                self.assertEqual(read_new(self.path, end, target, TOKEN, False), (end, False, None))

    def test_foreign_token_does_not_begin_turn(self):
        for target in ("codex", "gemini"):
            with self.subTest(target=target):
                end = self.write(prompt(target, envelope(target, "user", "stale", "旧任务")),
                                 reply(target, SEND + "\n错误轮次"))
                self.assertEqual(read_new(self.path, 0, target, TOKEN, False), (end, False, None))

    def test_foreign_direction_and_quoted_envelopes_do_not_begin_turn(self):
        for target, source in (("gemini", "codex"), ("codex", "gemini")):
            expected = envelope(target, source, TOKEN, "测试请求")
            for body in (envelope(source, target, TOKEN, "发送方向颠倒"),
                         "帮我检查这个例子\n" + expected, "> " + expected,
                         expected.replace("】", "】后缀", 1)):
                with self.subTest(target=target, first_line=body.splitlines()[0]):
                    self.write(prompt(target, body), reply(target, SEND + "\n误发"))
                    self.assertEqual(read_new(self.path, 0, target, TOKEN, False)[1:], (False, None))

    def test_gemini_wrapped_request(self):
        body = envelope("gemini", "codex", TOKEN, "新请求")
        end = self.write(prompt("gemini", "<USER_REQUEST>\n" + body + "\n</USER_REQUEST>"),
                         reply("gemini", SEND + "\n收到"))
        self.assertEqual(read_new(self.path, 0, "gemini", TOKEN, False), (end, True, ("send", "收到")))

    def test_wrong_reply_token_does_not_send(self):
        stale = "[[SEND stale]]\n忽略"
        self.write(reply("codex", stale))
        with self.assertRaises(Gate):
            read_new(self.path, 0, "codex", TOKEN, True)
        # A PLANNER_RESPONSE can be an intermediate step in Gemini.
        end = self.write(reply("gemini", stale))
        self.assertEqual(read_new(self.path, 0, "gemini", TOKEN, True), (end, True, None))

    def test_interjections_never_select_a_reply_or_replace_the_token(self):
        for target in ("codex", "gemini"):
            with self.subTest(target=target):
                first = self.write(prompt(target, envelope(target, "user", TOKEN, "开始")),
                                   prompt(target, "我补充一句，请考虑另一种办法"),
                                   prompt(target, SEND + "\n用户引用的标记不能当作模型答复"),
                                   reply(target, "本地讨论内容"))
                self.assertEqual(read_new(self.path, 0, target, TOKEN, False), (first, True, None))
                with self.path.open("ab") as log:
                    log.write(record(prompt(target, "还有一个补充条件")))
                    log.write(record(reply(target, SEND + "\n模型整理后的意见")))
                    end = log.tell()
                expected = (end, True, ("send", "模型整理后的意见"))
                self.assertEqual(read_new(self.path, first, target, TOKEN, True), expected)
                self.assertEqual(read_new(self.path, 0, target, TOKEN, False), expected)

    def test_non_gemini_model_stops_round(self):
        for model in ("other-model", None):
            with self.subTest(model=model):
                self.write(dict(reply("gemini", SEND + "\n错误模型"), model=model))
                with self.assertRaises(Gate):
                    read_new(self.path, 0, "gemini", TOKEN, True)

    def test_ignore_tools_and_unfinished_messages(self):
        text = SEND + "\n中间数据"
        draft = reply("gemini", text)
        streams = {
            "codex": [
                {"type": "response_item", "payload": {"type": "function_call_output", "output": text}},
                {"type": "event_msg", "payload": {"type": "agent_message", "message": text}}],
            "gemini": [
                dict(draft, source="TOOL"), dict(draft, type="TOOL_RESULT"),
                dict(draft, status="IN_PROGRESS"), dict(draft, content="普通进度")],
        }
        for target, events in streams.items():
            with self.subTest(target=target):
                end = self.write(*events, reply(target, DONE + "\n收尾"))
                self.assertEqual(read_new(self.path, 0, target, TOKEN, True),
                                 (end, True, ("done", "收尾")))

    def test_split_utf8_record_and_truncation(self):
        for target in ("codex", "gemini"):
            with self.subTest(target=target):
                start = record(prompt(target, envelope(target, "user", TOKEN, "测试")))
                finish = record(reply(target, SEND + "\n收到"))
                cut = finish.index("收".encode("utf-8")) + 1
                self.path.write_bytes(start + finish[:cut])
                offset, seen, result = read_new(self.path, 0, target, TOKEN, False)
                self.assertEqual((offset, seen, result), (len(start), True, None))
                with self.path.open("ab") as stream:
                    stream.write(finish[cut:])
                self.assertEqual(read_new(self.path, offset, target, TOKEN, seen),
                                 (len(start + finish), True, ("send", "收到")))
                self.path.write_bytes(b"")
                with self.assertRaises(Gate):
                    read_new(self.path, offset, target, TOKEN, seen)


class CodexRolloutTests(unittest.TestCase):
    cid = "11111111-1111-4111-a111-111111111111"
    other = "22222222-2222-4222-b222-222222222222"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.clients = Clients(dict(home=self.home, exe="codex.exe", agent="language_server.exe"))
        self.folder = self.home / "sessions/2026/12/13"
        self.folder.mkdir(parents=True)

    def rollout(self, ids, metadata_id, folder=None):
        path = (folder or self.folder) / f"rollout-2026-12-13T14-07-07-{ids}.jsonl"
        path.write_bytes(record(dict(type="session_meta", payload=dict(id=metadata_id))))
        return path

    def resolve(self, path):
        with patch.object(self.clients, "query", return_value=[(str(path),)]):
            return self.clients.path("codex", self.cid)

    def test_standard_and_suffixed_rollouts_for_same_thread(self):
        for ids in (self.cid, f"{self.cid}_{self.other}"):
            with self.subTest(ids=ids):
                path = self.rollout(ids, self.cid)
                self.assertEqual(self.resolve(path), path.resolve())

    def test_only_the_primary_uuid_can_identify_the_thread(self):
        for ids in (f"{self.other}_{self.cid}", f"{self.cid}_invalid"):
            with self.subTest(ids=ids), self.assertRaises(Gate):
                self.resolve(self.rollout(ids, self.cid))

    def test_both_rollout_formats_require_matching_session_header(self):
        for ids in (self.cid, f"{self.cid}_{self.other}"):
            path = self.rollout(ids, self.other)
            with self.subTest(ids=ids, header="conflicting ID"), self.assertRaises(Gate):
                self.resolve(path)
            for header in (b"", b"{", record(dict(type="event_msg", payload=dict(id=self.cid)))):
                with self.subTest(ids=ids, header=header), self.assertRaises(Gate):
                    path.write_bytes(header)
                    self.resolve(path)

    def test_rollout_outside_sessions_rejected_even_with_matching_id(self):
        for ids in (self.cid, f"{self.cid}_{self.other}"):
            with self.subTest(ids=ids), self.assertRaises(Gate):
                self.resolve(self.rollout(ids, self.cid, self.home))

    @unittest.skipUnless(os.name == "nt", "Windows extended-length paths")
    def test_extended_windows_paths_respect_the_same_sessions_boundary(self):
        for ids in (self.cid, f"{self.cid}_{self.other}"):
            with self.subTest(ids=ids):
                path = self.rollout(ids, self.cid)
                indexed = "\\\\?\\" + str(path.resolve())
                self.assertTrue(self.resolve(indexed).samefile(path))
            with self.subTest(ids=ids, outside=True), self.assertRaises(Gate):
                outside = self.rollout(ids, self.cid, self.home)
                self.resolve("\\\\?\\" + str(outside.resolve()))


class UsageTests(unittest.TestCase):
    @patch("adapters.subprocess.run")
    def test_codex_upgrade_revalidates_unique_replacement(self, run):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
            root = Path(tmp) / "OpenAI/Codex/bin"
            old = root / "old/codex.exe"
            c = Clients(dict(home=tmp, exe=str(old), agent="language_server.exe"))
            with self.assertRaises(Gate):
                c.codex_command()
            for name in ("first", "second"):
                path = root / name / "codex.exe"
                path.parent.mkdir(parents=True)
                path.touch()
            with self.assertRaises(Gate):
                c.codex_command()
            run.assert_not_called()
            path.unlink()
            run.return_value.returncode = 0
            run.return_value.stdout = b"--message --thread"
            run.return_value.stderr = b""
            self.assertEqual(c.codex_command(), str(root / "first/codex.exe"))
            self.assertEqual(run.call_args.args[0][1:], ["queue", "--help"])

    def sample(self, rates):
        return dict(type="event_msg", payload=dict(type="token_count", rate_limits=rates))

    def test_quota_is_display_only(self):
        rates = dict(limit_id="codex", credits={"balance":"4.00"},
                     primary=dict(used_percent=100, window_minutes=300),
                     secondary=dict(used_percent=12.5, window_minutes=10080))
        self.assertEqual(quota_text(self.sample(rates)), "5 小时剩 0% · 本周剩 87.5%")

    def test_unknown_or_malformed_data_returns_no_display(self):
        for value in [None, {}, "na", {"limit_id":"other"}, {"limit_id":"codex", "primary":[]},
                      {"limit_id":"codex", "primary":{"used_percent": True, "window_minutes":300}},
                      {"limit_id":"codex", "primary":{"used_percent": 0, "window_minutes":[]}}]:
            self.assertEqual(quota_text(self.sample(value)), "")
        self.assertEqual(quota_text(prompt("codex", "token_count")), "")

    @patch("adapters.subprocess.Popen")
    def test_only_desktop_delivery_commands_are_called(self, run):
        cid = "11111111-1111-4111-a111-111111111111"
        clients = Clients(dict(home=".",exe="codex.exe",agent="language_server.exe"))
        run.return_value.returncode = 0
        run.return_value.communicate.return_value = ("Queued message example for thread " + cid, "")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        transcript = Path(temp.name) / "log"
        transcript.touch()
        clients.path = lambda host, target: transcript
        clients.deliver("codex", cid, "test")
        run.return_value.communicate.return_value = ('{"response":{}}', "")
        with self.assertRaises(Gate):
            clients.deliver("gemini", cid, "test")
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            ["codex.exe", "queue", "--thread", cid, "--message", "test"]])
        def turn(user, model):
            rows = [{"type":"USER_INPUT","source":"USER_EXPLICIT","content":"<USER_REQUEST>\n"+user},
                    {"type":"PLANNER_RESPONSE","source":"MODEL","status":"DONE","model":model}]
            with transcript.open("a",encoding="utf8") as f:
                for row in rows:
                    print(json.dumps(row),file=f)
        turn("OK", "gemini-helium-medium")
        turn("【双向桥 · 来自 Codex】", "gemini-other-high")
        clients.deliver("gemini", cid, "test")
        self.assertEqual(run.call_args.args[0][-3:], ["--model=gemini-helium-medium", cid, "test"])
        turn("OK", "gemini-helium-high")
        clients.deliver("gemini", cid, "test")
        self.assertEqual(run.call_args.args[0][-3], "--model=gemini-helium-high")
        # A new selection takes precedence even before another manual turn.
        for tier in ("xhigh", "medium"):
            clients.deliver("gemini", cid, "test", selected="gemini-4-neon-" + tier)
            self.assertEqual(run.call_args.args[0][-3:], ["--model=gemini-4-neon-" + tier, cid, "test"])
        turn("OK", "gemini-invalid --flag")
        with self.assertRaises(Gate):
            clients.deliver("gemini", cid, "test")


if __name__ == "__main__":
    unittest.main()
