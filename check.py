"""Verify the v2.1.0 source snapshot. Optionally rerun an authorised reviewer archive."""
from __future__ import annotations

import argparse
import csv
import hashlib
import shutil
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
REVIEWER_SHA256 = "d21d88af1189a4212b3fb6ec889bd3e5f81155a3d715cce3d956a758cc7a5e22"


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_sources() -> None:
    with (ROOT / "PUBLIC_FILES.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows:
        raise ValueError("Source inventory is empty.")
    for row in rows:
        path = ROOT / row["path"]
        path.resolve().relative_to(ROOT)
        if path.stat().st_size != int(row["bytes"]) or digest(path) != row["sha256"]:
            raise ValueError("Source size or hash mismatch for " + row["path"])
        if path.suffix == ".py":
            compile(path.read_bytes(), row["path"], "exec", dont_inherit=True)
    print(f"Verified {len(rows)} public source files and compiled the Python sources.", flush=True)


def run_archive(archive: Path, output: Path | None) -> None:
    if digest(archive) != REVIEWER_SHA256:
        raise ValueError("The ZIP does not match the R06.1 reviewer archive SHA-256.")
    if output is not None:
        output = output.resolve()
        output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="r061_check_") as temp:
        dest = Path(temp)
        with zipfile.ZipFile(archive) as package:
            for item in package.infolist():
                path = PurePosixPath(item.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in item.filename or ":" in item.filename:
                    raise ValueError("Unexpected path in reviewer archive.")
            package.extractall(dest)
        args = [sys.executable, "-I", "-B", "-X", "utf8", str(dest / "verify.py")]
        if output is not None:
            args.extend(["--output", str(output)])
        subprocess.run(args, cwd=dest, check=True)
    print("Completed processed-input checks. A public source-only checkout cannot reconstruct the upstream data.")


def main() -> None:
    if sys.version_info < (3, 11):
        raise SystemExit("Use Python 3.11 or newer.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewer-zip", type=Path, help="Separately obtained R06.1 reviewer ZIP")
    parser.add_argument("--output", type=Path, help="New directory for outputs controlled by verify.py")
    options = parser.parse_args()
    if options.output and not options.reviewer_zip:
        parser.error("--output requires --reviewer-zip")
    verify_sources()
    if options.reviewer_zip:
        run_archive(options.reviewer_zip.resolve(), options.output)
    else:
        print("Source-only check complete. To recalculate results, supply the separately distributed reviewer ZIP.")


if __name__ == "__main__":
    main()

