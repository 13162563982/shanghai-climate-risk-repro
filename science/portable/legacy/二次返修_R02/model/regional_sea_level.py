"""Run local AR6 water-level offsets through the S4 spatial loss and S5 index kernels."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from replay_stage import module, MF, MODEL, digest
from physical_sweep import save, utc

S4=MF/"S4-direct-R01"
loss=module("sea_level_loss",S4/"loss/run_loss.py")


def run():
    started=utc()
    source=MODEL.parent/"independent/sea_level/regional_2050.csv"
    data=pd.read_csv(source)
    out=MODEL/"results/sea_level"
    out.mkdir(parents=True,exist_ok=True)
    baseline=pd.read_parquet(MODEL/"results/physical/central/events.parquet")
    dist_base=pd.read_csv(MODEL/"results/physical/central/district.csv")
    baseline=baseline[baseline.scenario_id.isin(["hist_replay","present_2023_baseline"])]
    dist_base=dist_base[dist_base.scenario_id.isin(["hist_replay","present_2023_baseline"])]
    reg,water=loss.read_inputs()
    engine=loss.Projection()
    cat=loss.model.Catalogue("synth",engine.a,engine.lock)
    summary=[]
    for (archive,target),record in data.groupby(["archive","target"]):
        for q in ["q17","q50","q83"]:
            label=("novlm" if "novlm" in archive else "total")+"_"+target+"_"+q
            dest=out/label
            dest.mkdir(exist_ok=True)
            panels=[baseline];districts=[dist_base]
            for r in record.itertuples():
                sid=r.scenario+"_ar6_primary"
                w=water[water.SLA_policy.eq("outside_zero")&water.scenario_id.eq(sid)].set_index("event_key").loc[cat.keys]
                offset=float(getattr(r,q))/1000
                heights=w.TWL_m.to_numpy()-w.SLR_m.to_numpy()+offset
                engine.physical_cache.clear()
                for profile in loss.model.PROFILES:
                    mats,wet,deep,distinct=engine.loss(cat,heights,float(w.tc_intensity_factor.iloc[0]),profile)
                    city=pd.DataFrame(dict(wind=mats[0].sum(axis=1),base_surge=mats[1].sum(axis=1),
                        interaction=mats[2].sum(axis=1),total=mats[4].sum(axis=1)))
                    value=mats[4].reshape(cat.n,16,6)
                    city["residential_loss"]=value[:,:,0].sum(axis=1)
                    city["residential_exposure"]=engine.exposure.reshape(16,6)[:,0].sum()
                    city["exposure"]=engine.exposure.sum()
                    city["catalog"]="synth";city["scenario_id"]=sid;city["profile"]=profile
                    city["event_key"]=cat.keys;city["frequency"]=cat.freq
                    city["year"]=cat.years;city["month"]=cat.months
                    city["parent_event_key"]=w.parent_event_key.to_numpy()
                    city["legacy_adjusted_total"]=np.nan
                    np.testing.assert_allclose(city.wind+city.base_surge+city.interaction,city.total,rtol=1e-12,atol=.0001)
                    panels.append(city)
                    d=pd.DataFrame({k:np.sum(mat.reshape(cat.n,16,6).sum(axis=2)*cat.freq[:,None],axis=0)
                                    for k,mat in zip(("wind","base_surge","interaction","total"),[mats[0],mats[1],mats[2],mats[4]])})
                    d["catalog"]="synth";d["scenario_id"]=sid;d["profile"]=profile
                    d["exposure"]=engine.exposure.reshape(16,6).sum(axis=1);d["district"]=engine.a.districts
                    d["absolute_rank"]=d.total.rank(method="min",ascending=False)
                    d["relative_rank"]=(d.total/d.exposure).rank(method="min",ascending=False)
                    d["legacy_annual_adjusted_total"]=np.nan
                    districts.append(d)
                    summary.append(dict(case=label,scenario=r.scenario,profile=profile,slr_m=offset,
                        city_eal=d.total.sum(),wind_eal=d.wind.sum(),surge_contribution_eal=(d.total-d.wind).sum(),
                        wet_events=int((wet>0).sum()),wet_buildings=distinct,max_depth_m=deep.max()))
            pd.concat(panels,ignore_index=True).to_parquet(dest/"events.parquet",index=False,compression="zstd")
            pd.concat(districts,ignore_index=True).to_csv(dest/"district.csv",index=False)
            save(dest/"receipt.json",dict(source_sha=digest(source),start=started,end=utc(),exit_code=0,
                                          outputs={k:digest(dest/k) for k in ["events.parquet","district.csv"]}))
            print(label,flush=True)
    pd.DataFrame(summary).to_csv(out/"regional_eal.csv",index=False)
    from index_sweep import analysis
    index=out/"index";index.mkdir(exist_ok=True)
    sig=digest(Path(__file__))+digest(MODEL/"index_sweep.py")
    for label in dict.fromkeys(r["case"] for r in summary):
        analysis(label,{},label,out/label,index,sig)
    pd.concat([pd.read_csv(p) for p in sorted(index.glob("*/endpoints.csv"))]).to_csv(out/"regional_endpoints.csv",index=False)


if __name__=="__main__":
    run()
