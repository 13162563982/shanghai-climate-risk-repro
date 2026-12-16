"""Reproduce version R05 local checks from archived observations and frozen inputs."""
from __future__ import annotations

import argparse
import gzip
import io
import json
import pickle
import re
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "证据"
OUTPUT = ROOT / "results" / "observations"
STATIONS = {"Hongqiao": "583670", "Pudong": "583211"}
SEED = 20261215

# Provider names sometimes differ from the China event name or numeric convention.
# These aliases follow the dates and original name in CFDID.
STORM_ALIASES = {"RUSA": "KROSA"}
GAUGES = {
    "1997": (("Daji", 8, 9), ("Tanxu", 11, 12)),
    "2007": (("Daji", 1, 2), ("Tanxu", 4, 5)),
}
GAUGE_SIDS = {"1997": "1997217N06168", "2007": "2007257N16134"}


def read_tracks(legacy: Path, upstream: Path | None) -> dict:
    if upstream is None:
        root = legacy / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    else:
        root = upstream / "results" / "cold" / "wind"
    return {t.attrs["sid"]: t for t in pickle.loads((root / "tc_tracks_shanghai.pkl").read_bytes()).data}


def csv(frame: pd.DataFrame, name: str) -> None:
    frame.to_csv(OUTPUT / (name + ".csv"), index=False, encoding="utf-8-sig", float_format="%.10g")


def cfdid(legacy: Path, physical: Path | None) -> None:
    import netCDF4

    source = SOURCE / "CFDID/China Flood Disaster Impact Database.csv"
    d = pd.read_csv(source)
    sh = d.loc[d["Province"].eq("Shanghai")].copy()
    events = pd.read_csv(legacy / "planner-executor-documentations/manifests/S3-direct-R01/catalog/catalog_events.csv")
    events = events[events.catalog.eq("hist")]
    agency = pd.read_csv(legacy / "二次返修_R02/evidence/results/catalogue_agency_event_crosswalk.csv").set_index("sid")
    best_track = next((legacy / "data" / "Hazard_data").rglob("*old_202510.nc"))
    with netCDF4.Dataset("ibtracs.nc", memory=best_track.read_bytes()) as raw:
        track = pd.DataFrame({
            "sid": netCDF4.chartostring(raw["sid"][:]),
            "season": raw["season"][:],
            "name": netCDF4.chartostring(raw["name"][:]),
        })
    def match(row: pd.Series) -> pd.Series:
        field = str(row["Typhoon information"])
        m = re.search(r"Typhoon (.+)", field)
        if not m:
            return pd.Series({"sid": "", "matching": "outside TC ledger"})
        name = m.group(1).upper()
        candidate = STORM_ALIASES.get(name, name)
        a = track.loc[track.season.eq(row["Start year"]) & track.name.str.upper().eq(candidate)]
        if len(a) != 1:
            return pd.Series({"sid": "", "matching": "no unique same-year name in IBTrACS"})
        rec = a.iloc[0]
        inside = rec.sid in agency.index
        return pd.Series({
            "sid": rec.sid,
            "matching": "year and storm name" if name == candidate else "probable alias by 2007 October 7–8 impact and Chinese storm number 0716; CFDID lists Rusa",
            "USA_catalogued": rec.sid in events.event_key.values,
            "CMA_operational": bool(inside and agency.loc[rec.sid, "cma_operational"]),
            "regional_agency_ledger": inside,
        })
    result = pd.concat([sh, sh.apply(match, axis=1)], axis=1)
    result = result.merge(events[["event_key", "filter_nearest_utc", "nearest_km"]], how="left", left_on="sid", right_on="event_key", validate="many_to_one")
    money = "Direct economic losses (million CNY)"
    collapse = "Collapsed dwellings (thousand rooms)"
    damaged = "Damaged dwellings (thousand rooms)"
    result["eligible_structural_loss_fit"] = False
    result["quantitative_scope"] = "Multi-hazard, multi-sector direct loss, rooms, or reporting footprint"
    csv(result, "cfdid_shanghai_matching")
    if physical is not None:
        simulation = pd.read_parquet(physical / "cases" / "central" / "events.parquet")
        simulation = simulation[simulation.catalog.eq("hist") & simulation.scenario_id.eq("hist_replay")]
        observed = result.loc[result.sid.ne(""), ["sid","Typhoon information","Specific location",money,collapse,damaged]]
        columns = ["event_key","profile","wind","base_surge","interaction","total","wet_buildings"]
        paired = observed.merge(simulation[columns], how="left", left_on="sid", right_on="event_key", validate="one_to_many")
        paired["comparison_scope"] = "CFDID records total multi-sector impacts. Model columns cover fixed-portfolio structural damage."
        csv(paired, "cfdid_named_event_scope_comparison")
    t = result[result["Disaster category"].eq("typhoon")]
    summary = {
        "all_database_rows": len(d),
        "province_exclusive_shanghai_rows": len(result),
        "shanghai_named_typhoon_rows": len(t),
        "matched_same_year_sid": int(t.sid.ne("").sum()),
        "matched_regional_agency_ledger": int(t["regional_agency_ledger"].eq(True).sum()),
        "matched_archived_historical_sid": int(t["USA_catalogued"].eq(True).sum()),
        "reported_typhoon_nominal_amounts": int(t[money].notna().sum()),
        "typhoons_with_dwelling_amounts": int(t[[collapse, damaged]].notna().any(axis=1).sum()),
        "eligible_separate_building_repair_cost": 0,
    }
    (OUTPUT / "cfdid_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")


