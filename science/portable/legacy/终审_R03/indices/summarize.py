"""Verify component closure, build the 85-trial register and manuscript-facing score tables."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from model_io import HERE, OUT, ROOT, digest, store_csv, write_json
from projections import MAIN, protocol


def summarize(out,physical):
    central=set(protocol()[0][0:1])
    order=[x[0] for x in protocol()[1:]]
    configs=json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]
    registers=[];all_rows=[];sensitivity=[]
    for v in ("asof","full"):
        location=out/"cases"/f"42_{v}"
        centre=pd.read_csv(location/"central/endpoints.csv").query("n_paths==500")
        for name in order:
            p=location/name/"endpoints.csv";rec=json.loads(p.with_name("receipt.json").read_text(encoding="utf8"))
            assert digest(p)==rec["outputs"]["endpoints.csv"]
            f=pd.read_csv(p)
            assert len(f)==9 and len(f.drop_duplicates(["scenario","variant"]))==9
            np.testing.assert_allclose(f.target_rho,f.achieved_rho,atol=.001,rtol=0)
            q=f.query("variant=='pure'").set_index("scenario")
            pure=q.HSI_p50.to_numpy()
            np.testing.assert_allclose(pure,pure[0],rtol=0,atol=1e-10)
            physics=next(e[2] for e in protocol() if e[0]==name)
            ed=pd.read_csv(physical/physics/"district.csv")
            for sc,r in q.iterrows():
                sid={"baseline":"present_2023_baseline","ssp245":"ssp245_ar6_primary","ssp585":"ssp585_ar6_primary"}[sc]
                shell=ed[(ed.view==v)&(ed.scenario_id==sid)&(ed.catalog=="synth")]
                for pro,key in [("A","nodef"),("B","coastal_crest_only"),("C","full_defence")]:
                    np.testing.assert_allclose(r["scenario_EAL_"+pro],shell.loc[shell.profile==key,"total"].sum(),rtol=2e-12,atol=.001)
            registers.append(dict(view=v,setting=name,physical_case=physics,passed=True,rows=len(f),signature=rec["signature"],source_sha256=rec["physical_input"],result_sha256=digest(p)))
            all_rows.append(f)
        data=pd.concat(all_rows[-85:],ignore_index=True)
        q=data.query("variant=='pure' and scenario=='baseline'").copy()
        for config in configs:
            name=config["id"];group=q[q.case.str.startswith(name+"__")]
            if len(group)!=5:raise ValueError(name)
            if name in ("HP_LAMBDA","VOLATILITY_WINDOW","FRI_WEIGHT_GAP"):metric="HSI_p50"
            elif name.startswith(("CFI_","CRI_")):metric="CRI_p50"
            elif name=="CFCI_TARGET_RHO":metric="CCHI_p50"
            else:metric="present_EAL_A"
            bench=centre.query("variant=='pure' and scenario=='baseline'")[metric].item()
            delta=100*(group[metric]/bench-1)
            sensitivity.append(dict(view=v,parameter=name,historical_settings=json.dumps(config.get("values",config.get("values_tuples"))),
                          outcome=metric,baseline=bench,low=group[metric].min(),high=group[metric].max(),
                          min_deviation_pct=delta.min(),max_deviation_pct=delta.max()))
    store_csv(pd.DataFrame(registers),out/"sweep_register.csv")
    store_csv(pd.concat(all_rows,ignore_index=True),out/"sweep_endpoints.csv")
    store_csv(pd.DataFrame(sensitivity),out/"table9_summary.csv")
    rows=[]
    for folder in sorted((out/"cases").glob("*_asof")):
        t=pd.read_csv(folder/"central/endpoints.csv")
        rows.append(t.loc[t.variant=="pure",["seed","n_paths","scenario","CCHI_p50","change_from_sameyear_pct","change_from_2023_pct"]])
    mc=pd.concat(rows,ignore_index=True)
    store_csv(mc,out/"paired_seed_stability.csv")
    mids=pd.read_csv(out/"cases/42_asof/central/endpoints.csv").query("n_paths==500")
    contrast=[]
    for name in ("central","NBS_linked_price","land_cover_observed","land_recent_trend","neutral_hazard_drift","fixed_loss_severity","tail_origin_support"):
        trial=pd.read_csv(out/f"cases/42_asof/{name}/endpoints.csv").query("n_paths==500 and scenario=='ssp585'")
        contrast.append(trial[["case","view","scenario","variant","observed_rho","ci025","ci975","CRI_p50","HSI_p50","CCHI_p50","change_from_2023_pct","change_from_sameyear_pct"]])
    store_csv(pd.concat(contrast,ignore_index=True),out/"asof_ssp585_contrasts.csv")
    hist=pd.read_csv(out/"cases/42_asof/central/conditional_parameters.csv")
    section=[]
    for r in hist.itertuples():
        section.append(dict(scenario=r.scenario,E_origin=r.E_last,V_origin=r.V_last,E_saturated_pathyear_fraction=r.E_ceiling_fraction,V_saturated_pathyear_fraction=r.V_ceiling_fraction,
                          E_drift=r.E_growth_per_year,V_drift=r.V_growth_per_year))
    store_csv(pd.DataFrame(section),out/"saturation.csv")
    write_json(out/"index_summary_receipt.json",dict(settings=85,views=2,rows=len(pd.concat(all_rows)),n_seed_replicates=mc.seed.nunique(),
        district_to_city_EAL="Every level, both catalogues and A/B/C, all three scenarios",origin="2023-12 conditional reconstruction",
        scope="The single-location price workbook and several gridded dynamic series lack authentic contemporaneous release snapshots."))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=OUT);p.add_argument("--physical",type=Path,default=MAIN)
    a=p.parse_args();summarize(a.out,a.physical)
