"""Download and replay fixed multi-station wind validation for the R05 upgrade."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
import json
import os
from pathlib import Path
import pickle
import re
import time

for thread_var in ("OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "OMP_NUM_THREADS"):
    os.environ.setdefault(thread_var, "1")

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "portable/legacy"
EVIDENCE = ROOT / "model_upgrade/evidence/wind"
PROTOCOL = EVIDENCE / "protocol.json"
OUTPUT = ROOT / "model_upgrade/wind"
STATION_CATALOGUE = "https://www.ncei.noaa.gov/pub/data/noaa/isd-history.csv"
NOAA_URL = "https://www.ncei.noaa.gov/pub/data/noaa/{year}/{station}-99999-{year}.gz"
NOAA_DOCUMENTATION = {
    "isd-format-document.pdf": "https://www.ncei.noaa.gov/pub/data/noaa/isd-format-document.pdf",
    "ncei-isd-overview.html": "https://www.ncei.noaa.gov/products/land-based-station/integrated-surface-database",
}
EVENTS = LEGACY / "planner-executor-documentations/manifests/S3-direct-R01/catalog/catalog_events.csv"
LEGACY_NOAA = LEGACY / "二次返修_R02/evidence/raw"
CONTROL = "USA_H10_pressure_vmax"
NOAA_PATHS = [LEGACY_NOAA, ROOT / "证据/NOAA", ROOT / "证据/补查", ROOT / "证据/逐项终审/风和水位"]
HTTP_HEADERS = {"User-Agent": "Shanghai typhoon research reproducibility (R05, open NOAA ISD)"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def dump(path: Path, obj) -> None:
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n", "utf-8")
    temporary.replace(path)


def load_protocol() -> dict:
    return json.loads(PROTOCOL.read_text("utf-8"))


def read_events() -> pd.DataFrame:
    frame = pd.read_csv(EVENTS).query("catalog == 'hist' and nearest_local_year >= 1997").copy()
    frame = frame.rename(columns={"event_key": "sid", "storm_name": "storm", "nearest_local_year": "year"})
    frame["nearest_utc"] = pd.to_datetime(frame.nearest_utc, utc=True)
    return frame.sort_values("nearest_utc").reset_index(drop=True)


def file_already_archived(station: str, year: int, name: str) -> Path | None:
    for source in NOAA_PATHS:
        for filename in (f"{station}-99999-{year}.gz", f"{name}_{year}_NOAA.gz",
                         f"isd_{name.lower()}_{year}.gz"):
            candidate = source / filename
            if candidate.is_file():
                return candidate
    return None


def download_noaa_entry(entry: tuple[str, int, str]) -> dict:
    import requests

    station, year, name = entry
    url = NOAA_URL.format(station=station, year=year)
    path = file_already_archived(station, year, name)
    state = "previous_archive"
    transferred = 0
    error = None
    if path is None:
        path = EVIDENCE / "NOAA" / url.rsplit("/", 1)[1]
        state = "existing_file" if path.is_file() else "downloaded"
    if not path.is_file():
        for attempt in range(3):
            try:
                response = requests.get(url, headers=HTTP_HEADERS, timeout=(10, 30))
                if response.status_code in (404, 410):
                    state = f"HTTP_{response.status_code}"
                    break
                response.raise_for_status()
                transferred += len(response.content)
                data = gzip.decompress(response.content)
                if not data.startswith(tuple(str(d).encode("ascii") for d in range(10))):
                    raise ValueError("NOAA ISD fixed-width rows are absent.")
                temporary = path.with_suffix(".part")
                temporary.write_bytes(response.content)
                temporary.replace(path)
                error = None
                break
            except (OSError, requests.RequestException, ValueError) as exception:
                error = f"{type(exception).__name__}: {exception}"
                if attempt < 2:
                    time.sleep(attempt + 1)
        if error:
            state = "failed"
    return {"station": station, "year": year, "name": name, "url": url,
            "status": state, "error": error, "transferred_bytes": transferred,
            "path": path.relative_to(ROOT).as_posix() if path.is_file() else None,
            "bytes": path.stat().st_size if path.is_file() else 0,
            "sha256": digest(path) if path.is_file() else None,
            "publisher": "NOAA National Centers for Environmental Information",
            "use": "NOAA ISD public archive, station-year original compressed file"}


def download() -> None:
    import requests

    protocol = load_protocol()
    (EVIDENCE / "NOAA").mkdir(parents=True, exist_ok=True)
    station_history = EVIDENCE / "isd-history.csv"
    station_origin = "downloaded"
    if not station_history.is_file():
        try:
            response = requests.get(STATION_CATALOGUE, headers=HTTP_HEADERS, timeout=(12, 35))
            response.raise_for_status()
            if b"USAF" not in response.content[:256]:
                raise ValueError("Unexpected station metadata response")
            station_history.write_bytes(response.content)
        except (OSError, requests.RequestException, ValueError):
            station_history = ROOT / "证据/补查/ncei_station_history.csv"
            station_origin = "previous_archive"
    else:
        station_origin = "existing_file"
    documentation = []
    for filename, url in NOAA_DOCUMENTATION.items():
        path = EVIDENCE / filename
        if not path.is_file():
            response = requests.get(url, headers=HTTP_HEADERS, timeout=(12, 35))
            response.raise_for_status()
            if filename.endswith(".pdf") and not response.content.startswith(b"%PDF"):
                raise ValueError("Unexpected NOAA data documentation response")
            path.write_bytes(response.content)
        documentation.append({"url": url, "path": path.relative_to(ROOT).as_posix(),
                              "sha256": digest(path), "bytes": path.stat().st_size})
    years = read_events().year.unique()
    entries = [(station, int(year), name) for station, name in protocol["station_ids"].items()
               for year in sorted(years)
               if protocol["new_station_coverage_start"][station] <= year
               <= protocol["new_station_coverage_end"].get(station, 2025)]
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(download_noaa_entry, entries))
    statuses = pd.Series([row["status"] for row in results]).value_counts().to_dict()
    dump(EVIDENCE / "sources.json", {
        "protocol_sha256": digest(PROTOCOL),
        "station_history": {"url": STATION_CATALOGUE, "path": station_history.relative_to(ROOT).as_posix(),
                            "sha256": digest(station_history), "bytes": station_history.stat().st_size,
                            "status": station_origin},
        "status_counts": statuses,
        "documentation": documentation,
        "new_noaa_transferred_bytes": sum(row["transferred_bytes"] for row in results),
        "files": results,
    })
    print(statuses, flush=True)


def load_noaa(sources: dict, protocol: dict) -> pd.DataFrame:
    preference = {kind: value for value, kind in enumerate(protocol["preferred_reports"])}
    rows = []
    for item in sources["files"]:
        if item["path"] is None:
            continue
        local_file = ROOT / item["path"]
        if local_file.stat().st_size != item["bytes"] or digest(local_file) != item["sha256"]:
            raise ValueError(f"NOAA ISD input differs from inventory: {item['path']}")
        for line in gzip.decompress(local_file.read_bytes()).decode("ascii", errors="replace").splitlines():
            kind = line[41:46].strip()
            if len(line) < 105 or kind not in preference:
                continue
            sustained = int(line[65:69])
            if sustained == 9999 or line[69] not in {"1", "5"}:
                continue
            remarks_at = line.find("REM", 105)
            remarks_at = remarks_at if remarks_at >= 0 else len(line)
            reported_gust = re.search(r"OC1(\d{4})[15]", line[105:remarks_at])
            metar_gust = re.search(r"\d{2}G(\d{2,3})(MPS|KT)", line[remarks_at:])
            wind_gust = int(reported_gust[1]) / 10 if reported_gust and reported_gust[1] != "9999" else np.nan
            gust_metar = int(metar_gust[1]) * (0.514444 if metar_gust[2] == "KT" else 1) if metar_gust else np.nan
            lat, lon = int(line[28:34]) / 1000, int(line[34:41]) / 1000
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            rows.append((item["station"], item["name"], line[15:27], preference[kind], kind,
                         line[63], line[69], lat, lon, sustained / 10, wind_gust, gust_metar,
                         item["status"], item["path"]))
    frame = pd.DataFrame(rows, columns=["station", "site", "obs_utc", "preference", "report_type",
                                        "wind_type_code", "wind_quality_code", "lat", "lon", "obs_ms",
                                        "gust_oc1_ms", "gust_metar_ms", "source_status", "source_path"])
    frame["obs_utc"] = pd.to_datetime(frame.obs_utc, utc=True, format="%Y%m%d%H%M")
    frame = frame.sort_values(["station", "obs_utc", "preference", "source_path"], kind="stable")
    return frame.drop_duplicates(["station", "obs_utc"], keep="first").reset_index(drop=True)


def validate_tracks(sids, native_path: Path):
    from climada.hazard import TCTracks

    with native_path.open("rb") as stream:
        usa = {track.attrs["sid"]: track for track in pickle.load(stream).data}
    raw = next((LEGACY / "data/Hazard_data").rglob("*old_202510.nc"))
    # netCDF4 on Windows cannot open the non-ASCII archive path. The public
    # CLIMADA reader accepts a file path, so use the isolated runtime copy.
    import shutil
    output_folder = Path(os.environ.get("R05_WIND_TMP", str(OUTPUT / "_run" / "tmp")))
    output_folder.mkdir(parents=True, exist_ok=True)
    source = output_folder / "ibtracs-wp-frozen.nc"
    if not source.is_file() or digest(source) != digest(raw):
        shutil.copyfile(raw, source)
    if not source.as_posix().isascii():
        # Give an explicit error with the existing project convention.
        raise ValueError("Run the offline wind check through programs/windows_paths.py on a short ASCII drive.")
    cma = TCTracks.from_ibtracs_netcdf(provider="cma", basin="WP", storm_id=list(sids),
                                     estimate_missing=True, correct_pres=True, file_name=str(source))
    return usa, {track.attrs["sid"]: track for track in cma.data}, raw


def regularize(track, step: float):
    from climada.hazard import TCTracks

    tracks = TCTracks([track.copy(deep=True)])
    tracks.equal_timestep(time_step_h=step)
    return tracks.data[0]


def station_prediction(track, points, candidate: str, protocol: dict) -> tuple[pd.DatetimeIndex, np.ndarray]:
    from climada.hazard import TCTracks
    from climada.hazard.trop_cyclone import TropCyclone

    opts = {"intensity_thres": protocol["validation_hazard_storage_floor_ms"],
            "store_windfields": True, "max_dist_eye_km": protocol["eye_range_km"]}
    if candidate == "USA_H08":
        opts["model"] = "H08"
    else:
        opts["model"] = "H10"
        if candidate == "USA_H10_reported_vmax":
            opts["model_kwargs"] = {"vmax_from_cen": False}
        if candidate == "USA_H10_450km":
            opts["max_dist_eye_km"] = 450
    hazard = TropCyclone.from_tracks(TCTracks([track]), centroids=points, **opts)
    model_times = pd.DatetimeIndex(track.time.values, tz="UTC")
    vectors = hazard.windfields[0].toarray().reshape(len(model_times), len(points.lat), 2)
    return model_times, np.linalg.norm(vectors, axis=2)


def scoring_stage(sid: str, year: int, station: str, protocol: dict) -> str:
    airports = {"583670", "583211"}
    if sid == protocol["yagi_id"]:
        return "diagnostic"
    if year <= 2014 and station in airports:
        return "development"
    if 2015 <= year <= 2023 and station not in airports:
        return "new_geography"
    if year == 2025:
        return "new_year"
    return "diagnostic"


def predict(events, obs, usa, cma, protocol) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    from climada.hazard import Centroids

    candidates = protocol["candidate_order"]
    timestep = protocol["common_validation_time_step_hours"]
    time_window = pd.Timedelta(hours=protocol["matched_window_hours_each_side"])
    tolerance = pd.Timedelta(minutes=protocol["maximum_time_offset_minutes"])
    previous_end, cluster = None, None
    all_pairs, all_windows, native_diagnostics = [], [], []
    for event in events.itertuples(index=False):
        start, end = event.nearest_utc - time_window, event.nearest_utc + time_window
        if previous_end is None or start > previous_end:
            cluster = event.sid
        previous_end = end
        reports = obs.loc[obs.obs_utc.between(start, end)].copy()
        if event.sid not in usa or reports.empty:
            continue
        sites = reports.groupby("station", sort=True)[["lat", "lon"]].median()
        station_points = Centroids(lat=sites.lat.to_numpy(), lon=sites.lon.to_numpy())
        station_index = dict(zip(sites.index, range(len(sites))))
        usa_steady = regularize(usa[event.sid], timestep)
        cma_steady = regularize(cma[event.sid], timestep) if event.sid in cma else None
        for candidate in candidates:
            physical_track = cma_steady if candidate.startswith("CMA") else usa_steady
            if physical_track is None:
                reports[candidate] = np.nan
                continue
            times, model = station_prediction(physical_track, station_points, candidate, protocol)
            matches = times.get_indexer(reports.obs_utc, method="nearest", tolerance=tolerance)
            cols = reports.station.map(station_index).to_numpy()
            reports[candidate] = np.where(matches >= 0, model[matches.clip(min=0), cols], np.nan)
            if candidate == CONTROL:
                nearest = times[matches.clip(min=0)]
                reports["model_utc"] = nearest.where(matches >= 0)
                reports["offset_minutes"] = (reports.obs_utc - reports.model_utc).abs().dt.total_seconds() / 60
                track_lat = usa_steady.lat.to_numpy()[matches.clip(min=0)]
                track_lon = usa_steady.lon.to_numpy()[matches.clip(min=0)]
                dlon = (reports.lon.to_numpy() - track_lon + 180) % 360 - 180
                eye_distance = 111.12 * np.hypot(reports.lat.to_numpy() - track_lat,
                                                dlon * np.cos(np.deg2rad(track_lat)))
                reports["control_eye_distance_km"] = np.where(matches >= 0, eye_distance, np.nan)
                reports["in_control_range"] = ((matches > 0) & (eye_distance > 0.001) &
                                               (eye_distance <= protocol["eye_range_km"]))
            if event.sid == protocol["yagi_id"]:
                for site_index, site in enumerate(sites.index):
                    inside = times.to_series().between(start, end).to_numpy()
                    peak_pos = np.arange(len(times))[inside][model[inside, site_index].argmax()]
                    native_diagnostics.append({"station": site, "candidate": candidate,
                                               "resolution_hours": timestep,
                                               "peak_utc": times[peak_pos],
                                               "peak_ms": model[peak_pos, site_index]})
        reports["stage"] = [scoring_stage(event.sid, event.year, station, protocol)
                            for station in reports.station]
        reports["sid"], reports["storm"], reports["year"], reports["cluster"] = (
            event.sid, event.storm, event.year, cluster)
        for site, group in reports.groupby("station", sort=True):
            gust = group.gust_oc1_ms
            metar = group.gust_metar_ms
            kind = group.report_type.value_counts().sort_index()
            all_windows.append(dict(sid=event.sid, storm=event.storm, stage=group.stage.iloc[0],
                                    cluster=cluster, station=site, site=group.site.iloc[0],
                                    obs_records=len(group), obs_peak_ms=group.obs_ms.max(),
                                    obs_gust_count=gust.count(), obs_gust_oc1_peak_ms=gust.max(),
                                    obs_gust_metar_count=metar.count(), obs_gust_metar_peak_ms=metar.max(),
                                    gust_conflicting_records=((gust - metar).abs() > .15).sum(),
                                    confirmed_gust_count=((gust - metar).abs() <= .15).sum(),
                                    report_types=" ".join(f"{key}:{n}" for key, n in kind.items())))
        reports = reports.dropna(subset=["model_utc"]).sort_values(
            ["station", "model_utc", "offset_minutes", "preference", "obs_utc"], kind="stable")
        reports = reports.drop_duplicates(["station", "model_utc"], keep="first")
        all_pairs.append(reports)
        print(f"{event.sid} {event.storm} stations={len(sites)} pairs={len(reports)}", flush=True)
    return pd.concat(all_pairs, ignore_index=True), pd.DataFrame(all_windows), pd.DataFrame(native_diagnostics)


def score(pairs: pd.DataFrame, protocol: dict, candidates: list[str] | None = None
          ) -> tuple[pd.DataFrame, pd.DataFrame]:
    candidates = candidates or protocol["candidate_order"]
    # Candidate metrics and the reference use identical sites, windows and
    # timestamps. Coverage excluded by agency differences is reported separately.
    common = pairs.dropna(subset=candidates)
    summaries, site_scores = [], []
    stages = sorted(pairs.stage.unique()) + ["all"]
    for stage in stages:
        frame = common if stage == "all" else common.loc[common.stage == stage]
        for speed_factor in protocol["obs_wind_speed_factors"]:
            for candidate in candidates:
                d = frame.assign(obs=frame.obs_ms * speed_factor)
                d = d.assign(squared=(d[candidate] - d.obs) ** 2,
                             signed=d[candidate] - d.obs)
                station_rows = []
                for (sid, station), site in d.groupby(["sid", "station"], sort=True):
                    within = site.loc[site.in_control_range]
                    rec = {"stage": stage, "factor": speed_factor, "candidate": candidate,
                           "sid": sid, "station": station, "cluster": site.cluster.iloc[0],
                           "pairs": len(site), "in_range_pairs": len(within),
                           "peak_observed_ms": site.obs.max(), "peak_modelled_ms": site[candidate].max(),
                           "peak_abs_error_ms": abs(site.obs.max() - site[candidate].max()),
                           "peak_time_offset_hours": (site.loc[site[candidate].idxmax(), "model_utc"] -
                               site.loc[site.obs.idxmax(), "obs_utc"]).total_seconds() / 3600,
                           "squared_error_full": site.squared.mean(),
                           "bias_full_ms": site.signed.mean(), "bias_in_range_ms": within.signed.mean(),
                           "squared_error_in_range": within.squared.mean()}
                    for threshold in protocol["structural_thresholds_ms"]:
                        observed = site.obs >= threshold
                        modelled = site[candidate] >= threshold
                        rec[f"exceedances_{threshold}"] = int(observed.sum())
                        rec[f"misses_{threshold}"] = int((observed & ~modelled).sum())
                        rec[f"peak_exceedance_{threshold}"] = int(observed.any())
                        rec[f"peak_miss_{threshold}"] = int(observed.any() and not modelled.any())
                        rec[f"false_alarms_{threshold}"] = int((~observed & modelled).sum())
                    station_rows.append(rec)
                if not station_rows:
                    continue
                tab = pd.DataFrame(station_rows)
                site_scores.extend(station_rows)
                by_cluster = tab.drop(columns=["station", "sid", "candidate", "stage"]).groupby("cluster").mean()
                metrics = {"stage": stage, "factor": speed_factor, "candidate": candidate,
                           "clusters": len(by_cluster), "storms": int(tab.sid.nunique()),
                           "station_storms": len(tab), "pairs": int(tab.pairs.sum()),
                           "in_range_pairs": int(tab.in_range_pairs.sum()),
                           "peak_mae_ms": by_cluster.peak_abs_error_ms.mean(),
                           "peak_time_mae_hours": tab.peak_time_offset_hours.abs().groupby(tab.cluster).mean().mean(),
                           "rmse_full_ms": np.sqrt(by_cluster.squared_error_full.mean()),
                           "rmse_in_range_ms": np.sqrt(by_cluster.squared_error_in_range.mean()),
                           "bias_full_ms": by_cluster.bias_full_ms.mean(),
                           "bias_in_range_ms": by_cluster.bias_in_range_ms.mean()}
                for threshold in protocol["structural_thresholds_ms"]:
                    for label in ("exceedances", "misses", "peak_exceedance", "peak_miss", "false_alarms"):
                        metrics[f"{label}_{threshold}"] = int(tab[f"{label}_{threshold}"].sum())
                summaries.append(metrics)
    return pd.DataFrame(summaries), pd.DataFrame(site_scores)


def decide(scores: pd.DataFrame, protocol: dict) -> dict:
    threshold = protocol["primary_threshold_ms"]
    primary = scores.loc[scores.factor.eq(1.)].set_index(["stage", "candidate"], verify_integrity=True)
    mandatory = ["development", "new_geography"]
    if ("new_year", CONTROL) in primary.index and primary.loc[("new_year", CONTROL), "clusters"] >= 3:
        mandatory.append("new_year")
    eligible, evaluation = [], {}
    for candidate in protocol["candidate_order"][1:]:
        criteria = {}
        for stage in mandatory:
            keys = ((stage, CONTROL), (stage, candidate))
            if any(key not in primary.index for key in keys):
                criteria[stage] = {"pass": False, "reason": "empty same-support score"}
                continue
            before, after = (primary.loc[key] for key in keys)
            result = {
                "lower_peak_absolute_error": bool(after.peak_mae_ms < before.peak_mae_ms),
                "lower_in_range_rmse": bool(after.rmse_in_range_ms < before.rmse_in_range_ms),
                "no_additional_threshold_misses": bool(after[f"misses_{threshold}"] <= before[f"misses_{threshold}"]),
                "threshold_observable": bool(before[f"exceedances_{threshold}"] > 0),
            }
            result["pass"] = all(value for key, value in result.items()
                                 if key != "threshold_observable" or stage == "new_geography")
            criteria[stage] = result
        evaluation[candidate] = criteria
        if all(result["pass"] for result in criteria.values()):
            eligible.append(candidate)
    selected = min(eligible, key=lambda key: (
        primary.loc[("development", key), "peak_mae_ms"],
        primary.loc[("development", key), "rmse_in_range_ms"],
        protocol["candidate_order"].index(key)), default=CONTROL)
    return {"selected_model": selected, "reference_model": CONTROL,
            "main_forcing_model_changed": selected != CONTROL,
            "hazard_storage_floor_ms": 0.0, "structural_threshold_ms": threshold,
            "mandatory_stages": mandatory, "eligible_candidates": eligible,
            "evaluation": evaluation}


def bootstrap_differences(station_scores: pd.DataFrame, protocol: dict) -> pd.DataFrame:
    random = np.random.default_rng(20261216)
    result = []
    core = station_scores.loc[station_scores.factor.eq(1.)]
    for stage, subset in core.groupby("stage", sort=True):
        metrics = ["peak_abs_error_ms", "squared_error_in_range", "squared_error_full"]
        tab = subset.groupby(["candidate", "cluster"])[metrics].mean()
        reference = tab.loc[CONTROL]
        for name in protocol["candidate_order"][1:]:
            candidate = tab.loc[name]
            for metric in metrics:
                common = pd.concat([candidate[metric], reference[metric]], axis=1).dropna().to_numpy()
                n = len(common)
                if n < 2:
                    continue
                repetitions = random.integers(0, n, size=(4000, n))
                estimate = common.mean(axis=0)
                draws = common[repetitions].mean(axis=1)
                if metric.startswith("squared"):
                    estimate = np.sqrt(estimate)
                    draws = np.sqrt(draws)
                p025, p975 = np.quantile(draws[:, 0] - draws[:, 1], [.025, .975])
                result.append(dict(stage=stage, candidate=name, metric=metric, groups=n,
                                   candidate_minus_reference_ms=estimate[0] - estimate[1],
                                   p025_ms=p025, p975_ms=p975))
    return pd.DataFrame(result)


def threshold_probes(protocol: dict) -> pd.DataFrame:
    from climada.entity import ImpfTropCyclone

    effect_rows = []
    central = protocol["primary_threshold_ms"]
    for name, half_multiplier in (("A_old", .80), ("A_new", .90), ("B_old", .95),
                                  ("B_new", 1.), ("C", 1.05), ("D", 1.10)):
        half = 112.8 * half_multiplier
        intensity = np.arange(0., 181., 1.)
        curve = ImpfTropCyclone.from_emanuel_usa(
            intensity=intensity, v_thresh=central, v_half=half, scale=1.)
        velocities = [10.8, 17.2, 23., 25., 25.5, 25.699, central, 25.701, 26., 28.5, 40., half]
        for velocity in velocities:
            excess = max(0., velocity - central) / (half - central)
            ratio = excess ** 3 / (1 + excess ** 3)
            effect_rows.append({"building_class": name, "wind_ms": velocity,
                                "structural_onset_ms": central, "half_damage_ms": half,
                                "analytical_mdr": ratio,
                                "climada_table_mdr": float(curve.calc_mdr(np.array([velocity]))[0])})
    result = pd.DataFrame(effect_rows)
    if not result.loc[result.wind_ms.le(central), "analytical_mdr"].eq(0.).all():
        raise AssertionError("Zero structural damage below the onset is violated.")
    np.testing.assert_array_equal(result.loc[result.wind_ms.eq(result.half_damage_ms), "analytical_mdr"], .5)
    return result


def yagi_city(usa_track, cma_track, protocol, output) -> pd.DataFrame:
    import h5py
    from climada.hazard import Centroids
    from scipy.spatial import cKDTree

    archive = LEGACY / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    with (archive / "haz_TC_hist.hdf5").open("rb") as stream, h5py.File(stream, "r") as hazard:
        coords = hazard["centroids/block0_values"][:]
        names = hazard["event_name"][:].astype(str)
        loc = int(np.flatnonzero(names == protocol["yagi_id"])[0])
        first, last = hazard["intensity/indptr"][loc:loc + 2]
        original = np.zeros(len(coords))
        original[hazard["intensity/indices"][first:last]] = hazard["intensity/data"][first:last]
    centroids = Centroids(lon=coords[:, 0], lat=coords[:, 1])
    exposure = pd.read_parquet(LEGACY / "planner-executor-documentations/manifests/S2-direct-R01/assets/assets.parquet",
                               columns=["district", "use", "centroid_lat", "centroid_lon"])
    housing = exposure.loc[exposure.use.eq("Residence")].copy()
    housing["cell"] = cKDTree(coords).query(housing[["centroid_lon", "centroid_lat"]].to_numpy())[1]
    options = [(f"{CONTROL}_native_uncensored", usa_track, CONTROL),
               (f"{CONTROL}_hourly_uncensored", regularize(usa_track, 1.), CONTROL),
               ("USA_H10_reported_vmax_native_uncensored", usa_track, "USA_H10_reported_vmax")]
    if cma_track is not None:
        options.append(("CMA_H10_pressure_vmax_native_uncensored", cma_track, "CMA_H10_pressure_vmax"))
    fields = {"r05_historical_stored": original}
    for label, track, candidate in options:
        _, speed = station_prediction(track, centroids, candidate, protocol)
        fields[label] = speed.max(axis=0)
    tab = pd.DataFrame({"lon": coords[:, 0], "lat": coords[:, 1], **fields})
    tab.to_csv(output / "yagi_grid_peaks.csv", index=False, float_format="%.10g")
    summary = []
    for label, values in fields.items():
        for district, cells in [("All grid cells", np.arange(len(values))),
                                *[(x, block.cell.to_numpy()) for x, block in housing.groupby("district")]]:
            v = values[cells]
            summary.append(dict(model=label, area=district, n=len(cells), peak_ms=v.max(),
                                positives=int((v > 0).sum()), at_least_17p5=int((v >= 17.5).sum()),
                                above_25p7=int((v > 25.7).sum())))
    return pd.DataFrame(summary)


def replay(output: Path, upstream: Path | None) -> None:
    protocol = load_protocol()
    sources = json.loads((EVIDENCE / "sources.json").read_text("utf-8"))
    if sources["protocol_sha256"] != digest(PROTOCOL):
        raise ValueError("The observation archive references a different protocol.")
    output.mkdir(parents=True, exist_ok=True)
    metadata = ROOT / sources["station_history"]["path"]
    if digest(metadata) != sources["station_history"]["sha256"]:
        raise ValueError(f"Station history differs from inventory: {metadata}")
    for record in sources.get("documentation", []):
        if digest(ROOT / record["path"]) != record["sha256"]:
            raise ValueError(f"NOAA product documentation differs from inventory: {record['path']}")
    reports = load_noaa(sources, protocol)
    event_table = read_events()
    archive = LEGACY / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    track_source = ((upstream / "results/cold/wind") if upstream else archive) / "tc_tracks_shanghai.pkl"
    usa, cma, raw = validate_tracks(event_table.sid.to_list(), track_source)
    pairs, windows, peaks = predict(event_table, reports, usa, cma, protocol)
    scores, by_site = score(pairs, protocol)
    non_cma = [name for name in protocol["candidate_order"] if not name.startswith("CMA")]
    new_year_scores, _ = score(pairs.loc[pairs.stage.eq("new_year")], protocol, non_cma)
    new_year_scores = new_year_scores.loc[new_year_scores.stage.eq("new_year")]
    # Comparable for H08, the reported-vmax H10, and the extended H10 only.
    # The minimum number of independent storms is fixed in protocol.json.
    decision = decide(pd.concat([scores, new_year_scores]), protocol)
    intervals = bootstrap_differences(by_site, protocol)
    threshold_checks = threshold_probes(protocol)
    yagi = protocol["yagi_id"]
    city = yagi_city(usa[yagi], cma.get(yagi), protocol, output)
    for filename, frame in (("wind_pairs", pairs), ("wind_observation_windows", windows),
                            ("wind_scores", scores), ("wind_station_storm_scores", by_site),
                            ("wind_2025_available_models", new_year_scores),
                            ("wind_storm_cluster_intervals", intervals),
                            ("structural_threshold_probes", threshold_checks),
                            ("yagi_station_model_peaks", peaks), ("yagi_city_wind", city)):
        frame.to_csv(output / f"{filename}.csv", index=False, encoding="utf-8-sig", float_format="%.10g")
    decision.update({
        "protocol_sha256": digest(PROTOCOL), "sources_sha256": digest(EVIDENCE / "sources.json"),
        "ibtracs_archive_sha256": digest(raw), "native_tracks_sha256": digest(track_source),
        "source_status_counts": sources["status_counts"], "observation_windows": len(windows),
        "station_ids": sorted(pairs.station.unique()), "storms": int(pairs.sid.nunique()),
        "total_pairs_before_common_mask": len(pairs),
        "common_candidate_pairs": int(pairs[protocol["candidate_order"]].notna().all(axis=1).sum()),
        "pairs_by_model_and_stage": json.loads(pairs.groupby("stage")[protocol["candidate_order"]]
                                               .count().reset_index().to_json(orient="records")),
        "same_support_scores": json.loads(scores.loc[scores.factor.eq(1.0)].to_json(orient="records", double_precision=12)),
        "new_year_scores_for_available_candidates": json.loads(new_year_scores.loc[
            new_year_scores.factor.eq(1.0)].to_json(orient="records", double_precision=12)),
        "yagi_grid_results": json.loads(city.loc[city.area.isin(["All grid cells", "虹口区", "松江区"])].to_json(
            orient="records", double_precision=12)),
        "yagi_stations": json.loads(windows.loc[windows.sid.eq(yagi)].to_json(orient="records", double_precision=12)),
        "artifacts": {item.name: digest(item) for item in sorted(output.glob("*.csv"))},
    })
    dump(output / "decision.json", decision)
    print(decision["selected_model"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--download", action="store_true")
    action.add_argument("--offline", action="store_true")
    parser.add_argument("--upstream", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if args.download:
        download()
    else:
        replay(args.output, args.upstream)