def read_noaa(path: Path, airport: str, report_types=("FM-15", "FM-16")) -> list[dict]:
    rows = []
    for line in gzip.decompress(path.read_bytes()).decode("ascii", errors="replace").splitlines():
        if len(line) < 70 or line[41:46].strip() not in report_types or line[69] not in ("1", "5"):
            continue
        value = int(line[65:69])
        if value == 9999:
            continue
        rows.append(dict(
            airport=airport, utc=line[15:27], lat=int(line[28:34]) / 1000, lon=int(line[34:41]) / 1000,
            report=line[41:46].strip(), wind_type=line[63], quality=line[69], observed_report_wind_ms=value / 10,
        ))
    return rows


def metrics(g: pd.DataFrame, rng: np.random.Generator) -> dict:
    dif = g.model_1min_10m_ms - g.observed_report_wind_ms
    cluster = pd.DataFrame({"sid": g.sid, "difference": dif, "difference2": dif**2}).groupby("sid").agg(
        count=("difference", "size"), diff=("difference", "sum"), diff2=("difference2", "sum")
    ).to_numpy()
    simulated = cluster[rng.integers(len(cluster), size=(4000, len(cluster)))].sum(axis=1)
    b1, b2 = np.quantile(simulated[:, 1] / simulated[:, 0], [.025, .975])
    r1, r2 = np.quantile(np.sqrt(simulated[:, 2] / simulated[:, 0]), [.025, .975])
    return dict(pairs=len(g), events=g.sid.nunique(), bias=dif.mean(), mae=dif.abs().mean(),
                rmse=np.sqrt(np.mean(dif**2)), bias_p025=b1, bias_p975=b2, rmse_p025=r1, rmse_p975=r2)


