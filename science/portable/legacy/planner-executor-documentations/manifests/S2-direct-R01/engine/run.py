"""Run S2 event and district revaluation from locked building and hazard identities.

Usage from package root:
  env/run.ps1 planner-executor-documentations/manifests/S2-direct-R01/engine/run.py
  Add --only primary joint_01 matched_tu_primary_25.7 --out <empty-path> for replay.
"""
import argparse
import hashlib
import json
import time
from datetime import datetime,timezone
from pathlib import Path

import numpy as np
import pandas as pd

from scenarios import DEFAULT_K, USES, scenarios
from model import A08, HERE, POLICIES, PROFILES, ROOT, S1, T06, Buildings, Catalogue, Depths, Locked, check, digest, grouped_wind, wet_kernel

KEY_COLS=["scenario_id","catalog","SLA_policy","profile"]
COMP=["wind_cny","base_surge_cny","interaction_cny","surge_cny","total_cny"]
PANEL_CASES={"primary","primary_adjusted","legacy_assets_adjusted","legacy_assets_direct","legacyD_rebuild_res",
             "age_legacy","age_mix","age_reverse","market2019","oldD9800","business9800","joint_01","matched_tu_primary_25.7","matched_sealed_primary_25.7"}
CORRIDOR_CASES={"primary","age_reverse","age_legacy","age_mix"}

def put(path,d):
    path.write_text(json.dumps(d,ensure_ascii=False,allow_nan=False,indent=2),encoding="utf-8")

def panel_frame(cat,info,components,exposure,districts):
    n=len(cat.keys)
    g=len(districts)*len(USES)
    columns={k:v for k,v in zip(KEY_COLS,info)}
    columns.update(event_key=np.repeat(cat.keys,n and g),frequency=np.repeat(cat.freq,g),
                   year=np.repeat(cat.years,g),month=np.repeat(cat.months,g),
                   district=np.tile(np.repeat(districts,len(USES)),n),use=np.tile(USES,n*len(districts)),
                   exposure_cny=np.tile(exposure.reshape(g,2).sum(axis=1),n))
    for c,v in components.items():columns[c]=v.reshape(n,g,2).sum(axis=2).reshape(-1)
    return pd.DataFrame(columns)

def annual_frame(cat, info, components,exposure,assets,corridor=False):
    nd=len(assets.districts);n=len(cat.keys)
    ex=exposure.reshape(nd,len(USES),2)
    accum={k:v.reshape(n,nd,len(USES),2) for k,v in components.items()}
    if corridor:
        ex=ex[:,:,1:]
        accum={k:v[:,:,:,1:] for k,v in accum.items()}
    result=pd.DataFrame({"district":assets.districts,"exposure_cny":ex.sum(axis=(1,2))})
    for k,v in accum.items():result[k]=np.sum(v.sum(axis=(2,3))*cat.freq[:,None],axis=0)
    result.loc[len(result)]=["全市",*result.iloc[:,1:].sum().tolist()]
    for k,v in zip(KEY_COLS,info):result[k]=v
    result["eal_over_exposure"]=result.total_cny.div(result.exposure_cny.replace(0,np.nan))
    result["wind_share"]=result.wind_cny.div(result.total_cny.replace(0,np.nan))
    result["surge_share"]=result.surge_cny.div(result.total_cny.replace(0,np.nan))
    return result

