"""Exercise the two Windows entry points with an inert stand-in installer."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import install


@unittest.skipUnless(os.name == "nt", "Windows launchers")
class SetupTests(unittest.TestCase):
    def test_copied_runtime_imports_only_the_deployed_bridge(self):
        if not (install.SOURCE / "runtime/python.exe").is_file():
            self.skipTest("Source checkout without bundled runtime")
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "双向桥 test"
            skill = Path(tmp) / "codex-skill/SKILL.md"
            with patch.multiple(install, PLUGIN=plugin, SKILL=skill):
                install.install_files({}, plugin / "duet.install", (install.SOURCE / install.SKILL_FILE).read_bytes())
            sidecar = json.loads((plugin / "sidecars/relay/sidecar.json").read_bytes())
            probe = ("import bridge, chat_start, adapters, pathlib, sys;"
                     "assert all(pathlib.Path(m.__file__).parent == pathlib.Path(sys.argv[1]) "
                     "for m in (bridge, chat_start, adapters))")
            subprocess.run([sidecar["command"], *sidecar["args"][:-1], "-c", probe, str(plugin)],
                           cwd=tmp, timeout=20, check=True)

    def test_windows_launchers_use_the_selected_interpreter(self):
        self.exercise_launchers(False)

    def test_release_prioritizes_the_bundled_interpreter(self):
        if not (Path(__file__).resolve().parents[1] / "runtime/python.exe").is_file():
            self.skipTest("Source checkout without bundled runtime")
        self.exercise_launchers(True)

    def exercise_launchers(self, embedded):
        source = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "双向桥 release"
            package.mkdir()
            for entry in ("setup.ps1", "setup.cmd"):
                shutil.copyfile(source / entry, package / entry)
            (package / "install.py").write_text(
                "import sys, json\nprint(json.dumps([sys.executable,sys.argv[1:]]))\n",
                encoding="utf8")
            runtime = source / "runtime"
            if embedded:
                shutil.copytree(runtime, package / "runtime")
                python = package / "runtime/python.exe"
            else:
                python = Path(sys.executable)
            # No access to a real installer, client, or configuration in these tests.
            system = Path(os.environ["SystemRoot"]) / "System32"
            powershell = system / "WindowsPowerShell/v1.0/powershell.exe"
            env = dict(os.environ, PATH=str(system) + os.pathsep + str(Path(sys.executable).parent))
            for cmd, expected in (
                    ([str(system / "cmd.exe"), "/D", "/C", "setup.cmd", "-Check", "-CodexHome", str(package)],
                     ["-Check", "-CodexHome", str(package)]),
                    ([str(powershell), "-NoProfile", "-NonInteractive", "-File", "setup.ps1", "-Check",
                      "-CodexHome", str(package)], ["--codex-home", str(package), "--check"])):
                with self.subTest(wrapper=cmd[0]):
                    done = subprocess.run(cmd, cwd=package, env=env, capture_output=True,
                                          stdin=subprocess.DEVNULL, timeout=20)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    exe, args = json.loads(done.stdout)
                    self.assertEqual(Path(exe).resolve(), python.resolve())
                    self.assertEqual(args, expected)


if __name__ == "__main__":
    unittest.main()
