"""Propagate regional sea level and river-threshold substitutions to all index definitions."""
import argparse
import json
from pathlib import Path

import pandas as pd

from model_io import HERE, MONTHLY, OUT, SCENARIOS, digest, store_csv, write_json
from projections import MAIN, run_case


def run(physical,out):
    base=pd.read_csv(MONTHLY,index_col=0,parse_dates=[0],float_precision="round_trip")
    center=physical/"cases/central/events.parquet"
    known=pd.read_parquet(center)
    source=physical/"forcing"
    designs=[]
    for kind,expect in (("sea_level",12),("river",5)):
        folders=sorted(x for x in (source/kind).iterdir() if x.is_dir())
        if len(folders)!=expect:raise ValueError((kind,len(folders),expect))
        for path in folders:
            files={x.parent.name:x for x in path.glob("*/events.parquet")}
            expected={"ssp245_ar6_primary","ssp585_ar6_primary"}
            if kind=="river":expected.update(["hist_replay","present_2023_baseline"])
            if set(files)!=expected:raise ValueError((path.name,files.keys()))
            current=known.loc[~known.scenario_id.isin(files)].copy()
            replacements=[current]
            receipts={}
            for sid,file in files.items():
                rec=json.loads(file.with_name("receipt.json").read_text(encoding="utf-8"))
                assert rec["outputs"]["events.parquet"]==digest(file)
                parts=pd.read_parquet(file)
                assert set(parts.scenario_id)=={sid}
                receipts[sid]=rec["signature"]
                replacements.append(parts)
            city=pd.concat(replacements,ignore_index=True)
            name=kind+"_"+path.name
            for view in ("asof","full"):
                df=run_case(city,base,name,{},view,[500])[0]
                designs.append(df)
            print(name,flush=True)
    data=pd.concat(designs,ignore_index=True)
    store_csv(data,out/"regional_river_index_endpoints.csv")
    write_json(out/"regional_river_index_receipt.json",dict(rows=len(data),designs=data.case.nunique(),views=2,
             physical_central=digest(center),regional_receipts={p.relative_to(source).as_posix():digest(p) for typ in ("sea_level","river") for p in (source/typ).glob("*/*/receipt.json")},
             scientific_inputs=digest(MONTHLY),code=digest(__file__)))

if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--physical",type=Path,default=MAIN.parent);ap.add_argument("--out",type=Path,default=OUT)
    a=ap.parse_args();run(a.physical,a.out)
