"""Compare original USA quadrant R34, H10 and instantaneous NOAA ISD reporting support."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np
import pandas as pd
from pyproj import Geod


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "model_upgrade"
R34 = WORK / "r34"
THRESHOLD = 34 * 1852 / 3600
YAGI = "2018218N18134"
CONTROL = "USA_H10_pressure_vmax"
DOCS = {
    "ibtracs_description.html": "https://www.ncei.noaa.gov/products/international-best-track-archive",
    "IBTrACS_v04r01_column_documentation.pdf": "https://www.ncei.noaa.gov/sites/default/files/2025-09/IBTrACS_v04r01_column_documentation.pdf",
    "IBTrACS_version4r01_Technical_Details.pdf": "https://www.ncei.noaa.gov/sites/default/files/2025-04/IBTrACS_version4r01_Technical_Details.pdf",
}


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def decode(values):
    return [v.tobytes().decode("ascii").replace("\x00", "").strip() for v in values]


def track_times(nc, selected):
    """Read fields directly without CLIMADA's intensity or radius inference."""
    rows = []
    with nc.open("rb") as stream, h5py.File(stream, "r") as file:
        names = decode(file["sid"][:])
        var = file["usa_r34"]
        valid_min = int(var.attrs["valid_min"][0])
        valid_max = int(var.attrs["valid_max"][0])
        if var.attrs["units"] != b"nmile" or var.shape[-1] != 4:
            raise ValueError("R34 units or quadrants differ from the documented archive")
        for sid in sorted(selected):
            index = names.index(sid)
            records = int(file["numobs"][index])
            timestamps = decode(file["iso_time"][index, :records])
            agencies = decode(file["usa_agency"][index, :records])
            flags = decode(file["iflag"][index, :records])
            lat, lon = (file["usa_" + name][index, :records] for name in ("lat", "lon"))
            radii = var[index, :records].astype(float)
            wind = file["usa_wind"][index, :records].astype(float)
            radii[(radii < valid_min) | (radii > valid_max)] = np.nan
            for i, utc in enumerate(timestamps):
                rows.append({
                    "sid": sid, "utc": utc, "usa_agency": agencies[i], "usa_flag": flags[i][:1],
                    "eye_lat": float(lat[i]), "eye_lon": float(lon[i]),
                    "usa_wind_kt": wind[i] if wind[i] > 0 else np.nan,
                    **dict(zip(("r34_ne_nm", "r34_se_nm", "r34_sw_nm", "r34_nw_nm"), radii[i])),
                })
    tracks = pd.DataFrame(rows)
    tracks["utc"] = pd.to_datetime(tracks["utc"], utc=True)
    if tracks.duplicated(["sid", "utc"]).any():
        raise ValueError("Duplicate raw storm times")
    return tracks


