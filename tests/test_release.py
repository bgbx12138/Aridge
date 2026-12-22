"""Synthetic chats, temporary user profiles and an ephemeral loopback server only."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import access
import install
import test_console
import test_install
import test_review
from bridge import Bridge
from webrelay import EXTENSION


class ContinuationTests(test_review.ReviewTests):
    def complete_round(self, host="codex", route="Team"):
        self.prompt(host, "请三方讨论" if route == "Team" else "只问 Gemini App", "[[DUET "+route+"]]\nfirst")
        self.b.tick()
        if route == "Team":
            self.answer("DONE", "first opinion")
        job, = self.jobs()
        kw = dict(id=job["id"], token=job["token"], model="Example")
        self.web("claim", **kw)
        self.web("reply", reply=f"[[DONE {job['token']}]]\nreview", **kw)
        self.b.tick()
        self.answer("DONE", "synthesis")
        self.assertEqual(self.p["state"], "done")
        self.assertEqual(self.p["continuation"]["host"], host)
        report = self.b.change(dict(action="chat_status",source=host,source_id=self.p[host+"_id"]))
        self.assertEqual(report["continuation"],"team" if route=="Team" else "web")

    def test_same_conversation_new_draft_after_restart(self):
        self.complete_round()
        self.b = Bridge(self.c, self.root)
        self.p = self.b.pairs[0]
        self.prompt("codex","那就按这个方向继续推进，验证假设。","[[DUET Team]]\nfresh")
        self.b.tick()
        self.assertEqual(self.p["count"],1)
        self.assertEqual(len(self.c.sent),3)
        self.assertTrue(self.c.sent[-1][2].endswith("fresh"))
        self.assertEqual(self.p["work"]["question"], "fresh")
        self.b.tick()
        self.assertEqual(len(self.c.sent),3)

    def test_no_magic_phrase_and_narrower_draft(self):
        self.complete_round()
        self.prompt("codex","这个边界条件也值得让他们看一眼。","[[DUET Team]]\nthird")
        self.b.tick()
        self.assertEqual(self.p["work"]["question"],"third")
        self.assertEqual(self.p["count"],1)

    def test_desktop_draft_can_narrow_the_audience(self):
        self.complete_round()
        self.prompt("codex","继续。","[[DUET Gemini]]\nlocal")
        self.b.tick()
        self.assertNotIn("question",self.p["work"])
        self.assertEqual(len(self.c.sent),3)

    def test_readme_example_selects_three(self):
        self.prompt("codex","请让对方检查这个计算，再请 Gemini 网页端独立复核。","[[DUET Team]]\nfirst")
        self.b.tick()
        self.assertEqual(self.p["work"]["question"],"first")

    def test_reverse_host_web_only(self):
        self.complete_round("gemini", "App")
        self.prompt("gemini", "Go ahead", "[[DUET App]]\ncheck")
        self.b.tick()
        self.assertEqual(len(self.jobs()),1)
        self.assertEqual(len(self.c.sent),1)

    def test_continuation_never_spreads(self):
        self.complete_round()
        for host, msg, marker in [("gemini","继续","Team"),("codex","继续","App"),
                                   ("codex","继续",""),("codex","这句话是什么意思？","Team"),
                                   ("codex","继续，你自己处理","Team"),
                                   ("codex","只在本地继续","Team"),("codex","接着推进","Team")]:
            self.prompt(host,msg, "[[DUET "+marker+"]]\nwrong" if marker else "ordinary answer")
            self.b.tick()
            self.assertEqual(len(self.c.sent),2)
            self.assertFalse(self.jobs())

    def test_no_inheritance_on_rebind_and_back(self):
        self.complete_round()
        self.act("web_config", web="3"*16)
        self.act("web_config", web="1"*16)
        self.prompt("codex","继续","[[DUET Team]]\nwrong")
        self.b.tick()
        self.assertEqual(len(self.c.sent),2)
        self.assertFalse(self.jobs())

    def test_ordinary_prompt_does_not_grant_access_or_broaden_web(self):
        self.complete_round("codex", "App")
        for text in ("继续", "下一步", "请三方讨论但不要发网页"):
            self.prompt("codex", text, "[[DUET Team]]\nwrong")
            self.b.tick()
            self.assertEqual(len(self.c.sent),1)
            self.assertFalse(self.jobs())


class AuthTests(test_console.ConsoleTests):
    def test_roles_cannot_impersonate_each_other(self):
        for key in ("", "wrong", self.server.keys["web"], self.server.keys["desktop"]):
            for path in ("/api/state", "/api/options"):
                self.assertEqual(self.req("GET", path, **{"X-Aridge-Key":key})[0],403)
            self.actions.clear()
            self.assertNotEqual(self.req("POST","/api/action",'{"action":"stop_all"}',
                **{"X-Bridge":"1", "Origin":"http://"+test_console.AUTHORITY, "X-Aridge-Key":key})[0],200)
            self.assertFalse(self.actions)
        for key in ("", self.server.keys["panel"], self.server.keys["desktop"]):
            self.assertNotEqual(self.req("POST","/api/web",'{"op":"poll"}',
                **{"X-ThreadDuet":"1","Origin":EXTENSION,"X-Aridge-Key":key})[0],200)

    def test_ticket_single_use_and_expiry(self):
        import threading
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            self.server.bridge.file=folder/"state.json"
            self.server.bridge.lock=threading.RLock()
            def redeem(ticket):
                return self.req("POST","/api/unlock",json.dumps(dict(ticket=ticket)),
                       **{"Origin":"http://"+test_console.AUTHORITY,"X-Bridge":"1","X-Aridge-Key":""})
            value=access.issue_ticket(folder,install.write)
            self.assertEqual(redeem("bad")[0],400)
            self.assertEqual(json.loads(redeem(value)[1]),{"key":self.server.keys["panel"]})
            self.assertEqual(redeem(value)[0],400)
            with patch("access.time.time",return_value=5):
                expired=access.issue_ticket(folder,install.write)
            self.assertEqual(redeem(expired)[0],400)

    def test_old_poll_never_receives_jobs(self):
        import threading
        b=self.server.bridge
        b.lock=threading.RLock()
        b.web_update=SimpleNamespace(poll=lambda *args: {"reload":"0.8.0"})
        res=self.req("POST","/api/web",'{"op":"poll","version":"0.7.2","reloadReady":true}',
                     **{"X-ThreadDuet":"1","Origin":EXTENSION,"X-Aridge-Key":""})
        self.assertEqual(json.loads(res[1]),{"jobs":[],"reload":"0.8.0"})


class LifecycleTests(test_install.InstallTests):
    def test_idle_diagnostics_watch_binary_changes(self):
        import compat
        clients=SimpleNamespace(agent=self.agent, codex_command=lambda:self.exe,
                                env={},databases={"codex":self.db, "gemini":self.db})
        cache={}
        with patch("compat.missing_fields",return_value=[]):
            self.assertFalse(compat.check(clients,cache))
            self.assertFalse(compat.check(clients,cache))
            self.assertEqual(self.run_help.call_count,2)
            self.agent.write_bytes(b"updated")
            self.run_help.side_effect=lambda *a,**k: SimpleNamespace(returncode=1)
            self.assertEqual(list(compat.check(clients,cache)),["gemini"])
            self.assertEqual(self.run_help.call_count,3)

    def test_preserve_unmanaged_extension(self):
        folder=self.local/"ThreadDuet/Chrome"
        folder.mkdir(parents=True)
        (folder/"worker.js").write_bytes(b"foreign")
        before=self.snapshot()
        with self.assertRaisesRegex(ValueError, "Existing extension"):
            install.install([])
        self.assertEqual(self.snapshot(),before)

    def test_busy_upgrade_preserves_user(self):
        install.install([])
        for state in ("active","paused"):
            install.write(self.data/"state.json",dict(pairs=[dict(state=state)]))
            before=self.snapshot()
            for args in ([],["-Uninstall","-Purge"]):
                with self.assertRaisesRegex(ValueError,"Finish"):
                    install.install(args)
                self.assertEqual(before,self.snapshot())

    def test_credential_lifetime_and_uninstall(self):
        install.install([])
        first=access.keys(self.plugin/"access.json")
        install.install([])
        self.assertEqual(first,access.keys(self.plugin/"access.json"))
        chrome=self.local/"ThreadDuet/Chrome"
        self.assertIn(first["web"],(chrome/"access.js").read_text())
        self.assertNotIn(first["desktop"],(chrome/"access.js").read_text())
        install.write(self.data/"state.json",dict(pairs=[]))
        other=self.data/"mine.txt"
        other.write_bytes(b"other")
        install.install(["-Uninstall"])
        self.assertTrue((self.data/"state.json").exists())
        for path in (self.plugin, self.skill,chrome):
            self.assertFalse(path.exists(),path)
        self.assertEqual(json.loads(self.config.read_bytes()),self.original)
        install.install([])
        self.assertNotEqual(first,access.keys(self.plugin/"access.json"))
        self.skill.write_bytes(b"mine")
        (self.data/"body-0123456789ab.txt").write_bytes(b"synthetic")
        install.install(["-Uninstall","-Purge"])
        self.assertEqual(self.skill.read_bytes(),b"mine")
        self.assertEqual(list(self.data.iterdir()),[other])
        self.assertFalse(list((self.base/"projects").iterdir()))

    def test_diagnosis_checks_columns_without_rows(self):
        with self.assertRaisesRegex(ValueError,"test chat"):
            install.install(["-Diagnose"])
        ag=self.base.parent/"antigravity/conversation_summaries.db"
        ag.parent.mkdir(parents=True,exist_ok=True)
        for path,query in [(ag,"conversation_summaries(conversation_id,title,nesting_depth,parent_conversation_id,killed,last_modified_time,status,not_fully_idle)"),
                           (self.db,"threads(id,title,archived,source,model_provider,updated_at,rollout_path)")]:
            db=sqlite3.connect(path)
            db.execute("CREATE TABLE "+query)
            db.close()
        before=self.snapshot()
        install.install(["-Diagnose","-Lang","en"])
        self.assertEqual(before,self.snapshot())
        with self.assertRaisesRegex(ValueError,"Uninstall"):
            install.install(["-Purge"])


def load_tests(loader, standard, pattern):
    # Reuse fixtures without counting the base cases a second time.
    import unittest
    return unittest.TestSuite(cls(name) for cls in (ContinuationTests, AuthTests, LifecycleTests)
                              for name in cls.__dict__ if name.startswith("test_"))