def calculate(assets,cat,depth,code,policy,key,case,out,annual,corridor,activation,full_traces=False):
    ft,fl=assets.area(case)
    value=assets.valuations(case,ft,fl)
    nw,ow,ss,pold,theta=assets.vulnerability(case,fl)
    table=cat.wind_table(assets,case)
    W=grouped_wind(assets,cat,table,nw,ow,pold,value)
    exposure=np.bincount(assets.grp,weights=value,minlength=len(assets.grp_dist))
    # S1 T06 (EAL) used period mean alpha. Historical C05 uses the event year.
    # Both are reconstructed from the same raw direct-loss panel.
    if case["modifier"]: adj=np.repeat(assets.adj_mean,12)[None,:]
    else:adj=1.
    rows=[]
    wanted=PROFILES if key!="primary" else [*PROFILES,"legacy_nodef","legacy_full"]
    for profile in wanted:
        did=depth.keys(code,cat,policy,profile)
        if np.array_equal(depth.starts[did],depth.ends[did]):
            S0=S=np.zeros_like(W);counts=np.zeros((4,3),dtype=int)
        else:
            S0,S,counts=wet_kernel(depth.starts,depth.ends,depth.ids,depth.h,did,
                cat.cent_idx,cat.velocity_idx,table,nw,ow,pold,ss,theta,assets.delta,
                np.asarray(case["kappa"]),assets.grp,assets.use,fl,value,assets.ss_x,assets.ss_y,
                case["scale"]/.176,case["family"]=="tu")
        info=[key,code,policy,profile]
        components=dict(zip(COMP,[W*adj,S0*adj,(S-S0)*adj,S*adj,(W+S)*adj]))
        annual.append(annual_frame(cat,info,components,exposure,assets))
        if key in CORRIDOR_CASES:corridor.append(annual_frame(cat,info,components,exposure,assets,corridor=True))
        if key in PANEL_CASES or full_traces:
            rows.append(panel_frame(cat,info,components,exposure,assets.districts))
        for ci,name in enumerate(("low_rise","mid_rise","high_rise","nonres_D")):
            activation.append(dict(zip(KEY_COLS,info),surge_class=name,wet_building_events=int(counts[ci,0]),
                wet_and_positive_wind_mdr=int(counts[ci,1]),effective_depth_over_4m=int(counts[ci,2])))
    if rows:
        panel=pd.concat(rows,ignore_index=True)
        storage=out/"event_panels"
        panel.to_parquet(storage/f"{key}__{code}__{policy}.parquet",compression="zstd",index=False)
        if key in ("primary","legacy_assets_direct") and code=="hist" and policy=="outside_zero":
            m=panel[panel.profile.eq("full_defence")].copy()
            for c in COMP:
                m[c+"_C05_adjusted"]=m[c]*(1+.15*m.district.map(dict(zip(assets.districts,assets.svi))))*m.year.map(assets.alpha).fillna(1.)
            metrics=COMP+[c+"_C05_adjusted" for c in COMP]
            # C05 month panel records event-bearing months in the historical catalogue.
            sums=m.groupby(["year","month","district"],as_index=False)[metrics].sum()
            count=m.groupby(["year","month","district"]).event_key.nunique().rename("n_events")
            sums=sums.merge(count,on=["year","month","district"],validate="one_to_one")
            sums.to_csv(out/f"monthly_{key}.csv",index=False,encoding="utf-8-sig")

