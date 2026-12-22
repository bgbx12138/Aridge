"""Build by allowlist. The only media are synthetic dashboard demos."""
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import json

ROOT = Path(__file__).resolve().parents[1]
VERSION = json.loads((ROOT/"plugin.json").read_bytes())["version"]
NAME = "Aridge-" + VERSION
OUT = ROOT/"dist"
FILES = (
    "docs/logo.svg", "docs/demo-zh.gif", "docs/demo-en.gif", "docs/dashboard-zh.jpg", "docs/dashboard-en.jpg",
    "docs/COMPATIBILITY.md", "SECURITY.md", "CONTRIBUTING.md",
    "compat.py", "access.py", "Open-Aridge.cmd", "ARIDGE.md", "webrelay.py", "wake.py", "chrome/manifest.json", "chrome/worker.js",
    "plugin.json", "adapters.py", "bridge.py", "host.py", "install.py", "chat_start.py", "pair_chat.py", "ModelReader.cs",
    "setup.cmd", "setup.ps1", "skills/threadduet/SKILL.md",
    "web/index.html", "web/style.css", "web/app.js", "web/i18n.js", "README.md", "README.en.md",
    "ARIDGE.en.md", "LICENSE", "CHANGELOG.md", "docs/PUBLISHING.md",
)
DEV = (
    "tests/test_release.py", ".github/workflows/windows.yml", ".github/ISSUE_TEMPLATE/bug.yml",
    ".github/ISSUE_TEMPLATE/feature.yml", ".github/pull_request_template.md",
    ".gitignore", ".gitattributes", "tools/prepare_runtime.py", "tools/package.py", "tools/verify_release.py",
    "tests/test_adapters.py", "tests/test_bridge.py", "tests/test_webrelay.py", "tests/test_worker.js", "tests/test_i18n.js", "tests/test_chat.py",
    "tests/test_recovery.py", "tests/test_review.py", "tests/test_install.py", "tests/test_console.py", "tests/test_setup.py", "tests/test_pair_chat.py",
)


def build(suffix, paths):
    file = OUT / f"{NAME}-{suffix}.zip"
    with ZipFile(file, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for path in paths:
            p = ROOT / path
            if p.is_symlink() or not p.resolve().is_relative_to(ROOT):
                raise ValueError(f"Unexpected file: {path}")
            # Use fixed ZIP metadata so an unchanged checkout rebuilds identically.
            entry = ZipInfo(NAME + "/" + path)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            data = p.read_bytes()
            if not path.startswith("runtime/") and p.suffix not in (".gif", ".jpg"):
                data = data.replace(b"\r\n", b"\n")
                if p.suffix in (".cmd", ".ps1", ".url"):
                    data = data.replace(b"\n", b"\r\n")
            z.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(file) as z:
        if z.testzip() is not None or len(z.namelist()) != len(paths):
            raise RuntimeError("Failed to verify " + file.name)
    return sha256(file.read_bytes()).hexdigest() + "  " + file.name


if __name__ == "__main__":
    for doc in ("ARIDGE.md", "ARIDGE.en.md", "skills/threadduet/SKILL.md"):
        if "# Aridge " + VERSION + " " not in (ROOT/doc).read_text(encoding="utf8"):
            raise ValueError(f"Update {doc} for Aridge {VERSION} before packaging")
    runtime = sorted((ROOT/"runtime").iterdir(), key=lambda p:p.name)
    # Includes the single ._pth change made by prepare_runtime.py.
    fingerprint = sha256(b"".join(p.name.encode() + b"\0" + sha256(p.read_bytes()).digest()
                                  for p in runtime)).hexdigest()
    if fingerprint != "48cfa2a74c24e85e73a5a0ebbcef4c2e6b77a9da353fd14cd6ff0c5359d54181":
        raise ValueError("Runtime mismatch. Use tools/prepare_runtime.py in a clean checkout.")
    OUT.mkdir(exist_ok=True)
    sums = [build("Source", FILES + DEV),
            build("Windows-x64", FILES + tuple("runtime/" + p.name for p in runtime))]
    (OUT/"SHA256SUMS.txt").write_text("\n".join(sums) + "\n", encoding="ascii")
    print(*sums, sep="\n")
