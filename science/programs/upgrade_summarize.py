"""Aggregate upgraded event losses, uncertainty, ranks, defensive contrasts and index inputs."""
from argparse import ArgumentParser
from pathlib import Path
import numpy as np
import pandas as pd
import importlib.util
import sys

from physical import REVISION,DISTRICT_NAMES


def summarize(work, draws=2000):
    loss=work/"loss"
    files=sorted(loss.glob("event_*.parquet"))
    required={"native","hourly"}|{f"n{n}_s{s}" for n in (10,30,50) for s in (54,1501,2843,4181,7907)}
    for prefix in ("event","district"):
        missing=required-{x.stem.split("_",1)[1] for x in loss.glob(prefix+"_*.parquet")}
        if missing:
            raise FileNotFoundError(f"Incomplete {prefix} loss data for {sorted(missing)}")
    city_event=pd.concat([pd.read_parquet(p) for p in files],ignore_index=True)
    district_event=pd.concat([pd.read_parquet(p) for p in sorted(loss.glob("district_*.parquet"))],ignore_index=True)
    hist=city_event[(city_event.catalogue=="native")&(city_event.scenario_id=="hist_replay")].copy()
    syn=city_event[(city_event.catalogue=="expanded")&city_event.scenario_id.isin([
        "present_2023_baseline","ssp245_ar6_primary","ssp585_ar6_primary"])].copy()
    expanded=city_event[city_event.catalogue=="expanded"].copy()
    years=(("historical",1945),("window_1980",1980),("window_1995",1995))
    cityrows=[]; rankrows=[]
    for data in (city_event,):
        for (method,catalog,scenario,seed,count,profile),g in data.groupby(
            ["method","catalogue","scenario_id","seed","perturbed_members","profile"],sort=False):
            for label,start in years:
                z=g[g.parent_year.ge(start)&g.parent_year.le(2023)]
                n_years=2024-start
                weights=n_years*(count+1)
                peryear=z[["wind","base_surge","interaction","total"]].sum()/weights
                peryear["surge"]=peryear.base_surge+peryear.interaction
                cityrows.append(dict(method=method,catalogue=catalog,scenario=scenario,seed=seed,
                    perturbed_members=count,start_year=start,end_year=2023,profile=profile,
                    families=z.parent_event_key.nunique(),zero_event_years=n_years-z.parent_year.nunique(),
                    exposure=z.exposure.iloc[0],**peryear.to_dict(),wind_share=peryear.wind/peryear.total,
                    wet_event_count=z.loc[z.wet_buildings.gt(0),"event_key"].nunique()))
    profile_ids={"nodef":"A","coastal_crest_only":"B","full_defence":"C"}
    city=pd.DataFrame(cityrows)
    city["profile"]=city.profile.map(profile_ids)
    bykeys=["method","catalogue","scenario","seed","perturbed_members","start_year","end_year","profile"]
    historic_d=[];syn_d=[]
    for ddata in (district_event[district_event.catalogue=="native"],
                  district_event[district_event.catalogue.isin(["expanded","hourly"])]):
        for keys,g in ddata.groupby(["method","catalogue","scenario_id","seed","perturbed_members","profile"],sort=False):
            method,catalog,scenario,seed,count,profile=keys
            for _,start in years:
                z=g[g.parent_year.ge(start)&g.parent_year.le(2023)]
                n=(2024-start)*(count+1)
                table=z.groupby("district")[["wind","base_surge","interaction","total"]].sum()
                table["exposure"]=z.groupby("district").exposure.first()
                table["surge"]=table.base_surge+table.interaction
                table["wind_share"]=table.wind/table.total
                table["loss_per_thousand"]=table.total/table.exposure*1000
                for district,row in table.iterrows():
                    rankrows.append(dict(method=method,catalogue=catalog,scenario=scenario,seed=seed,
                         perturbed_members=count,start_year=start,end_year=2023,profile=profile,district=district,
                         **{k:row[k]/n for k in ("wind","base_surge","interaction","total","surge")},
                         exposure=row.exposure,wind_share=row.wind_share,
                         loss_per_thousand=row.loss_per_thousand/n,
                         absolute_rank=int(table.total.rank(ascending=False,method="min")[district]),
                         relative_rank=int(table.loss_per_thousand.rank(ascending=False,method="min")[district])))
    district=pd.DataFrame(rankrows)
    district["district"]=district.district.map(DISTRICT_NAMES)
    district["profile"]=district.profile.map(profile_ids)
    totals=district.groupby(bykeys).total.sum().reindex(pd.MultiIndex.from_frame(city[bykeys]))
    np.testing.assert_allclose(totals,city.total,rtol=2e-12,atol=.001)
    # Catalogue-level paired block and family uncertainty uses the frozen seed set.
    native=city.query("method=='primary' and catalogue=='native' and profile=='A'")
    expanded_all=city.query("method=='primary' and catalogue=='expanded' and profile=='A'")
    rows=[]
    for (start,scenario,count),g in expanded_all.groupby(["start_year","scenario","perturbed_members"],sort=False):
        member_values=g.wind_share.to_numpy()
        rows.append(dict(catalogue="expanded",scenario=scenario,start_year=start,
                         seeds=int(g.seed.nunique()),members=int(g.perturbed_members.iloc[0]),
                         point_min=member_values.min(),point_max=member_values.max(),
                         above_half=int((member_values>.5).sum()),
                         wind_share_mean=member_values.mean(),eal_mean_cny_per_year=g.total.mean()))
    seed_ranges=pd.DataFrame(rows)
    defence=[]
    base=city
    for (method,catalog,scenario,seed,count,start,end),g in base.groupby(["method","catalogue","scenario","seed","perturbed_members","start_year","end_year"],sort=False):
        if not set(g.profile) >= {"A","B","C"}:continue
        a=g.set_index("profile").loc["A"]
        for p in ("B","C"):
            if p not in g.profile.values:continue
            b=g.set_index("profile").loc[p]
            defence.append(dict(method=method,catalogue=catalog,scenario=scenario,seed=seed,
                 perturbed_members=count,start_year=start,end_year=end,profile=p,total=b.total,
                 wind=b.wind,surge=b.surge,remaining_eal_cny_per_year=b.total,
                 avoided_total_fraction=1-b.total/a.total,avoided_surge_fraction=1-b.surge/a.surge if a.surge>0 else np.nan,
                 avoided_eal_cny_per_year=a.total-b.total))
    defence=pd.DataFrame(defence)
    selected=city_event[(city_event.method=="primary") & (
        ((city_event.catalogue=="native") & (city_event.scenario_id=="hist_replay")) | ((city_event.catalogue=="expanded") &
         (city_event.seed==54) & (city_event.perturbed_members==10)))].copy()
    selected["frequency_factor"]=1.
    index_dir=work/"indices"
    index_dir.mkdir(exist_ok=True,parents=True)
    events_path=index_dir/"upgraded_events.parquet"
    selected.to_parquet(events_path,index=False,compression="zstd")
    result=work/"tables"
    result.mkdir(exist_ok=True,parents=True)
    city.to_csv(result/"city.csv",index=False,float_format="%.12g")
    district.to_csv(result/"district.csv",index=False,float_format="%.12g")
    seed_ranges.to_csv(result/"seed_ranges.csv",index=False,float_format="%.12g")
    defence.to_csv(result/"defence.csv",index=False,float_format="%.12g")
    # Descriptive seed ranges. Statistical resampling is handled separately.
    matrix=city.query("method=='primary'").groupby(["catalogue","scenario","start_year","profile"],as_index=False).agg(
        mean_wind_share=("wind_share","mean"),min_wind_share=("wind_share","min"),
        max_wind_share=("wind_share","max"),mean_eal=("total","mean"),min_eal=("total","min"),max_eal=("total","max"))
    matrix.to_csv(result/"primary_summary.csv",index=False,float_format="%.12g")
    print(f"tables city={len(city)} district={len(district)} defense={len(defence)}",flush=True)
    print(matrix.query("start_year==1980 and profile=='A'").to_string(index=False),flush=True)
    print("Index event file:",events_path,flush=True)


def main():
    p=ArgumentParser()
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--draws",type=int,default=2000)
    a=p.parse_args()
    summarize(a.work,a.draws)


if __name__=="__main__":main()


