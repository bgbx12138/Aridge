"""Per-user Windows installation for the Antigravity sidecar and Codex skill."""
import argparse
import access
import compat
import re
import locale
import hashlib
import json
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
BASE = Path.home() / ".gemini/config"
PLUGIN = BASE / "plugins/duet-bridge"
DATA = Path.home() / ".gemini/antigravity/sidecar_data/duet-bridge/relay/data"
SKILL = Path.home() / ".agents/skills/threadduet/SKILL.md"
KEY = "duet-bridge/relay"
FILES = ("compat.py", "access.py", "plugin.json", "host.py", "adapters.py", "bridge.py", "chat_start.py", "pair_chat.py", "ModelReader.cs",
         "ARIDGE.md", "ARIDGE.en.md", "LICENSE", "web/i18n.js", "webrelay.py", "wake.py", "chrome/manifest.json", "chrome/worker.js", "web/index.html", "web/style.css", "web/app.js")
SKILL_FILE = "skills/threadduet/SKILL.md"
MARKER = b"<!-- ThreadDuet managed skill -->"
NAME = "Aridge · Agent Bridge"
EN = False


def tr(zh, en):
    return en if EN else zh


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not isinstance(data, bytes):
        data = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    if path.is_file() and path.read_bytes() == data:
        return  # In particular, Windows may lock an identical DLL or interpreter.
    tmp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def choose(label, option, candidates, exists):
    found = {}
    for path in candidates:
        if path and exists(path):
            found.setdefault(path.resolve(), path.absolute())
    if len(found) == 1:
        return next(iter(found.values()))
    if found:
        detail = tr("找到多个", "Multiple matches for ") + label + "：\n" + "\n".join(map(str, found.values()))
    else:
        detail = tr("未找到可用的", "Missing ") + label
    raise ValueError(tr(f"{detail}\n请用 {option} 明确指定。", f"{detail}\nSpecify {option} explicitly."))


def dependencies(args, saved):
    local = Path(os.environ["LOCALAPPDATA"])
    homes = [Path(os.environ["CODEX_HOME"])] if os.environ.get("CODEX_HOME") else []
    if saved.get("home"):
        homes.append(Path(saved["home"]))
    if not args.codex_home:
        for previous in homes:
            if not (previous / "state_5.sqlite").is_file():
                raise ValueError(tr(f"原 Codex 目录无效：{previous}。请用 -CodexHome 指定桌面数据目录。", f"Invalid Codex directory {previous}. Specify -CodexHome."))
    homes.append(Path.home() / ".codex")
    home = choose(tr("Codex 桌面数据目录（需含 state_5.sqlite）", "Codex data directory with state_5.sqlite"), "-CodexHome",
                  [args.codex_home] if args.codex_home else homes,
                  lambda p: (p / "state_5.sqlite").is_file()).resolve()

    # A Windows desktop update can leave several versioned directories behind.
    # Prefer the desktop binary on PATH; never guess between multiple versions.
    bins = local / "OpenAI/Codex/bin"
    paths = [Path(p.strip('"')) / "codex.exe" for p in os.get_exec_path()
             if p and Path(p.strip('"')).is_absolute()]
    desktop = [p for p in paths if p.is_relative_to(bins) and p.is_file()]
    if args.codex_exe:
        candidates = [args.codex_exe]
    elif desktop:
        candidates = desktop
    else:
        candidates = list(bins.glob("*/codex.exe")) + [bins / "codex.exe"]
        if saved.get("exe"):
            candidates.append(Path(saved["exe"]))
        if not any(p.is_file() for p in candidates):
            candidates = paths
    exe = choose(tr("Codex 桌面命令行 codex.exe", "desktop codex.exe"), "-CodexExe", candidates,
                 lambda p: p.name.lower() == "codex.exe" and p.is_file())
    agents = [local / "Programs/antigravity/resources/bin/language_server.exe"]
    if saved.get("agent"):
        agents.append(Path(saved["agent"]))
    agent = choose(tr("Antigravity 桌面程序 language_server.exe", "Antigravity language_server.exe"), "-AgentExe",
                   [args.agent_exe] if args.agent_exe else agents,
                   lambda p: p.name.lower() == "language_server.exe" and p.is_file())
    print(tr(f"Codex 数据目录：{home}\nCodex 程序：{exe}\nAntigravity 程序：{agent}", f"Codex home: {home}\nCodex: {exe}\nAntigravity: {agent}"))
    return dict(saved, home=str(home), exe=str(exe), agent=str(agent))