def airports(legacy: Path, upstream: Path | None, include_extra: bool = False,
             include_closure: bool = False) -> None:
    from climada.hazard import Centroids, TCTracks
    from climada.hazard.trop_cyclone import TropCyclone

    raw = legacy / "二次返修_R02/evidence/raw"
    observations = []
    for airport in STATIONS:
        files = list(raw.glob(airport + "_*_NOAA.gz"))
        if include_extra:
            files.extend(f for f in (SOURCE/"NOAA").glob(airport + "_*_NOAA.gz") if f.name not in {x.name for x in files})
        for file in files:
            observations.extend(read_noaa(file, airport))
    if include_closure:
        for year in (2011, 2013):
            observations.extend(read_noaa(SOURCE / "补查" / f"isd_hongqiao_{year}.gz", "Hongqiao"))
        observations.extend(read_noaa(
            SOURCE / "逐项终审/风和水位/583620-99999-2024.gz", "Shanghai 583620", ("FM-12",)))
    station = pd.DataFrame(observations)
    station["utc"] = pd.to_datetime(station.utc, format="%Y%m%d%H%M", utc=True)
    station = station.sort_values(["airport", "utc", "report"]).drop_duplicates(["airport", "utc"], keep="first")
    tracks = read_tracks(legacy, upstream)
    file = legacy / "planner-executor-documentations/manifests/S3-direct-R01/catalog/catalog_events.csv"
    events = pd.read_csv(file).query('catalog == "hist"')
    candidates = events[events.nearest_local_year.isin(station.utc.dt.year.unique())].copy()
    event_rows = []
    peaks = []
    for rec in candidates.itertuples(index=False):
        instant = pd.Timestamp(rec.nearest_utc)
        g = station[station.utc.between(instant - pd.Timedelta(hours=36), instant + pd.Timedelta(hours=36))]
        if g.empty:
            continue
        coords = g.groupby("airport")[["lat", "lon"]].median()
        tr = tracks[rec.event_key]
        times = pd.DatetimeIndex(tr.time.values, tz="UTC")
        tc = TCTracks([tr])
        points = Centroids(lat=coords.lat.values, lon=coords.lon.values)
        haz = TropCyclone.from_tracks(tc, centroids=points, model="H10", store_windfields=True, intensity_thres=.0001, max_dist_eye_km=300)
        fields = np.linalg.norm(haz.windfields[0].toarray().reshape(len(times), len(coords), 2), axis=2)
        for j, (airport, xy) in enumerate(coords.iterrows()):
            g_site = g[g.airport == airport].reset_index(drop=True)
            delta_lat = xy.lat - tr.lat.to_numpy()
            delta_lon = xy.lon - tr.lon.to_numpy()
            angle = (delta_lon + 180) % 360 - 180
            eye_distance = 111.12 * np.hypot(delta_lat, angle * np.cos(np.deg2rad(tr.lat.to_numpy())))
            model_in_window = np.flatnonzero(np.abs(times - instant) <= pd.Timedelta(hours=36))
            for i in model_in_window:
                t = times[i]
                offsets = (g_site.utc - t).abs()
                k = offsets.idxmin()
                delta_min = offsets[k].total_seconds() / 60
                if delta_min <= 10:
                    event_rows.append(dict(sid=rec.event_key, storm=rec.storm_name, airport=airport,
                        model_utc=t, obs_utc=g_site.utc[k], time_offset_min=delta_min, site_lat=xy.lat, site_lon=xy.lon,
                        eye_distance_km=eye_distance[i], native_first=i == 0,
                        in_model_range=1e-3 < eye_distance[i] <= 300 and i != 0,
                        model_1min_10m_ms=fields[i, j], observed_report_wind_ms=g_site.observed_report_wind_ms[k]))
            if len(model_in_window):
                peak_idx = model_in_window[np.argmax(fields[model_in_window, j])]
                obs_idx = g_site.observed_report_wind_ms.idxmax()
                peaks.append(dict(sid=rec.event_key, storm=rec.storm_name, airport=airport,
                    model_peak_utc=times[peak_idx], observed_peak_utc=g_site.utc[obs_idx],
                    model_1min_10m_ms=fields[peak_idx, j], observed_report_wind_ms=g_site.observed_report_wind_ms[obs_idx],
                    station_report_count=len(g_site), observed_wind_report_type=g_site.report[obs_idx]))
    d = pd.DataFrame(event_rows)
    p = pd.DataFrame(peaks)
    p["peak_time_offset_hours"] = (p.model_peak_utc - p.observed_peak_utc).dt.total_seconds() / 3600
    p["model_minus_observation_peak_ms"] = p.model_1min_10m_ms - p.observed_report_wind_ms
    assert d.loc[~d.in_model_range, "model_1min_10m_ms"].eq(0).all()
    assert d.time_offset_min.max() <= 10
    assert not d.duplicated(["sid", "airport", "model_utc"]).any()
    before = d.sid.str[:4].astype(int) <= 2023
    rng = np.random.default_rng(SEED)
    scores = []
    robustness = []
    for cut, selected in [("all", d), ("through_2023", d[before]), ("after_2023", d[~before])]:
        for domain, group in [("72h", selected), ("eye_300km", selected[selected.in_model_range])]:
            for site, subset in group.groupby("airport", sort=True):
                scores.append(dict(catalogue=cut, scope=domain, airport=site, **metrics(subset, rng)))
                if domain == "eye_300km":
                    for event in subset.sid.unique():
                        residuals = subset.loc[subset.sid.ne(event)]
                        if not residuals.empty:
                            robustness.append(dict(catalogue=cut, scope=domain, airport=site, omitted_sid=event,
                                                   **metrics(residuals, rng)))
    thresh = []
    for t in (23, 25.7, 28.5):
        for (source, data) in [("72h independent station peaks", p), ("same_times", d.groupby(["airport","sid"], as_index=False)[
                ["model_1min_10m_ms","observed_report_wind_ms"]].max())]:
            modeled = data.model_1min_10m_ms >= t
            observed = data.observed_report_wind_ms >= t
            thresh.append(dict(threshold_ms=t, source=source, sites_events=len(data), model_count=int(modeled.sum()),
                               obs_count=int(observed.sum()), coincident_count=int((modeled & observed).sum()),
                               missed_count=int((~modeled & observed).sum()),
                               model_only_count=int((modeled & ~observed).sum())))
    prefix = "noaa_closure" if include_closure else ("noaa_extra" if include_extra else "noaa")
    csv(d, prefix + "_time_pairs")
    csv(p, prefix + "_peaks")
    csv(pd.DataFrame(scores), prefix + "_cluster_metrics")
    csv(pd.DataFrame(robustness), prefix + "_leave_one_storm")
    threshold_table = pd.DataFrame(thresh)
    if not include_closure:
        threshold_table = threshold_table.drop(columns=["missed_count", "model_only_count"])
    csv(threshold_table, prefix + "_threshold_summary")


