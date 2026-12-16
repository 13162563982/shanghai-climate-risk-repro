"""Recompute an archived stage into an explicitly isolated R02 directory."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

MODEL = Path(__file__).resolve().parent
ROOT = MODEL.parents[1]
MF = ROOT / "planner-executor-documentations/manifests"
OUT = MODEL / "results/cold"


def module(name, filename):
    sys.path.insert(0, str(filename.parent))
    spec = importlib.util.spec_from_file_location(name, filename)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def digest(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(stage):
    dest = OUT / stage
    if dest.exists():
        if (dest/"r02_receipt.json").is_file():
            raise FileExistsError(f"Completed stage already exists: {dest}")
        unfinished=MODEL/"logs"/f"incomplete_{stage}_{time.time_ns()}"
        if dest.resolve().parent!=OUT.resolve() or unfinished.resolve().parent!=(MODEL/"logs").resolve():
            raise ValueError("Unsafe recovery path")
        dest.rename(unfinished)
    started = time.time()
    dest.mkdir(parents=True)
    script = MF / (stage + "-direct-R01")
    if stage == "S5":
        replay = module("s5_replay", script / "audit/replay.py")
        generated = dest / "generated"
        replay.rerun(generated)
        tested = []
        for path in sorted(p for p in generated.rglob("*") if p.is_file()):
            rel = path.relative_to(generated)
            archive = script / rel
            tested.append(dict(file=rel.as_posix(), sha256=digest(path), reference=digest(archive)))
        assert len(tested) >= 75
        assert all(r["sha256"] == r["reference"] for r in tested)
    elif stage == "twl":
        script = MF / "S4-direct-R01"
        twl = module("rebuild_twl",script/"twl/build_twl.py")
        twl.HERE = dest
        twl.OUT = dest / "ssp_event_twl.csv"
        sys.argv = [str(script/"twl/build_twl.py")]
        twl.main()
        tested=[dict(file=twl.OUT.name,sha256=digest(twl.OUT),reference=digest(script/"twl"/twl.OUT.name))]
        assert tested[0]["sha256"]==tested[0]["reference"]
    elif stage == "assets":
        script = MF / "S2-direct-R01"
        assets = module("build_assets", script / "assets/build_assets.py")
        assets.OUT = dest
        shutil.copytree(script / "assets/sources", dest / "sources")
        assets.main()
        tested = [dict(file="assets.parquet",sha256=digest(dest/"assets.parquet"),
                       reference=digest(script/"assets/assets.parquet"))]
        assert tested[0]["sha256"] == tested[0]["reference"]
    else:
        arguments = [sys.executable, "-B", str(ROOT/"env/bootstrap.py")]
        if stage == "S2":
            source = script / "engine"
            arguments += [str(source/"run.py"), "--asset-path", str(OUT/"assets/assets.parquet")]
        elif stage == "S1":
            source = script/"T06"
            arguments += [str(source/"compute.py")]
        else:
            source = script / "loss"
            arguments += [str(source/"run_loss.py")]
        subprocess.run([*arguments,"--out",str(dest)],cwd=ROOT,check=True)
        tested = []
        for path in sorted(p for p in dest.rglob("*") if p.is_file() and p.suffix in {".csv",".parquet"}):
            rel=path.relative_to(dest)
            tested.append(dict(file=rel.as_posix(),sha256=digest(path),reference=digest(source/rel)))
        assert tested and all(row["sha256"]==row["reference"] for row in tested)
    (dest/"r02_receipt.json").write_text(json.dumps(dict(stage=stage, started_epoch=started, finished_epoch=time.time(),files=tested),indent=2),encoding="utf-8")


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("stage",choices=["S1","assets","twl","S2","S4","S5"])
    os.environ.update(PYTHONDONTWRITEBYTECODE="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",OMP_NUM_THREADS="1",NUMBA_NUM_THREADS="8")
    run(parser.parse_args().stage)
