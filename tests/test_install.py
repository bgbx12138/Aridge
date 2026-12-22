"""Temporary homes, synthetic settings and command help only. No desktop clients."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install


class InstallTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name) / "测试 目录"
        self.home = root / "user"
        self.source = root / "package"
        self.base = self.home / ".gemini/config"
        self.plugin = self.base / "plugins/duet-bridge"
        self.data = root / "data"
        self.skill = self.home / ".agents/skills/threadduet/SKILL.md"
        self.config = self.base / "config.json"
        self.original = {"plugins":{"existing":{"enabled":True}}, "sidecars":{"existing/task":{"enabled":True}},
                         "userSettings":{"unrelated":"保留"}}
        self.local = root / "Local"
        self.agent = self.local / "Programs/antigravity/resources/bin/language_server.exe"
        self.exe = self.local / "OpenAI/Codex/bin/test/codex.exe"
        self.db = self.home / ".codex/state_5.sqlite"
        for path in (self.config, self.agent, self.exe, self.db):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.config.write_text(json.dumps(self.original), encoding="utf8")
        for name in (*install.FILES, install.SKILL_FILE):
            path = self.source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((install.SOURCE / name).read_bytes())

        for p in (patch.multiple(install, BASE=self.base, PLUGIN=self.plugin, DATA=self.data,
                                 SKILL=self.skill, SOURCE=self.source),
                  patch.object(Path, "home", return_value=self.home),
                  patch.dict(os.environ, dict(LOCALAPPDATA=str(self.local), PATH=""), clear=True),
                  patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        mock = patch.object(install.subprocess, "run", side_effect=self.fake_help)
        self.run_help = mock.start()
        self.addCleanup(mock.stop)

    @staticmethod
    def fake_help(args, **kwargs):
        command = tuple(args[1:])
        output = {("queue", "--help"): "--thread --message",
                  ("agentapi", "send-message", "--help"): "--as-user"}[command]
        return subprocess.CompletedProcess(args, 0, "", output)

    def snapshot(self):
        return {p:(p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.home.parent.rglob("*")}

    def test_read_only_check_and_reject_missing_commands(self):
        before = self.snapshot()
        install.install(["--check"])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual([call.args[0] for call in self.run_help.call_args_list], [
            [str(self.exe), "queue", "--help"],
            [str(self.agent), "agentapi", "send-message", "--help"],
        ])
        self.run_help.side_effect = lambda *a, **k: subprocess.CompletedProcess(a, 0, "", "")
        with self.assertRaisesRegex(ValueError, "queue"):
            install.install([])
        self.assertEqual(self.snapshot(), before)
        self.run_help.side_effect = [subprocess.CompletedProcess([], 0, "--thread --message", ""),
                                     subprocess.CompletedProcess([], 0, "", "")]
        with self.assertRaisesRegex(ValueError, "agentapi"):
            install.install(["--check"])
        self.assertEqual(self.snapshot(), before)
        self.run_help.side_effect = subprocess.TimeoutExpired("probe", 15)
        with self.assertRaisesRegex(ValueError, "无法检查"):
            install.install(["--check"])
        self.assertEqual(self.snapshot(), before)

    def test_ambiguous_paths_and_overrides(self):
        other = self.home.parent / "other"
        other.mkdir()
        (other / "state_5.sqlite").touch()
        os.environ["CODEX_HOME"] = str(other)
        with self.assertRaisesRegex(ValueError, "CodexHome"):
            install.install(["--check"])
        other_exe = self.exe.parent.parent / "v2/codex.exe"
        other_exe.parent.mkdir()
        other_exe.touch()
        args = ["-CodexHome", str(other)]
        with self.assertRaisesRegex(ValueError, "CodexExe"):
            install.install(args)
        os.environ["PATH"] = str(self.exe.parent)
        install.install(args + ["-Check"])
        self.assertEqual(self.run_help.call_args_list[0].args[0][0], str(self.exe))
        moved = other / "language_server.exe"
        self.agent.rename(moved)
        install.install(args + ["-CodexExe", str(other_exe), "-AgentExe", str(moved)])
        self.assertEqual(json.loads((self.plugin / "local.json").read_bytes()),
                         dict(home=str(other.resolve()), exe=str(other_exe), agent=str(moved)))

    def test_stale_home_never_silently_switches_to_another_account(self):
        os.environ["CODEX_HOME"] = str(self.home / "missing")
        with self.assertRaisesRegex(ValueError, "CodexHome"):
            install.install(["--check"])
        self.run_help.assert_not_called()
        install.install(["--check", "-CodexHome", str(self.db.parent)])

    def test_preserve_other_plugins_reuse_project_and_disable(self):
        install.install([])
        install.install([])
        doc = json.loads(self.config.read_bytes())
        self.assertEqual(doc["userSettings"], self.original["userSettings"])
        self.assertTrue(doc["plugins"]["existing"]["enabled"])
        self.assertTrue(doc["plugins"]["duet-bridge"]["enabled"])
        self.assertTrue(doc["sidecars"][install.KEY]["enabled"])
        self.assertEqual(len(list((self.base / "projects").glob("*.json"))), 1)
        self.assertEqual(json.loads(next(self.base.glob("config.duet-*.bak")).read_bytes()), self.original)
        self.assertFalse((self.data / "new-test.once").exists())
        self.assertTrue((self.plugin / "chat_start.py").is_file())
        for name in ("web/index.html", "web/i18n.js", "ARIDGE.md", "ARIDGE.en.md", "LICENSE"):
            self.assertTrue((self.plugin / name).is_file(), name)
        self.assertEqual((self.plugin / install.SKILL_FILE).read_bytes(), self.skill.read_bytes())
        sidecar = json.loads((self.plugin / "sidecars/relay/sidecar.json").read_bytes())
        self.assertEqual(sidecar["command"], sys.executable)
        self.exe.unlink()
        self.db.unlink()
        self.agent.unlink()
        self.run_help.reset_mock()
        install.install(["--disable"])
        self.run_help.assert_not_called()
        off = json.loads(self.config.read_bytes())
        self.assertFalse(off["plugins"]["duet-bridge"]["enabled"])
        self.assertFalse(off["sidecars"][install.KEY]["enabled"])
        self.assertTrue(off["sidecars"]["existing/task"]["enabled"])
        self.assertTrue((self.data / "disabled").exists())
        self.assertFalse(self.skill.exists())

    def test_embedded_runtime_is_persistent_and_identical_files_are_not_replaced(self):
        runtime = self.source / "runtime"
        runtime.mkdir()
        for name in ("python.exe", "python314._pth", "python314.zip", "_sqlite3.pyd", "LICENSE.txt"):
            (runtime / name).write_bytes(name.encode())
        (runtime / "python314._pth").write_bytes(b"python314.zip\n.\n..\n")
        install.install([])
        folder = self.plugin / "runtime"
        self.assertEqual(json.loads((self.plugin / "sidecars/relay/sidecar.json").read_bytes())["command"],
                         str(folder / "python.exe"))
        self.assertEqual({p.name for p in folder.iterdir()}, {p.name for p in runtime.iterdir()})
        with patch.object(os, "replace", wraps=os.replace) as replace:
            install.install([])
            self.assertFalse(any(c.args[1].parent == folder for c in replace.call_args_list))

    def test_unknown_skill_is_never_overwritten(self):
        self.skill.parent.mkdir(parents=True)
        self.skill.write_bytes(install.MARKER + b" foreign")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "同名技能"):
            install.install([])
        self.assertEqual(self.snapshot(), before)

    def test_edited_skill_is_not_deleted_or_overwritten(self):
        install.install([])
        custom = self.skill.read_bytes() + b" custom"
        self.skill.write_bytes(custom)
        with self.assertRaisesRegex(ValueError, "同名技能"):
            install.install([])
        install.install(["-Disable"])
        self.assertEqual(self.skill.read_bytes(), custom)

    def test_upgrade_010_preserves_pairs_and_custom_settings(self):
        self.plugin.mkdir(parents=True)
        (self.plugin / "duet.install").touch()  # 0.1.0 used an empty ownership file
        (self.plugin / "local.json").write_text(json.dumps(dict(home=str(self.db.parent), exe=str(self.exe))))
        self.data.mkdir()
        (self.data / "host.pid").write_text("123")
        (self.data / "state.json").write_bytes(b'{"pairs":[{"id":"keep"}]}')
        self.original["plugins"]["duet-bridge"] = {"enabled":True, "custom":42}
        self.original["sidecars"][install.KEY] = {"enabled":True, "projectId":"keep"}
        self.config.write_text(json.dumps(self.original))
        install.install([])
        self.assertEqual(json.loads(self.config.read_bytes()), self.original)
        self.assertEqual(json.loads((self.data / "state.json").read_bytes())["pairs"][0]["id"], "keep")
        self.assertTrue((self.data / "restart.once").exists())
        self.assertTrue(self.skill.is_file())
        self.assertEqual(json.loads((self.plugin / "local.json").read_bytes())["agent"], str(self.agent))


if __name__ == "__main__":
    unittest.main()