def hamtide() -> None:
    import netCDF4

    out = []
    sites = {"Luchaogang_coast": (121.83, 30.86), "Pudong_offshore": (122.125, 31.125),
             "Yangtze_estuary_offshore": (122.25, 31.5)}
    for path in sorted((SOURCE / "HAMTIDE").glob("*.hamtide11a.nc")):
        with netCDF4.Dataset("hamtide.nc", memory=path.read_bytes()) as data:
            lon = np.asarray(data["LON"][:])
            lat = np.asarray(data["LAT"][:])
            kx = np.flatnonzero((lon >= 120.5) & (lon <= 123))
            ky = np.flatnonzero((lat >= 30) & (lat <= 32.5))
            slant = (slice(ky[0], ky[-1] + 1), slice(kx[0], kx[-1] + 1))
            amp = data["AMPL"][slant].filled(np.nan)
            phase = data["PHAS"][slant].filled(np.nan)
            factor = {"cm": .01, "m": 1.}[data["AMPL"].units.strip()]
            for site, (x, y) in sites.items():
                dist = 111.12 * np.hypot((lon[kx][None, :] - x)*np.cos(np.deg2rad(y)), lat[ky][:, None] - y)
                j, i = np.unravel_index(np.argmin(np.where(np.isfinite(amp), dist, np.inf)), dist.shape)
                out.append(dict(site=site, intended_lat=y, intended_lon=x, grid_lat=lat[ky[j]], grid_lon=lon[kx[i]],
                    distance_km=dist[j, i], constituent=path.name.split(".")[0], amplitude_m=amp[j, i]*factor,
                    phase_native=phase[j, i], phase_units=data["PHAS"].units,
                    scope="Global tide harmonic about grid mean. Different datum and spatial support from Huangpu levels."))
    csv(pd.DataFrame(out), "hamtide_coastal_constituents")


