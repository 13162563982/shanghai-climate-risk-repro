"""Isolate the Huangpu response threshold at fixed coast, geometry, wind, and value."""
import numpy as np
import pandas as pd
from regional_sea_level import loss,MODEL,digest
from physical_sweep import save,utc
from pathlib import Path


def main():
    start=utc()
    out=MODEL/"results/river_thresholds";out.mkdir(exist_ok=True)
    data=MODEL/"results/physical/central"
    base=pd.read_parquet(data/"events.parquet")
    districts=pd.read_csv(data/"district.csv")
    engine=loss.Projection()
    cats={n:loss.model.Catalogue(n,engine.a,engine.lock) for n in ("hist","synth")}
    _,water=loss.read_inputs()
    sid=["hist_replay","present_2023_baseline","ssp245_ar6_primary","ssp585_ar6_primary"]
    water=water[water.scenario_id.isin(sid)&water.SLA_policy.eq("outside_zero")]
    original=engine.profiles["full_defence"].copy()
    records=[]
    for shift in [-.5,-.25,0.,.25,.5]:
        label=f"shift_{shift:+.2f}";dest=out/label;dest.mkdir(exist_ok=True)
        profile={**original}
        for col in ["huangpu_trigger_twl_m","huangpu_reference_twl_m","huangpu_full_response_twl_m"]:
            profile[col]+=shift
        engine.profiles["full_defence"]=profile
        events=[base[base.profile!="full_defence"]]
        sums=[districts[districts.profile!="full_defence"]]
        for (catname,scenario),part in water.groupby(["catalog","scenario_id"]):
            cat=cats[catname];w=part.set_index("event_key").loc[cat.keys]
            engine.wind_cache.clear();engine.physical_cache.clear()
            mats,wet,deep,nb=engine.loss(cat,w.TWL_m.to_numpy(),float(w.tc_intensity_factor.iloc[0]),"full_defence")
            q=base[(base.profile=="full_defence")&(base.catalog==catname)&(base.scenario_id==scenario)].set_index("event_key").loc[cat.keys].copy()
            for k,v in zip(["wind","base_surge","interaction","total"],[mats[0],mats[1],mats[2],mats[4]]):q[k]=v.sum(axis=1)
            q["residential_loss"]=mats[4].reshape(cat.n,16,6)[:,:,0].sum(axis=1)
            q["legacy_adjusted_total"]=np.nan
            events.append(q.reset_index())
            d=districts[(districts.profile=="full_defence")&(districts.catalog==catname)&(districts.scenario_id==scenario)].copy()
            for k,v in zip(["wind","base_surge","interaction","total"],[mats[0],mats[1],mats[2],mats[4]]):
                d[k]=(v.reshape(cat.n,16,6).sum(axis=2)*cat.freq[:,None]).sum(axis=0)
            d["absolute_rank"]=d.total.rank(method="min",ascending=False)
            d["relative_rank"]=(d.total/d.exposure).rank(method="min",ascending=False)
            sums.append(d)
            records.append(dict(shift_m=shift,trigger_m=profile["huangpu_trigger_twl_m"],catalog=catname,
                scenario=scenario,wet_events=int((wet>0).sum()),wet_buildings=nb,maximum_depth_m=deep.max(),
                open_coast_unchanged=True,full_defence_eal_CNY=d.total.sum(),surge_eal_CNY=(d.base_surge+d.interaction).sum()))
        pd.concat(events,ignore_index=True).to_parquet(dest/"events.parquet",index=False,compression="zstd")
        pd.concat(sums,ignore_index=True).to_csv(dest/"district.csv",index=False)
        save(dest/"receipt.json",dict(start=start,end=utc(),exit_code=0,parameters=profile,output=digest(dest/"events.parquet")))
    pd.DataFrame(records).to_csv(out/"thresholds.csv",index=False)
    from index_sweep import analysis
    index=out/"index";index.mkdir(exist_ok=True)
    for shift in [-.5,-.25,0.,.25,.5]:
        case=f"shift_{shift:+.2f}";analysis(case,{},case,out/case,index,digest(Path(__file__))+digest(MODEL/"index_sweep.py"))
    pd.concat([pd.read_csv(p) for p in sorted(index.glob("*/endpoints.csv"))]).to_csv(out/"threshold_endpoints.csv",index=False)


if __name__=="__main__":main()
