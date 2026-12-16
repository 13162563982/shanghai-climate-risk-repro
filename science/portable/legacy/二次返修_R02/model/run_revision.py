"""One entry point for the revised scientific chain; execute through env/run.ps1."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from replay_stage import MODEL,ROOT,MF,digest


def write(p,value):
    tmp=p.with_suffix(".tmp")
    tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False),encoding="utf8")
    os.replace(tmp,p)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--verify-only",action="store_true")
    opts=ap.parse_args()
    results=MODEL/"results";cold=results/"cold";logs=MODEL/"logs"
    logs.mkdir(exist_ok=True)
    scripts={p.name:digest(p) for p in sorted(MODEL.glob("*.py"))}
    settings=json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]
    levels=[f"{r['id']}__{i}" for r in settings for i in [0,2,4]]
    phy=[k for k in levels if k.startswith(("TC_","V_HALF_","GAMMA_SVI","SURGE_MDR"))]
    tasks=[
        ("wind","rebuild_wind.py",[],cold/"wind/r02_receipt.json"),
        ("exposure","rebuild_exposure.py",[],cold/"exposure/r02_receipt.json"),
        ("river_geometry",MF/"S1-direct-R01/T05/build_templates.py",["--out",str(cold/"templates")],cold/"templates/execution_manifest.json"),
        ("event_water","rebuild_water.py",[],cold/"water/r02_receipt.json"),
        *[(n,"replay_stage.py",[n],cold/n/"r02_receipt.json") for n in ("S1","assets","S2")],
        ("S3","rebuild_calibration.py",[],cold/"S3/r02_receipt.json"),
        *[(n,"replay_stage.py",[n],cold/n/"r02_receipt.json") for n in ("twl","S4","S5")],
        ("physical_sweep","physical_sweep.py",[],results/"physical/GAMMA_SVI__4/receipt.json"),
        ("index_sweep","index_sweep.py",[],results/"index/FRI_WEIGHT_GAP__4/receipt.json"),
        ("independent_physical","physical_sweep.py",["--out",str(results/"independent_physical"),"--only","central",*phy],
            results/"independent_physical/GAMMA_SVI__4/receipt.json"),
        ("independent_index","index_sweep.py",["--physical",str(results/"independent_physical"),"--out",str(results/"independent_index"),
            "--only","central",*levels],results/"independent_index/FRI_WEIGHT_GAP__4/receipt.json"),
        ("structure","structural_sweep.py",[],results/"structural/structural_endpoints.csv"),
        ("regional_slr","regional_sea_level.py",[],results/"sea_level/regional_endpoints.csv"),
        ("river_threshold","river_thresholds.py",[],results/"river_thresholds/threshold_endpoints.csv"),
        ("external_proxies","land_price_checks.py",[],results/"proxy_tests/comparison.csv"),
        ("publication","publish.py",[],results/"publication/table9.csv")]
    env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1","MKL_NUM_THREADS":"1","NUMBA_NUM_THREADS":"8"}
    records=[]
    for name,src,args,marker in tasks:
        path=src if isinstance(src,Path) else MODEL/src
        start=time.time()
        run_now=not opts.verify_only and (not marker.exists() or name in ("physical_sweep","index_sweep","independent_physical","independent_index","publication"))
        if run_now:
            with (logs/(name+"_entrypoint.log")).open("w",encoding="utf8") as f:
                proc=subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(path),*args],
                    cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
            if proc.returncode:
                raise RuntimeError(f"{name} failed; see {logs/(name+'_entrypoint.log')}")
        if not marker.is_file():raise FileNotFoundError(marker)
        records.append(dict(stage=name,script=path.relative_to(ROOT).as_posix(),script_sha256=digest(path),
                 completion_record=marker.relative_to(MODEL).as_posix(),record_sha256=digest(marker),
                 status="executed" if run_now else "existing_record",started_epoch=start,ended_epoch=time.time()))
        print(name,records[-1]["status"],flush=True)
    for stage in ("S1","assets","S2","S3","S4","S5","twl"):
        receipt=json.loads((cold/stage/"r02_receipt.json").read_text(encoding="utf8"))
        prefix=cold/stage/("generated" if stage=="S5" else "")
        for item in receipt["files"]:
            assert digest(prefix/item["file"])==item["sha256"],(stage,item["file"])
    geom=cold/"templates"
    original_geom=MF/"S1-direct-R01/T05"
    for p in geom.iterdir():
        if p.suffix in {".npy",".parquet"}:
            assert digest(p)==digest(original_geom/p.name),p
    for key in ("events.parquet","district.csv"):
        for param in ["central",*phy]:
            assert digest(results/"physical"/param/key)==digest(results/"independent_physical"/param/key)
    for param in ["central",*levels]:
        assert digest(results/"index"/param/"endpoints.csv")==digest(results/"independent_index"/param/"endpoints.csv")
    if opts.verify_only:
        subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(MODEL/"publish.py")],cwd=ROOT,env=env,check=True)
    write(results/"run_revision_receipt.json",dict(stages=records,scripts=scripts,mode="verification" if opts.verify_only else "resume_or_full",
         scientific_reuse="Stages verifying exact input/output matches can reuse the frozen equivalent at the legacy reader path. Wind compares keyed trajectories, frequencies and full sparse fields as HDF5 container bytes may differ.",
         trials=85,independent_trials=51,seed=42))


if __name__=="__main__":
    main()