def tongji() -> None:
    time = []
    for path in sorted((SOURCE / "Tongji").glob("*CSV.zip")):
        with zipfile.ZipFile(path) as z:
            files = [n for n in z.namelist() if n.endswith(".csv") and "/observations/" in n]
            if not files:
                continue
            for filename in files:
                df = pd.read_csv(io.BytesIO(z.read(filename)), usecols=["timestamp", "height_m","horizontal_wind_speed_mps","wind_status"])
                df["time"] = pd.to_datetime(df.timestamp, format="mixed", errors="coerce").dt.floor("10min")
                df = df[df.horizontal_wind_speed_mps.notna()]
                df["accepted_speed_ms"] = df.horizontal_wind_speed_mps.where(df.wind_status.eq(1) | df.wind_status.isna())
                df["event"] = path.stem.removesuffix("_CSV")
                time.append(df.groupby(["event", "time","height_m"], as_index=False).accepted_speed_ms.agg(
                    accepted_sum="sum", sample_count="count", finite_count="size"))
    if time:
        ts = pd.concat(time).groupby(["event", "time", "height_m"], as_index=False)[
            ["accepted_sum","sample_count","finite_count"]].sum()
        ts["retention"] = ts.sample_count / ts.finite_count
        ts["mean_speed_ms"] = ts.accepted_sum / ts.sample_count
        ts["support"] = "Bebinca native 10-min profiles. Other events require >=5 accepted rows and >=80% of finite rows"
        ts = ts[(ts.event.str.contains("Bebinca") & ts.sample_count.ge(1)) | (ts.sample_count.ge(5) & ts.retention.ge(.8))]
        csv(ts, "tongji_wind_profiles")
        peaks = ts[ts.groupby(["event","height_m"], sort=False).mean_speed_ms.transform("max").eq(ts.mean_speed_ms)]
        csv(peaks, "tongji_wind_profile_peaks")


def figshare() -> None:
    rows = []
    path = SOURCE / "Figshare/Bebinca_DWL_raw_exports_20240916.zip"
    with zipfile.ZipFile(path) as archive:
        stations = {x["station_id"]: x for x in json.loads(archive.read("stations.json"))}
        all_columns = [f"{height:.1f}m WindSpeed" for height in (52.0,77.9,103.9,129.9,311.8,389.7)]
        for name in archive.namelist():
            if not name.startswith("raw/"):
                continue
            station = name.split("/")[1]
            frame = pd.read_csv(io.BytesIO(archive.read(name)), skiprows=1, usecols=["Date_time", *all_columns])
            frame["timestamp"] = pd.to_datetime(frame.Date_time, format="%Y%m%d %H:%M:%S").dt.tz_localize("Asia/Shanghai")
            frame = frame[frame.timestamp.between(pd.Timestamp("2024-09-16T01:30:00+08:00"),
                                                 pd.Timestamp("2024-09-16T12:00:00+08:00"))]
            for column in all_columns:
                speed = pd.to_numeric(frame[column], errors="coerce")
                speed = speed[speed.ge(0) & ~speed.isin([999,9999])]
                if speed.empty:
                    continue
                data = pd.DataFrame({"timestamp": frame.timestamp.loc[speed.index], "speed_ms": speed})
                data["height_m"] = float(column.split("m")[0])
                data["station"] = station
                rows.append(data)
    observations = pd.concat(rows, ignore_index=True).drop_duplicates(["station","height_m","timestamp"])
    observations["time_utc"] = observations.timestamp.dt.tz_convert("UTC").dt.floor("10min")
    periods = observations.groupby(["station","height_m","time_utc"], as_index=False).speed_ms.agg(
        mean_speed_ms="mean", positive_or_zero_samples="size")
    periods = periods[periods.positive_or_zero_samples.ge(90)].copy()
    periods["scope"] = "Exploratory high-level 10-min means, sentinel filtered; no external AWS rain flag or SNR reweighting"
    for col in ("latitude_degrees_north","longitude_degrees_east"):
        periods[col] = periods.station.map({station: value[col] for station,value in stations.items()})
    csv(periods, "figshare_wind_profiles")
    peak_rows = periods.groupby(["station","height_m"]).mean_speed_ms.idxmax()
    csv(periods.loc[peak_rows], "figshare_wind_profile_peaks")


