"""Antigravity launches this file as the duet-bridge/relay sidecar."""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ["ANTIGRAVITY_EXECUTABLE_DATA_DIR"])
DATA.mkdir(parents=True, exist_ok=True)
os.chdir(ROOT)
NO_WINDOW = subprocess.CREATE_NO_WINDOW


def supervise():
    (DATA / "host.pid").write_text(str(os.getpid()))
    while not (DATA / "disabled").exists():
        code = subprocess.call([sys.executable, "-E", "-s", "-B", "-X", "utf8",
                                str(ROOT / "bridge.py"), str(os.getpid())], creationflags=NO_WINDOW)
        if code == 0:
            break
        time.sleep(3)


if __name__ == "__main__":
    supervise()
