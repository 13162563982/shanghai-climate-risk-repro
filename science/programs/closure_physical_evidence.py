"""Recompute the comparisons added in response to the physical-risk reviews."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

import numpy as np
import pandas as pd

import observations


def station_residuals(legacy, upstream, observation_results, output):
    from climada.hazard import TCTracks

    configuration = legacy / "planner-executor-documentations/manifests/S1-direct-R01/candidate_code/Climate"
    sys.path.insert(0, str(configuration))
    from climate_functions import compute_surge_for_tracks
    from importlib import import_module
    cfg = import_module("00_config")
    constants = [getattr(cfg, name) for name in (
        "RMAX_DEFAULT_KM", "HOLLAND_B_DEFAULT", "RHO_WATER", "G", "CD_MAX",
        "FETCH_RMAX_FACTOR", "RHO_AIR", "L_SHELF_M", "H_SHELF_M")]
    coords = {"Daji": (30.81, 122.175), "Tanxu": (30.61, 121.62)}
    tracks = observations.read_tracks(legacy, upstream)
    data = pd.read_csv(observation_results / "dong_surge_series.csv")
    combined = []
    diagnostics = []
    for (year, sid, station), rows in data.groupby(["event_year", "sid", "station"]):
        local_times = []
        for description, extra in zip(rows.time_label, rows.rows_since_label):
            hour, date = description.split()
            if len(date) == 5:
                date = f"{year}-{date}"
            local_times.append(pd.Timestamp(f"{date} {hour}") + pd.Timedelta(hours=int(extra)))
        assert pd.DatetimeIndex(local_times).is_unique
        hourly = TCTracks([tracks[sid].copy(deep=True)])
        hourly.equal_timestep()
        track = hourly.data[0]
        hourly_steps = TCTracks([track.isel(time=slice(i, i + 1)) for i in range(track.sizes["time"])])
        latitude, longitude = coords[station]
        for delta_lat, delta_lon in ((0, 0), (-.025, -.025), (-.025, .025), (.025, -.025), (.025, .025)):
            kernel = compute_surge_for_tracks(hourly_steps, latitude + delta_lat, longitude + delta_lon,
                                              *constants, label=f"{year} {station}")
            series = kernel.S_e_m.where(kernel.skip_reason.eq("")).set_axis(
                pd.to_datetime(kernel.event_time, utc=True))
            for timezone in ("UTC", "Asia/Shanghai"):
                times = pd.DatetimeIndex(local_times).tz_localize(timezone).tz_convert("UTC")
                matches = rows.assign(utc=times, clock_assumption=timezone,
                                      latitude=latitude + delta_lat, longitude=longitude + delta_lon,
                                      nominal_station=delta_lat == 0,
                                      r05_meteorological_m=series.reindex(times).to_numpy())
                combined.append(matches)
                common = matches.dropna(subset=["r05_meteorological_m"])
                residual = common.r05_meteorological_m - common.value_observed_surge_m
                assert not common.empty
                simulated_peak = common.loc[common.r05_meteorological_m.idxmax()]
                observed_peak = common.loc[common.value_observed_surge_m.idxmax()]
                diagnostics.append(dict(
                    sid=sid, event_year=year, station=station, clock_assumption=timezone,
                    latitude=latitude + delta_lat, longitude=longitude + delta_lon,
                    nominal_station=delta_lat == 0, source_hours=len(matches), paired_hours=len(common),
                    observed_paired_peak_m=observed_peak.value_observed_surge_m,
                    r05_paired_peak_m=simulated_peak.r05_meteorological_m,
                    peak_difference_m=simulated_peak.r05_meteorological_m - observed_peak.value_observed_surge_m,
                    peak_time_difference_h=(simulated_peak.utc - observed_peak.utc).total_seconds() / 3600,
                    bias_m=residual.mean(), mae_m=residual.abs().mean(),
                    rmse_m=np.sqrt(np.mean(residual**2)),
                    scope="Meteorological kernel evaluated at the station. Workbook clock ambiguous. No absolute datum."))
    pd.concat(combined, ignore_index=True).drop(columns="scope").to_csv(output / "dong_r05_hourly.csv", index=False)
    pd.DataFrame(diagnostics).to_csv(output / "dong_r05_scores.csv", index=False)
    trace_path = legacy / "二次返修_R02/evidence/results/de_tided_surge_hourly_trace.csv"
    trace = pd.read_csv(trace_path)
    scores = []
    for (sid, station), layer in trace.groupby(["sid", "station"]):
        for modeled in ("regional_meteorological_m", "regional_plus_monthly_sla_m"):
            g = layer.dropna(subset=[modeled, "digitized_station_detided_m"])
            residual = g[modeled] - g.digitized_station_detided_m
            t = pd.to_datetime(g.utc, utc=True)
            scores.append(dict(
                sid=sid, station=station, modelled_quantity=modeled, paired_hours=len(g),
                bias_m=residual.mean(), mae_m=residual.abs().mean(), rmse_m=np.sqrt(np.mean(residual**2)),
                model_paired_peak_m=g[modeled].max(), observed_paired_peak_m=g.digitized_station_detided_m.max(),
                peak_difference_m=g[modeled].max() - g.digitized_station_detided_m.max(),
                peak_time_difference_h=(t.loc[g[modeled].idxmax()] -
                                        t.loc[g.digitized_station_detided_m.idxmax()]).total_seconds() / 3600))
    trace.to_csv(output / "bulletin_detided_hourly.csv", index=False)
    pd.DataFrame(scores).to_csv(output / "bulletin_detided_scores.csv", index=False)


def force_and_defence(legacy, upstream_physical, physical, output):
    ranks = pd.read_csv(physical / "defence_experiments_district.csv")
    ranks = ranks.query("view == 'asof' and catalog == 'synth' and scenario_id == 'present_2023_baseline' and profile == 'C'")
    pairs = []
    for offset, old, new in ((0, "legacy_response", "reference"), (1, "legacy_response_plus1m", "water_plus1m")):
        fields = ["district", "total", "absolute_rank", "relative_rank", "wind", "base_surge", "interaction"]
        pair = ranks.loc[ranks.design.eq(old), fields].merge(
            ranks.loc[ranks.design.eq(new), fields], on="district", validate="1:1", suffixes=("_old", "_corrected"))
        assert len(pair) == 16
        for key in ("absolute_rank", "relative_rank", "total"):
            pair[f"{key}_difference"] = pair[f"{key}_corrected"] - pair[f"{key}_old"]
        pair["water_offset_m"] = offset
        pairs.append(pair)
    pd.concat(pairs).to_csv(output / "river_response_rank.csv", index=False)
    defence = pd.read_csv(physical / "defence_experiments_city.csv")
    for name, val in zip(("base", "plus1"), pairs):
        selection = defence.query("catalogue == 'synth' and scenario == 'present_2023_baseline' and profile == 'C'")
        design = "reference" if name == "base" else "water_plus1m"
        np.testing.assert_allclose(val.total_corrected.sum(), selection.loc[selection.design.eq(design), "total"].item())
    flow = pd.read_csv(upstream_physical / "forcing/summary.csv")
    keep = flow.query("view == 'asof' and catalog == 'synth' and profile in ['nodef', 'full_defence']")
    keep = keep[keep.name.str.startswith("outside_zero__") | keep.name.str.endswith("_q50")]
    open_ = keep[keep.profile.eq("nodef")]
    defended = keep[keep.profile.eq("full_defence")]
    keys = ["scenario_id", "name", "kind"]
    cols = keys + ["wind", "surge", "total", "wind_share", "slr", "shift"]
    linked = open_[cols].merge(defended[cols], on=keys, validate="1:1", suffixes=("_open", "_defended"))
    assert len(linked) > 10
    linked["avoided_total_cny"] = linked.total_open - linked.total_defended
    linked["avoided_total_fraction"] = linked.avoided_total_cny / linked.total_open
    linked["avoided_surge_fraction"] = (linked.surge_open - linked.surge_defended) / linked.surge_open.where(linked.surge_open > 0)
    ref = linked.loc[linked.name.eq("outside_zero__present_2023_baseline"), "total_open"].item()
    linked["change_from_reference"] = linked.total_open / ref - 1
    linked.to_csv(output / "forcing_comparisons.csv", index=False)
    sensitivity = pd.read_csv(physical / "physical_sensitivity_city_windows.csv")
    sensitivity = sensitivity[sensitivity.case.str.startswith(("matched_", "k_"))]
    sensitivity.to_csv(output / "vulnerability_crosses.csv", index=False)
    district = pd.read_csv(physical / "physical_sensitivity_district.csv")
    district = district[district.case.str.startswith(("matched_", "k_"))]
    district.to_csv(output / "vulnerability_districts.csv", index=False)
    source = legacy / "沿海-黄浦江-堤坝防御事实"
    coast = pd.read_csv(source / "海塘堤顶_防浪墙顶_分岸段_2018环评.csv")
    river = pd.read_csv(source / "黄浦江防汛墙_墙顶标高_2025年版.csv")
    coast_rows = pd.DataFrame({
        "system": "coastal", "reach": coast["堤段所在范围"],
        "district_or_side": coast["所在区县"], "crest_m": coast["堤顶高程_m"],
        "separate_wave_wall_m": coast["防浪墙顶高程_m"], "source_year": 2018,
        "datum": "Source/qualified conversion in the coastal provenance register",
        "physical_condition": "Unknown", "event_operation": "Unknown",
        "source_locator": "2018 环评，见事实台账及原文定位",
    })
    river_rows = []
    for _, row in river.iterrows():
        for side, reach in (("west", row["浦西岸段"]), ("east", row["浦东岸段"])):
            if pd.isna(reach) or str(reach).strip() in {"", "-", "—", "无"}:
                continue
            river_rows.append(dict(system="Huangpu", reach=reach, district_or_side=side,
                reach_number=row["序号"], crest_m=row["防汛墙设计标高_m"], source_year=2025, datum="Wusong",
                crest_1985_m=pd.to_numeric(row["防汛墙设计标高_m"], errors="coerce")-1.680,
                seasonally_temporary_design_crest_wusong_m=row["非汛期临时墙顶标高_m"],
                physical_condition="Unknown", event_operation="Unknown",
                source_locator="沪水务〔2025〕389号，附件1"))
    pd.concat([coast_rows,pd.DataFrame(river_rows)], ignore_index=True).to_csv(output / "defence_inventory_evidence.csv", index=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--science-physical", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    legacy = observations.ROOT / "portable/legacy"
    observations.OUTPUT = args.out
    observations.airports(legacy, args.upstream, include_extra=True, include_closure=True)
    station_residuals(legacy, args.upstream, args.results / "observations", args.out)
    force_and_defence(legacy, args.science_physical, args.results / "physical", args.out)


if __name__ == "__main__":
    main()