def dong(legacy: Path, upstream: Path | None) -> None:
    from openpyxl import load_workbook

    with zipfile.ZipFile(SOURCE / "Dong/source.zip") as z:
        member = next(x for x in z.namelist() if x.endswith("/ssl - comparison.xlsx"))
        work = load_workbook(io.BytesIO(z.read(member)), read_only=True, data_only=True)
        sheet = work["07"]
        rows = list(sheet.values)
        member = next(x for x in z.namelist() if x.endswith("/wind - comparison.xlsx"))
        wind = load_workbook(io.BytesIO(z.read(member)), read_only=True, data_only=True)
        wind_rows = {year: list(wind[year[-2:]].values) for year in GAUGES}
    data = []
    for year, pairs in GAUGES.items():
        time_col = 0 if year == "2007" else 7
        sequence = 0
        for i, row in enumerate(rows[2:], 3):
            if isinstance(row[time_col], str) and re.search(r"\d{2}:\d{2}", row[time_col]):
                label = row[time_col].strip()
                sequence = 0
            for j, (station, observed, modeled) in enumerate(pairs):
                if len(row) <= modeled or not isinstance(row[observed], (int, float)) or not isinstance(row[modeled], (int, float)):
                    continue
                data.append(dict(event_year=int(year), sid=GAUGE_SIDS[year], station=station,
                    sheet="07", excel_row=i, time_label=label, rows_since_label=sequence,
                    value_observed_surge_m=row[observed], value_regional_hydrodynamic_model_m=row[modeled],
                    scope="Published station residual and Dong hydrodynamic comparison"))
            sequence += 1
    d = pd.DataFrame(data)
    d["difference_m"] = d.value_regional_hydrodynamic_model_m - d.value_observed_surge_m
    csv(d, "dong_surge_series")
    metrics_rows = []
    for (year, station), g in d.groupby(["event_year", "station"]):
        metrics_rows.append(dict(event_year=year, station=station, count=len(g),
                                 observed_peak_m=g.value_observed_surge_m.max(),
                                 dong_model_peak_m=g.value_regional_hydrodynamic_model_m.max(),
                                 bias_m=g.difference_m.mean(), rmse_m=np.sqrt(np.mean(g.difference_m**2))))
    csv(pd.DataFrame(metrics_rows), "dong_surge_summary")
    records = []
    for year, values in wind_rows.items():
        for i, row in enumerate(values[2:], 3):
            for station, obs, mod, dir_obs, dir_mod in [
                ("Daji", 1, 2, 5, 6), ("Tanxu", 3, 4, 7, 8)
            ]:
                if not isinstance(row[obs], (int, float)) or not isinstance(row[mod], (int, float)):
                    continue
                records.append(dict(event_year=int(year), sid=GAUGE_SIDS[year], station=station,
                    sheet=year[-2:], excel_row=i, observed_speed_ms=row[obs], dong_modeled_speed_ms=row[mod],
                    observed_direction_deg=row[dir_obs], dong_modeled_direction_deg=row[dir_mod]))
    values = pd.DataFrame(records)
    values["difference_ms"] = values.dong_modeled_speed_ms - values.observed_speed_ms
    csv(values, "dong_wind_series")
    rows = []
    for (year, station), g in values.groupby(["event_year", "station"]):
        rows.append(dict(event_year=year, station=station, n=len(g), observed_peak_ms=g.observed_speed_ms.max(),
                         dong_peak_ms=g.dong_modeled_speed_ms.max(), bias_ms=g.difference_ms.mean(),
                         rmse_ms=np.sqrt(np.mean(g.difference_ms**2))))
    csv(pd.DataFrame(rows), "dong_wind_summary")

    # Figure 2 labels the stations without a coordinate table. Use the map's
    # 0.5 degree ticks to locate each marker and perturb both axes by 0.025 degrees.
    from climada.hazard import Centroids, TCTracks
    from climada.hazard.trop_cyclone import TropCyclone
    coordinates = {"Daji": (30.81, 122.175), "Tanxu": (30.61, 121.62)}
    tracks = read_tracks(legacy, upstream)
    with zipfile.ZipFile(SOURCE / "Dong/source.zip") as z:
        member = next(x for x in z.namelist() if x.endswith("/wind - comparison.xlsx"))
        w = load_workbook(io.BytesIO(z.read(member)), read_only=True, data_only=True)
    rows = []
    for (year, name), group in values.groupby(["event_year", "station"]):
        tab = list(w[str(year)[-2:]].values)
        start = pd.Timestamp(tab[2][0].strip().replace(".", ":") if "." in tab[2][0] else tab[2][0])
        end = start + pd.Timedelta(hours=len(tab)-3)
        track = tracks[GAUGE_SIDS[str(year)]]
        times = pd.DatetimeIndex(track.time.values, tz="UTC")
        y, x = coordinates[name]
        offsets = [(0.,0.),(-.025,-.025),(-.025,.025),(.025,-.025),(.025,.025)]
        points = Centroids(lat=[y+u for u,v in offsets], lon=[x+v for u,v in offsets])
        haz = TropCyclone.from_tracks(TCTracks([track]), centroids=points, model="H10",
            store_windfields=True, intensity_thres=.0001, max_dist_eye_km=300)
        field = np.linalg.norm(haz.windfields[0].toarray().reshape(len(times),len(offsets),2), axis=2)
        for timezone in ["Asia/Shanghai", "UTC"]:
            period = (times>=start.tz_localize(timezone)) & (times<=end.tz_localize(timezone))
            h10_peaks = field[period].max(axis=0)
            rows.append(dict(year=year, sid=GAUGE_SIDS[str(year)], station=name, map_lat_deg=y, map_lon_deg=x,
                             source_timezone_assumption=timezone, measured_peak_ms=group.observed_speed_ms.max(),
                             h10_nominal_peak_ms=h10_peaks[0], h10_location_range_min=h10_peaks.min(),
                             h10_location_range_max=h10_peaks.max(), h10_track_times=int(period.sum()),
                             scope="Storm-window maxima. Map-read locations plus or minus 0.025 degrees. Observation height and wind averaging unverified."))
    csv(pd.DataFrame(rows), "dong_h10_storm_peak_comparison")


