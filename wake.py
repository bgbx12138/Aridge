"""Wake one dormant, already queued Codex thread through the installed local client."""

from contextlib import closing
import json
import sqlite3
import subprocess
import threading
from adapters import FLAGS, Gate, need


def find_queued(home, cid, token):
    """Only identify an existing queued item, never insert or edit queue rows."""
    db = home / "queue_1.sqlite"
    if not db.is_file():
        return None
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.15)) as conn:
        rows = conn.execute("SELECT id, payload_json FROM queued_items WHERE thread_id=? LIMIT 2",
                            (cid,)).fetchall()
    if len(rows) != 1:
        return None
    item, raw = rows[0]
    try:
        fields = [json.loads(raw)]
    except (TypeError, ValueError):
        return None
    while fields:
        value = fields.pop()
        if isinstance(value, dict):
            fields.extend(value.values())
        elif isinstance(value, list):
            fields.extend(value)
        elif isinstance(value, str) and value.startswith("【双向桥 · 来自 "):
            if value.partition("\n")[0].rstrip().endswith(" → Codex · " + token + "】"):
                return item
    return None


def pending(home, cid, item):
    db = home / "queue_1.sqlite"
    if not db.is_file():
        return False
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        return conn.execute("SELECT id FROM queued_items WHERE thread_id=? LIMIT 2", (cid,)).fetchall() == [
            (item,)
        ]


def active_turn(path):
    """A missing, rotated or unreadable lifecycle marker cannot authorize inline delivery."""
    try:
        with path.open("rb") as f:
            end = f.seek(0, 2)
            start = max(0, end - 8 * 1024 * 1024)
            f.seek(start)
            if start:
                f.readline()
            lines = f.read(end - f.tell()).splitlines(keepends=True)
        for line in reversed(lines):
            if not line.endswith(b"\n"):
                return None
            if b'"event_msg"' not in line[:200] or not any(
                    k in line for k in (b'"task_started"', b'"task_complete"', b'"turn_aborted"')):
                continue
            row = json.loads(line)
            if row.get("type") != "event_msg":
                continue
            data = row.get("payload", {})
            if data.get("type") in ("task_complete", "turn_aborted"):
                return None
            if data.get("type") == "task_started":
                turn = data.get("turn_id")
                return turn if isinstance(turn, str) and turn else None
    except (OSError, ValueError):
        return None
    return None


def quiet(path, offset):
    # No new events since submission. Never resume a known running turn.
    with path.open("rb") as f:
        if f.seek(0, 2) != offset:
            return False
        start = max(0, offset - 262144)
        f.seek(start)
        lines = f.readlines()
        for line in reversed(lines[1:] if start else lines):
            obj = json.loads(line)
            if obj.get("type") == "event_msg":
                kind = obj["payload"].get("type")
                if kind in ("task_started", "task_complete", "turn_aborted"):
                    return kind != "task_started"
    return False


def launch(clients, cid, item, offset, allowed, report):
    """No turn/start, new prompt, model override, open network listener or automatic approvals."""

    def eligible():
        return allowed() and pending(clients.home, cid, item) and quiet(clients.path("codex", cid), offset)

    def run():
        if not eligible():
            return
        proc = subprocess.Popen(
            [clients.codex_command(), "app-server", "--listen", "stdio://"],
            env=clients.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=FLAGS,
        )

        def send(**msg):
            proc.stdin.write(json.dumps(msg).encode() + b"\n")
            proc.stdin.flush()

        timer = threading.Timer(45, proc.terminate)
        timer.start()
        try:
            send(
                id=1,
                method="initialize",
                params=dict(clientInfo=dict(name="aridge", title="Aridge", version="0.8.5")),
            )
            for line in proc.stdout:
                d = json.loads(line)
                if "error" in d:
                    if "already has an active writer" in str(d["error"]):
                        report("对话由客户端占用，已保留队列，等待客户端接收")
                        return
                    raise Gate("Codex 本机唤醒失败，请在客户端查看原队列")
                if "method" in d:
                    if "id" in d:
                        send(
                            id=d["id"],
                            error={
                                "code": -32601,
                                "message": "Interactive operations require desktop approval",
                            },
                        )
                    if d["method"] == "turn/started":
                        timer.cancel()
                    if d["method"] == "turn/completed":
                        return
                elif d.get("id") == 1:
                    send(method="initialized", params={})
                    send(id=2, method="account/read", params={"refreshToken": False})
                elif d.get("id") == 2:
                    need(
                        (d["result"].get("account") or {}).get("type") == "chatgpt",
                        "未确认 ChatGPT 登录，本机桥不主动唤醒",
                    )
                    if not eligible():
                        return
                    send(id=3, method="thread/resume", params=dict(threadId=cid, excludeTurns=True))
                elif d.get("id") == 3:
                    need(d["result"]["thread"]["id"] == cid, "唤醒对话不匹配")
                    report("已请求 Codex 恢复原对话，等待收件")
            raise Gate("本机唤醒没有完成，请核对 Codex 队列")
        finally:
            timer.cancel()
            proc.stdin.close()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.terminate()
            proc.stdout.close()

    def guarded():
        try:
            run()
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            sqlite3.Error,
            Gate,
            subprocess.SubprocessError,
        ) as exc:
            report(str(exc) if isinstance(exc, Gate) else "未能确认 Codex 唤醒条件，保留原队列")

    threading.Thread(target=guarded, daemon=True).start()
