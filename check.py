"""Independent, standard-library reproduction, Python 3.11+."""
from pathlib import Path
import csv
import hashlib
import subprocess
import sys

ROOT = Path(__file__).resolve().parent

def check_files():
    with (ROOT / "PUBLIC_FILES.csv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        p = ROOT / row["path"]
        p.resolve().relative_to(ROOT)
        if not p.is_file():
            raise FileNotFoundError("Missing public file " + row["path"])
        with p.open("rb") as f:
            if p.stat().st_size != int(row["bytes"]) or hashlib.file_digest(f, "sha256").hexdigest() != row["sha256"]:
                raise ValueError("SHA-256 or size mismatch in " + row["path"])
    print("Checked", len(rows), "public files", flush=True)


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        raise SystemExit("Use Python 3.11 or newer")
    check_files()
    if "--files-only" not in sys.argv:
        scripts_to_run = ("verify.py",) if (ROOT/"reviewer/upgrade_public.py").is_file() else ("verify.py", "verify_cri.py", "verify_numeric.py", "verify_exposure.py")
        for name in scripts_to_run:
            scripts = list((ROOT/"reviewer").rglob(name))
            if len(scripts) != 1:
                raise ValueError("Expected one copy of " + name)
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(scripts[0])],
                           cwd=scripts[0].parent, check=True)
        print("R05 reviewer checks completed. Raw-data regeneration is outside this check.")
