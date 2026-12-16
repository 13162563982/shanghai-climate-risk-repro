"""Carry explicit model-family, exposure, kappa, and joint endpoint changes into the indices."""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import physical_sweep as phys
from physical_sweep import HERE, MF, ROOT, S4, model, scenarios, save, sha, utc


def main():
    out=HERE/"results/structural";out.mkdir(exist_ok=True)
    cases=scenarios(ROOT)
    selected=[n for n in cases if n.startswith(("joint_","k_","matched_","age_","residential_","business_")) or
              n in ("primary","market2019","oldD9800","no_cap","floor_3.3","floor_2.8")]
    cases={k:cases[k] for k in selected}
    cases["SVI_direct_zero"]=cases["primary"]
    def structurals():
        return cases
    phys.parameters=structurals
    phys.run(out/"physical",None)
    from index_sweep import analysis
    index=out/"index";index.mkdir(exist_ok=True)
    sig=sha(Path(__file__))+sha(HERE/"index_sweep.py")+sha(HERE/"physical_sweep.py")
    for k in cases:
        analysis(k,{},k,out/"physical"/k,index,sig)
    allrows=pd.concat([pd.read_csv(p) for p in sorted(index.glob("*/endpoints.csv"))])
    allrows.to_csv(out/"structural_endpoints.csv",index=False)
    district=[]
    for k in cases:
        d=pd.read_csv(out/"physical"/k/"district.csv")
        district.append(d.assign(case=k))
    pd.concat(district,ignore_index=True).to_csv(out/"structural_districts.csv",index=False)
    print("Structural experiments:",len(cases),flush=True)


if __name__=="__main__":main()
