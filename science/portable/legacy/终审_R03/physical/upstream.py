"""Rebuild H10, raw event water, scenario water and fixed assets in a separate directory."""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SHANGHAI_PROJECT", HERE.parents[1])).resolve()
MF = ROOT / "planner-executor-documentations/manifests"
R02 = ROOT / "二次返修_R02/model"
sys.path.insert(0, str(R02))
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True


def digest(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["wind", "water", "assets"])
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    work = args.work.resolve()
    cold = work / "results/cold"
    if args.stage == "wind":
        import rebuild_wind
        rebuild_wind.MODEL = work
        rebuild_wind.run()
        return
    from replay_stage import module
    if args.stage == "assets":
        import pandas as pd
        import shutil
        src = MF/"S2-direct-R01/assets"
        output = cold/"assets"
        output.mkdir(parents=True,exist_ok=True)
        build = module("r03_assets",src/"build_assets.py")
        build.OUT = output
        source_skeleton=cold/"exposure/Climate/output/intermediate/building_skeleton.parquet"
        if not source_skeleton.is_file():
            raise FileNotFoundError("Rebuild the C03 portfolio with release/upstream_support.py exposure first.")
        shutil.copytree(src/"sources",output/"sources",dirs_exist_ok=True)
        build.load_locked=lambda:(pd.read_parquet(source_skeleton),source_skeleton)
        build.main()
        pd.testing.assert_frame_equal(pd.read_parquet(output/"assets.parquet"),pd.read_parquet(src/"assets.parquet"),check_exact=True)
        (output/"receipt.json").write_text(json.dumps(dict(skeleton=digest(source_skeleton),assets=digest(output/"assets.parquet"),
                      reference=digest(src/"assets.parquet"),identical_scientific_fields=True),indent=2),encoding="utf8")
        return
    import numpy as np
    import pandas as pd
    import pickle
    a08 = MF / "S1-T01-T03-A08"
    contract = a08 / "subtasks/T03"
    source = a08 / "candidate_code/Climate"
    out = cold / "water"
    out.mkdir(parents=True, exist_ok=True)
    os.environ["V8_ISOLATED_OUTPUT_DIR"] = str(out)
    os.environ["V8_CONFIG_PATH"] = str(source / "00_config.py")
    sys.path.insert(0, str(source))
    producer = module("r03_water_producer", source / "02_hazard_surge.py")
    import climate_functions as cf
    lock = json.loads((contract / "sla_input_manifest.json").read_text("utf8"))
    records = []
    for row in lock["members"]:
        path = ROOT / lock["source_directory"] / row["file"]
        assert digest(path).upper() == row["sha256"]
        records.append(cf.extract_sla_from_raster(path, tuple(lock["bbox_wgs84"])))
    calendar = cf.build_sla_month_series(records)
    calendar.attrs["input_sha256"] = lock["member_manifest_sha256"]
    calendar.to_csv(out / "sla_monthly.csv", index=False, float_format="%.17g")
    cfg = producer.config
    constants = [getattr(cfg, k) for k in ("SHANGHAI_CENTER_LAT", "SHANGHAI_CENTER_LON", "RMAX_DEFAULT_KM",
                 "HOLLAND_B_DEFAULT", "RHO_WATER", "G", "CD_MAX", "FETCH_RMAX_FACTOR", "RHO_AIR", "L_SHELF_M", "H_SHELF_M")]
    compared = []
    for code, name in [("hist", "tc_tracks_shanghai.pkl"), ("synth","tc_tracks_all.pkl")]:
        trpath = cold / "wind" / name
        windpath = cold / "wind" / f"haz_TC_{code}.hdf5"
        with trpath.open("rb") as f:
            tracks = pickle.load(f)
        snap = cf.compute_surge_for_tracks(tracks, *constants, label=code)
        meta = cf.read_tc_event_metadata(windpath)
        snap.attrs["input_sha256"] = digest(trpath).upper()
        meta.attrs["input_sha256"] = digest(windpath).upper()
        dest, _ = producer.produce_event_tables(snap, calendar, code, meta)
        old = pd.read_csv(contract / Path(dest).name)
        new = pd.read_csv(dest)
        pd.testing.assert_frame_equal(old.drop(columns="source_hash"), new.drop(columns="source_hash"), check_exact=True)
        compared.append(dict(code=code, n=len(new), sha256=digest(dest), track=digest(trpath), wind=digest(windpath)))
    twl = module("r03_s4_twl", MF / "S4-direct-R01/twl/build_twl.py")
    twl.A08 = out
    registry = twl.csv(twl.REGISTRY)
    expanded = twl.expand(twl.load_inputs(), registry)
    output = out / "ssp_event_twl.csv"
    expanded.to_csv(output,index=False,float_format="%.17g",lineterminator="\n")
    old = pd.read_csv(MF / "S4-direct-R01/twl/ssp_event_twl.csv",float_precision="round_trip").set_index(twl.KEY).sort_index()
    new = pd.read_csv(output,float_precision="round_trip").set_index(twl.KEY).sort_index()
    pd.testing.assert_index_equal(new.index, old.index)
    for col in ("frequency","S_IB_m","S_wind_raw_m","SLA_used_m","SLR_m","TWL_m","tc_intensity_factor"):
        np.testing.assert_allclose(new[col], old[col],rtol=0,atol=1e-12)
    (out/"receipt.json").write_text(json.dumps(dict(catalogues=compared,seasonal_rasters=len(records),
                        rows=len(new), sha256=digest(output)),indent=2),encoding="utf8")

if __name__ == "__main__":
    main()
