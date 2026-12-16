# === 02_hazard_surge.py ===
# Step 2: Storm Surge Hazard — DEM + parametric surge + bathtub inundation
# Depends on: 01 (tc_tracks), 03 (building_skeleton for centroids)
# Outputs:
#   intermediate/dem_shanghai.tif, sla_monthly.csv, surge_heights_hist.csv
#   intermediate/building_elevation.npy, building_coast_distance_m.npy
#   intermediate/haz_SS_{hist,synth,ssp245,ssp585}.hdf5
#   intermediate/twl_vec_{hist,synth}.npy

import gc
import importlib.util
import os
import pickle
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import rasterio
from rasterio.merge import merge
from rasterio.warp import reproject, Resampling
from rasterio.transform import from_bounds
from tqdm import tqdm
import warnings
warnings.filterwarnings("ignore")

_config_override = os.environ.get("V8_CONFIG_PATH")
_config_path = Path(_config_override) if _config_override else \
    (Path(__file__).resolve().parent / "00_config.py")
_spec = importlib.util.spec_from_file_location("config", _config_path)
config = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(config)
config.init_environment()

from climate_functions import (
    s1_profile, load_s1_template,
    setup_logger, save_intermediate, load_raster_clip_shanghai,
    compute_surge_for_tracks, extract_sla_from_raster, build_surge_hazard,
    compute_east_sea_coast_distance, build_huangpu_proximity_template,
    assign_surge_hybrid_zones,
    read_tc_event_metadata, build_event_twl_table, write_event_twl_table,
    append_event_twl_table, read_event_twl, align_event_frequency,
    resolve_intermediate_dir, event_table_path, locked_ibtracs_path,
    read_track_field_authority, track_timestep_keys, build_sla_month_series,
    SCENARIO_ID_BASELINE, LEGACY_SSP_SCENARIO_IDS, SLA_POLICY_PRIMARY,
    SLA_MONTH_OBSERVED, SLA_MONTH_INTERPOLATED, SLA_STATUS_MISSING,
    EVENT_TABLE_NAMES,
)


def produce_event_tables(surge_df, sla_monthly, catalog, tc_event_meta,
                         scenario_id=SCENARIO_ID_BASELINE, surge_wind_scale=1.0,
                         slr_m=0.0, astronomical_tide_m=0.0, logger=None):
    """Production path: build and write the published event water-level table.

    The path comes from `event_table_path`, the same resolver C05 and C06 use, so
    the producer cannot write a name the consumers do not open. The baseline owns
    the file; other scenario ids append to it and are selected by `scenario_id`.
    """
    table = build_event_twl_table(
        surge_df, sla_monthly, catalog, tc_event_meta,
        scenario_id=scenario_id, surge_wind_scale=surge_wind_scale, slr_m=slr_m,
        astronomical_tide_m=astronomical_tide_m)
    path = event_table_path(config, catalog)
    if scenario_id == SCENARIO_ID_BASELINE:
        write_event_twl_table(table, path)
    else:
        path = append_event_twl_table(table, path)
    if logger:
        logger.info("  event table [%s|%s] -> %s (%d rows, TWL %.3f..%.3f)"
                    % (catalog, scenario_id, path.name, len(table),
                       table["TWL_m"].min(), table["TWL_m"].max()))
    return path, table


def produce_surge_hazard(surge_df, table_path, catalog, tc_event_meta, elev,
                         centroids, batch_size, out_dir, label, logger=None,
                         scenario_id=SCENARIO_ID_BASELINE,
                         sla_policy=SLA_POLICY_PRIMARY,
                         coast_distance_m=None, river_template=None,
                         hybrid_zones=None, defense_profile=None,
                         write=True, output_filename=None):
    """Production path: keyed TWL read -> hazard build -> HDF5 write.

    `read_event_twl` validates both key sides, every number and every frequency
    before the hazard object exists; the file is written last, so a rejected
    input leaves no HDF5 behind.
    """
    keys = validate_surge_keys(surge_df)
    if defense_profile is None or coast_distance_m is None or river_template is None:
        raise ValueError("S1 hazard requires the declared profile, coast distance and river template")
    twl_series, meta = read_event_twl(
        table_path, catalog, scenario_id, sla_policy, keys,
        expected_frequency=align_event_frequency(keys, tc_event_meta))
    haz, twl = build_surge_hazard(
        surge_df, twl_series, elev, centroids, batch_size,
        logger=logger, label=label, coast_distance_m=coast_distance_m,
        config=config, river_template=river_template, hybrid_zones=hybrid_zones,
        defense_profile=defense_profile, tc_event_meta=tc_event_meta)
    path = None
    if write:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        filename = output_filename or ("haz_SS_%s.hdf5" % label)
        path = Path(out_dir) / str(filename)
        if path.exists():
            raise FileExistsError("refusing to overwrite hazard output: %s" % path)
        haz.write_hdf5(str(path))
        if logger:
            logger.info("  hazard [%s] -> %s" % (label, path.name))
    return haz, twl, meta, path


