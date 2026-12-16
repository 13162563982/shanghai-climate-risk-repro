"""Write paired parent-family sensitivity and five-year-block intervals."""
from argparse import ArgumentParser
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from physical import shared_resamples, DISTRICT_NAMES, divide


def large_summary(work,draws):
    event_files=sorted((work/"loss").glob("event_*.parquet"))
    records=[]
    families=[]
    scopes=[]
    for path in event_files:
        e=pd.read_parquet(path).query("method=='primary' and parent_year<=2023")
        d=pd.read_parquet(path.with_name(path.name.replace("event_","district_"))).query("method=='primary' and parent_year<=2023")
        for (cat,seed,count,sc,raw_profile), all_years in e.groupby(["catalogue","seed","perturbed_members","scenario_id","profile"]):
            profile={"nodef":"A","coastal_crest_only":"B","full_defence":"C"}[raw_profile]
            ds=d[(d.scenario_id==sc)&(d.profile==raw_profile)]
            for start in (1945,1980,1995):
                s=all_years[all_years.parent_year.ge(start)]
                weights=s.groupby("parent_event_key").size()
                if not weights.eq(count+1).all():
                    raise ValueError(("Non-uniform family support", path.name, weights))
                divisor=(2024-start)*(count+1)
                group=s.groupby("parent_event_key")[["wind","total"]].sum()/divisor
                by_district=ds[ds.parent_year.ge(start)].groupby(["parent_event_key","district"]).total.sum().unstack()/divisor
                by_district=by_district.reindex(group.index)
                if by_district.isna().any().any():
                    raise ValueError("Incomplete event/district support in family sampling")
                asset=ds.groupby("district").exposure.first().reindex(by_district.columns)
                meta=dict(catalogue=cat,seed=seed,perturbed_members=count,scenario=sc,profile=profile,start_year=start)
                totals=group.sum()
                for sid,r in group.iterrows():
                    f=(totals-r)
                    families.append(dict(**meta,omitted_family=sid,fraction_total_removed=r.total/totals.total,
                                         remaining_eal=f.total,remaining_wind_share=f.wind/f.total))
                for name,draw in shared_resamples(group.index,start,2024-start,draws).items():
                    w=draw@group.wind.to_numpy()
                    t=draw@group.total.to_numpy()
                    for m,z in [("wind_share",divide(w,t)),("total_eal",t)]:
                        lo,median,hi=np.nanquantile(z,[.025,.50,.975])
                        records.append(dict(**meta,scheme=name,metric=m,p025=lo,p50=median,p975=hi))
                    if name=="five_year_blocks":
                        z=draw@by_district.to_numpy()
                        for estimator,value in [("absolute",z),("relative",z/asset.to_numpy())]:
                            ranks=rankdata(-value,axis=1,method="min")
                            for i,dist in enumerate(asset.index):
                                lo,median,hi=np.quantile(ranks[:,i],[.025,.5,.975])
                                scopes.append(dict(**meta,district=DISTRICT_NAMES[dist],metric=estimator,
                                       p025=lo,p50=median,p975=hi,fraction_first=float((ranks[:,i]==1).mean())))
    for name,result in [("bootstrap",records),("family_leave_one",families),("rank_intervals",scopes)]:
        pd.DataFrame(result).to_csv(work/"tables"/f"{name}.csv",index=False,float_format="%.12g")


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--draws",type=int,default=2000)
    a=p.parse_args()
    large_summary(a.work,a.draws)

