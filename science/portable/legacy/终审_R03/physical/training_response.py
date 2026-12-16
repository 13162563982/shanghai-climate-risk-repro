"""Probe identifiability using unweighted, occurrence-year historical event losses."""
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--annual",type=Path,required=True)
    p.add_argument("--decision",type=Path,required=True)
    args=p.parse_args();root=args.out
    eligibility=pd.read_csv(args.annual)
    observed=set(eligibility.loc[eligibility.official_surge_diagnostic_eligible,"year"])
    train=range(1995,2015);tables=[];events=[];summary=[]
    decision=json.loads(args.decision.read_text(encoding="utf8"))
    for param,field in [("TC_V_HALF_BASE_SCALE","wind"),("SURGE_MDR_CALIBRATION_SCALE","surge")]:
        blocks=[]
        for level in [0,2,4]:
            folder=root/"cases"/f"{param}__{level}"
            frame=pd.read_parquet(folder/"events.parquet")
            frame=frame[frame.catalog.eq("hist")&frame.year.isin(train)].copy()
            frame["surge"]=frame.base_surge+frame.interaction
            frame["parameter"]=param;frame["level_id"]=level
            effective=json.loads((folder/"receipt.json").read_text(encoding="utf8"))["effective"]
            frame["value"]=effective["scale" if field=="surge" else "half"]
            events.append(frame[["parameter","level_id","value","profile","year","event_key","wind","surge","total"]])
            for profile,g in frame.groupby("profile"):
                z=g.groupby("year")[field].sum().reindex(train,fill_value=0.).rename("amount_cny").reset_index()
                blocks.append(z.assign(profile=profile,level_id=level,value=frame.value.iloc[0]))
        all_years=pd.concat(blocks)
        all_years["diagnostic_reported_year"]=all_years.year.isin(observed)
        tables.append(all_years.assign(parameter=param))
        for profile,g in all_years.groupby("profile"):
            varying=g.pivot(index="year",columns="level_id",values="amount_cny").max(axis=1)-g.pivot(index="year",columns="level_id",values="amount_cny").min(axis=1)
            active=varying[varying>1e-6].index
            summary.append(dict(parameter=param,measure=field,profile=profile,train_years=len(train),
                    responsive_years=len(active),responsive_year_ids="|".join(map(str,active)),
                    eligible_multisector_training_years=len(observed.intersection(train)),
                    responsive_multisector_years=len(observed.intersection(active)),
                    matched_structural_training_blocks=decision["strict_blocks"]["training"][field],
                    price_year=2019))
    pd.concat(tables,ignore_index=True).to_csv(root/"training_annual_parameter_response.csv",index=False)
    pd.concat(events,ignore_index=True).to_csv(root/"training_event_parameter_response.csv",index=False)
    pd.DataFrame(summary).to_csv(root/"training_identifiability.csv",index=False)
    print(pd.DataFrame(summary).to_string(index=False))

if __name__=="__main__":main()
