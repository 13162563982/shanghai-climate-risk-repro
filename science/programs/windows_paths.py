"""Expose the project through an ASCII drive and close the mapping after the run."""
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess


@contextmanager
def short_project_path(root):
    if os.name != "nt" or (str(root).isascii() and len(str(root)) < 60):
        yield root
        return
    listing = subprocess.check_output(["subst.exe"], text=True, errors="replace")
    for letter in "RSTUVWXYZQPONMLKJIHGF":
        drive = f"{letter}:"
        if Path(f"{drive}/").exists() or f"{drive}\\:" in listing:
            continue
        completed = subprocess.run(["subst.exe", drive, str(root)], capture_output=True)
        if completed.returncode == 0 and Path(f"{drive}/reproduce.py").is_file():
            try:
                yield Path(f"{drive}/")
            finally:
                subprocess.run(["subst.exe", drive, "/D"], check=True)
            return
    raise RuntimeError("A spare drive letter is required by Windows numeric libraries.")

