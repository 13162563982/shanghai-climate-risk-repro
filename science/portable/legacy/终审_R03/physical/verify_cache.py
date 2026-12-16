"""Exercise a stale checkpoint, changed calibration, and a complete case regenerated after interruption."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pandas as pd
from upstream import ROOT, digest

HERE=Path(__file__).resolve().parent
def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--coast",required=True,type=Path);ap.add_argument("--parameters",required=True,type=Path)
    ap.add_argument("--reference",required=True,type=Path);ap.add_argument("--out",required=True,type=Path)
    ap.add_argument("--upstream",type=Path)
    args=ap.parse_args();ref=args.reference.resolve();out=args.out.resolve()
    if out==ref or out.parent==ref:raise ValueError("Requires a separate diagnostics directory")
    case=out/"cases/central";case.mkdir(parents=True,exist_ok=True)
    baseline=json.loads(args.parameters.read_text(encoding="utf8"))
    candidate=out/"changed_parameters.json"
    change=json.loads(json.dumps(baseline))
    wind=change["selected_parameters"]["wind_half_multiplier"]
    change["selected_parameters"]["wind_half_multiplier"]=.95 if wind!=.95 else 1.05
    change["controlled_test"]=True
    candidate.write_text(json.dumps(change,ensure_ascii=False,indent=2),encoding="utf8")
    command=[sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(HERE/"compute.py"),"--out",str(out),
             "--coast",str(args.coast.resolve()),"--only","central"]
    if args.upstream:command+=["--upstream",str(args.upstream.resolve())]
    def invoke(parameters):
        proc=subprocess.run([*command,"--parameters",str(parameters.resolve())],capture_output=True,text=True,
               errors="replace",env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1","OPENBLAS_NUM_THREADS":"1","OMP_NUM_THREADS":"1"})
        if proc.returncode:raise RuntimeError(proc.stdout[-1000:]+"\n"+proc.stderr[-4000:])
        return dict(stdout=proc.stdout[-180:],receipt=json.loads((case/"receipt.json").read_text(encoding="utf8")))
    for n in ["events.parquet","district.csv","event_district.parquet","receipt.json"]:
        shutil.copy2(ref/"cases"/"central"/n,case/n)
    first=invoke(candidate)
    if "verified existing" in first["stdout"]:raise AssertionError("Changed calibration was skipped")
    old=pd.read_parquet(ref/"cases/central/events.parquet")
    new=pd.read_parquet(case/"events.parquet")
    delta=(new.wind-old.wind).abs().max()
    if delta<=0:raise AssertionError("Changed parameter produced identical winds")
    first_digest=digest(case/"events.parquet")
    with (case/"district.csv").open("wb") as f:
        f.write(b"incomplete")
    second=invoke(candidate)
    if "verified existing" in second["stdout"] or digest(case/"events.parquet")!=first_digest:
        raise AssertionError("Truncated result was not regenerated consistently")
    third=invoke(candidate)
    if "verified existing" not in third["stdout"]:raise AssertionError("Valid receipt was not reused")
    final=invoke(args.parameters)
    if "verified existing" in final["stdout"]:raise AssertionError("Restored parameter incorrectly skipped")
    pd.testing.assert_frame_equal(pd.read_parquet(case/"events.parquet"),old,check_exact=True)
    result=dict(physical_case="central",original=wind,changed=change["selected_parameters"]["wind_half_multiplier"],
                maximum_event_wind_change_CNY=float(delta),invalidation_on_parameter_change=True,
                truncated_output_recomputed=True,restored_scientific_values_match=True,verified_resume=True,
                changed_input_signature=first["receipt"]["input_signature"],restored_input_signature=final["receipt"]["input_signature"],
                parameter_decision_sha=digest(args.parameters),reference_events_sha=digest(ref/"cases/central/events.parquet"))
    (out/"verification.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print(json.dumps(result),flush=True)

if __name__=="__main__":main()
