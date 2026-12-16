"""Matched family and year resampling of SSP-minus-present losses and rank changes."""
import argparse
import numpy as np
import pandas as pd
from pathlib import Path
from analyse import NBOOT, SEED, VIEWS, annual_blocks, safe_ratio, summary

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",type=Path,required=True)
    root=p.parse_args().out
    city=pd.read_parquet(root/"cases/central/events.parquet").query("catalog=='synth'")
    district=pd.read_parquet(root/"cases/central/event_district.parquet").query("catalog=='synth'")
    groups=["ssp245_ar6_primary","ssp585_ar6_primary"]
    rows=[]
    for view,end in VIEWS.items():
        data=city[city.parent_year<=end];d=district[district.parent_year<=end];ny=end-1945+1
        family=np.sort(data.parent_event_key.unique())
        year=np.array([int(f[:4]) for f in family])
        rng=np.random.default_rng(SEED)
        samples={"paired_parent_families":rng.multinomial(len(family),np.ones(len(family))/len(family),size=NBOOT),
              "calendar_years_including_zeros":annual_blocks(rng,ny,1)[:,year-1945],
              "5_year_circular_blocks":annual_blocks(rng,ny,5)[:,year-1945]}
        block=data.groupby(["profile","scenario_id","parent_event_key"])[["total","wind"]].sum()/(ny*11)
        panel=d.groupby(["profile","scenario_id","parent_event_key","district"]).total.sum().unstack()/(ny*11)
        exp=d.groupby("district").exposure.first().loc[panel.columns].to_numpy()
        for profile in data.profile.unique():
            base=block.loc[(profile,"present_2023_baseline")].loc[family]
            dist0=panel.loc[(profile,"present_2023_baseline")].loc[family]
            for variant in groups:
                sc=block.loc[(profile,variant)].loc[family]; dist1=panel.loc[(profile,variant)].loc[family]
                for name,W in samples.items():
                    a,b=W@base.to_numpy(), W@sc.to_numpy()
                    def append(metric,values,where="city"):
                        rows.append(dict(view=view,profile=profile,scenario=variant,resampling=name,district=where,
                                     statistic=metric,**summary(values)))
                    append("SSP_minus_reference_EAL_CNY",b[:,0]-a[:,0])
                    append("SSP_minus_reference_fraction",safe_ratio(b[:,0]-a[:,0],a[:,0]))
                    append("SSP_minus_reference_wind_share",safe_ratio(b[:,1],b[:,0])-safe_ratio(a[:,1],a[:,0]))
                    m0=W@dist0.to_numpy(); m1=W@dist1.to_numpy()
                    for label,t0,t1 in [("absolute",m0,m1),("relative",m0/exp,m1/exp)]:
                        rank=lambda z:np.argsort(np.argsort(-z,axis=1,kind="stable"),axis=1,kind="stable")+1
                        delta=rank(t1)-rank(t0)
                        for j,loc in enumerate(panel.columns):append("SSP_minus_reference_"+label+"_rank",delta[:,j],loc)
    frame=pd.DataFrame(rows)
    frame.to_csv(root/"paired_catalogue_scenario_effects.csv",index=False)
    print(len(frame),"paired scenario comparisons")

if __name__=="__main__":main()
