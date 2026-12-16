"""Resolve conda/pip binary overlaps in a dedicated fresh environment before installing locked wheels."""
from pathlib import Path
import argparse
import csv
import hashlib
import shutil
import sys
import sysconfig
import zipfile
from importlib.metadata import PathDistribution
from packaging.utils import canonicalize_name, parse_wheel_filename

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--wheels",required=True,type=Path)
    p.add_argument("--lock",type=Path,required=True)
    a=p.parse_args()
    site=Path(sysconfig.get_paths()["purelib"]).resolve()
    prefix=Path(sys.prefix).resolve()
    if not (prefix/"conda-meta/history").is_file() or not site.is_relative_to(prefix):
        raise ValueError("Run inside the dedicated conda environment after conda create.")
    hashes={r.split("sha256:")[-1].strip() for r in a.lock.read_text().splitlines() if "sha256:" in r}
    for wheel in sorted(a.wheels.glob("*.whl")):
        with wheel.open("rb") as f:actual=hashlib.file_digest(f,"sha256").hexdigest()
        if actual not in hashes:continue
        name,version,*_=parse_wheel_filename(wheel.name)
        with zipfile.ZipFile(wheel) as z:
            inventory=set(z.namelist())
            for member in sorted(inventory):
                if not member.endswith(".pyd"):continue
                f=(site/member).resolve();f.relative_to(site)
                stem=f.name.split(".")[0]
                for old in f.parent.glob(stem+".*.pyd"):
                    old.resolve().relative_to(site)
                    if old.relative_to(site).as_posix() not in inventory:
                        print("Remove superseded binary",old.relative_to(site))
                        old.unlink()
        for info in site.glob("*.dist-info"):
            info.resolve().relative_to(site)
            metadata=PathDistribution(info)
            label=metadata.metadata.get("Name")
            if label and canonicalize_name(label)==name and metadata.version!=str(version):
                print("Remove superseded installation metadata",info.name)
                shutil.rmtree(info)
if __name__=="__main__":main()

