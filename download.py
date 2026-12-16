"""Optional upstream retrieval with byte and SHA-256 checks. No provider files are committed."""
from pathlib import Path
from urllib.request import urlopen, Request
import argparse
import csv
import hashlib
import shutil
import time
import zipfile

ROOT = Path(__file__).resolve().parent
MIRROR = ROOT / "upstream_cache"


def validate(p, row):
    if p.is_file() and p.stat().st_size == int(row["bytes"]):
        with p.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() == row["sha256"].lower()
    return False


def obtain(row, offline=False):
    path = MIRROR / row["path"]
    path.resolve().relative_to(MIRROR)
    if validate(path, row):
        return
    if path.exists() or offline:
        raise ValueError("Missing or mismatched local file " + row["path"])
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name+".part")
    for attempt in range(3):
        if validate(part, row):
            break
        offset = part.stat().st_size if part.exists() else 0
        if offset >= int(row["bytes"]):
            raise ValueError("Hash mismatch for complete download " + str(part))
        req = Request(row["url"], headers={"Range":f"bytes={offset}-"} if offset else {})
        try:
            with urlopen(req, timeout=120) as r:
                if r.getcode() == 206:
                    if not r.headers.get("Content-Range","").startswith(f"bytes {offset}-"):
                        raise ValueError("Unexpected range for " + str(part))
                elif r.getcode() == 200:
                    offset = 0
                else:
                    raise ValueError("Unexpected response for " + row["url"])
                with part.open("ab" if offset else "wb") as stream:
                    shutil.copyfileobj(r, stream, length=1024*1024)
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    if not validate(part, row):
        raise ValueError("Provider version or incomplete transfer " + row["path"])
    part.rename(path)


def verify_cmab():
    with (ROOT/"provenance/cmab_sha256.csv").open(encoding="utf-8",newline="") as f:
        checks = list(csv.DictReader(f))
    with zipfile.ZipFile(MIRROR/"CMAB-v7/shanghai.zip") as z:
        members = [entry.filename for entry in z.infolist() if not entry.is_dir()]
        if sorted(members) != sorted(r["member"] for r in checks):
            raise ValueError("Unexpected CMAB members")
        for row in checks:
            with z.open(row["member"]) as f:
                if hashlib.file_digest(f,"sha256").hexdigest() != row["sha256"]:
                    raise ValueError("CMAB mismatch in " + row["member"])
    print("CMAB member hashes matched", len(checks))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--match", default="", help="Select a substring of a relative path")
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--download", action="store_true")
    action.add_argument("--check", action="store_true")
    args = cli.parse_args()
    with (ROOT/"provenance/upstream_downloads.csv").open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if args.match in r["path"]]
    if not rows:
        raise SystemExit("No matching source files")
    print("Selected", len(rows), "files,", sum(int(r["bytes"]) for r in rows), "bytes")
    for row in rows:
        print(row["path"], flush=True)
        if args.download or args.check:
            obtain(row, args.check)
            if row["path"] == "CMAB-v7/shanghai.zip":
                verify_cmab()