def check_land_cover(legacy: Path) -> None:
    import rasterio
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import from_bounds

    geo = legacy / "data/external_scenarios/shanghai"
    with rasterio.open(geo / "surface_common_100m_utm51n.tif") as target_grid:
        target_transform = target_grid.transform
        target_crs = target_grid.crs
        target_bounds = target_grid.bounds
        support = target_grid.read(1) == 1

    def transfer(path: Path) -> np.ndarray:
        with rasterio.open(path) as source:
            extent = transform_bounds(target_crs, source.crs, *target_bounds)
            window = from_bounds(*extent, transform=source.transform).round_offsets().round_lengths()
            if source.count != 1:
                raise ValueError(f"Unexpected raster band count in {path.name}")
            pixel_data = source.read(1, window=window, boundless=True)
            target = np.full(support.shape, 255, dtype=np.uint8)
            reproject(pixel_data, target, src_transform=source.window_transform(window), src_crs=source.crs,
                      dst_transform=target_transform, dst_crs=target_crs, dst_nodata=255,
                      resampling=Resampling.nearest)
            return target

    cisc = transfer(SOURCE / "CISC/cisc2022.tif")
    valid_cisc = transfer(SOURCE / "CISC/valid_mask_2022.tif") == 1
    clcd = transfer(SOURCE / "CLCD/CLCD_v01_2022_albert.tif")
    valid_clcd = np.isin(clcd, np.arange(1, 10))
    shared = support & valid_cisc & valid_clcd
    if shared.sum() < 0.95 * support.sum():
        raise ValueError("The external products cover under 95% of the fixed R04 land grid")
    assert np.all(np.isin(cisc[shared], [0, 1, 2, 3]))
    rows = []
    for name, values, category, valid in [("CISC 2022", cisc, 1, valid_cisc), ("CLCD 2022", clcd, 8, valid_clcd)]:
        for label, target in [("R04 support with product validity", support & valid),
                              ("intersection of R04 support and both products", shared)]:
            rows.append(dict(product=name, mask=label, cells=int(target.sum()), percent_R04_coverage=100*target.sum()/support.sum(),
                             impervious_class_cells=int((values[target] == category).sum()),
                             fraction_impervious=(values[target] == category).mean()))
    csv(pd.DataFrame(rows), "land_external_2022")
    crosstab = pd.crosstab(pd.Series(cisc[shared], name="CISC_class"), pd.Series(clcd[shared], name="CLCD_class"))
    csv(crosstab.reset_index(), "land_external_2022_cross_tab")
    target_predictions = pd.read_csv(geo / "land_holdout.csv").query("year == 2022")
    rows = []
    observations = {
        "CISC 2022": (cisc[shared] == 1).mean(),
        "CLCD 2022": (clcd[shared] == 8).mean(),
        "R04 Esri-scaled proxy": target_predictions.proxy_target.iloc[0],
    }
    predictions = target_predictions.set_index("scenario").calibrated_prediction.to_dict()
    predictions["persistence_2020"] = target_predictions.persistence.iloc[0]
    for product, measurement in observations.items():
        for model, predicted in predictions.items():
            rows.append(dict(product=product, model=model, classification_fraction=measurement,
                             projected_fraction=predicted, delta_percentage_points=(predicted-measurement)*100,
                             difference_type="For external products, cross-product disagreement, not model forecast error"))
    csv(pd.DataFrame(rows), "land_external_2022_predictions")
    earlier_clcd = transfer(SOURCE / "CLCD/CLCD_v01_2020_albert.tif")
    earlier_cisc = transfer(SOURCE / "CISC/cisc2020.tif")
    valid_earlier_cisc = transfer(SOURCE / "CISC/valid_mask_2020.tif") == 1
    change_support = shared & np.isin(earlier_clcd, np.arange(1, 10)) & valid_earlier_cisc
    for product, older, newer, category in (("CLCD", earlier_clcd, clcd, 8), ("CISC", earlier_cisc, cisc, 1)):
        fractions = [float(np.mean(t[change_support] == category)) for t in (older, newer)]
        change = fractions[1]-fractions[0]
        csv(pd.DataFrame([dict(
            product=product, start_year=2020, end_year=2022, common_cells=int(change_support.sum()),
            percent_R04_coverage=100*change_support.sum()/support.sum(),
            start_impervious_fraction=fractions[0], end_impervious_fraction=fractions[1], difference_pp=100*change,
            R04_2020_impervious=target_predictions.persistence.iloc[0],
            R04_2022_proxy=target_predictions.proxy_target.iloc[0],
            R04_2022_local_change_pp=100*(predictions["local_trend"]-predictions["persistence_2020"]),
            R04_2022_proxy_change_pp=100*(target_predictions.proxy_target.iloc[0]-predictions["persistence_2020"]),
            scope="Same-product cross-epoch classification on fixed common land"
        )]), "land_external_" + product.lower() + "_change")


