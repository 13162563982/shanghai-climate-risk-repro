from __future__ import annotations

import argparse
import hashlib
import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

from observations import read_tracks
from upgrade_water_forcing import GEOD, hourly_stage

ROOT = Path(__file__).resolve().parents[1]
WATER = ROOT / "model_upgrade/water"
LEGACY = ROOT / "portable/legacy"
EVIDENCE = ROOT / "model_upgrade/evidence/water"

# Approximate shoreline positions. Normals are a local geometry convention:
# towards the Hangzhou Bay north shore at Luchaogang and its proxy at this
# inland estuarine gauge. These normals are not estimated from the scores.
SITES = {
    "2021197N17135": {"name": "芦潮港", "lat": 30.86, "lon": 121.83,
                     "shore_normal_east": -0.35, "shore_normal_north": 0.94},
    "2022247N26147": {"name": "黄浦公园", "lat": 31.244, "lon": 121.491,
                     "shore_normal_east": -1.0, "shore_normal_north": 0.0},
}


def _hash(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def grade(group, column):
    model = group[column]
    observed = group["digitized_station_detided_m"]
    difference = model - observed
    time_difference = (group.loc[model.idxmax(), "utc"] -
                       group.loc[observed.idxmax(), "utc"]).total_seconds() / 3600.
    return {"paired_hours": len(group), "bias_m": difference.mean(),
            "mae_m": difference.abs().mean(), "rmse_m": np.sqrt(np.mean(difference ** 2)),
            "observed_peak_m": observed.max(), "model_peak_m": model.max(),
            "peak_difference_m": model.max() - observed.max(), "peak_time_difference_h": time_difference}


def site_comparisons(output):
    baseline = ROOT / "results/closure/observed/bulletin_detided_hourly.csv"
    data = pd.read_csv(baseline)
    data["utc"] = pd.to_datetime(data["utc"], utc=True)
    tracks = read_tracks(LEGACY, None)
    comparison = []
    scores = []
    for sid, data_event in data.groupby("sid"):
        site = SITES[sid]
        track = tracks[sid]
        modeled = hourly_stage(track, [site]).drop(columns="station")
        merged = data_event.merge(modeled, on="utc", how="left", validate="1:1")
        merged["supplied_monthly_sla_m"] = merged.regional_plus_monthly_sla_m - merged.regional_meteorological_m
        merged["site_meteorological_plus_sla_m"] = merged.meteorological_m + merged.supplied_monthly_sla_m
        merged["site_scalar_plus_sla_m"] = merged.scalar_stage_m + merged.supplied_monthly_sla_m
        candidates = ["regional_meteorological_m", "regional_plus_monthly_sla_m", "ib_m", "scalar_stage_m",
                      "meteorological_m", "site_meteorological_plus_sla_m", "site_scalar_plus_sla_m"]
        common = merged.dropna(subset=candidates + ["digitized_station_detided_m"])
        merged["scored_common_support"] = merged.index.isin(common.index)
        merged["station_latitude"] = site["lat"]
        merged["station_longitude"] = site["lon"]
        for column in candidates:
            scores.append({"sid": sid, "station": site["name"], "comparison": column,
                           **grade(common, column)})
        comparison.append(merged)
    by_site = pd.DataFrame(scores)
    by_site.to_csv(output / "site_residual_scores.csv", index=False)
    pd.concat(comparison, ignore_index=True).to_csv(output / "site_residual_time_pairs.csv", index=False)
    by_quantity = by_site.pivot(index="comparison", columns="sid", values="rmse_m")
    reference = by_quantity.loc["regional_meteorological_m"]
    candidates = by_quantity.loc[["ib_m", "scalar_stage_m", "meteorological_m"]]
    clears = list(candidates.index[candidates.lt(reference, axis="columns").all(axis=1)])
    return {"source": baseline.relative_to(ROOT).as_posix(), "source_sha256": _hash(baseline),
            "scores": "site_residual_scores.csv", "time_pairs": "site_residual_time_pairs.csv",
            "new_meteorological_candidates_improving_both_storms": clears,
            "validation_scope": "Two event-level diagnostics on matched native track times, using published digitized de-tided station records. Coordinates and normals are approximate. Independent storm validation remains pending.",
            "central_forcing_promoted": False}


def workbook_scope(output):
    archive = ROOT / "证据/Dong/source.zip"
    with zipfile.ZipFile(archive) as source:
        member = next(name for name in source.namelist() if name.endswith("/ssl - comparison.xlsx"))
        contents = source.read(member)
    workbook = load_workbook(io.BytesIO(contents), read_only=True, data_only=True)
    data = pd.read_csv(ROOT / "results/observations/dong_surge_series.csv")
    times = [pd.Timestamp(f"{year}-{date} {clock}" if len(date) == 5 else f"{date} {clock}")
             + pd.Timedelta(hours=int(extra))
             for label, extra, year in zip(data.time_label, data.rows_since_label, data.event_year)
             for clock, date in [label.split()]]
    data["workbook_naive_clock"] = times
    data = data.rename(columns={"value_observed_surge_m": "observed_water_level_as_published_m",
                                "value_regional_hydrodynamic_model_m": "published_coupled_model_water_level_m"})
    data = data.drop(columns=["scope", "difference_m"])
    modeled_wind_rows = []
    for excel_row, values in enumerate(workbook["07 (2)"].values, start=1):
        if excel_row <= 2:
            continue
        for station, without, with_wind in (("Daji", 6, 7), ("Tanxu", 9, 10)):
            if isinstance(values[without], (float, int)) and isinstance(values[with_wind], (float, int)):
                modeled_wind_rows.append({"excel_row": excel_row, "station": station, "event_year": 1997,
                                          "published_1997_without_wind_m": values[without],
                                          "published_1997_with_wind_m": values[with_wind]})
    data = data.merge(pd.DataFrame(modeled_wind_rows), how="left",
                      on=["excel_row", "station", "event_year"], validate="1:1")
    data["published_wind_effect_m"] = data.published_1997_with_wind_m - data.published_1997_without_wind_m
    data["observation_scope"] = "Water level as published. Tide removal, clock and vertical datum unresolved."
    data["wind_effect_scope"] = "Published simulation with minus without wind. Model diagnostic."
    diagnostics = []
    for (year, station), group in data.groupby(["event_year", "station"]):
        hours = (group.workbook_naive_clock - group.workbook_naive_clock.min()).dt.total_seconds() / 3600.
        arg = np.pi * 2. * hours / 12.4206
        basis = np.column_stack((np.ones(len(arg)), np.sin(arg), np.cos(arg)))
        y = group.observed_water_level_as_published_m.to_numpy()
        fit = basis @ np.linalg.lstsq(basis, y, rcond=None)[0]
        diagnostics.append({"event_year": year, "station": station, "observations": len(group),
                            "published_observed_peak_m": y.max(), "published_coupled_model_peak_m":
                                group.published_coupled_model_water_level_m.max(),
                            "semidiurnal_station_variance_fraction":
                                1. - np.sum((y - fit) ** 2) / np.sum((y - y.mean()) ** 2),
                            "compare_to_meteorological_residual": False})
    data.to_csv(output / "dong_water_level_scope_and_components.csv", index=False)
    pd.DataFrame(diagnostics).to_csv(output / "dong_water_level_scope_summary.csv", index=False)
    first = data.loc[data.station.eq("Tanxu") & data.event_year.eq(1997)].iloc[0]
    return {"doi": "10.5194/nhess-22-931-2022", "archive_sha256": _hash(archive), "workbook": member,
            "observation_scope": "The publisher reports water levels in Figure 7. The MIKE 21 comparator includes astronomical tides. Neither the manuscript nor the workbook documents the subtraction needed to identify meteorological residuals.",
            "first_1997_tanxu_m": {"observed": first.observed_water_level_as_published_m,
                                   "with_wind": first.published_1997_with_wind_m,
                                   "without_wind": first.published_1997_without_wind_m},
            "semidiurnal_diagnostic_scores": "dong_water_level_scope_summary.csv",
            "direct_peak_bias_claim_supported": False}


def evidence_limits(output):
    data = pd.read_csv(ROOT / "results/closure/observed/sar_overpass_scores.csv")
    radar = data.query("profile == 'nodef' and vv_db == -16").iloc[0]
    area = pd.read_csv(ROOT / "results/closure/observed/sar_overpass_coverage.csv")
    return {"sar": {"open_land_pixels": int(radar.common_pixels), "radar_candidate_pixels": int(radar.radar_candidate_pixels),
                    "model_wet_pixels": int(radar.model_wet_pixels), "hits": int(radar.hits),
                    "sites_missing_temporal_overlap": area.loc[~area.in_track_time, "area"].tolist(),
                    "time_from_recorded_peak_hours": -26.08,
                    "attribution": "The thresholded flood candidate mask covers the available open terrain at the overpass. Local causes, observed wetness and flood extent at event peak remain unresolved."},
            "historical_2d_status": "Observed boundary elevations, domain elevation and the actual operated barriers are not linked in a common vertical datum."}


def official_peak_register(output):
    path = LEGACY / "planner-executor-documentations/manifests/S1-direct-R01/T07/surge_validation_results.csv"
    original = pd.read_csv(path)
    peak = original.loc[original.obs_kind.isin(["total_high_water", "detided_event_peak"]),
                        ["event_key", "year", "local_name", "station", "obs_value_m", "obs_kind",
                         "observation_datum", "obs_time_or_window", "source", "source_page", "applicability"]].copy()
    peak["eligible_as_absolute_boundary_in_common_datum"] = False
    peak.to_csv(output / "official_station_peak_register.csv", index=False)
    valid = peak.loc[peak.obs_kind.eq("detided_event_peak")]
    totals = peak.loc[peak.obs_kind.eq("total_high_water")]
    return {"register": "official_station_peak_register.csv", "source_sha256": _hash(path),
            "residual_peaks": int(len(valid)), "total_water_peaks": int(len(totals)),
            "residual_peaks_by_year": {str(k): int(v) for k, v in valid.groupby("year").size().items()},
            "absolute_stage_common_datum_count": 0,
            "scope": "Reported peak observations, preserving site, time and observation kind. These peak points do not provide local forcing hydrographs in a common vertical datum."}


def tide_evidence(output):
    constituents = ROOT / "results/observations/hamtide_coastal_constituents.csv"
    table = pd.read_csv(constituents)
    assert table.groupby("site").constituent.nunique().eq(9).all()
    table.to_csv(output / "hamtide_forcing_scope.csv", index=False)
    markers = ["site", "grid_lat", "grid_lon", "distance_km", "amplitude_m"]
    m2 = table.loc[table.constituent.eq("m2"), markers].to_dict(orient="records")
    source = EVIDENCE / "gtsm_access_probe.json"
    access = json.loads(source.read_text(encoding="utf-8")) if source.exists() else {}
    return {"m2": m2, "constituent_source_sha256": _hash(constituents),
            "scope": "Nine open-water harmonics around the model mean sea level. No common inland datum or observed event-stage connection. No phase screening selection by outcome.",
            "gtsm_access_probe": access,
            "gtsm_used": False}


def archived_pudong(output):
    path = LEGACY / "planner-executor-documentations/manifests/S1-direct-R01/T07/v6_structure_matched_cells.parquet"
    data = pd.read_parquet(path)
    simply_wet = data.max_depth_s1_nodef_m.ge(.1)
    local_wet = data.max_depth_v6_nodef_m.ge(.1)
    river = data.distance_river_m.le(2500.)
    return {"archive": path.relative_to(ROOT).as_posix(), "archive_sha256": _hash(path),
            "n_land_cells": len(data), "old_s1_wet_cells": int(simply_wet.sum()),
            "old_diffusion_wet_cells": int(local_wet.sum()), "old_s1_only_coast_distance_wet_cells": int((simply_wet & ~river).sum()),
            "old_s1_wet_cells_ground_at_or_above_4p5m": int((simply_wet & data.elevation_input_m.ge(4.5)).sum()),
            "archived_comparison_scope": "Regional coast and river water source versus narrow river inlet within a masked diffusion proxy. Both see a 4.5 m numerical peak."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=WATER)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    receipt = {"observation_scores": site_comparisons(args.out), "dong_observation_review": workbook_scope(args.out),
               "old_pudong": archived_pudong(args.out), "historic_evidence": evidence_limits(args.out),
               "tide": tide_evidence(args.out), "official_peaks": official_peak_register(args.out)}
    (args.out / "water_observation_receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n",
                                                              encoding="utf-8")


if __name__ == "__main__":
    main()