def validate_surge_keys(surge_df):
    """The producer side of the key contract, before any table or HDF5 write."""
    keys = [str(k) for k in surge_df["event_id"].tolist()]
    blank = [k for k in keys if k.strip().lower() in
             {"", "nan", "none", "null", "na", "n/a", "-"}]
    if blank:
        raise ValueError("surge catalogue carries %d blank event key(s)" % len(blank))
    if len(set(keys)) != len(keys):
        raise ValueError("surge catalogue carries duplicate event keys")
    return keys


if __name__ == "__main__":
    logger = setup_logger("02_hazard_surge", config.LOGS_DIR)
    t0 = time.time()

    L_SHELF_M = config.L_SHELF_M
    H_SHELF_M = config.H_SHELF_M

    # ── Step 1.6: FABDEM DEM preprocessing ───────────────────────────
    logger.info("=" * 60)
    logger.info("Step 1.6: FABDEM DEM preprocessing")
    logger.info("=" * 60)

    for tile in config.FABDEM_TILES_SHANGHAI:
        if not tile.exists():
            raise FileNotFoundError(f"FABDEM tile missing: {tile}")

    src_files = [rasterio.open(str(t)) for t in config.FABDEM_TILES_SHANGHAI]
    merged_data, merged_transform = merge(src_files, nodata=-9999)
    merged_crs = src_files[0].crs
    for s in src_files:
        s.close()

    merged_data = merged_data.astype(np.float32)
    merged_data[merged_data <= config.FABDEM_NODATA_VALUE + 1] = np.nan

    lon_min, lat_min, lon_max, lat_max = config.SHANGHAI_BBOX
    res = config.MODEL_RESOLUTION_DEG
    dst_w = int((lon_max - lon_min) / res)
    dst_h = int((lat_max - lat_min) / res)
    dst_transform = from_bounds(lon_min, lat_min, lon_max, lat_max, dst_w, dst_h)

    dst_data = np.full((1, dst_h, dst_w), np.nan, dtype=np.float32)
    reproject(source=merged_data, destination=dst_data,
              src_transform=merged_transform, src_crs=merged_crs,
              dst_transform=dst_transform, dst_crs=config.CRS_STANDARD,
              resampling=Resampling.bilinear, src_nodata=np.nan, dst_nodata=np.nan)
    dem = dst_data[0]
    dem[dem < -100] = np.nan
    dem = np.nan_to_num(dem, nan=0.0)
    logger.info(f"DEM: {dem.shape}, min={dem.min():.1f}, max={dem.max():.1f}, mean={dem.mean():.1f}")

    dem_path = config.DEM_SHANGHAI_TIF
    dem_path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(str(dem_path), "w", driver="GTiff",
                       height=dst_h, width=dst_w, count=1, dtype=np.float32,
                       crs=config.CRS_STANDARD, transform=dst_transform, nodata=-9999.0) as f:
        f.write(dem, 1)
    logger.info(f"DEM saved: {dem_path.name}")

    # ── Step 1.7: Parametric surge heights ───────────────────────────
    logger.info("=" * 60)
    logger.info("Step 1.7: Parametric surge height estimation")
    logger.info("=" * 60)

    logger.info(f"Shelf params: L={L_SHELF_M:.0f}m, h={H_SHELF_M:.1f}m")

    out_dir = resolve_intermediate_dir(config)
    logger.info(f"Isolated intermediate dir: {out_dir}")
    Path(out_dir).mkdir(parents=True, exist_ok=True)

    with open(config.TC_TRACKS_PKL, "rb") as f:
        tc_shanghai = pickle.load(f)
    logger.info(f"Loaded {tc_shanghai.size} historical tracks")

    # Value provenance: which radius/wind numbers are supplier values and which
    # are upstream fills inside the locked track file. Read from the S0-locked
    # IBTrACS release, hash-verified against the S0 lock.
    authority_path = locked_ibtracs_path(config)
    authority_sids = {str(getattr(t, "sid", "")) for t in tc_shanghai.data}
    with open(config.TC_TRACKS_ALL_PKL, "rb") as f:
        tc_all = pickle.load(f)
    logger.info(f"Loaded {tc_all.size} tracks (hist+synth)")
    authority_sids |= {str(getattr(t, "sid", "")) for t in tc_all.data}
    track_keys = track_timestep_keys(tc_shanghai) | track_timestep_keys(tc_all)
    radius_authority = read_track_field_authority(
        authority_path, sids=authority_sids, track_keys=track_keys)
    logger.info(f"Track value authority: {len(radius_authority)} timestep records "
                f"from {authority_path.name}")

    surge_df_hist = compute_surge_for_tracks(
        tc_shanghai, config.SHANGHAI_CENTER_LAT, config.SHANGHAI_CENTER_LON,
        config.RMAX_DEFAULT_KM, config.HOLLAND_B_DEFAULT,
        config.RHO_WATER, config.G, config.CD_MAX, config.FETCH_RMAX_FACTOR,
        config.RHO_AIR, L_SHELF_M, H_SHELF_M, logger=logger, label="historical",
        radius_authority=radius_authority)
    save_intermediate(surge_df_hist, out_dir / "surge_heights_hist.csv",
                      "surge_heights_hist", logger)

    surge_df_all = compute_surge_for_tracks(
        tc_all, config.SHANGHAI_CENTER_LAT, config.SHANGHAI_CENTER_LON,
        config.RMAX_DEFAULT_KM, config.HOLLAND_B_DEFAULT,
        config.RHO_WATER, config.G, config.CD_MAX, config.FETCH_RMAX_FACTOR,
        config.RHO_AIR, L_SHELF_M, H_SHELF_M, logger=logger, label="hist+synth",
        radius_authority=radius_authority)
    del tc_all

    # Per-event frequency authority: the TC catalogue in the same directory.
    tc_meta_hist = read_tc_event_metadata(config.HAZ_TC_HIST_HDF5)
    tc_meta_synth = read_tc_event_metadata(config.HAZ_TC_SYNTH_HDF5)
    logger.info(f"TC frequency: hist {tc_meta_hist['frequency'].iloc[0]:.12f} "
                f"({len(tc_meta_hist)} events), synth {tc_meta_synth['frequency'].iloc[0]:.12f} "
                f"({len(tc_meta_synth)} events)")

    # ── Step 1.8: SLA monthly time series ────────────────────────────
    logger.info("=" * 60)
    logger.info("Step 1.8: SLA monthly time series")
    logger.info("=" * 60)

    sla_files = sorted(config.SLA_DIR.glob("sla_*.tif"))
    logger.info(f"SLA rasters: {len(sla_files)}")
    sla_bbox = (121.2, 30.6, 122.5, 31.9)
    sla_recs = []
    with ThreadPoolExecutor(max_workers=config.IO_WORKERS) as ex:
        futs = {ex.submit(extract_sla_from_raster, p, sla_bbox): p for p in sla_files}
        for fut in tqdm(as_completed(futs), total=len(futs), desc="SLA"):
            r = fut.result()
            if r: sla_recs.append(r)

    sla_df = pd.DataFrame(sla_recs).sort_values(["year", "month"]).reset_index(drop=True)
    # Interpolation status is built by the production helper, which keeps the
    # observation and the fill in separate columns. A02 interpolated into
    # SLA_mean_m and lost the distinction, so the event table could label a fill
    # as observed.
    if len(sla_df) > 0:
        sla_out = build_sla_month_series(sla_recs)
        logger.info("SLA months: %d, observed %d, interpolated %d, unresolved %d"
                    % (len(sla_out),
                       int((sla_out["SLA_month_status"] == SLA_MONTH_OBSERVED).sum()),
                       int((sla_out["SLA_month_status"] == SLA_MONTH_INTERPOLATED).sum()),
                       int((sla_out["SLA_month_status"] == SLA_STATUS_MISSING).sum())))
    else:
        sla_out = sla_df
    save_intermediate(sla_out, out_dir / "sla_monthly.csv", "sla_monthly", logger)

    # ── Step 1.9: Event water-level tables + surge hazards ───────────
    logger.info("=" * 60)
    logger.info("Step 1.9: Event water-level tables and surge hazards")
    logger.info("=" * 60)

    from climada.hazard import Centroids

    bldg = pd.read_parquet(config.BUILDING_SKELETON_PARQUET)
    logger.info(f"Building skeleton: {len(bldg):,}")
    bldg_lons = bldg["centroid_lon"].values
    bldg_lats = bldg["centroid_lat"].values

    # Sample building elevation from DEM
    with rasterio.open(str(config.DEM_SHANGHAI_TIF)) as src:
        elev = np.array([v[0] for v in src.sample(zip(bldg_lons, bldg_lats))])
    elev = np.where(np.isnan(elev) | (elev <= -100), 0.0, elev)
    np.save(str(out_dir / "building_elevation.npy"), elev)
    logger.info(f"Building elevation: mean={elev.mean():.1f}m, low(≤3m)={np.mean(elev<=3):.1%}")

    # Coast distance
    coast_dist = compute_east_sea_coast_distance(bldg_lons, bldg_lats, config, logger=logger)
    np.save(str(out_dir / "building_coast_distance_m.npy"), coast_dist.astype(np.float32))

    # Huangpu river proximity template
    district_names = bldg["district"].astype(str).values
    profile = s1_profile(config.S1_PRIMARY_PROFILE)
    hp_template = load_s1_template(config, profile, bldg)
    np.save(str(out_dir / "building_huangpu_overbank_template_m.npy"),
            hp_template.astype(np.float32))

    hybrid_zones = assign_surge_hybrid_zones(coast_dist, river_template=hp_template,
                                              district_names=district_names, config=config)
    surge_centroids = Centroids(lat=bldg_lats, lon=bldg_lons)
    batch_size = max(1, int(64 * 1024 * 1024 / (len(bldg) * 8)))  # ~64MB per batch

    table_hist, _ = produce_event_tables(
        surge_df_hist, sla_out, "hist", tc_meta_hist, logger=logger)
    table_synth, _ = produce_event_tables(
        surge_df_all, sla_out, "synth", tc_meta_synth, logger=logger)

    # Historical
    logger.info("Building historical surge hazard...")
    haz_hist, twl_hist, meta_hist, path_hist = produce_surge_hazard(
        surge_df_hist, table_hist, "hist", tc_meta_hist, elev, surge_centroids,
        batch_size, out_dir, "hist", logger=logger, coast_distance_m=coast_dist,
        river_template=hp_template, hybrid_zones=hybrid_zones, defense_profile=profile)

    # Synthetic (hist+synth)
    logger.info("Building synthetic surge hazard...")
    haz_synth, twl_synth, meta_synth, path_synth = produce_surge_hazard(
        surge_df_all, table_synth, "synth", tc_meta_synth, elev, surge_centroids,
        batch_size, out_dir, "synth", logger=logger, coast_distance_m=coast_dist,
        river_template=hp_template, hybrid_zones=hybrid_zones, defense_profile=profile)

    # ── Step 1.10: SSP sea-level rise scenarios ──────────────────────
    logger.info("=" * 60)
    logger.info("Step 1.10: SSP sea-level rise scenarios")
    logger.info("=" * 60)

    for ssp in (() if config.S1_BASELINE_ONLY else ("SSP2-4.5", "SSP5-8.5")):
        slr = config.SSP_SEA_LEVEL_RISE_2050[ssp]
        tc_factor = config.SSP_TC_INTENSITY_FACTOR_2050.get(ssp, 1.0)
        wind_factor = tc_factor ** 2
        scenario_id = LEGACY_SSP_SCENARIO_IDS[ssp]
        logger.info(f"{ssp}: SLR +{slr}m, surge_wind_scale={wind_factor:.4f}, "
                    f"scenario_id={scenario_id}")
        table_ssp, _ = produce_event_tables(
            surge_df_all, sla_out, "synth", tc_meta_synth,
            scenario_id=scenario_id, surge_wind_scale=wind_factor, slr_m=slr,
            logger=logger)
        _haz_ssp, _twl, _meta, path_ssp = produce_surge_hazard(
            surge_df_all, table_ssp, "synth", tc_meta_synth, elev, surge_centroids,
            batch_size, out_dir, scenario_id, logger=logger,
            scenario_id=scenario_id, coast_distance_m=coast_dist,
            river_template=hp_template, hybrid_zones=hybrid_zones, defense_profile=profile)
        logger.info(f"  {ssp} saved: {path_ssp.name}")


    logger.info(f"02_hazard_surge.py complete in {time.time()-t0:.0f}s")
