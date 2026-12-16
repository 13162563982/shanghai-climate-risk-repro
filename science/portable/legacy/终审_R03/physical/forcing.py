"""Recalculate isolated physical forcing, alternative sea levels and river thresholds."""
import argparse
import json
import os
from pathlib import Path
import numpy as np
import pandas as pd
from compute import HERE, ROOT, S2, S4, MAIN, COMP, Engine, cases, dump, sha, signature, stage_inputs

def run():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--coast",type=Path,required=True)
    ap.add_argument("--parameters",type=Path,required=True)
    ap.add_argument("--upstream",type=Path)
    args=ap.parse_args()
    out=args.out.resolve();folder=out/"forcing";folder.mkdir(parents=True,exist_ok=True)
    cold=args.upstream.resolve()/"results/cold" if args.upstream else None
    water=(cold/"water/ssp_event_twl.csv" if cold else S4/"twl/ssp_event_twl.csv")
    assets=(cold/"assets/assets.parquet" if cold else S2/"assets/assets.parquet")
    engine=Engine(args.coast.resolve(),water,assets,cold)
    param=args.parameters.resolve();case=cases(json.loads(param.read_text(encoding="utf-8-sig")))["central"]
    inputs=stage_inputs(engine,param,args.coast.resolve(),water,assets)
    regs=ROOT/"二次返修_R02/independent/sea_level/regional_2050.csv"
    inputs["auxiliary"]={"code":sha(__file__),"regional":sha(regs)}
    # Every auxiliary scenario uses the same SST/track catalogue and physical kernel.
    designs=[]
    for policy in engine.water.SLA_policy.unique():
        for code,scenario in engine.water[["catalog","scenario_id"]].drop_duplicates().itertuples(index=False,name=None):
            designs.append(dict(kind="forcing",name=policy+"__"+scenario,code=code,scenario=scenario,policy=policy,slr=None,shift=0.))
    for (source,target),group in pd.read_csv(regs).groupby(["archive","target"]):
        for q in ["q17","q50","q83"]:
            name=("_".join(["novlm" if "novlm" in source else "total",target,q]))
            for row in group.itertuples():
                designs.append(dict(kind="sea_level",name=name,code="synth",scenario=row.scenario+"_ar6_primary",
                                 policy="outside_zero",slr=float(getattr(row,q))/1000,shift=0.))
    for shift in [-.50,-.25,0.,.25,.50]:
        for sc in MAIN:
            designs.append(dict(kind="river",name=f"river_{shift:+.2f}",code="hist" if sc=="hist_replay" else "synth",
                                  scenario=sc,policy="outside_zero",slr=None,shift=shift))
    valid=[]
    for d in designs:
        code=d["code"];sc=d["scenario"]
        sub=folder/d["kind"]/d["name"]/sc;sub.mkdir(exist_ok=True,parents=True)
        tag=signature(dict(inputs=signature(inputs),design=d))
        rec=sub/"receipt.json"
        if rec.exists():
            old=json.loads(rec.read_text(encoding="utf8"))
            if old["signature"]==tag and all((sub/p).is_file() and sha(sub/p)==v for p,v in old["outputs"].items()):
                valid.append((d,sub));continue
        w=engine.water_group(code,sc,d["policy"],d["slr"])
        e,ds,_=engine.evaluate(case,code,sc,w,d["shift"])
        # Large sparse depth matrices have no consumers across unrelated experimental arms.
        engine.banks.clear()
        ev=pd.concat(e,ignore_index=True);dg=pd.concat(ds,ignore_index=True)
        ev.to_parquet(sub/"events.parquet",index=False,compression="zstd")
        dg.to_csv(sub/"district.csv",index=False)
        activation=[]
        for view,yr in [("asof",2023),("full",2025)]:
            for name,g in ev[ev.parent_year<=yr].groupby("profile"):
                dp=engine.profiles[name]
                trigger=dp["huangpu_trigger_twl_m"]+(d["shift"] if name=="full_defence" else 0.)
                active=g.wet_buildings.gt(0)
                a=engine.a;cat=engine.cats[code]
                # Because every profile's curve and depth are monotone, the maximum-TWL
                # event's support is exactly the union of event footprints in the view.
                peak=g.loc[g.TWL_m.idxmax()]
                activation.append(dict(view=view,profile=name,wet_events=int(active.sum()),
                     unique_wet_buildings=int(peak.wet_buildings),building_event_count=int(g.wet_buildings.sum()),
                     max_depth_m=float(g.max_depth_m.max()),max_TWL_m=float(peak.TWL_m),
                     river_trigger_m=trigger,events_above_river_trigger=int((g.TWL_m>trigger).sum())))
        pd.DataFrame(activation).to_csv(sub/"activation.csv",index=False)
        dump(rec,dict(signature=tag,design=d,effective_parameters=case,outputs={p:sha(sub/p) for p in ("events.parquet","district.csv","activation.csv")}))
        print(d["kind"],d["name"],sc,flush=True)
        valid.append((d,sub))
    counts=[];totals=[]
    for d,sub in valid:
        activation=pd.read_csv(sub/"activation.csv")
        district=pd.read_csv(sub/"district.csv")
        keys=["view","catalog","scenario_id","profile"]
        city=district.groupby(keys,as_index=False)[COMP+["exposure"]].sum()
        city["surge"]=city.base_surge+city.interaction
        city["wind_share"]=city.wind/city.total
        labels={k:d[k] for k in ("kind","name","policy","slr","shift")}
        totals.append(city.assign(**labels))
        counts.append(activation.assign(catalog=d["code"],scenario_id=d["scenario"],**labels))
    pd.concat(counts).to_csv(folder/"activation.csv",index=False)
    pd.concat(totals).to_csv(folder/"summary.csv",index=False)
    dump(folder/"inputs.json",inputs)

if __name__=="__main__":
    run()
