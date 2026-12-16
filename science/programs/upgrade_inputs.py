"""Freeze and verify all inputs specific to the R05 upgrade."""
from argparse import ArgumentParser
import csv
import hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
UPGRADE=ROOT/"model_upgrade"
MANIFEST=UPGRADE/"input_manifest.csv"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def files():
    for input_file in [UPGRADE/"protocol.json",UPGRADE/"baseline_sha256.csv"]:
        yield input_file
    for input_file in (UPGRADE/"finalization/maps").rglob("*"):
        if input_file.is_file():
            yield input_file
    for input_file in (UPGRADE/"r34").glob("*"):
        if input_file.suffix in (".pdf",".html"):
            yield input_file
    for path in (UPGRADE/"evidence").rglob("*"):
        if (not set(path.parts).intersection({"solver_runtime","pip-cache","隔离 验收","__pycache__"})
                and path.is_file() and path.suffix.lower() not in (".partial",".part",".tmp",".pyc")):
            yield path
    for group in ("upgrade_*.py","reproduce_upgrade.py","test_upgrade_migration.py"):
        for path in (ROOT/"programs").glob(group):
            if path.is_file():
                yield path


def freeze():
    p=MANIFEST.with_suffix(".tmp")
    with p.open("w",encoding="utf8",newline="") as stream:
        out=csv.DictWriter(stream,fieldnames=["path","bytes","sha256"])
        out.writeheader()
        for path in sorted(set(files())):
            out.writerow(dict(path=path.relative_to(ROOT).as_posix(),bytes=path.stat().st_size,sha256=digest(path)))
    p.replace(MANIFEST)


def check():
    with MANIFEST.open(encoding="utf8",newline="") as stream:
        records=list(csv.DictReader(stream))
    if not records:
        raise ValueError("The model upgrade manifest is empty")
    for record in records:
        path=ROOT/record["path"]
        path.resolve().relative_to(ROOT)
        if not path.is_file():
            raise FileNotFoundError(f"Missing frozen upgrade file {record['path']}")
        if path.stat().st_size!=int(record["bytes"]) or digest(path)!=record["sha256"]:
            raise ValueError(f"Invalid frozen upgrade file {record['path']}")
    return len(records)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--freeze",action="store_true")
    if cli.parse_args().freeze:
        freeze()
    print(f"Verified {check():,} upgraded inputs")

