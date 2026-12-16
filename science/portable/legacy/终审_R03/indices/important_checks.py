"""Detect accidental parameter-cache reuse and quantify conditioning and index identities."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
from model_io import HERE,OUT,store_csv,write_json,digest


def run(out):
    d=pd.read_csv(out/"sweep_endpoints.csv")
    controls=[]
    for view,g in d.groupby("view"):
        x=g[g.variant.eq("pure")&g.scenario.eq("ssp585")].set_index("case")
        ref=pd.read_csv(out/f"cases/42_{view}/central/endpoints.csv").query("variant=='pure' and n_paths==500 and scenario=='ssp585'").iloc[0]
        for label,names,column,relation in [
            ("changing physical parameters preserves pure housing",x.index[x.index.str.startswith(("V_HALF","TC_","SURGE_MDR"))],"HSI_p50","same"),
            ("changing HP and volatility leaves physical amount fixed",x.index[x.index.str.startswith(("HP_","VOLATILITY"))],"scenario_EAL_A","same"),
            ("housing volatility changes housing projection",x.index[x.index.str.startswith("VOLATILITY_")],"HSI_p50","changes"),
            ("wind threshold changes SSP physical projection",x.index[x.index.str.startswith("TC_IMPACT")],"scenario_EAL_A","changes"),
            ("changing rho leaves weather projection fixed",x.index[x.index.str.startswith("CFCI_TARGET")],"CRI_p50","same")]:
            delta=float(np.max(np.abs(x.loc[names,column].to_numpy()-ref[column])))
            passed=delta<1e-8 if relation=="same" else delta>1e-6
            if not passed:raise ValueError((view,label,delta))
            controls.append(dict(view=view,experiment=label,outcome=column,n=len(names),max_abs_change=delta,expected=relation,passed=passed))
    store_csv(pd.DataFrame(controls),out/"index_isolation_checks.csv")
    summarize={}
    for n in (500,1000):
        g=pd.read_csv(out/"paired_seed_stability.csv").query("n_paths==@n and scenario=='ssp585'")
        summarize[str(n)]={col:dict(low=g[col].min(),high=g[col].max(),average=g[col].mean()) for col in ["change_from_sameyear_pct","change_from_2023_pct","CCHI_p50"]}
    write_json(out/"paired_seed_ranges.json",summarize)


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,default=OUT);run(ap.parse_args().out)
