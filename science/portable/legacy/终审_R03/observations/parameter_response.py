"""Rebuild the annual decomposition of physical parameter response on the new shoreline."""
from pathlib import Path
import argparse
import pandas as pd

def response(base,out):
    base=base.resolve()
    records=[]
    for key,field,weights in [
        ("TC_V_HALF_BASE_SCALE","wind",[.95,1.,1.05]),
        ("SURGE_MDR_CALIBRATION_SCALE","surge",[.10,.176,.30])]:
        pieces=[]
        for level,value in zip((0,2,4),weights):
            # The sweep JSON has five levels with a central entry; use the same conditional centre as S3.
            frame=pd.read_parquet(base/f"{key}__{level}/events.parquet")
            frame=frame[frame.catalog.eq("hist")&frame.scenario_id.eq("hist_replay")&frame.year.between(1995,2014)].copy()
            frame["surge"]=frame.base_surge+frame.interaction
            pieces.append(frame.groupby(["year","profile"])[field].sum().rename(value))
        grid=pd.concat(pieces,axis=1)
        for profile,grp in grid.groupby(level="profile"):
            g=grp.droplevel("profile").reindex(range(1995,2015),fill_value=0.)
            rec=dict(parameter=key,channel=field,profile=profile,training_years=len(g),
                responsive_years=int(((g.max(axis=1)-g.min(axis=1))>1.e-6).sum()),
                responsive_year_list="|".join(str(x) for x in g.index[(g.max(axis=1)-g.min(axis=1))>1.e-6]))
            records.append(rec)
    out.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(records).to_csv(out,index=False)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("cases",type=Path);p.add_argument("out",type=Path)
    a=p.parse_args();response(a.cases,a.out)

