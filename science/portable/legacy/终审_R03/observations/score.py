"""Pair unweighted historical events with the official annual diagnostic by calendar year."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
S3=ROOT/"planner-executor-documentations/manifests/S3-direct-R01"
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--events",type=Path,required=True)
    p.add_argument("--out",type=Path,default=HERE/"results")
    args=p.parse_args();out=args.out.resolve();out.mkdir(exist_ok=True,parents=True)
    panel=pd.read_parquet(args.events.resolve())
    hist=panel[panel.catalog.eq("hist") & panel.scenario_id.eq("hist_replay")].copy()
    hist=hist[hist.year.between(1995,2023)]
    assert not hist.duplicated(["event_key","profile"]).any()
    hist["surge"]=hist.base_surge+hist.interaction
    src=pd.read_csv(S3/"annual/bulletin_years.csv")
    data=pd.MultiIndex.from_product([src.year,sorted(hist.profile.unique())],names=["year","profile"]).to_frame(index=False)
    money=["wind","base_surge","interaction","surge","total"]
    annual=hist.groupby(["year","profile"])[money].sum()
    annual["catalogued_events"]=hist.groupby(["year","profile"]).size()
    data=data.merge(annual.reset_index(),how="left",on=["year","profile"])
    data[money+["catalogued_events"]]=data[money+["catalogued_events"]].fillna(0)
    data["model_status"]=np.select([data.catalogued_events.eq(0),data.total.eq(0)],["no historical catalogue event","catalogued event, zero model total"],default="positive model total")
    columns=["year","split","official_status","official_locator","official_source","official_sha256","surge_observation_nominal_cny","surge_observation_cny2019","official_surge_diagnostic_eligible"]
    data=data.merge(src[columns],on="year",validate="many_to_one")
    data["model_minus_official_cny2019"]=data.surge-data.surge_observation_cny2019
    data["squared_error_share"]=np.nan
    stats=[]
    for (profile,split),g in data.groupby(["profile","split"]):
        g=g[g.official_surge_diagnostic_eligible & g.surge_observation_cny2019.notna()]
        diff=g.model_minus_official_cny2019;obs=g.surge_observation_cny2019
        denom=((obs-obs.mean())**2).sum()
        data.loc[g.index,"squared_error_share"]=(diff**2)/(diff**2).sum()
        stats.append(dict(profile=profile,split=split,n=len(g),rmse_cny=np.sqrt(np.mean(diff**2)),bias_cny=diff.mean(),
            r2=1-(diff**2).sum()/denom if denom>0 else np.nan,strict_wind_rmse=np.nan,strict_surge_rmse=np.nan,
            measured_target="multisector reported surge; building surge model used only as a cross-scope diagnostic"))
    data.to_csv(out/"annual_diagnostic.csv",index=False)
    pd.DataFrame(stats).to_csv(out/"period_errors.csv",index=False)
    named=pd.read_csv(S3/"annual/named_event_checks.csv")
    keys=["event_key","profile"]
    named=named.drop(columns=[c for c in named if c.endswith("_cny") and not c.startswith("nominal") or c.startswith("surge_minus_")])
    named=named.merge(hist[keys+money+["wet_buildings","TWL_m"]],on=keys,how="left",validate="one_to_one")
    named["surge_minus_multisector_cny2019"]=named.surge-named.bulletin_event_cny2019
    named.to_csv(out/"named_storms.csv",index=False)
    registry=pd.read_csv(out/"observation_eligibility.csv")
    ev=hist.loc[hist.year.isin([2005,2018,2022])].copy()
    obs=registry[registry.sid.notna()].groupby("sid").agg(source_ids=("original_record",lambda x:"|".join(sorted(set(x)))),observed_asset_scopes=("asset_scope",lambda x:" | ".join(sorted(set(x.dropna())))))
    ev=ev.merge(obs,left_on="event_key",right_index=True,how="left")
    ev["reconstructed_defence_status"]="Unknown historical operation; A/B/C are controlled model configurations"
    ev.to_csv(out/"event_breakdown_2005_2018_2022.csv",index=False)
    print(pd.DataFrame(stats).to_string(index=False))
if __name__=="__main__":main()

