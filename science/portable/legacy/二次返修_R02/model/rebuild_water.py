"""Recompute the 372-month SLA input and event-level atmospheric water from the tracks."""
import json
import os
import pickle
import sys
from pathlib import Path
import pandas as pd
from replay_stage import ROOT, MF, MODEL, module, digest
from physical_sweep import save,utc


def main():
    started=utc()
    a08=MF/"S1-T01-T03-A08"
    original=a08/"subtasks/T03"
    src=a08/"candidate_code/Climate"
    out=MODEL/"results/cold/water";out.mkdir(parents=True,exist_ok=True)
    lock=json.loads((original/"sla_input_manifest.json").read_text(encoding="utf8"))
    output_path=(out/"normalized_event_twl_hist.csv")
    os.environ["V8_ISOLATED_OUTPUT_DIR"]=str(out)
    os.environ["V8_CONFIG_PATH"]=str(src/"00_config.py")
    sys.path.insert(0,str(src))
    producer=module("a08_water",src/"02_hazard_surge.py")
    import climate_functions as cf
    assert cf.event_table_path(producer.config,"hist")==output_path
    records=[]
    for r in lock["members"]:
        p=ROOT/lock["source_directory"]/r["file"]
        assert digest(p).upper()==r["sha256"]
        records.append(cf.extract_sla_from_raster(p,tuple(lock["bbox_wgs84"])))
    assert len(records)==372 and all(x is not None for x in records)
    calendar=cf.build_sla_month_series(records)
    calendar.attrs["input_sha256"]=lock["member_manifest_sha256"]
    calendar.to_csv(out/"sla_monthly.csv",index=False,float_format="%.17g")
    cfg=producer.config
    args=(cfg.SHANGHAI_CENTER_LAT,cfg.SHANGHAI_CENTER_LON,cfg.RMAX_DEFAULT_KM,cfg.HOLLAND_B_DEFAULT,
          cfg.RHO_WATER,cfg.G,cfg.CD_MAX,cfg.FETCH_RMAX_FACTOR,cfg.RHO_AIR,cfg.L_SHELF_M,cfg.H_SHELF_M)
    source={Path(q["path"]).name:ROOT/q["path"] for q in json.loads((MF/"S1-direct-R01/archive_batch_inputs.json").read_text(encoding="utf8"))}
    tested=[]
    for code,tr in [("hist","tc_tracks_shanghai.pkl"),("synth","tc_tracks_all.pkl")]:
        path=source[tr]
        with path.open("rb") as f:tracks=pickle.load(f)
        snap=cf.compute_surge_for_tracks(tracks,*args,label=code)
        wind=source[f"haz_TC_{code}.hdf5"]
        meta=cf.read_tc_event_metadata(wind)
        snap.attrs["input_sha256"]=digest(path).upper()
        meta.attrs["input_sha256"]=digest(wind).upper()
        dest,frame=producer.produce_event_tables(snap,calendar,code,meta)
        expected=original/Path(dest).name
        assert digest(Path(dest))==digest(expected)
        tested.append(dict(file=expected.name,rows=len(frame),sha256=digest(expected),track=tr,
                           track_sha256=snap.attrs["input_sha256"],wind_sha256=meta.attrs["input_sha256"]))
    assert digest(out/"sla_monthly.csv")==digest(original/"sla_monthly.csv")
    save(out/"r02_receipt.json",dict(start=started,end=utc(),files=tested,monthly=digest(out/"sla_monthly.csv"),rasters_checked=372))


if __name__=="__main__":
    main()
