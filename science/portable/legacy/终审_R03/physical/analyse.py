"""Catalogue influence, paired uncertainty, defence attribution and physical headline tables."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

COMP=["wind","base_surge","interaction","total"]
VIEWS={"asof":2023,"full":2025}
SEED=202312
NBOOT=2000

def safe_ratio(n,d):
    n,d=np.broadcast_arrays(n,d)
    return np.divide(n,d,out=np.full(n.shape,np.nan),where=d!=0)

def metric_frame(frame):
    group=["view","catalog","scenario_id","profile"]
    city=frame.groupby(group,as_index=False)[COMP+["exposure"]].sum()
    city["surge"]=city.base_surge+city.interaction
    city["wind_share"]=safe_ratio(city.wind,city.total)
    city["surge_share"]=safe_ratio(city.surge,city.total)
    return city

def summary(distribution):
    arr=np.asarray(distribution)
    finite=np.isfinite(arr)
    q=np.quantile(arr[finite],[.025,.5,.975]) if finite.any() else [np.nan]*3
    return dict(q025=q[0],q50=q[1],q975=q[2],n_defined=int(finite.sum()),resamples=len(arr))

def annual_blocks(rng,n,block):
    m=(n+block-1)//block
    start=rng.integers(0,n,size=(NBOOT,m,1))
    ir=((start+np.arange(block))%n).reshape(NBOOT,-1)[:,:n]
    return np.eye(n,dtype=np.int32)[ir].sum(axis=1)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--catalog",type=Path,required=True)
    args=p.parse_args();out=args.out;folder=out/"cases/central"
    events=pd.read_parquet(folder/"events.parquet")
    profiles=list(events.profile.unique())
    if len(profiles)!=3:raise ValueError("Three profiles required")
    cat=pd.read_csv(args.catalog)
    ccols=["catalog","event_key","storm_name","in_domain","nearest_km","in_domain_peak_ms","min_degrees","s1_planar_nearest_wind_ms"]
    members=events.merge(cat[ccols],on=["catalog","event_key"],validate="many_to_one")
    members["asof_frequency"]=np.where(members.parent_year<=2023,1/np.where(members.catalog=="hist",79,869),0.)
    members.to_parquet(out/"catalogue_member_losses.parquet",compression="zstd",index=False)
    d=pd.read_parquet(folder/"event_district.parquet")
    districts=pd.read_csv(folder/"district.csv")
    districts.to_csv(out/"districts.csv",index=False)
    city=metric_frame(districts)
    city.to_csv(out/"city_eal.csv",index=False)
    contrasts=[];influence=[];family_summary=[];ranks=[];boot=[];comparisons=[]
    for keys,grp in city.groupby(["view","catalog","scenario_id"]):
        v=grp.set_index("profile")
        for a,b in [("nodef","coastal_crest_only"),("coastal_crest_only","full_defence"),("nodef","full_defence")]:
            delta=v.loc[a,"total"]-v.loc[b,"total"]
            contrasts.append(dict(zip(["view","catalog","scenario_id"],keys),from_profile=a,to_profile=b,avoided_cny=delta,
                  fraction_open_total=delta/v.loc["nodef","total"],fraction_open_surge=delta/v.loc["nodef","surge"],
                  fraction_start_total=delta/v.loc[a,"total"],fraction_start_surge=safe_ratio(delta,v.loc[a,"surge"]).item()))
    for view,end in VIEWS.items():
        years=np.arange(1945,end+1)
        hist=events[(events.catalog=="hist")&(events.profile=="nodef")&(events.parent_year<=end)]
        fam=np.sort(hist.parent_event_key.unique())
        assert len(fam)==(102 if end==2023 else 107)
        family_year=np.array([int(x[:4]) for x in fam])
        rng=np.random.default_rng(SEED)
        counts=rng.multinomial(len(fam),np.ones(len(fam))/len(fam),size=NBOOT)
        weights={"paired_parent_families":counts, "calendar_years_including_zeros":annual_blocks(rng,len(years),1)[:,family_year-1945],
                 "5_year_circular_blocks":annual_blocks(rng,len(years),5)[:,family_year-1945]}
        blockmeta=dict(view=view,seed=SEED,first_year=1945,last_year=end,calendar_years=len(years),zero_event_years=int(len(set(years)-set(family_year))))
        for (code,scenario),ev in events[events.parent_year<=end].groupby(["catalog","scenario_id"],sort=False):
            units=1 if code=="hist" else 11
            meta=dict(**blockmeta,catalog=code,scenario_id=scenario)
            rates=ev.groupby(["profile","parent_event_key"]).size()
            assert rates.eq(units).all() and len(rates)==len(fam)*3
            accumulation={}
            for profile in profiles:
                e=ev[ev.profile==profile]
                grouped=e.groupby("parent_event_key")[COMP].sum().loc[fam]/units/len(years)
                totals=grouped.sum()
                for sid,row in grouped.iterrows():
                    family_summary.append(dict(**meta,profile=profile,parent_event_key=sid,**row.to_dict(),
                          share_total_EAL=float(row.total/totals.total),
                          share_wind_EAL=float(row.wind/totals.wind)))
                dd=d[(d.parent_year<=end)&(d.catalog==code)&(d.scenario_id==scenario)&(d.profile==profile)]
                g=dd.groupby(["parent_event_key","district"]).total.sum().unstack().loc[fam]/units/len(years)
                val=dd.groupby("district").exposure.first().reindex(g.columns).to_numpy()
                sum_d=g.sum().to_numpy()
                loo=sum_d[None,:]-g.to_numpy()
                lhs=totals.to_numpy()[None,:]-grouped.to_numpy()
                order=lambda z: np.argsort(np.argsort(-z,axis=1,kind="stable"),axis=1,kind="stable")+1
                ar,rr=order(loo),order(loo/val)
                for idx,sid in enumerate(fam):
                    ranks.extend(dict(**meta,profile=profile,omitted_family=sid,district=dist,
                                   absolute_rank=int(ar[idx,j]),relative_rank=int(rr[idx,j]))
                                 for j,dist in enumerate(g.columns))
                    influence.append(dict(**meta,profile=profile,omitted_family=sid,remaining_EAL_cny=lhs[idx,3],
                         fixed_rate_remaining_EAL_cny=lhs[idx,3]*len(fam)/(len(fam)-1),
                         remaining_wind_share=safe_ratio(lhs[idx,0],lhs[idx,3]).item(),
                         total_EAL_fraction_removed=grouped.total.iloc[idx]/totals.total))
                accumulation[profile]=(grouped,g)
                for scheme,wt in weights.items():
                    z=wt@grouped.to_numpy()
                    loss_d=wt@g.to_numpy()
                    aa,rv=order(loss_d),order(loss_d/val)
                    for nm,arr in [("total_EAL_CNY",z[:,3]),("wind_EAL_CNY",z[:,0]),
                                  ("wind_fraction",safe_ratio(z[:,0],z[:,3]))]:
                        boot.append(dict(**meta,profile=profile,scheme=scheme,metric=nm,district="city",**summary(arr)))
                    for j,dist in enumerate(g.columns):
                        for nm,arr in [("absolute_rank",aa[:,j]),("relative_rank",rv[:,j])]:
                            boot.append(dict(**meta,profile=profile,scheme=scheme,metric=nm,district=dist,
                                             **summary(arr),p_top1=(arr==1).mean(),p_top3=(arr<=3).mean()))
            A=accumulation["nodef"][0]
            for pa,pb in [("nodef","coastal_crest_only"),("coastal_crest_only","full_defence"),("nodef","full_defence")]:
                numerator=accumulation[pa][0].total-accumulation[pb][0].total
                for measure,den in [("fraction_open_total",A.total),("fraction_open_surge",A.total-A.wind)]:
                    leave=safe_ratio(numerator.sum()-numerator.to_numpy(),den.sum()-den.to_numpy())
                    comparisons.extend(dict(**meta,from_profile=pa,to_profile=pb,metric=measure,omitted_family=sid,value=vv) for sid,vv in zip(fam,leave))
                    for scheme,wt in weights.items():
                        boot.append(dict(**meta,profile=pa+"→"+pb,scheme=scheme,metric=measure,district="city",
                                         **summary(safe_ratio(wt@numerator.to_numpy(),wt@den.to_numpy()))))
    for name,rows in [("defence_contrasts",contrasts),("family_contributions",family_summary),("leave_one_family_out",influence),
                      ("leave_one_family_district_ranks",ranks),("catalogue_resampling",boot),("leave_one_family_defence",comparisons)]:
        pd.DataFrame(rows).to_csv(out/(name+".csv"),index=False)
    cases=[]
    for p in sorted((out/"cases").glob("*/district.csv")):
        if not (p.parent/"receipt.json").exists():continue
        cases.append(metric_frame(pd.read_csv(p)).assign(case=p.parent.name))
    pd.concat(cases).to_csv(out/"case_metrics.csv",index=False)
    print("Central",len(city),"city EALs,",len(boot),"resampling statistics,",len(cases),"case summaries",flush=True)

if __name__=="__main__":main()