def check_commands(settings):
    env = dict(os.environ, CODEX_HOME=settings["home"])
    for key, host in (("exe","codex"), ("agent","gemini")):
        command, required = compat.COMMAND[host]
        exe = settings[key]
        try:
            supported = compat.probe(exe, host, env)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError(tr(f"无法检查 {exe} 的 {' '.join(command)} 命令：{exc}", f"Cannot check {exe} {' '.join(command)}: {exc}")) from exc
        if not supported:
            raise ValueError(tr(f"{exe} 未确认支持 {' '.join(command)} {' '.join(required)}，请检查桌面端版本或程序路径。", f"{exe} lacks {' '.join(command)} {' '.join(required)}. Verify the path or client version."))


def skill_owned(path, marker):
    if not marker.is_file() or not path.is_file() or path.is_symlink():
        return False
    content = path.read_bytes()
    return MARKER in content and marker.read_bytes() == hashlib.sha256(content).hexdigest().encode()


def check_files(marker):
    for name in (*FILES, SKILL_FILE):
        if not (SOURCE / name).is_file():
            raise ValueError(tr(f"安装包缺少 {name}，请完整解压后重试", f"Missing {name}. Extract the complete Windows ZIP."))
    skill = (SOURCE / SKILL_FILE).read_bytes()
    if MARKER not in skill:
        raise ValueError(tr("安装包中的 threadduet 技能没有管理标记", "Missing skill ownership marker."))
    for target in (SKILL, PLUGIN / SKILL_FILE):
        directory = target.parent
        if directory.is_symlink() or target.is_symlink() or (
                directory.exists() and any(directory.iterdir()) and not skill_owned(target, marker)):
            raise ValueError(tr(f"同名技能不属于双向桥或已被修改，已取消安装：{directory}", f"Foreign or edited skill at {directory}. Back up your changes first."))
    runtime = SOURCE / "runtime"
    if runtime.exists():
        pth = list(runtime.glob("python*._pth"))
        if (len(pth) != 1 or ".." not in pth[0].read_text(encoding="utf8").splitlines()
                or not pth[0].with_suffix(".zip").is_file()
                or not all((runtime / name).is_file() for name in ("python.exe", "_sqlite3.pyd", "LICENSE.txt"))):
            raise ValueError(tr("内置 Python 不完整，请重新解压整个安装包", "Bundled Python incomplete. Extract the entire Windows ZIP."))
    return skill


def install_files(settings, marker, skill):
    credentials = PLUGIN / "access.json"
    if not credentials.exists():
        write(credentials, access.new_keys())
    keys = access.keys(credentials)
    python = sys.executable
    runtime = SOURCE / "runtime"
    if runtime.is_dir():
        for item in runtime.iterdir():
            if item.is_file():
                write(PLUGIN / "runtime" / item.name, item.read_bytes())
        python = str(PLUGIN / "runtime/python.exe")
    for name in FILES:
        write(PLUGIN / name, (SOURCE / name).read_bytes())
    if os.environ.get("LOCALAPPDATA") and PLUGIN == Path.home() / ".gemini/config/plugins/duet-bridge":
        write(chrome_dir() / "access.js", ("globalThis.aridgeWebKey='" + keys["web"] + "';\n").encode())
        # Publish the version last. A partially copied update must not trigger reload.
        for name in ("worker.js", "manifest.json"):
            write(Path(os.environ["LOCALAPPDATA"]) / "ThreadDuet/Chrome" / name, (SOURCE / "chrome" / name).read_bytes())
    write(PLUGIN / "local.json", settings)
    write(PLUGIN / "sidecars/relay/sidecar.json", {
        "display_name": NAME, "command": python,
        "args": ["-E", "-s", "-B", "-X", "utf8", str(PLUGIN / "host.py")],
        "restart_policy": "on-failure", "description": "Codex 与 Gemini 的本地会话配对和消息转发"
    })
    write(PLUGIN / SKILL_FILE, skill)
    write(SKILL, skill)
    write(marker, hashlib.sha256(skill).hexdigest().encode())


def safe_path(path):
    # Never traverse Windows junctions, mounted folders or other reparse points.
    for item in (path, *path.parents):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if item.is_symlink() or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError("拒绝链接目录 / Linked path refused: " + str(item))
    return path