def government() -> None:
    from download import check_format, digest

    registry = pd.read_csv(SOURCE / "government_cases.csv")
    manifest = pd.DataFrame(json.loads((SOURCE / "sources.json").read_text(encoding="utf8")))
    manifest = manifest[manifest.id.isin(registry.source_id)].copy()
    for row in manifest.itertuples(index=False):
        path = SOURCE / row.file
        check_format(path, "html", row.anchor if isinstance(row.anchor,str) else None)
    manifest["sha256"] = manifest.file.map(lambda name: digest(SOURCE/name))
    result = registry.merge(manifest[["id","url","sha256"]], left_on="source_id", right_on="id", validate="many_to_one")
    result["eligible_separate_building_repair_cost"] = False
    csv(result.drop(columns="id"), "government_event_observation_register")


def main() -> None:
    global OUTPUT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path, default=ROOT / "portable" / "legacy")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--upstream", type=Path, help="Cold upstream root containing results/cold/wind")
    parser.add_argument("--physical-source", type=Path, help="Cold physical root containing cases/central/events.parquet")
    parser.add_argument("--only", nargs="+", choices=["airport","airport_extra","cfdid","dong","figshare","hamtide","tongji","land","government"])
    args = parser.parse_args()
    OUTPUT = args.out.resolve()
    OUTPUT.mkdir(parents=True, exist_ok=True)
    physical = args.physical_source
    if physical is None:
        fallback = args.legacy / "终审_R03/physical/results"
        physical = fallback if (fallback/"cases/central/events.parquet").exists() else None
    tasks = {"airport": lambda: airports(args.legacy, args.upstream),
             "airport_extra": lambda: airports(args.legacy, args.upstream, include_extra=True),
             "cfdid": lambda: cfdid(args.legacy, physical), "dong": lambda: dong(args.legacy, args.upstream),
             "figshare": figshare, "hamtide": hamtide, "tongji": tongji, "land": lambda: check_land_cover(args.legacy),
             "government": government}
    for name in (args.only or tasks):
        tasks[name]()
        print(name, "done", flush=True)


if __name__ == "__main__":
    main()
