"""Independently check scientific tables from two run roots, including all event inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd

def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("reference",type=Path);p.add_argument("repeat",type=Path);p.add_argument("--out",required=True,type=Path)
    args=p.parse_args();ref=args.reference.resolve();repl=args.repeat.resolve()
    if ref==repl:raise ValueError("Distinct run roots required")
    def inventory(folder):
        scientific={"events.parquet","district.csv","event_district.parquet","activation.csv","summary.csv"}
        return {f.relative_to(folder).as_posix() for src in (folder/"cases",folder/"forcing")
                for f in src.rglob("*") if f.is_file() and f.name in scientific}
    a,b=inventory(ref),inventory(repl)
    if a!=b:raise ValueError(f"Different inventory. Missing {sorted(a-b)[:5]}, additional {sorted(b-a)[:5]}")
    assert len(a)>=600
    rows=[]
    for rel in sorted(a):
        left,right=ref/rel,repl/rel
        h1,h2=sha(left),sha(right)
        delta=0.
        if h1!=h2:
            read=pd.read_parquet if left.suffix==".parquet" else pd.read_csv
            x,y=read(left),read(right)
            pd.testing.assert_frame_equal(x,y,check_exact=False,rtol=2e-12,atol=.0001)
            ncols=x.select_dtypes(include=["number"]).columns
            for col in ncols:
                dv=np.abs(x[col].to_numpy(float)-y[col].to_numpy(float))
                if np.any(np.isfinite(dv)):delta=max(delta,float(np.nanmax(dv)))
        rows.append(dict(product=rel,reference_sha256=h1,repeat_sha256=h2,byte_equal=h1==h2,max_numeric_abs_delta=delta))
    dest=args.out.resolve();dest.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(rows).to_csv(dest/"physical_files_compared.csv",index=False)
    result=dict(products=len(rows),byte_identical=sum(r["byte_equal"] for r in rows),tolerance=dict(relative=2e-12,absolute=1e-4),
            max_discrepancy=max(r["max_numeric_abs_delta"] for r in rows),reference_input_json=sha(ref/"inputs.json"),
            repeat_input_json=sha(repl/"inputs.json"),registered_case_count=len(list((ref/"cases").glob("*/receipt.json"))),
            other_forcing_configurations=len(list((ref/"forcing").rglob("receipt.json"))))
    (dest/"independent_physical_replay.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print(json.dumps(result))

if __name__=="__main__":main()