def guard_idle():
    path = DATA / "state.json"
    if path.is_file():
        pairs = json.loads(path.read_bytes())["pairs"]
        if any(p.get("state") in ("active", "paused") for p in pairs):
            raise ValueError("协作尚未结束，请先完成或停止 / Finish or stop active or paused rounds first.")


def chrome_dir():
    return Path(os.environ["LOCALAPPDATA"]) / "ThreadDuet/Chrome"


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def owned_files():
    fixed = [*FILES, SKILL_FILE, "local.json", "access.json", "sidecars/relay/sidecar.json"]
    yield from (("plugin/" + s, PLUGIN / s) for s in fixed)
    if (SOURCE / "runtime").is_dir():
        for file in (SOURCE / "runtime").iterdir():
            if file.is_file():
                yield "python/" + file.name, PLUGIN / "runtime" / file.name
    yield "skill", SKILL
    for file in ("worker.js", "manifest.json", "access.js"):
        yield "chrome/" + file, chrome_dir() / file


def register_files(project):
    records = {key: fingerprint(f) for key, f in owned_files() if f.is_file()}
    if project and re.fullmatch(r"[a-f0-9-]{36}", project):
        path = BASE / "projects" / (project + ".json")
        if path.is_file():
            value = json.loads(path.read_bytes())
            if (value.get("name") == KEY and value.get("id") == project and
                    value.get("sidecar") == {"sidecarId": KEY} and not value.get("projectResources")):
                records["project/" + project] = fingerprint(path)
    write(PLUGIN / "owned.json", records)


def uninstall(config, original, doc, purge):
    marker = PLUGIN / "owned.json"
    if not marker.is_file() or not (PLUGIN / "duet.install").is_file():
        raise ValueError("未找到 0.8 安装清单 / Install or repair 0.8 first.")
    guard_idle()
    # Files are enumerated from this package. Never use a manifest key as a path.
    records = json.loads(marker.read_bytes())
    targets = list(owned_files())
    side = doc["sidecars"].get(KEY, {})
    project = side.get("projectId")
    if project and re.fullmatch(r"[a-f0-9-]{36}", project) and not any(
            s.get("projectId") == project for k, s in doc["sidecars"].items() if k != KEY):
        targets.append(("project/" + project, BASE / "projects" / (project + ".json")))
    remove = []
    for key, path in targets:
        safe_path(path)
        if path.is_file():
            if records.get(key) == fingerprint(path):
                remove.append(path)
            else:
                print("保留修改文件 / Preserved modified file:", path)
    for path in PLUGIN.glob("ModelReader-*.exe"):
        if re.fullmatch(r"ModelReader-[a-f0-9]{16}\.exe", path.name):
            safe_path(path)
            if path.name == "ModelReader-" + fingerprint(SOURCE / "ModelReader.cs")[:16] + ".exe":
                remove.append(path)
    for path in DATA.iterdir() if DATA.exists() else ():
        if (path.name in ("disabled","host.pid","restart.once","panel.once")
                or re.fullmatch(r"chrome-reload-[0-9.]+\.once", path.name)
                or (purge and re.fullmatch(r"state(?:\.backup)?\.json|state.invalid-[a-f0-9]{12}|body-[a-f0-9]{12}\.txt", path.name))):
            if safe_path(path).is_file():
                remove.append(path)
    # Check for a running host before changing configuration or deleting files.
    pid = DATA / "host.pid"
    if pid.is_file() and os.name == "nt":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, int(pid.read_text()))
        if handle:
            kernel.CloseHandle(ctypes.c_void_p(handle))
            raise ValueError("请退出 Antigravity / Close Antigravity and retry.")
    doc["plugins"].pop("duet-bridge", None)
    doc["sidecars"].pop(KEY, None)
    if config.read_bytes() != original:
        raise RuntimeError(tr("配置刚被更新，请重新运行安装程序", "Configuration changed during setup. Run setup again."))
    if doc != json.loads(original):
        shutil.copy2(config, config.with_name("config.duet-" + uuid.uuid4().hex[:8] + ".bak"))
        write(config, doc)
    for path in remove:
        path.unlink(missing_ok=True)
    for path in (PLUGIN / "duet.install", marker):
        path.unlink(missing_ok=True)
    for path in (PLUGIN/"runtime", PLUGIN/"sidecars/relay", PLUGIN/"sidecars", PLUGIN/"skills/threadduet",
                 PLUGIN/"skills", PLUGIN/"web", PLUGIN/"chrome", PLUGIN, SKILL.parent, chrome_dir(), DATA):
        if path.is_dir() and not any(path.iterdir()):
            path.rmdir()
    print("已卸载 / Uninstalled.", "桥历史已清除 / Bridge history removed." if purge else "保留配对和历史 / History kept.")
    print("请在 Chrome 移除扩展 / Remove Aridge in chrome://extensions.")


