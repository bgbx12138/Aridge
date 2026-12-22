"""Fail CI if the released archives do not match version control or contain runtime state."""
import hashlib
import subprocess
from zipfile import ZipFile
from package import ROOT, NAME, OUT, FILES, DEV

def verify():
    files = set(subprocess.check_output(["git","ls-files","-z"], cwd=ROOT).decode().strip("\0").split("\0"))
    source = set(FILES + DEV)
    if source != files:
        raise ValueError("Review unlisted or missing files: " + repr(sorted(source ^ files)))
    expected = {NAME+"-Source.zip": source, NAME+"-Windows-x64.zip": set(FILES) |
                {"runtime/"+path.name for path in (ROOT/"runtime").iterdir()}}
    for line in (OUT/"SHA256SUMS.txt").read_text("ascii").splitlines():
        digest, filename = line.split()
        entries = expected.pop(filename)
        file = OUT/filename
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError("Checksum mismatch: " + filename)
        with ZipFile(file) as archive:
            if archive.testzip() or sorted(archive.namelist()) != sorted(NAME+"/"+p for p in entries):
                raise ValueError("Invalid package contents: " + filename)
            for entry in entries:
                path = ROOT/entry
                if (path.name in {"local.json","access.json","access.js","state.json","config.json","owned.json"}
                        or path.suffix in (".sqlite",".log",".bak",".pid",".jsonl",".once",".env")):
                    raise ValueError("Unexpected local data: " + entry)
                if archive.read(NAME+"/"+entry) != path.read_bytes():
                    raise ValueError("Release differs from the checkout. Check line endings: " + entry)
            print("Verified",filename,len(entries))
    if expected:
        raise ValueError("Missing checksums")

if __name__ == "__main__":
    verify()
