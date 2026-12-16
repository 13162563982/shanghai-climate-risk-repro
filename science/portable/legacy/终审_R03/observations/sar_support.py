"""Reevaluate Jinshan In-fa footprint under the revised shoreline, on the actual SAR support."""
import argparse
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"physical"))
from compute import Engine,S2,S4

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--radar",type=Path,required=True)
    p.add_argument("--coast",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    eng=Engine(a.coast.resolve(),S4/"twl/ssp_event_twl.csv",S2/"assets/assets.parquet",None)
    sid="2021197N17135"
    water=eng.water_group("hist","hist_replay").loc[[sid]]
    buildings=eng.a.b
    lon=buildings.centroid_lon.to_numpy();lat=buildings.centroid_lat.to_numpy()
    idx=np.flatnonzero((lon>=121.31)&(lon<=121.39)&(lat>=30.72)&(lat<=30.78))
    with rasterio.open(a.radar) as ds:
        xx,yy=Transformer.from_crs(4326,ds.crs,always_xy=True).transform(lon[idx],lat[idx])
        samples=np.array([z[0] for z in ds.sample(zip(xx,yy))])
    rows=[]
    for profile in eng.profiles:
        bank=eng.bank(water,profile,0.)
        wet=np.isin(idx,bank.ids);good=samples!=255;dark=samples==1
        rows.append(dict(sid=sid,profile=profile,buildings_bbox=len(idx),valid_radar_center=good.sum(),
            builtup_water_or_unobserved=(~good).sum(),model_wet_all=wet.sum(),model_wet_within_valid=(wet&good).sum(),water_change_center=dark.sum(),
            both=(wet&dark).sum(),peak_extent_IoU=np.nan,
            interpretation="Observation precedes the gauge peak and excludes built-up land; no measured peak building inundation."))
    a.out.parent.mkdir(parents=True,exist_ok=True)
    pd.DataFrame(rows).to_csv(a.out,index=False)
    print(pd.DataFrame(rows).to_string(index=False))
if __name__=="__main__":main()

