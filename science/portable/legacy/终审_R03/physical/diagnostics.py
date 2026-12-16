"""Separate track perturbation, filtering and threshold effects, verify accounting independently."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True);args=p.parse_args();out=args.out
    df=pd.read_parquet(out/"catalogue_member_losses.parquet")
    original=df.query("scenario_id=='hist_replay' and profile=='nodef'").copy()
    hourly=df.query("scenario_id=='present_2023_baseline' and profile=='nodef' and member_id==0").copy()
    synth=df.query("scenario_id=='present_2023_baseline' and profile=='nodef'").copy()
    tests=[];decomp=[]
    for name,end,years in [("asof",2023,79),("full",2025,81)]:
        h=original[original.parent_year<=end].set_index("parent_event_key",verify_integrity=True)
        u=hourly[hourly.parent_year<=end].set_index("parent_event_key",verify_integrity=True)
        s=synth[synth.parent_year<=end].copy()
        f=s.groupby("parent_event_key")
        joined=h[["storm_name","wind","total","nearest_km","in_domain_peak_ms","expected_wind_damaged_buildings"]].add_prefix("historical_").join(
            u[["wind","total","nearest_km","in_domain_peak_ms","expected_wind_damaged_buildings"]].add_prefix("hourly_"),how="inner",validate="one_to_one")
        joined["n_members"]=f.size()
        joined["in_domain_members"]=f.in_domain.sum()
        joined["positive_wind_members"]=f.wind.apply(lambda x:int((x>0).sum()))
        joined["mean_member_wind"]=f.wind.mean()
        joined["mean_member_total"]=f.total.mean()
        joined["max_member_wind"]=f.wind.max()
        joined["mean_member_nearest_km"]=f.nearest_km.mean()
        joined["mean_positive_buildings_equivalent"]=f.expected_wind_damaged_buildings.mean()
        joined["in_domain_wind_contribution_cny"]=s.assign(value=s.wind*s.in_domain).groupby("parent_event_key").value.sum()/(11*years)
        joined["out_of_domain_wind_contribution_cny"]=s.assign(value=s.wind*~s.in_domain).groupby("parent_event_key").value.sum()/(11*years)
        joined["native_to_hourly_delta_eal"]=(joined.hourly_wind-joined.historical_wind)/years
        joined["hourly_to_expanded_delta_eal"]=(joined.mean_member_wind-joined.hourly_wind)/years
        joined["delta_eal"]=(joined.mean_member_wind-joined.historical_wind)/years
        np.testing.assert_allclose(joined.delta_eal,joined.native_to_hourly_delta_eal+joined.hourly_to_expanded_delta_eal,rtol=1e-12,atol=1e-6)
        joined["view"]=name
        joined.sort_values("delta_eal",ascending=False,inplace=True)
        decomp.append(joined.reset_index())
        tests.append(dict(view=name,parent_families=len(h),years=years,hist_native_rate=len(h)/years,
                          original_members_rate=u.in_domain.sum()/years,expanded_in_domain_rate=s.in_domain.sum()/(11*years),
                          native_to_hourly_change_eal=joined.native_to_hourly_delta_eal.sum(),
                          hourly_to_perturbed_change_eal=joined.hourly_to_expanded_delta_eal.sum(),
                          historical_native_wind_eal=h.wind.sum()/years,expanded_wind_eal=s.wind.sum()/(11*years),
                          share_out_of_domain_wind=joined.out_of_domain_wind_contribution_cny.sum()/(s.wind.sum()/(11*years)),
                          n_zero_event_years=years-len(set(h.parent_year)),
                          share_wind_increment_from_top3=(joined.delta_eal.iloc[:3].sum()/joined.delta_eal.sum())))
    pd.concat(decomp,ignore_index=True).to_csv(out/"perturbation_by_family.csv",index=False)
    pd.DataFrame(tests).to_csv(out/"perturbation_decomposition.csv",index=False)
    table=pd.read_csv(out/"city_eal.csv").set_index(["view","catalog","scenario_id","profile"])
    check=[]
    for (cat,scenario,profile),sub in df.groupby(["catalog","scenario_id","profile"]):
        for view,end,ny in [("asof",2023,79),("full",2025,81)]:
            d=sub[sub.parent_year<=end]
            denom=ny*(1 if cat=="hist" else 11)
            for q in ("wind","base_surge","interaction","total"):
                actual=sum(map(float,d[q]))/denom
                expected=table.at[(view,cat,scenario,profile),q]
                np.testing.assert_allclose(actual,expected,rtol=2e-12,atol=1e-4)
                check.append(dict(view=view,catalog=cat,scenario_id=scenario,profile=profile,
                                  field=q,from_events=actual,from_district_sums=expected,delta_cny=actual-expected))
    pd.DataFrame(check).to_csv(out/"independent_accounting.csv",index=False)

if __name__=="__main__":main()
