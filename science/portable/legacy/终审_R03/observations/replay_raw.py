"""Recompute observation diagnostics from the project archive without refreshing online source records."""
import argparse
import importlib
import json
from pathlib import Path
import shutil
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
SRC=ROOT/"二次返修_R02/evidence/src"
sys.path.insert(0,str(SRC))
import common

def run():
    p=argparse.ArgumentParser()
    p.add_argument("experiment",choices=["catalogue","cma_wind","wind","tang","tide_process","sar"])
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args();d=a.out.resolve();d.mkdir(exist_ok=True,parents=True)
    common.OUT=d
    def frozen_fetch(url,path,expected_md5=None):
        if not path.is_file():raise RuntimeError("Unavailable in frozen source inventory: "+url)
        if expected_md5 and common.digest(path,"md5")!=expected_md5:raise ValueError(path)
        return dict(url=url,local_file=path.relative_to(common.BASE).as_posix(),bytes=path.stat().st_size,
                    sha256=common.digest(path),publisher_md5=expected_md5 or "",verification="frozen local source")
    common.fetch=frozen_fetch
    mod=importlib.import_module(a.experiment)
    if a.experiment=="sar":
        # Only raster cutouts and the STAC response records are needed for the orbit pairing.
        # Original support comparison uses sealed D20 event depths; R03 reevaluates this cell below.
        store=d/"sar_material";store.mkdir(exist_ok=True)
        for f in (common.RAW/"sentinel1_cutouts").iterdir():
            if f.is_file() and not (store/f.name).exists():shutil.copyfile(f,store/f.name)
        mod.STORE=store
        items=[json.loads(f.read_bytes()) for f in store.glob("*.json")]
        mod.search=lambda collection,dates,point=None:[f for f in items if f.get("collection")==collection]
    mod.main()
    if a.experiment=="sar":
        original=d/"sar_model_support.csv";original.replace(d/"sar_model_support_R02_geometry.csv")
if __name__=="__main__":run()

