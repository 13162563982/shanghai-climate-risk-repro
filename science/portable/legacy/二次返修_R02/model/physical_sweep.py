"""Run the revised wind and surge vulnerability sweeps on both event catalogues."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
MF = ROOT / "planner-executor-documentations/manifests"
S2 = MF/"S2-direct-R01"
S4 = MF/"S4-direct-R01"
sys.path.insert(0,str(S2/"engine"))
import model
from scenarios import STANDARD, CATEGORIES, USES, scenarios

NAMES = ("present_2023_baseline","ssp245_ar6_primary","ssp585_ar6_primary")
PROFILES = model.PROFILES
COMPONENT = ("wind","base_surge","interaction","total")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def save(path,value):
    temp=path.with_suffix(".tmp")
    temp.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf-8")
    os.replace(temp,path)


def utc():
    return datetime.now(timezone.utc).isoformat()


def parameters():
    source=json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))
    cases={"central":dict(STANDARD)}
    for row in source["sweeps"]:
        name=row["id"]
        if name not in ("SURGE_MDR_CALIBRATION_SCALE","TC_V_HALF_BASE_SCALE","TC_IMPACT_V_THRESH","GAMMA_SVI") and not name.startswith("V_HALF_ADJ_"):
            continue
        for i,v in enumerate(row["values"]):
            c=dict(STANDARD)
            if name=="GAMMA_SVI":
                c["legacy_gamma"]=v
            elif name.startswith("V_HALF_ADJ_"):
                adj=list(c["adj"])
                adj[CATEGORIES.index(name.removeprefix("V_HALF_ADJ_"))]=v
                c["adj"]=adj
            else:
                c[{"SURGE_MDR_CALIBRATION_SCALE":"scale","TC_V_HALF_BASE_SCALE":"half","TC_IMPACT_V_THRESH":"threshold"}[name]]=v
            cases[f"{name}__{i}"]=c
    return cases


def evaluate(assets,cat,depth,case,water,code,forcing):
    ft,floors=assets.area(case)
    values=assets.valuations(case,ft,floors)
    nw,ow,sg,pold,theta=assets.vulnerability(case,floors)
    nodes=cat.velocity_nodes
    # The engine table lookup key is conditional on the velocity grid.
    # Each intensity factor therefore uses a separate cache.
    old_cache=cat.cache
    try:
        cat.cache={}
        cat.velocity_nodes=nodes*forcing
        wind=cat.wind_table(assets,case)
    finally:
        cat.velocity_nodes=nodes
        cat.cache=old_cache
    w=model.grouped_wind(assets,cat,wind,nw,ow,pold,values)
    n=cat.n
    exposure=np.bincount(assets.grp,weights=values,minlength=16*6*2).reshape(16,6,2).sum(axis=2)
    events=[]
    district=[]
    masks=PROFILES if forcing==1 else ["full_defence"]
    for profile in masks:
        # All full-defence Shanghai buildings are dry in each primary SSP; this
        # is checked against the independent S4 activation record by the caller.
        if forcing==1 and profile!="full_defence":
            ix=depth.keys(code,cat,"outside_zero",profile)
            s0,s,_=model.wet_kernel(depth.starts,depth.ends,depth.ids,depth.h,ix,
                cat.cent_idx,cat.velocity_idx,wind,nw,ow,pold,sg,theta,assets.delta,
                np.asarray(case["kappa"]),assets.grp,assets.use,floors,values,assets.ss_x,assets.ss_y,
                case["scale"]/.176,case["family"]=="tu")
        else:
            s0=s=np.zeros_like(w)
        arrays=[x.reshape(n,16,6,2).sum(axis=3) for x in (w,s0,s-s0,w+s)]
        sums={key:v.sum(axis=(1,2)) for key,v in zip(COMPONENT,arrays)}
        city=pd.DataFrame(sums)
        city["residential_loss"]=arrays[-1][:,:,0].sum(axis=1)
        city["residential_exposure"]=exposure[:,0].sum()
        city["exposure"]=exposure.sum()
        city["year"]=cat.years
        city["month"]=cat.months
        city["event_key"]=cat.keys
        city["frequency"]=cat.freq
        city["profile"]=profile
        city["parent_event_key"]=water.parent_event_key.to_numpy()
        city["scenario_id"]=water.scenario_id.iloc[0]
        city["catalog"]=code
        gamma=case.get("legacy_gamma",.15)
        alpha=np.array([assets.alpha.get(int(y),1.) for y in cat.years])
        city["legacy_adjusted_total"]=np.einsum("ed,d->e",arrays[-1].sum(axis=2),1+gamma*assets.svi)*alpha
        np.testing.assert_allclose(city.wind+city.base_surge+city.interaction,city.total,rtol=2e-12,atol=.0001)
        each=pd.DataFrame({k:(mat.sum(axis=2)*cat.freq[:,None]).sum(axis=0) for k,mat in zip(COMPONENT,arrays)})
        each["legacy_annual_adjusted_total"]=each.total*(1+gamma*assets.svi)*assets.alpha.mean()
        each["exposure"]=exposure.sum(axis=1)
        each["absolute_rank"]=each.total.rank(method="min",ascending=False).astype(int)
        each["relative_rank"]=(each.total/each.exposure).rank(method="min",ascending=False).astype(int)
        each["district"]=assets.districts
        each["profile"]=profile
        each["scenario_id"]=city.scenario_id.iloc[0]
        each["catalog"]=code
        np.testing.assert_allclose(each.total.sum(),np.dot(city.total,city.frequency),rtol=1e-12,atol=.001)
        events.append(city)
        district.append(each)
    return pd.concat(events),pd.concat(district)


def run(folder,only):
    folder.mkdir(parents=True,exist_ok=True)
    cold=HERE/"results/cold"
    waterfile=cold/"twl/ssp_event_twl.csv"
    assetfile=cold/"assets/assets.parquet"
    water=pd.read_csv(waterfile,float_precision="round_trip")
    water=water[water.SLA_policy.eq("outside_zero") & water.scenario_id.isin(("hist_replay",*NAMES))]
    activation=pd.read_csv(S4/"loss/activation.csv")
    dry=activation[activation.scenario_id.isin(("hist_replay",*NAMES)) &
                   activation.SLA_policy.eq("outside_zero") & activation.configuration.eq("C")]
    assert len(dry)==4 and dry.wet_events.eq(0).all() and dry.unique_wet_buildings.eq(0).all()
    lock=model.Locked()
    a=model.Buildings(lock,assetfile)
    depth=model.Depths()
    cats={name:model.Catalogue(name,a,lock) for name in ("hist","synth")}
    cases=parameters()
    handles={p.relative_to(ROOT).as_posix():sha(p) for p in [
        Path(__file__),S2/"engine/model.py",S2/"engine/scenarios.py",waterfile,assetfile,
        S4/"loss/activation.csv",model.T06/"defense_profile_event_depths.parquet",
        model.T06/"event_depth_index.parquet",model.T06/"depth_vectors.parquet", ROOT/"config/sensitivity_sweep.json"]}
    handles.update(lock.hashes)
    # A restart can reuse only receipts with these identical file bindings.
    signature=hashlib.sha256(json.dumps(handles,sort_keys=True).encode()).hexdigest()
    save(folder/"inputs.json",handles)
    selected=only or list(cases)
    for key in selected:
        case=cases[key]; base=folder/key;base.mkdir(exist_ok=True)
        receipt=base/"receipt.json"
        if receipt.exists():
            previous=json.loads(receipt.read_text(encoding="utf-8"))
            if previous["input_signature"]==signature and all(sha(base/k)==v for k,v in previous["outputs"].items()):
                continue
        started=utc()
        city=[]; district=[]
        for (code,scenario),part in water.groupby(["catalog","scenario_id"],sort=False):
            cat=cats[code]
            part=part.set_index("event_key",verify_integrity=True).loc[cat.keys]
            np.testing.assert_allclose(cat.freq,part.frequency,atol=1e-16,rtol=0)
            records,rows=evaluate(a,cat,depth,case,part,code,float(part.tc_intensity_factor.iloc[0]))
            city.append(records);district.append(rows)
        full=pd.concat(city,ignore_index=True)
        bydist=pd.concat(district,ignore_index=True)
        full.to_parquet(base/"events.parquet",index=False,compression="zstd")
        bydist.to_csv(base/"district.csv",index=False)
        save(receipt,dict(case=key,effective=case,start=started,end=utc(),exit_code=0,
                          outputs={k:sha(base/k) for k in ["events.parquet","district.csv"]},input_signature=signature))
        print(key,len(full),flush=True)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--out",type=Path,default=HERE/"results/physical")
    ap.add_argument("--only",nargs="+")
    args=ap.parse_args()
    run(args.out.resolve(),args.only)
