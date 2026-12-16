"""Build the frozen Windows environment using the packages in this folder."""
from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import urlsplit

ENV = Path(__file__).resolve().parent
ROOT = ENV.parent
BASE = ROOT / "portable/legacy/终审_R03/release/environment"


def file_hash(path, algorithm):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def inventory():
    for entry in (BASE/"conda-win-64.lock").read_text(encoding="utf-8").splitlines():
        if entry.startswith("https://"):
            url, md5 = entry.rsplit("#",1)
            yield Path(urlsplit(url).path).name, md5


def prepare(cache):
    packages = ENV/"packages"
    packages.mkdir(exist_ok=True)
    for filename, md5 in inventory():
        target = packages/filename
        if target.is_file() and file_hash(target, "md5") == md5:
            continue
        original = cache/filename
        if not original.is_file() or file_hash(original, "md5") != md5:
            raise ValueError(f"Invalid package in the supplied cache: {filename}")
        staging = target.with_suffix(target.suffix+".part")
        shutil.copyfile(original, staging)
        os.replace(staging,target)
    print(f"Staged {len(list(inventory()))} frozen conda archives",flush=True)


def install(manager):
    active = ENV/"active"
    cache = ENV/"install-cache"
    cache.mkdir(exist_ok=True)
    exact = ENV/"offline-explicit.txt"
    rows = ["@EXPLICIT"]
    for filename, md5 in inventory():
        path = ENV/"packages"/filename
        if not path.is_file() or file_hash(path, "md5") != md5:
            raise ValueError(f"Missing or altered offline package: {filename}")
        rows.append(path.as_uri()+"#"+md5)
    exact.write_text("\n".join(rows)+"\n",encoding="utf-8")
    env = {**os.environ, "CONDA_PKGS_DIRS": str(cache), "CONDA_OFFLINE": "true",
           "TEMP": str(cache), "TMP": str(cache)}
    subprocess.run([str(manager),"create","--offline","--yes","--prefix",str(active),"--file",str(exact)],
                   env=env,check=True)
    wheelhouse = ENV/"wheels"
    lock = BASE/"pip-win-64.lock"
    py = active/"python.exe"
    env["PATH"] = os.pathsep.join((str(active/"Library/bin"),str(active),env["PATH"]))
    subprocess.run([str(py),"-B",str(BASE/"prepare_wheels.py"),"--wheels",str(wheelhouse),
                    "--lock",str(lock)], env=env,check=True)
    subprocess.run([str(py),"-B","-m","pip","install","--no-index","--no-deps","--require-hashes",
                    "--ignore-installed","--find-links",str(wheelhouse),"-r",str(lock)], env=env,check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage-conda",type=Path)
    parser.add_argument("--manager",default=shutil.which("conda.exe"))
    args = parser.parse_args()
    if args.stage_conda:
        prepare(args.stage_conda)
    elif args.manager:
        import sys
        sys.path.insert(0, str(ROOT / "programs"))
        from windows_paths import short_project_path
        with short_project_path(ROOT) as mapped:
            ENV = mapped / "environment"
            BASE = mapped / "portable/legacy/终审_R03/release/environment"
            install(args.manager)
    else:
        parser.error("Pass the path of conda.exe with --manager.")