def match(wind, track):
    wind = wind.rename(columns={"model_utc": "utc", CONTROL: "h10_ms"}).copy()
    wind["utc"] = pd.to_datetime(wind.utc, utc=True)
    wind["obs_utc"] = pd.to_datetime(wind.obs_utc, utc=True)
    wind["exact_time"] = wind.obs_utc.eq(wind.utc)
    raw = wind.merge(track, how="left", on=["sid", "utc"], validate="many_to_one")
    valid_fix = raw.eye_lat.between(-90, 90) & raw.eye_lon.between(-180, 180)
    strict = raw.exact_time & raw.usa_flag.eq("O") & raw.usa_agency.fillna("").ne("") & valid_fix
    eligible = raw.loc[strict & raw.h10_ms.notna() & raw.obs_ms.notna()].copy().reset_index(drop=True)
    geod = Geod(ellps="WGS84")
    bearing, _, distance_m = geod.inv(
        eligible.eye_lon.to_numpy(), eligible.eye_lat.to_numpy(),
        eligible.lon.to_numpy(), eligible.lat.to_numpy(),
    )
    eligible["eye_to_station_km"] = distance_m / 1000
    eligible["bearing_deg"] = np.mod(bearing, 360)
    quadrant_index = (eligible["bearing_deg"].to_numpy() // 90).astype(int)
    if (distance_m <= 0).any() or (quadrant_index > 3).any():
        raise ValueError("A station has no uniquely defined quadrant")
    eligible["quadrant"] = np.take(["NE", "SE", "SW", "NW"], quadrant_index)
    radii = eligible[["r34_ne_nm", "r34_se_nm", "r34_sw_nm", "r34_nw_nm"]].to_numpy()
    eligible["reported_r34_nm"] = radii[np.arange(len(eligible)), quadrant_index]
    eligible["reported_r34_km"] = eligible.reported_r34_nm * 1.852
    eligible["reported_outer_radius"] = eligible.reported_r34_nm.notna()
    included = eligible.loc[eligible.reported_outer_radius].copy()
    included["within_quadrant_envelope"] = included.eye_to_station_km <= included.reported_r34_km
    included["isd_at_least_34kt"] = included.obs_ms >= THRESHOLD
    included["h10_at_least_34kt"] = included.h10_ms >= THRESHOLD
    included["h10_minus_isd_ms"] = included.h10_ms - included.obs_ms
    included["isd_wind_support"] = included.report_type.map({
        "FM-12": "SYNOP, averaging period not specified in this ISD field",
        "FM-15": "METAR, averaging period not specified in this ISD field",
        "FM-16": "SPECI, averaging period not specified in this ISD field",
    })
    if included.duplicated(["sid", "station", "utc"]).any():
        raise ValueError("Duplicate station fixes")
    return raw, eligible, included


def scores(frame):
    observed = frame.isd_at_least_34kt
    model = frame.h10_at_least_34kt
    enclosed = frame.within_quadrant_envelope
    difference = frame.h10_minus_isd_ms
    return {
        "station_times": len(frame), "storms": frame.sid.nunique(),
        "stations": frame.station.nunique(), "storm_station_pairs": len(frame[["sid","station"]].drop_duplicates()),
        "storm_times": len(frame[["sid","utc"]].drop_duplicates()),
        "within_envelope": int(enclosed.sum()), "isd_exceedances": int(observed.sum()),
        "h10_exceedances": int(model.sum()), "joint_exceedances": int((observed & model).sum()),
        "isd_exceedances_h10_missed": int((observed & ~model).sum()),
        "h10_exceedances_without_isd_hit": int((model & ~observed).sum()),
        "enclosed_below_h10_threshold": int((enclosed & ~model).sum()),
        "enclosed_below_isd_threshold": int((enclosed & ~observed).sum()),
        "outside_isd_exceedances": int((~enclosed & observed).sum()),
        "outside_h10_exceedances": int((~enclosed & model).sum()),
        "h10_minus_isd_bias_ms": float(difference.mean()) if len(frame) else None,
        "h10_vs_isd_rmse_ms": float(np.sqrt(np.mean(np.square(difference)))) if len(frame) else None,
        "isd_peak_ms": float(frame.obs_ms.max()) if len(frame) else None,
        "h10_peak_ms": float(frame.h10_ms.max()) if len(frame) else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Use only archived observations and documentation.")
    parser.add_argument("--wind", type=Path, default=WORK / "wind", help="Existing wind_pairs.csv and decision.json folder")
    parser.add_argument("--out", type=Path, default=R34)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    nc = next((ROOT / "portable/legacy/data/Hazard_data").rglob("*old_202510.nc"))
    wind_file = args.wind / "wind_pairs.csv"
    decision = json.loads((args.wind / "decision.json").read_text("utf-8-sig"))
    if digest(nc) != decision["ibtracs_archive_sha256"]:
        raise ValueError("Frozen IBTrACS SHA-256 differs from the wind experiment")
    if digest(wind_file) != decision["artifacts"]["wind_pairs.csv"]:
        raise ValueError("Wind-pair SHA-256 differs from the wind experiment")
    if not all((R34 / f).exists() for f in DOCS):
        raise FileNotFoundError("Missing frozen NOAA IBTrACS column documentation")
    wind = pd.read_csv(wind_file, dtype={"station": str})
    tracks = track_times(nc, set(wind.sid))
    raw, valid_fixes, tested = match(wind, tracks)
    if not len(tested):
        raise ValueError("No exact station-time match with reported R34")
    summaries = []
    for label, selected in [
        ("all", tested), ("yagi", tested.loc[tested.sid.eq(YAGI)]),
        ("other_storms", tested.loc[~tested.sid.eq(YAGI)]),
        ("within_reported_quadrant", tested.loc[tested.within_quadrant_envelope]),
        ("outside_reported_quadrant", tested.loc[~tested.within_quadrant_envelope]),
        ("in_h10_range", tested.loc[tested.in_control_range]),
        ("within_reported_quadrant_in_h10_range", tested.loc[tested.in_control_range & tested.within_quadrant_envelope]),
        ("yagi_within_reported_quadrant", tested.loc[tested.sid.eq(YAGI) & tested.within_quadrant_envelope]),
        ("shanghai_stations", tested.loc[tested.station.isin(["583211","583620","583670"])]),
    ]:
        summaries.append({"support": label, **scores(selected)})
    for report, frame in tested.groupby("report_type"):
        summaries.append({"support": "type_" + report, **scores(frame)})
    by_storm = [
        {"sid": sid, "storm": storm, **scores(frame)}
        for (sid, storm), frame in tested.groupby(["sid","storm"])
    ]
    by_storm_site = [
        {"sid": sid, "storm": storm, "station": station, "site": site, **scores(frame)}
        for (sid, storm, station, site), frame in tested.groupby(["sid", "storm", "station", "site"])
    ]
    coverage = []
    for sid, frame in raw.groupby("sid"):
        valid = valid_fixes[valid_fixes.sid.eq(sid)]
        subset = tested[tested.sid.eq(sid)]
        coverage.append({
            "sid": sid, "storm": frame.storm.iloc[0], "matched_input":len(frame),
            "exact_noaa_time":int(frame.exact_time.sum()), "raw_usa_fixes":len(valid),
            "r34_unavailable":int(valid.reported_r34_nm.isna().sum()), "r34_eligible":len(subset),
        })
    outputs = {
        "r34_pairs.csv": tested, "r34_yagi_pairs.csv": tested[tested.sid.eq(YAGI)],
        "r34_summary.csv": pd.DataFrame(summaries), "r34_by_storm.csv": pd.DataFrame(by_storm),
        "r34_by_storm_site.csv": pd.DataFrame(by_storm_site), "r34_coverage.csv": pd.DataFrame(coverage),
        "r34_eligible_fixes_including_missing.csv": valid_fixes,
    }
    files = {}
    for name, data in outputs.items():
        file = args.out / name
        data.to_csv(file, index=False, float_format="%.12g", encoding="utf-8-sig")
        files[name] = digest(file)
    receipt = {
        "scope": "Strict original USA fixes. The R34 field is a separate diagnostic from H10 but shares IBTrACS track information. NOAA reports provide point-wind evidence.",
        "criteria": [
            "Exact UTC equality of the observed time, paired H10 time and IBTrACS time. The USA interpolation flag must be O and the reporting agency must be present.",
            "Use valid USA positions and original USA quadrant radii of 1 to 1000 nautical miles only. No interpolation or filling of radii. Exclude missing, invalid and fill-value radii.",
            "WGS84 geodesic centre-to-station bearing clockwise from north. NE, SE, SW and NW correspond to half-open 90-degree sectors in that order, following NOAA IBTrACS column documentation p. 4.",
            "USA radii are maximum spatial extents of US-agency one-minute 34-knot winds in each quadrant. Presence in the envelope does not imply that a point wind reached 34 kt.",
            "NOAA ISD station winds retain their native averaging support. The ISD wind field does not identify the exact averaging duration at each report. Gusts are excluded from the threshold count. No duration adjustment estimated or applied.",
            "Misses refer to observed station-wind exceedances with H10 below 34 kt on the same support. The comparison is separate from the 25.7 m/s building-loss threshold. Scores are pair-weighted descriptive diagnostics.",
        ],
        "threshold_ms": THRESHOLD, "original_pairs": len(wind), "eligible_original_fixes": len(valid_fixes),
        "no_reported_radius": int(valid_fixes.reported_r34_nm.isna().sum()),
        "source_hashes": {"raw_ibtracs": digest(nc), "wind_pairs.csv": digest(wind_file)},
        "documentation": {name: {"url": url, "bytes": (R34/name).stat().st_size, "sha256": digest(R34/name),
                                     "publisher":"NOAA NCEI", "rights":"Official public reference documentation. Cite source."}
                          for name, url in DOCS.items()},
        "summary": summaries, "outputs": files,
    }
    (args.out / "r34_receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False, allow_nan=False)+"\n", "utf-8")
    for record in summaries:
        if record["support"] in ("all","yagi","yagi_within_reported_quadrant","within_reported_quadrant_in_h10_range"):
            print(record)


if __name__=="__main__":
    main()
