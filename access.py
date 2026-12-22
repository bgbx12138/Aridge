"""Per-install capabilities. Never place real keys in a source tree or a log."""
import json
import re
import secrets
import time
from pathlib import Path

ROLES = ("desktop", "web", "panel")
KEY_FILE = Path(__file__).resolve().with_name("access.json")


def keys(path=KEY_FILE):
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict) or not all(isinstance(value.get(k), str) and
            re.fullmatch("[a-f0-9]{64}", value[k]) for k in ROLES) or len(set(value[k] for k in ROLES)) != 3:
        raise ValueError("Invalid local access file. Reinstall Aridge.")
    return value


def new_keys():
    return {k: secrets.token_hex(32) for k in ROLES}


def matches(value, expected):
    return bool(isinstance(value, str) and value and expected and value.isascii() and secrets.compare_digest(value, expected))


def issue_ticket(folder, write):
    secret = secrets.token_hex(32)
    write(folder / "panel.once", dict(code=secret, expires=time.time() + 90))
    return secret


def redeem(folder, code):
    # Caller holds the bridge lock. The installer may replace a pending ticket.
    path = folder / "panel.once"
    try:
        ticket = json.loads(path.read_bytes())
        if (not isinstance(code, str) or not matches(code, ticket["code"])
                or not 0 < ticket["expires"] - time.time() <= 90):
            return False
        path.unlink()
        return True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False
