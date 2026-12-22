"""Prepare the self-contained CPython runtime for the Windows x64 release."""
import hashlib
import io
import tempfile
import urllib.request
import zipfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = "3.14.11"
# Windows embeddable package (64-bit) on the PSF release page.
RELEASE = "https://www.python.org/downloads/release/python-31411/"
URL = f"https://www.python.org/ftp/python/{VERSION}/python-{VERSION}-embed-amd64.zip"
SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
PTH = "python314._pth"


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise RuntimeError("Unexpected redirect from the pinned Python distribution URL")


def prepare():
    dest = ROOT / "runtime"
    print(f"Release: {RELEASE}\nSource: {URL}", flush=True)
    with urllib.request.build_opener(NoRedirects()).open(URL, timeout=60) as response:
        if response.status != 200 or response.geturl() != URL:
            raise RuntimeError("Unexpected source or response status")
        data = response.read(16 * 1024 * 1024)
    digest = hashlib.sha256(data).hexdigest()
    if digest != SHA256:
        raise RuntimeError(f"Refusing to unpack unexpected SHA-256: {digest}")
    print(f"Verified SHA-256: {digest} ({len(data)} bytes)")
    with tempfile.TemporaryDirectory(dir=ROOT) as folder, zipfile.ZipFile(io.BytesIO(data)) as archive:
        staging = Path(folder) / "runtime"
        archive.extractall(staging)
        for name in ("LICENSE.txt", "python.exe", "pythonw.exe", "python314.zip", PTH):
            if not (staging / name).is_file():
                raise RuntimeError(f"Missing required embedded component: {name}")
        # Search the stdlib, embedded modules and sibling application files only.
        (staging / PTH).write_bytes(b"python314.zip\r\n.\r\n..\r\n")
        if dest.exists():
            # Never overwrite files in an existing distribution.
            expected = {p.name for p in staging.iterdir()}
            if expected != {p.name for p in dest.iterdir()} or any(
                (staging / name).read_bytes() != (dest / name).read_bytes() for name in expected
            ):
                raise RuntimeError("Existing runtime differs. Build in a clean workspace.")
        else:
            staging.rename(dest)
    print(f"Ready: {dest}")


if __name__ == "__main__":
    prepare()