def diagnose(settings):
    ok = True
    for host, path in (("codex", Path(settings["home"]) / "state_5.sqlite"),
                       ("gemini", BASE.parent / "antigravity/conversation_summaries.db")):
        table = compat.INDEX[host][0]
        missing = compat.missing_fields(path, host)
        print(table, "OK" if not missing else "缺失或不可读 / Missing or unreadable: " + ", ".join(missing))
        ok &= not missing
    if not ok:
        raise ValueError("先在两端新建测试对话，检查客户端版本 / Create a test chat in each app and check client compatibility.")
    print("桌面命令和索引兼容 / Desktop commands and indexes compatible. Web layout and billing not tested.")

def install(argv=None):
    ap = argparse.ArgumentParser(description=NAME + " 本机安装和检查 / Local setup")
    ap.add_argument("--codex-home", "-CodexHome", type=Path, help="桌面端 Codex 数据目录 / Codex data directory")
    ap.add_argument("--codex-exe", "-CodexExe", type=Path, help="桌面版 codex.exe 文件 / desktop codex.exe")
    ap.add_argument("--agent-exe", "-AgentExe", type=Path, help="Antigravity 的 language_server.exe 文件 / Antigravity language_server.exe")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--check", "-Check", action="store_true", help="检查依赖和目录，不安装 / preflight only")
    mode.add_argument("--disable", "-Disable", action="store_true", help="停用并保留配对与记录 / disable and keep data")
    mode.add_argument("--diagnose", "-Diagnose", action="store_true", help="兼容性诊断 / Compatibility report")
    mode.add_argument("--uninstall", "-Uninstall", action="store_true", help="卸载 / Uninstall")
    mode.add_argument("--open", "-Open", action="store_true", help="打开管理页 / Open dashboard")
    ap.add_argument("--purge", "-Purge", action="store_true", help="同时删除桥历史 / Remove bridge data")
    ap.add_argument("--lang", "-Lang", choices=("zh", "en"))
    args = ap.parse_args(argv)
    global EN
    EN = args.lang == "en" if args.lang else (argv is None and not (locale.getlocale()[0] or "zh").lower().startswith(("zh", "chinese")))
    if args.purge and not args.uninstall:
        raise ValueError("-Purge 仅可搭配 -Uninstall / Use -Purge with -Uninstall.")
    if args.open:
        access.keys(PLUGIN / "access.json")
        if (DATA / "disabled").exists():
            raise ValueError("服务已停用 / Reinstall to enable Aridge.")
        ticket = access.issue_ticket(safe_path(DATA), write)
        os.startfile("http://127.0.0.1:18746/#unlock=" + ticket)
        return
    if sys.version_info < (3, 9):
        raise ValueError(tr("请使用内置 Python 或安装 Python 3.9 及以上版本", "Use bundled Python or Python 3.9+."))
    config = BASE / "config.json"
    if not config.is_file():
        raise ValueError(tr(f"找不到 {config}，请先启动并登录 Antigravity 桌面版", f"Missing {config}. Start Antigravity Desktop and sign in."))
    original = config.read_bytes()
    doc = json.loads(original)
    plugins = doc.setdefault("plugins", {})
    sidecars = doc.setdefault("sidecars", {})
    marker = PLUGIN / "duet.install"
    if not marker.is_file() and (PLUGIN.exists() or "duet-bridge" in plugins or KEY in sidecars):
        raise ValueError(tr("同名插件或后台配置不属于双向桥，已取消", "Existing plugin or service belongs to another installation."))
    if not args.check and not args.diagnose:
        if args.uninstall and (SOURCE == PLUGIN or PLUGIN in SOURCE.parents):
            raise ValueError("从解压包卸载 / Uninstall from the extracted release folder.")
        for path in (PLUGIN, DATA, SKILL, chrome_dir(), config):
            safe_path(path)
        for _, path in owned_files():
            safe_path(path)
        if args.uninstall:
            return uninstall(config, original, doc, args.purge)
        if not args.disable:
            guard_idle()
            if not marker.exists() and any((chrome_dir() / name).exists()
                                           for name in ("worker.js", "manifest.json", "access.js")):
                raise ValueError("扩展目录已占用 / Existing extension files. Back up the Chrome folder first.")
    if args.disable:
        if not marker.is_file():
            print(NAME + tr(" 尚未安装。", " is not installed."))
            return
        if "duet-bridge" in plugins:
            plugins["duet-bridge"]["enabled"] = False
        if KEY in sidecars:
            sidecars[KEY]["enabled"] = False
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "disabled").touch()
        if skill_owned(SKILL, marker):
            SKILL.unlink()
        elif SKILL.exists():
            print(tr("保留已修改或不属于双向桥的 Codex 技能。", "Preserved the foreign or edited Codex skill."))
    else:
        try:
            import ctypes
            import sqlite3
        except ImportError as exc:
            raise ValueError(tr("当前 Python 缺少 ctypes 或 sqlite3，请使用完整安装包", "Missing ctypes or sqlite3. Use the Windows ZIP.")) from exc
        skill = check_files(marker)
        previous = PLUGIN / "local.json"
        saved = json.loads(previous.read_bytes()) if previous.is_file() else {}
        settings = dependencies(args, saved)
        check_commands(settings)
        if not (BASE.parent / "antigravity/conversation_summaries.db").is_file():
            print(tr("提示：未找到 Antigravity 本地对话索引，请先在桌面版中打开对话。", "Antigravity index missing. Open a desktop chat first."))
        if args.diagnose:
            return diagnose(settings)
        if args.check:
            print(tr("安装前检查通过，没有更改插件或配置。请确认以上路径属于正在使用的桌面端。", "Preflight passed. Nothing changed. Check that the paths match your desktop clients."))
            return
        if config.read_bytes() != original:
            raise RuntimeError(tr("配置刚被更新，请重新运行安装程序", "Configuration changed during setup. Run setup again."))
        DATA.mkdir(parents=True, exist_ok=True)
        PLUGIN.mkdir(parents=True, exist_ok=True)
        marker.touch(exist_ok=True)
        install_files(settings, marker, skill)
        plugins.setdefault("duet-bridge", {})["enabled"] = True
        side = sidecars.setdefault(KEY, {})
        if not side.get("projectId"):
            project = str(uuid.uuid4())
            write(BASE / "projects" / (project + ".json"), dict(id=project, name=KEY,
                  projectResources={}, permissionGrants={"permissionGrants": {}, "v2Migrated": True},
                  sidecar={"sidecarId": KEY}))
            side.update(projectId=project, schemaVersion=1)
        side["enabled"] = True
        register_files(side.get("projectId"))
        (DATA / "disabled").unlink(missing_ok=True)
    if doc != json.loads(original):
        if config.read_bytes() != original:
            raise RuntimeError(tr("配置刚被更新，请重新运行安装程序", "Configuration changed during setup. Run setup again."))
        backup = config.with_name("config.duet-" + uuid.uuid4().hex[:8] + ".bak")
        shutil.copy2(config, backup)
        write(config, doc)
    elif not args.disable and (DATA / "host.pid").exists():
        (DATA / "restart.once").touch()
    if args.disable:
        print(tr(f"已停用 {NAME}，配对、历史记录和原对话均已保留。", f"Disabled {NAME}. All chats, history and pairings retained."))
    else:
        print(tr(f"{NAME} 已安装到 {PLUGIN}", f"Installed {NAME} in {PLUGIN}"))
        print(tr("在任一端的对话里说「用双向桥配对对方的『完整标题』」，收到回执后再发一条协作请求。", "In a desktop chat, ask Aridge to pair it with the exact title on the other side. Wait for confirmation before sending a task."))
        print(tr("管理页可选。双击 Open-Aridge.cmd 或运行 setup.cmd -Open。", "Optional dashboard: open Open-Aridge.cmd or run setup.cmd -Open."))
        print(tr("若服务尚未启动，请等当前任务结束后重新打开 Antigravity。", "If offline, finish current work before restarting Antigravity."))


if __name__ == "__main__":
    try:
        install()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError) as error:
        print(tr(f"{NAME} 未完成操作：{error}", f"{NAME} could not complete the operation: {error}"), file=sys.stderr)
        sys.exit(1)