def attribution(frame):
    use=frame[frame.profile.isin(PROFILES)]
    idx=["scenario_id","catalog","SLA_policy","district"]
    t=use.pivot(index=idx,columns="profile",values="total_cny");w=use.pivot(index=idx,columns="profile",values="wind_cny")
    s=use.pivot(index=idx,columns="profile",values="surge_cny")
    A,B,C=[t[p] for p in PROFILES]
    np.testing.assert_array_equal(w.iloc[:,0],w.iloc[:,1])
    np.testing.assert_array_equal(w.iloc[:,1],w.iloc[:,2])
    np.testing.assert_allclose((A-B)+(B-C),A-C,atol=.005,rtol=1e-11)
    return pd.DataFrame(dict(A_total_cny=A,B_total_cny=B,C_total_cny=C,A_surge_cny=s.nodef,
        coastal_avoided_cny=A-B,river_conditional_avoided_cny=B-C,total_avoided_cny=A-C,
        pct_A_total=100*(A-C)/A.replace(0,np.nan),pct_A_surge=100*(A-C)/s.nodef.replace(0,np.nan))).reset_index()

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=HERE)
    parser.add_argument("--only",nargs="+")
    parser.add_argument("--asset-path",type=Path,default=HERE.parent/"assets/assets.parquet")
    args=parser.parse_args()
    time0=time.monotonic()
    out=args.out.resolve();out.mkdir(exist_ok=True,parents=True)
    check(not (out/"annual_district.csv").exists(),"output already contains completed run")
    (out/"event_panels").mkdir(exist_ok=True)
    locked=Locked()
    allscenarios=scenarios(ROOT); chosen=args.only or list(allscenarios)
    check(len(set(chosen))==len(chosen) and all(k in allscenarios for k in chosen),"invalid cases")
    put(out/"scenario_registry.json",{k:allscenarios[k] for k in chosen})
    check((args.asset_path).is_file(),"missing S2 asset table")
    print("load asset",flush=True)
    assets=Buildings(locked,args.asset_path)
    print("reading S1 sparse depths",flush=True)
    meta=json.loads((S1/"T08/independent_checks.json").read_text())
    for fname in ["asset_index.parquet","district_assets.csv","defense_profile_event_depths.parquet","event_depth_index.parquet","depth_vectors.parquet"]:
        locked.s1file(T06/fname,meta["reproduced_output_hashes"][fname])
    depth=Depths()
    annual=[];corridor=[];activation=[]
    for code in ["hist","synth"]:
        cat=Catalogue(code,assets,locked)
        print(code,"centroids",cat.cent_count,"distinct intensities",len(cat.velocity_nodes),flush=True)
        for i,key in enumerate(chosen):
            case=allscenarios[key]
            for policy in POLICIES if key=="primary" else POLICIES[:1]:
                calculate(assets,cat,depth,code,policy,key,case,out,annual,corridor,activation,full_traces=bool(args.only))
            if i%10==0 or i+1==len(chosen):print(code,i+1,"/",len(chosen),key,"elapsed",round(time.monotonic()-time0,1),flush=True)
    annual=pd.concat(annual,ignore_index=True)
    np.testing.assert_allclose(annual.wind_cny+annual.surge_cny,annual.total_cny,rtol=2e-12,atol=.01)
    np.testing.assert_allclose(annual.base_surge_cny+annual.interaction_cny,annual.surge_cny,rtol=2e-12,atol=.01)
    check(not annual.duplicated(KEY_COLS+["district"]).any(),"duplicate EAL key")
    annual.to_csv(out/"annual_district.csv",index=False,encoding="utf-8-sig")
    attribution(annual).to_csv(out/"defense_attribution.csv",index=False,encoding="utf-8-sig")
    if corridor:
        pd.concat(corridor,ignore_index=True).to_csv(out/"corridor_annual.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(activation).to_csv(out/"wet_wind_support.csv",index=False)
    put(out/"calculation_record.json",dict(status="PASS",completed_utc=datetime.now(timezone.utc).isoformat(),
        elapsed_seconds=time.monotonic()-time0,archive_inputs=locked.hashes,
        assets_sha256=digest(args.asset_path),total_scenarios=len(chosen),annual_rows=len(annual),
        WP3_TDR_vhalf=assets.wp3,corridor_definition="positive fixed S1 revised defended OSM template; identical asset subset for all compared profiles",
        Tu_boundary="0 is dry; 0<h<0.5 first class, left closed at 0.5 through 2.5; exactly 3 retains the single affected floor; >3 two affected floors, capped by actual floors",
        output_metrics="event panels are CNY/event; annual figures are CNY/year summed with each catalogue frequency once. 2019 replacement unless price branch selects legacy market; adjusted annual uses mean alpha, adjusted C05 monthly uses event year."))
    print("complete",len(annual),flush=True)

if __name__=="__main__":main()
