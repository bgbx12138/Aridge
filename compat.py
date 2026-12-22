"""Read-only client capability checks. Never open a transcript or submit work."""
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from adapters import Gate

INDEX = {
    "codex": ("threads", "id title archived source model_provider updated_at rollout_path"),
    "gemini": ("conversation_summaries",
               "conversation_id title nesting_depth parent_conversation_id killed last_modified_time status not_fully_idle"),
}
COMMAND = {
    "codex": (["queue"], ("--thread", "--message")),
    "gemini": (["agentapi", "send-message"], ("--as-user",)),
}


def missing_fields(path, host):
    table, fields = INDEX[host]
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(" + table + ")")}
        return sorted(set(fields.split()) - columns)
    except sqlite3.Error as exc:
        return [type(exc).__name__]


def probe(exe, host, env):
    command, required = COMMAND[host]
    result = subprocess.run([str(exe), *command, "--help"], cwd=Path(exe).parent,
                            env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
                            encoding="utf8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return not result.returncode and all(flag in result.stdout + result.stderr for flag in required)


def check(clients, cache):
    issues = {}
    for host in INDEX:
        try:
            path = Path(clients.codex_command() if host == "codex" else clients.agent)
            info = path.stat()
            signature = (path, info.st_mtime_ns, info.st_size)
            if cache.get(host) != signature:
                if not probe(path, host, clients.env):
                    issues[host] = "客户端命令不兼容，请检查版本并运行 setup.cmd -Diagnose"
                    continue
                cache[host] = signature
            if missing_fields(clients.databases[host], host):
                issues[host] = "无法核对对话索引，请创建测试对话并运行 setup.cmd -Diagnose"
        except (OSError, ValueError, Gate, subprocess.SubprocessError):
            issues[host] = "无法检查客户端，请核对安装路径并运行 setup.cmd -Check"
    return issues
