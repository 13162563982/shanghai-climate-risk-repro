"""Identify loss-of-vintage changes using an authentic June 2023 IBTrACS release."""
import argparse
import base64
import hashlib
import json
import shutil
import tempfile
import sys
from pathlib import Path

from climada.hazard import Hazard, TCTracks
from climada.hazard.trop_cyclone import TropCyclone
from netCDF4 import Dataset
import numpy as np
import pandas as pd
from model_io import HERE, OUT, ROOT, STAGE, R02, digest, store_csv, write_json


def run(out):
    arc=HERE/"internal/vintage_sources"
    src=arc/"ibtracs_all_20230606.nc"
    cdx=json.loads((arc/"ibtracs_all23.json").read_text(encoding="utf8"))
    assert base64.b32encode(hashlib.sha1(src.read_bytes()).digest()).decode()==cdx[1][5]
    with Dataset("snapshot",memory=src.read_bytes()) as nc:
        cutoff=nc.getncattr("time_coverage_end");created=nc.getncattr("date_created")
    frozen=next((ROOT/"data/Hazard_data").rglob("IBTrACS.WP.v04r01_old_202510.nc"))
    # Apply exactly the same CLIMADA USA provider, pressure reconstruction, and
    # Shanghai 3 degree mask; one file is all-basin, so filter basin during read.
    def load(path):
        with tempfile.TemporaryDirectory() as directory:
            copy=Path(directory)/"source.nc";shutil.copyfile(path,copy)
            tr=TCTracks.from_ibtracs_netcdf(provider="usa",basin="WP",estimate_missing=True,correct_pres=True,file_name=str(copy))
        out={}
        for t in tr.data:
            sid=t.attrs["sid"]
            d=np.hypot(t.lat.values-31.23,t.lon.values-121.47)
            if np.nanmin(d)>=3 or str(sid)[:4]>"2023":continue
            out[sid]=t
        return out
    a,b=load(src),load(frozen)
    rows=[]
    for sid in sorted(set(a)|set(b)):
        x,y=a.get(sid),b.get(sid)
        r=dict(sid=sid,in_june_2023=x is not None,in_october_2025=y is not None)
        for label,t in (("old",x),("new",y)):
            if t is not None:
                within=np.hypot(t.lat.values-31.23,t.lon.values-121.47)<3
                r[label+"_closest_date"]=str(pd.Timestamp(t.time.values[np.nanargmin(np.hypot(t.lat.values-31.23,t.lon.values-121.47))]).date())
                r[label+"_wind_peak_kt"]=float(np.nanmax(t.max_sustained_wind.values[within]))
        if x is not None and y is not None:
            cols=("lat","lon","max_sustained_wind","central_pressure","radius_max_wind")
            r["equal_track"]=bool(np.array_equal(x.time.values,y.time.values) and all(np.array_equal(x[c].values,y[c].values,equal_nan=True) for c in cols))
        rows.append(r)
    frame=pd.DataFrame(rows);store_csv(frame,out/"track_vintage_by_parent.csv")
    common=frame[frame.in_june_2023&frame.in_october_2025]
    # Use complete 1945–2022 calendar years in both catalogues, eliminating
    # the incomplete 2023 as a change in event-frequency denominators.
    sys.path.insert(0,str(R02/"evidence/src"))
    from cma_wind import losses, Buildings, Locked, STANDARD
    lock=Locked()
    ref=Hazard.from_hdf5(str(lock.source("haz_TC_hist.hdf5")))
    old_set=TCTracks([t for sid,t in a.items() if sid[:4]<="2022"])
    wind=TropCyclone.from_tracks(old_set,centroids=ref.centroids,model="H10",max_memory_gb=2.0)
    build=Buildings(lock,STAGE.parent/"S2-direct-R01/assets/assets.parquet")
    oldloss=losses(wind,build,STANDARD)
    newloss=losses(ref,build,STANDARD)
    newloss=newloss.loc[[str(s)[:4]<="2022" for s in newloss.index]]
    matched=pd.DataFrame({"event_wind_2023vintage_cny":oldloss.sum(axis=1),"event_wind_2025vintage_cny":newloss.sum(axis=1)})
    store_csv(matched.rename_axis("sid").reset_index(),out/"track_vintage_event_wind.csv")
    est_old=float(oldloss.to_numpy().sum()/78);est_new=float(newloss.to_numpy().sum()/78)
    write_json(out/"track_vintage_summary.json",dict(creation_date=created,observation_end=cutoff,sha256=digest(src),source_cdx_timestamp=cdx[1][1],
        reference_sha256=digest(frozen),parents_in_2023_06_snapshot=len(a),parents_in_later_snapshot_through_2023=len(b),
        intersection=len(common),changed_tracks=int((common.equal_track==False).sum()),old_only=sorted(set(a)-set(b)),new_only=sorted(set(b)-set(a)),
        comparable_years="1945–2022 inclusive, 78 calendar years",old_wind_EAL_cny2019=est_old,new_wind_EAL_cny2019=est_new,
        old_to_new_wind_change_pct=100*(est_new/est_old-1),old_positive_events=int((oldloss.sum(axis=1)>0).sum()),new_positive_events=int((newloss.sum(axis=1)>0).sum()),
        maximum_matching_in_domain_peak_difference_kt=float((common.old_wind_peak_kt-common.new_wind_peak_kt).abs().max()),
        warning="The June 2023 global snapshot lacks July–December 2023. Matching keys do not imply identical intensity, radius or trajectories. Loss sensitivity is historical wind only, holding the fixed portfolio and damage specification constant."))


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,default=OUT);run(ap.parse_args().out)
