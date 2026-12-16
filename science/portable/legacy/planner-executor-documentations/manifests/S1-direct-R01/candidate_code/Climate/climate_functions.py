# === climate_functions.py ===
# Shanghai Real-Estate Climate Risk Model v8 — Shared utility functions.
# All reusable helpers for the computation + visualization pipeline.

import gc
import hashlib
import json
import logging
import os
import pickle
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio


# =====================================================================
# 1. Logging
# =====================================================================

def setup_logger(name, log_dir, level=logging.INFO):
    """Create a timestamped file+console logger."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fh = logging.FileHandler(log_dir / f"log_{name}_{ts}.log", encoding="utf-8")
    fh.setLevel(level)
    ch = logging.StreamHandler()
    ch.setLevel(level)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")
    fh.setFormatter(fmt)
    ch.setFormatter(fmt)
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.handlers.clear()
    logger.addHandler(fh)
    logger.addHandler(ch)
    return logger


# =====================================================================
# 2. Intermediate I/O
# =====================================================================

def save_intermediate(data, file_path, step_name, logger=None):
    """Save intermediate data (csv/parquet/json/pkl) with auto format detection."""
    file_path = Path(file_path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    ext = file_path.suffix.lower()
    if ext == ".csv":
        data.to_csv(file_path, index=False, encoding="utf-8-sig")
    elif ext == ".parquet":
        data.to_parquet(file_path, index=False)
    elif ext == ".json":
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    elif ext == ".pkl":
        with open(file_path, "wb") as f:
            pickle.dump(data, f)
    else:
        raise ValueError(f"Unsupported format: {ext}")
    msg = f"[{step_name}] Saved: {file_path} ({file_path.stat().st_size / 1024:.1f} KB)"
    if logger:
        logger.info(msg)


def log_data_quality(df, step_name, logger=None, output_path=None):
    """Log basic data quality stats for a DataFrame."""
    n_rows, n_cols = df.shape
    missing = {col: df[col].isnull().mean() for col in df.columns}
    cols_missing = {k: v for k, v in missing.items() if v > 0}
    msg = f"[{step_name}] {n_rows:,} rows x {n_cols} cols"
    if cols_missing:
        msg += " | missing: " + ", ".join(f"{k}={v:.1%}" for k, v in cols_missing.items())
    if logger:
        logger.info(msg)


# =====================================================================
# 3. Raster utilities
# =====================================================================

def load_raster_clip_shanghai(tif_path, bbox, target_nodata=np.nan):
    """Load a GeoTIFF and clip to a spatial bounding box."""
    from rasterio.windows import from_bounds

    tif_path = Path(tif_path)
    if not tif_path.exists():
        raise FileNotFoundError(f"Raster file not found: {tif_path}")

    lon_min, lat_min, lon_max, lat_max = bbox

    with rasterio.open(tif_path) as src:
        window = from_bounds(lon_min, lat_min, lon_max, lat_max, src.transform)
        data = src.read(1, window=window)
        transform = src.window_transform(window)
        nodata = src.nodata
        if nodata is not None:
            mask = np.isclose(data, nodata, equal_nan=True)
            data = data.astype(np.float64)
            data[mask] = target_nodata

    return {
        "data": data,
        "transform": transform,
        "crs": src.crs,
        "shape": data.shape,
        "bounds": rasterio.transform.array_bounds(data.shape[0], data.shape[1], transform),
        "nodata": nodata,
    }


# =====================================================================
# 4. Building classification
# =====================================================================

def classify_building_category(row):
    """Map a building to category (A_old/A_new/B_old/B_new/C/D) by floors+age+function."""
    floors = row["estimated_floors"]
    age = row["age_year"]
    func = row["function_class"]
    if pd.isna(floors) or pd.isna(func):
        return "unknown"
    if func == "commercial":
        return "D"
    if pd.isna(age):
        if floors <= 6:
            return "A_unknown_age"
        if floors <= 30:
            return "B_unknown_age"
        return "C"
    if floors <= 6:
        return "A_old" if age <= 1990 else ("A_new" if age >= 2002 else "A_old")
    if floors <= 30:
        return "B_old" if age <= 2001 else "B_new"
    return "C"


# =====================================================================
# 5. Spatial join
# =====================================================================

def spatial_join_to_district(gdf_points, district_gdf, district_col="县",
                             nearest_fallback=True, fallback_max_distance_m=5000.0):
    """Spatially join points to Shanghai 16-district polygons."""
    import geopandas as gpd

    if gdf_points.crs != district_gdf.crs:
        district_gdf = district_gdf.to_crs(gdf_points.crs)
    district_ref = district_gdf[[district_col, "geometry"]].copy()

    result = gpd.sjoin(gdf_points, district_ref, how="left", predicate="within")
    if "index_right" in result.columns:
        result = result.drop(columns=["index_right"])
    result = result.rename(columns={district_col: "district"})
    result["district_match_method"] = np.where(result["district"].notna(), "within", "unmatched")

    unmatched_mask = result["district"].isna()
    if nearest_fallback and unmatched_mask.any():
        metric_crs = "EPSG:3857"
        unmatched_metric = result.loc[unmatched_mask].to_crs(metric_crs)
        district_metric = district_ref.to_crs(metric_crs)
        nearest = gpd.sjoin_nearest(unmatched_metric, district_metric, how="left",
                                     distance_col="_dist_m")
        valid = nearest[district_col].notna()
        if fallback_max_distance_m is not None:
            valid &= nearest["_dist_m"] <= fallback_max_distance_m
        if valid.any():
            result.loc[nearest.index[valid], "district"] = nearest.loc[valid, district_col].values
            result.loc[nearest.index[valid], "district_match_method"] = "nearest"
    result["district_matched"] = result["district"].notna()
    return result


# =====================================================================
# 6. Sentinel standardization
# =====================================================================

def standardize_sentinels(df, sentinel_values, columns=None, logger=None):
    """Replace sentinel/placeholder values with NaN."""
    cols = columns if columns is not None else df.columns.tolist()
    df_cleaned = df.copy()
    total = 0
    for col in cols:
        if df_cleaned[col].dtype == object:
            stripped = df_cleaned[col].astype(str).str.strip()
            mask = stripped.isin([str(s).strip() for s in sentinel_values])
        else:
            mask = df_cleaned[col].isin(sentinel_values)
        n = mask.sum()
        df_cleaned.loc[mask, col] = np.nan
        total += n
    if logger and total > 0:
        logger.info(f"Sentinel cleanup: {total:,} values replaced with NaN")
    return df_cleaned


# =====================================================================
# 7. Parametric storm surge computation
# =====================================================================

KN_TO_MS = 1852.0 / 3600.0
NMI_TO_KM = 1.852
DEFAULT_RADIUS_UNIT = "nmi"
IBTRACS_LOCKED_SHA256 = "DA05013357E6ADFC11DAE72C5830BED602A6C2AAFC3F3C228653850BA8DEF91D"


class UnitError(ValueError):
    """A measured track quantity has an absent or unsupported unit."""


def _track_unit(unit):
    if isinstance(unit, bytes):
        unit = unit.decode()
    return "" if unit is None else str(unit).strip().lower()


def wind_to_ms(values, unit):
    label = _track_unit(unit)
    v = np.asarray(values, dtype=np.float64)
    if label in ("kn", "kt", "kts", "knot", "knots"):
        result = v * 1852.0 / 3600.0
    else:
        factors = {"m/s": 1.0, "m s-1": 1.0, "ms-1": 1.0, "m s**-1": 1.0,
                   "km/h": 1 / 3.6, "kmh": 1 / 3.6, "kph": 1 / 3.6, "mph": 0.44704}
        if label not in factors:
            raise UnitError(f"unsupported wind unit {unit!r}")
        result = v * factors[label]
    return float(result) if result.ndim == 0 else result


def radius_to_km(values, unit=None):
    label = _track_unit(unit) or DEFAULT_RADIUS_UNIT
    factors = {"nmi": NMI_TO_KM, "nm": NMI_TO_KM, "nmile": NMI_TO_KM,
               "nautical mile": NMI_TO_KM, "nautical_mile": NMI_TO_KM,
               "km": 1.0, "kilometer": 1.0, "kilometre": 1.0,
               "m": 0.001, "metre": 0.001, "meter": 0.001, "mi": 1.609344}
    if label not in factors:
        raise UnitError(f"unsupported radius unit {unit!r}")
    result = np.asarray(values, dtype=np.float64) * factors[label]
    return float(result) if result.ndim == 0 else result


def _provider_time(t):
    t = pd.Timestamp(t)
    if t.tzinfo is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    # Floating-point NetCDF days may decode a few microseconds off a minute.
    return t.round("min")


def locked_ibtracs_path(config):
    import hashlib
    path = Path(config.IBTRACS_FILE).with_name("IBTrACS.WP.v04r01_old_202510.nc")
    if hashlib.sha256(path.read_bytes()).hexdigest().upper() != IBTRACS_LOCKED_SHA256:
        raise ValueError("IBTrACS source differs from the locked input")
    return path


def track_timestep_keys(tc_tracks):
    return {(str(t.sid), _provider_time(tm).isoformat()) for t in tc_tracks.data
            for tm in t.time.values}


def read_track_field_authority(ibtracs_path, sids=None, track_keys=None, tmp_dir=None):
    """Read USA provider samples at their native times. No staging copy is needed."""
    import hashlib
    import io
    import xarray as xr

    blob = Path(ibtracs_path).read_bytes()
    if hashlib.sha256(blob).hexdigest().upper() != IBTRACS_LOCKED_SHA256:
        raise ValueError("IBTrACS source differs from the locked input")
    if blob.startswith(b"CDF"):
        ds_input = xr.open_dataset(io.BytesIO(blob), engine="scipy")
    else:
        import netCDF4
        store = xr.backends.NetCDF4DataStore(netCDF4.Dataset("locked_ibtracs", memory=blob))
        ds_input = xr.open_dataset(store)
    result = {}
    wanted = None if sids is None else {str(s).strip() for s in sids}
    with ds_input as ds:
        if str(ds.usa_wind.attrs["units"]).strip().lower() not in {"kn", "kts", "kt", "knots"}:
            raise UnitError(f"unexpected provider wind unit: {ds.usa_wind.attrs['units']}")
        if str(ds.usa_rmw.attrs["units"]).strip().lower() not in {"nmile", "nmi", "nm", "nautical miles"}:
            raise UnitError(f"unexpected provider radius unit: {ds.usa_rmw.attrs['units']}")
        wind, rmw = ds.usa_wind.values, ds.usa_rmw.values
        times, counts = ds.time.values, ds.numobs.values
        for idx, encoded in enumerate(ds.sid.values):
            sid = bytes(encoded).decode().strip()
            if wanted is not None and sid not in wanted:
                continue
            rows = {}
            for pos in range(int(counts[idx])):
                if pd.isna(times[idx, pos]):
                    continue
                ts = _provider_time(times[idx, pos])
                if ts in rows:
                    raise ValueError(f"ambiguous IBTrACS timestamp {sid} {ts}")
                rows[ts] = (float(wind[idx, pos]), float(rmw[idx, pos]))
            result[sid] = (sorted(rows), rows, sum(np.isfinite(r) and r > 0 for w, r in rows.values()))
    return result


def _track_field_provenance(sid, time, wind, radius, raw_sources):
    """Distinguish temporal position, available observations and numeric support."""
    import bisect
    import re

    parent = re.sub(r"_gen[0-9]+$", "", sid)
    result = dict(parent_event_key=parent, radius_time_source="unknown",
                  radius_value_source="unknown", wind_value_source="unknown",
                  supplier_positive_radius_count=None, left_time=None, right_time=None,
                  left_rmw_nmi=np.nan, right_rmw_nmi=np.nan,
                  left_wind_kn=np.nan, right_wind_kn=np.nan)
    data = (raw_sources or {}).get(parent)
    if data is None:
        return result
    times, values, npositive = data
    ts = _provider_time(time)
    i = bisect.bisect_left(times, ts)
    left = times[i-1] if i else None
    right = times[i] if i < len(times) else None
    if right == ts:
        left = right
    result["supplier_positive_radius_count"] = int(npositive)
    for side, t in (("left", left), ("right", right)):
        if t is not None:
            result[side+"_time"] = t.isoformat()+"Z"
            result[side+"_wind_kn"], result[side+"_rmw_nmi"] = values[t]
    if left == right == ts:
        time_source = "exact_supplier_time"
    elif left is not None and right is not None:
        time_source = "resampled_between_supplier_times"
    else:
        time_source = "outside_provider_steps"
    result["radius_time_source"] = time_source
    if sid != parent:
        result.update(radius_value_source="generated_member_track_value",
                      wind_value_source="generated_member_track_value")
        return result

    def identify(x, col):
        if left == right == ts:
            observed = values[ts][col]
            if np.isfinite(observed) and observed > 0:
                return ("declared_supplier_value" if np.isclose(x, observed, atol=1e-6, rtol=1e-7)
                        else "track_value_different_from_provider")
            return "upstream_filled_track_value"
        if col == 1 and npositive == 0:
            return "upstream_filled_no_positive_supplier_radius"
        if left is not None and right is not None:
            a, b = values[left][col], values[right][col]
            if np.isfinite(a) and np.isfinite(b) and min(a, b) > 0:
                z = a + (b-a) * ((ts-left)/(right-left))
                if np.isclose(x, z, atol=1e-6, rtol=1e-6):
                    return "consistent_with_linear_interpolation_of_two_positive_provider_values"
        return "resampled_track_value_numeric_origin_unresolved"

    result.update(radius_value_source=identify(radius, 1), wind_value_source=identify(wind, 0))
    return result


def compute_surge_for_tracks(tc_tracks, center_lat, center_lon,
                             rmax_default_km, holland_b, rho_water, g,
                             cd_max, fetch_rmax_factor, rho_air,
                             l_shelf_m, h_shelf_m, logger=None, label="",
                             radius_authority=None, wind_authority=None):
    """Evaluate closest approach without mutating track values or their units."""
    from tqdm import tqdm

    records = []
    for track in tqdm(tc_tracks.data, desc=f"Surge ({label})", unit="trk"):
        sid = str(track.sid)
        dist_deg = np.sqrt((track.lat.values-center_lat)**2 + (track.lon.values-center_lon)**2)
        ci = int(np.nanargmin(dist_deg))
        et = pd.Timestamp(track.time.values[ci])
        def field(name):
            return float(track[name].values[ci]) if name in track.data_vars else np.nan

        wind, radius = field("max_sustained_wind"), field("radius_max_wind")
        pc = field("central_pressure")
        pe = field("environmental_pressure") if "environmental_pressure" in track.data_vars else field("penv")
        wind_unit = _track_unit(track.attrs.get("max_sustained_wind_unit"))
        r_unit = _track_unit(track.attrs.get("radius_max_wind_unit"))
        provenance = _track_field_provenance(sid, et, wind, radius, radius_authority)
        rec = dict(event_id=sid, event_name=str(getattr(track, "name", "unnamed")), event_time=et,
                   track_start_time=pd.Timestamp(track.time.values[0]), event_year=et.year, event_month=et.month,
                   Pc_hPa=pc, Penv_hPa=pe, Vmax_raw=wind, Vmax_unit=wind_unit,
                   Rmax_raw=radius, Rmax_unit=r_unit, Rmax_unit_used=r_unit or DEFAULT_RADIUS_UNIT,
                   Vmax_ms=np.nan, Rmax_km=np.nan, V_coast_ms=np.nan,
                   S_IB_m=0., S_wind_m=0., S_e_m=0., skip_reason="",
                   closest_dist_deg=float(dist_deg[ci]), wind_conversion_count=0,
                   radius_conversion_count=0, **provenance)
        if "central_pressure" not in track.data_vars:
            rec["skip_reason"] = "central_pressure_absent"
        elif not np.isfinite(pe):
            rec["skip_reason"] = "environmental_pressure_unresolved"
        elif "max_sustained_wind" not in track.data_vars:
            rec["skip_reason"] = "max_sustained_wind_absent"
        elif not (np.isfinite(pc) and np.isfinite(wind) and wind > 0):
            rec["skip_reason"] = "wind_or_pressure_unresolved"
        if rec["skip_reason"]:
            rec.update(radius_value_source="skipped_before_radius_use", wind_value_source="skipped_before_wind_use")
        else:
            vmax = wind_to_ms(wind, wind_unit)
            if np.isfinite(radius) and radius > 0:
                rkm = radius_to_km(radius, r_unit)
                rec["radius_conversion_count"] = 1
            else:
                rkm = float(rmax_default_km)
                rec["radius_value_source"] = "model_fallback_km"
            rm, dist_m = rkm*1000, float(dist_deg[ci])*111000
            v_coast = vmax
            if dist_m > rm:
                rr = (rm/dist_m)**holland_b
                v_coast = vmax * np.sqrt(rr*np.exp(1-rr))
            s_ib = (pe-pc)*100/(rho_water*g)
            cd = min((0.75+0.067*v_coast)*1e-3, cd_max)
            s_wind = (rho_air/rho_water)*cd*v_coast**2*min(l_shelf_m,fetch_rmax_factor*rm)/(g*h_shelf_m)
            rec.update(Vmax_ms=vmax,Rmax_km=rkm,V_coast_ms=v_coast,wind_conversion_count=1,
                       S_IB_m=s_ib,S_wind_m=s_wind,S_e_m=s_ib+s_wind)
        records.append(rec)
    df = pd.DataFrame(records)
    df["surge_height_m"] = df["S_e_m"]
    df["radius_authority"] = df["radius_value_source"]
    df["wind_authority"] = df["wind_value_source"]
    df.attrs["unit_audit"] = {"n_tracks": len(df), "n_skipped": int(df.skip_reason.ne("").sum()),
                              "radius_authority_counts": df.radius_value_source.value_counts().to_dict()}
    if logger:
        logger.info("[%s] %d events, %d skipped",label,len(df),int(df.skip_reason.ne("").sum()))
    return df




def extract_sla_from_raster(tif_path, bbox):
    """Extract mean SLA from a single monthly raster."""
    tif_path = Path(tif_path)
    parts = tif_path.stem.replace("sla_", "").split("-")
    if len(parts) != 2:
        return None
    year, month = int(parts[0]), int(parts[1])
    try:
        info = load_raster_clip_shanghai(tif_path, bbox)
        data = info["data"]
        valid = ~np.isnan(data) & (np.abs(data) < 10)
        if valid.sum() > 0:
            return {"year": year, "month": month, "date": f"{year:04d}-{month:02d}",
                    "SLA_mean_m": float(np.mean(data[valid]))}
    except Exception:
        pass
    return None


# =====================================================================
# 8. Coastal inundation (bathtub + Huangpu overlay)
# =====================================================================

def s1_profile(name):
    """Return a complete profile; A and B share the identical open-river template."""
    templates = {
        "nodef": "osm_nodef.npy",
        "coastal_crest_only": "osm_nodef.npy",
        "full_defence": "huangpu_template_primary.npy",
        "legacy_nodef": "legacy_nodef.npy",
        "legacy_full": "huangpu_template_legacy.npy",
    }
    template = templates[name]
    coast = name not in ("nodef", "legacy_nodef")
    defended_river = name in ("full_defence", "legacy_full")
    return {
        "profile_name": name, "template_file": template,
        "coastal_defense_enabled": coast, "coastal_defense_crest_m": 6.0 if coast else 0.0,
        "huangpu_template_scenario_tag": template, "huangpu_overbank_enabled": True,
        "huangpu_event_driven_enabled": True,
        "huangpu_trigger_twl_m": 2.86 if defended_river else 0.0,
        "huangpu_reference_twl_m": 3.11 if defended_river else 0.0,
        "huangpu_full_response_twl_m": 4.03 if defended_river else 0.0,
        "huangpu_curve": "full_node_smoothstep" if name == "full_defence" else
                         ("legacy_defended" if defended_river else "open_boundary"),
    }


def load_s1_template(config, profile, buildings):
    import hashlib
    import json
    folder = config.S1_TEMPLATE_DIR
    contract = json.loads((folder / "template_contract.json").read_text(encoding="utf-8-sig"))
    ids = buildings["building_id"].astype(str)
    order_hash = hashlib.sha256(("\n".join(ids) + "\n").encode()).hexdigest().upper()
    filename = profile["template_file"]
    if not ids.is_unique or order_hash != contract["building_id_order_sha256"]:
        raise ValueError("building ID order does not match the template")
    if _hash_file(folder / filename).upper() != contract["templates"][Path(filename).stem]["sha256"]:
        raise ValueError("river template content hash changed")
    template = np.load(folder / filename)
    if template.shape != (len(ids),) or not np.isfinite(template).all():
        raise ValueError("invalid river template")
    return template


def _compute_huangpu_event_scale(twl_values, config, defense_profile=None):
    """Compute Huangpu river branch event-response scale (0-1 per event)."""
    twl = np.asarray(twl_values, dtype=np.float64)
    dp = defense_profile or {}
    trigger = float(dp.get("huangpu_trigger_twl_m", getattr(config, "HYBRID_HUANGPU_TRIGGER_TWL_M", np.inf)))
    reference = float(dp.get("huangpu_reference_twl_m", getattr(config, "HYBRID_HUANGPU_REFERENCE_TWL_M", np.inf)))
    full_resp = float(dp.get("huangpu_full_response_twl_m", getattr(config, "HYBRID_HUANGPU_FULL_RESPONSE_TWL_M", reference)))
    max_scale = float(getattr(config, "HYBRID_HUANGPU_MAX_SCALE", 1.0))
    mode = str(getattr(config, "HYBRID_HUANGPU_RESPONSE_MODE", "linear")).lower()

    # No-defense open boundary scenario
    if trigger <= 0.0 and reference <= 0.0 and full_resp <= 0.0:
        open_ref = float(getattr(config, "HYBRID_HUANGPU_OPEN_BOUNDARY_REFERENCE_TWL_M", 1.0))
        if not np.isfinite(open_ref) or open_ref <= 0:
            open_ref = 1.0
        normed = np.clip(twl / open_ref, 0.0, 1.0)
        if mode == "smoothstep":
            s = normed * normed * (3.0 - 2.0 * normed)
        else:
            s = normed
        return np.where(twl > 0.0, np.clip(s * max_scale, 0.0, max_scale), 0.0)

    if dp.get("huangpu_curve") == "full_node_smoothstep":
        u = np.clip((twl - trigger) / (full_resp - trigger), 0., 1.)
        return max_scale * u * u * (3. - 2. * u)

    if not (np.isfinite(trigger) and np.isfinite(reference) and reference > trigger):
        return np.zeros_like(twl)

    normed = np.clip((twl - trigger) / (reference - trigger), 0.0, 1.0)
    if mode == "smoothstep":
        s = normed * normed * (3.0 - 2.0 * normed)
    else:
        s = normed
    eff_full = full_resp if np.isfinite(full_resp) and full_resp > reference else reference
    if eff_full > reference:
        tail = np.clip((twl - reference) / (eff_full - reference), 0.0, 1.0)
        s = np.where(twl > reference, np.maximum(s, tail), s)
    return np.clip(s * max_scale, 0.0, max_scale)


def compute_coastal_inundation_depth(twl_values, elevation, coast_dist, config,
                                     river_template=None, hybrid_zones=None,
                                     defense_profile=None):
    """Bathtub inundation: defense-crest overtopping + exponential decay + river overlay.

    Returns (n_events, n_buildings) array.
    """
    if defense_profile is None or river_template is None:
        raise ValueError("S1 depth requires an explicit defense profile and corresponding template")
    dp = defense_profile
    twl = np.asarray(twl_values, dtype=np.float64)
    elev = np.asarray(elevation, dtype=np.float64)
    cdist = np.asarray(coast_dist, dtype=np.float64)

    defense_on = dp.get("coastal_defense_enabled", True)
    crest = float(dp.get("coastal_defense_crest_m", getattr(config, "COASTAL_DEFENSE_CREST_M", 0.0))) if defense_on else 0.0
    atten_rate = float(getattr(config, "COASTAL_OVERLAND_ATTENUATION_RATE", 1e-4))
    min_reach = float(getattr(config, "COASTAL_MIN_REACH_M", 500.0))
    atten_exp = float(getattr(config, "COASTAL_ATTENUATION_EXPONENT", 3.0))

    h_over = np.maximum(0.0, twl - crest)  # (n_events,)
    reach = np.maximum(min_reach, h_over / max(atten_rate, 1e-12))[:, np.newaxis]
    h_base = np.minimum(np.maximum(0.0, twl[:, None] - elev[None, :]), h_over[:, None])
    decay = np.exp(-atten_exp * cdist[None, :] / reach)
    h_base *= decay
    h_base[cdist[None, :] > reach] = 0.0

    # Huangpu river overlay
    hp_on = dp.get("huangpu_overbank_enabled",
                    bool(getattr(config, "HYBRID_HUANGPU_OVERBANK_ENABLED", False)))
    if river_template is not None and hp_on:
        rt = np.asarray(river_template, dtype=np.float64)
        scale = _compute_huangpu_event_scale(twl, config, defense_profile=dp)
        river_depth = scale[:, None] * rt[None, :]
        h_base = np.maximum(h_base, river_depth)

    min_depth = float(getattr(config, "COASTAL_MIN_INUNDATION_DEPTH_M", 0.0))
    if min_depth > 0:
        h_base[h_base < min_depth] = 0.0
    return h_base


# ---------------------------------------------------------------------
# 8a. Event contract: identity, frequency, water-level table
# ---------------------------------------------------------------------

SCENARIO_ID_BASELINE = "baseline_physical"
SLA_POLICY_PRIMARY = "outside_zero"
SLA_POLICY_SENSITIVITY = "month_climatology_sensitivity"
SLA_POLICIES = (SLA_POLICY_PRIMARY, SLA_POLICY_SENSITIVITY)

VERTICAL_DATUM_PENDING = "model_native_unresolved_pending_T04"

EVENT_TABLE_KEY = ["catalog", "event_key", "scenario_id", "SLA_policy"]
EVENT_TABLE_COLUMNS = [
    "catalog", "event_key", "scenario_id", "SLA_policy",
    "event_time_track", "event_time_surge",
    "S_IB_m", "S_wind_raw_m", "surge_wind_scale", "S_wind_scaled_m",
    "SLA_raw_m", "SLA_used_m", "SLA_status",
    "SLR_m", "astronomical_tide_m", "TWL_m",
    "vertical_datum", "frequency", "source_hash",
]

SLA_STATUS_OBSERVED = "observed_or_source_value"
SLA_STATUS_INTERPOLATED = "interpolated_within_coverage"
SLA_STATUS_OUTSIDE_ZERO = "outside_coverage_zero_primary"
SLA_STATUS_OUTSIDE_CLIM = "outside_coverage_month_climatology_sensitivity"
SLA_STATUS_MISSING = "missing_unresolved"

SLA_STATUSES = (SLA_STATUS_OBSERVED, SLA_STATUS_INTERPOLATED,
                SLA_STATUS_OUTSIDE_ZERO, SLA_STATUS_OUTSIDE_CLIM,
                SLA_STATUS_MISSING)

# The month series keeps the source value and the used value in separate
# columns. A02 wrote the interpolated number into SLA_mean_m, so downstream
# code could not tell an observation from a fill and published it as observed.
SLA_MONTH_OBSERVED = "observed_source_month"
SLA_MONTH_INTERPOLATED = "interpolated_missing_month"

# One and only one published name per catalogue. The producer and both consumers
# resolve through `event_table_path`, so they cannot drift apart again.
EVENT_TABLE_NAMES = {
    "hist": "normalized_event_twl_hist.csv",
    "synth": "normalized_event_twl_synth.csv",
}

BLANK_KEY_TOKENS = {"", "nan", "none", "null", "na", "n/a", "-"}

FORMULA_TOLERANCE_M = 1e-12
FREQUENCY_TOLERANCE = 1e-12

# Explicit legacy placeholders: the A batch applied config SSP_SEA_LEVEL_RISE_2050
# and a squared Knutson factor. They stay selectable but carry a name that says
# they are not the formal AR6 forcing, which S4 owns.
LEGACY_SSP_SCENARIO_IDS = {
    "SSP2-4.5": "ssp245_legacy_placeholder",
    "SSP5-8.5": "ssp585_legacy_placeholder",
}


class EventContractError(ValueError):
    """Base class for event-contract violations."""


class EventTableSchemaError(EventContractError):
    pass


class EventKeyError(EventContractError):
    pass


class EventTableScenarioMissing(EventContractError):
    pass


class EventTableFrequencyError(EventContractError):
    pass


class EventTableFormulaError(EventContractError):
    pass


class EventTableSLAUnresolved(EventContractError):
    """A month inside coverage has no resolved SLA, so no row may be published."""


def parse_event_key(event_key):
    """Split a catalogue key into (parent_event_key, member_id)."""
    key = str(event_key)
    if "_gen" not in key:
        return key, 0
    parent, _, tail = key.rpartition("_gen")
    try:
        member_id = int(tail)
    except ValueError:
        raise EventKeyError("unparsable member suffix in event key %r" % key)
    if member_id < 1 or not parent:
        raise EventKeyError("unparsable member suffix in event key %r" % key)
    return parent, member_id


def is_member_key(event_key):
    return parse_event_key(event_key)[1] > 0


def is_blank_key(value):
    """A key is blank when it is missing, empty, whitespace or a text sentinel.

    `read_csv(dtype=str)` turns a NaN cell into NaN, and `astype(str)` then makes
    it the four character string 'nan'. Both forms must be rejected before any
    join, otherwise a blank key on one side silently matches a blank key on the
    other and the arrays look aligned.
    """
    if value is None:
        return True
    if isinstance(value, float) and not np.isfinite(value):
        return True
    text = str(value).strip()
    return text.lower() in BLANK_KEY_TOKENS


def validate_event_keys(keys, context, allow_duplicates=False):
    """Reject blank or duplicated event keys; return the stripped key list."""
    out = []
    blank = []
    for k in keys:
        if is_blank_key(k):
            blank.append(repr(k))
            continue
        out.append(str(k).strip())
    if blank:
        raise EventKeyError("%s: %d blank event key(s) such as %s"
                            % (context, len(blank), blank[:5]))
    if not allow_duplicates and len(set(out)) != len(out):
        dup = sorted({k for k in out if out.count(k) > 1})
        raise EventKeyError("%s: duplicate event key(s) %s" % (context, dup[:5]))
    return out


def validate_frequencies(freq, context, n_expected=None):
    """Every frequency must be present, finite and strictly positive."""
    arr = np.asarray(freq, dtype=np.float64)
    if arr.ndim != 1:
        raise EventTableFrequencyError("%s: frequency is not 1-D" % context)
    if n_expected is not None and arr.shape[0] != n_expected:
        raise EventTableFrequencyError("%s: %d frequencies for %d events"
                                       % (context, arr.shape[0], n_expected))
    bad_finite = int((~np.isfinite(arr)).sum())
    bad_pos = int((arr <= 0).sum())
    if bad_finite or bad_pos:
        raise EventTableFrequencyError(
            "%s: %d non-finite and %d non-positive frequency value(s)"
            % (context, bad_finite, bad_pos))
    return arr


def validate_numeric_block(frame, columns, context):
    """Fail on any non-finite number in `columns` before any residual is taken.

    A02 used `np.max(np.abs(...))`, and a single NaN anywhere made the maximum
    NaN, so `residual > tolerance` was False and a row with a 10 m TWL error
    passed behind another row's NaN. Finiteness is therefore checked first.
    """
    problems = {}
    for col in columns:
        if col not in frame.columns:
            raise EventTableSchemaError("%s: missing column %r" % (context, col))
        vals = pd.to_numeric(frame[col], errors="coerce").to_numpy(dtype=np.float64)
        n_bad = int((~np.isfinite(vals)).sum())
        if n_bad:
            problems[col] = n_bad
    if problems:
        raise EventContractError("%s: non-finite values %s" % (context, problems))
    return True


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def read_tc_event_metadata(hdf5_path):
    """Read event_name/frequency/event_id/date from a TC hazard without loading
    intensity. The TC catalogue in the same directory is the authoritative
    per-event frequency source for the surge catalogue."""
    import h5py

    path = Path(hdf5_path)
    if not path.exists():
        raise FileNotFoundError("TC hazard metadata source missing: %s" % path)
    with h5py.File(str(path), "r") as hf:
        if "event_name" not in hf or "frequency" not in hf:
            raise EventContractError("TC hazard %s lacks event_name/frequency" % path.name)
        raw_names = hf["event_name"][:]
        freq = np.asarray(hf["frequency"][:], dtype=np.float64)
        ids = np.asarray(hf["event_id"][:]) if "event_id" in hf else np.arange(1, len(raw_names) + 1)
        date = np.asarray(hf["date"][:]) if "date" in hf else np.full(len(raw_names), -1)

    names = [n.decode("utf-8") if isinstance(n, (bytes, np.bytes_)) else str(n)
             for n in raw_names]
    names = validate_event_keys(names, "TC hazard %s event_name" % path.name)
    freq = validate_frequencies(freq, "TC hazard %s frequency" % path.name, len(names))
    meta = pd.DataFrame({"event_name": names, "frequency": freq,
                         "event_id": ids, "date": date})
    meta.attrs["source"] = str(path)
    meta.attrs["source_sha256"] = _hash_file(path)
    meta.attrs["frequency_sum"] = float(freq.sum())
    return meta


def align_event_frequency(event_names, tc_event_meta, strict=True):
    """Return per-event frequency in `event_names` order, keyed by event_name."""
    if tc_event_meta is None:
        raise EventContractError("tc_event_meta is required: frequency must not be invented")
    if isinstance(tc_event_meta, pd.DataFrame):
        meta_names = validate_event_keys(
            tc_event_meta["event_name"].tolist(), "TC event metadata event_name")
        meta_freq = validate_frequencies(
            tc_event_meta["frequency"].to_numpy(dtype=np.float64),
            "TC event metadata frequency", len(meta_names))
        mapping = dict(zip(meta_names, meta_freq))
    else:
        meta_names = validate_event_keys(list(dict(tc_event_meta).keys()),
                                         "TC event frequency map keys")
        mapping = {k: float(dict(tc_event_meta)[k]) for k in meta_names}
        validate_frequencies([mapping[k] for k in meta_names],
                             "TC event frequency map values")

    want = validate_event_keys(event_names, "surge catalogue event_name")
    missing = [k for k in want if k not in mapping]
    extra = [k for k in mapping if k not in set(want)]
    if (missing or extra) and strict:
        raise EventKeyError("frequency join failed: missing=%s extra=%s"
                            % (missing[:5], extra[:5]))
    freq = np.asarray([mapping[k] for k in want], dtype=np.float64)
    return validate_frequencies(freq, "aligned surge-event frequency", len(want))


def frequency_by_key(tc_event_meta):
    if isinstance(tc_event_meta, pd.DataFrame):
        names = validate_event_keys(tc_event_meta["event_name"].tolist(),
                                    "TC event metadata event_name")
        freq = validate_frequencies(tc_event_meta["frequency"].to_numpy(dtype=np.float64),
                                    "TC event metadata frequency", len(names))
        return dict(zip(names, freq))
    names = validate_event_keys(list(dict(tc_event_meta).keys()),
                                "TC frequency map keys")
    return {k: float(dict(tc_event_meta)[k]) for k in names}


def resolve_intermediate_dir(config):
    """Isolated output root. V8_ISOLATED_OUTPUT_DIR keeps a candidate run out of
    the project's own Climate/output tree."""
    override = os.environ.get("V8_ISOLATED_OUTPUT_DIR")
    if override:
        return Path(override)
    return Path(config.INTERMEDIATE_DIR)


def event_table_path(config, catalog):
    """The single published path for a catalogue's normalized water-level table.

    C02 writes here and C05/C06 read here; there is no second naming scheme and
    no temp or attempt-specific directory in the production path.
    """
    if catalog not in EVENT_TABLE_NAMES:
        raise EventContractError("unknown catalogue %r for the event table" % catalog)
    return resolve_intermediate_dir(config) / EVENT_TABLE_NAMES[catalog]


def default_scenarios(config, consumer):
    """Production scenario list shared by C05 and C06.

    `consumer` selects the historical catalogue: the risk panel consumes the
    107-event hist catalogue, the defence sensitivity the 1177-event synth
    catalogue read as a historical-climate baseline (DR-08). Both call
    `event_table_path`, so a manual table path cannot enter production code.
    """
    if consumer not in {"risk", "defense"}:
        raise EventContractError("unknown consumer %r" % consumer)
    hist_catalog = "hist" if consumer == "risk" else "synth"
    hist_hazard = (config.HAZ_TC_HIST_HDF5 if consumer == "risk"
                   else config.HAZ_TC_SYNTH_HDF5)
    rows = [{
        "name": "historical",
        "haz_tc_path": hist_hazard,
        "catalog": hist_catalog,
        "event_table": event_table_path(config, hist_catalog),
        "scenario_id": SCENARIO_ID_BASELINE,
        "sla_policy": SLA_POLICY_PRIMARY,
    }]
    if getattr(config, "S1_BASELINE_ONLY", False):
        return rows
    for ssp in ("SSP2-4.5", "SSP5-8.5"):
        rows.append({
            "name": ssp,
            "haz_tc_path": getattr(config, "HAZ_TC_%s_HDF5" % ssp.replace("-", "").replace(".", "")),
            "catalog": "synth",
            "event_table": event_table_path(config, "synth"),
            "scenario_id": LEGACY_SSP_SCENARIO_IDS[ssp],
            "sla_policy": SLA_POLICY_PRIMARY,
        })
    return rows


def build_sla_month_series(sla_records):
    """Monthly SLA series with an explicit source/interpolation status per month.

    Returns columns: year, month, date, SLA_observed_m, SLA_mean_m,
    SLA_month_status. `SLA_observed_m` keeps only values that came from a raster;
    `SLA_mean_m` is the value to use, linearly interpolated inside the covered
    span and never extrapolated past it. A month still empty after interpolation
    is `missing_unresolved`, which later stops publication instead of being
    silently filled.

    A02 interpolated straight into `SLA_mean_m` and lost the distinction, so an
    interpolated number could be published as an observation.
    """
    df = pd.DataFrame(sla_records)
    if df.empty:
        return df
    df = df.sort_values(["year", "month"]).reset_index(drop=True)
    df["date_dt"] = pd.to_datetime(df["date"])
    full_dates = pd.date_range(f"{df['year'].min()}-01", f"{df['year'].max()}-12",
                               freq="MS")
    out = pd.DataFrame({"date_dt": full_dates}).merge(
        df[["date_dt", "SLA_mean_m"]], on="date_dt", how="left")
    out = out.rename(columns={"SLA_mean_m": "SLA_observed_m"})
    out["SLA_month_status"] = np.where(out["SLA_observed_m"].isna(),
                                       SLA_MONTH_INTERPOLATED, SLA_MONTH_OBSERVED)
    out["SLA_mean_m"] = out["SLA_observed_m"].interpolate("linear", limit_area="inside")
    out.loc[out["SLA_mean_m"].isna(), "SLA_month_status"] = SLA_STATUS_MISSING
    out["year"] = out["date_dt"].dt.year
    out["month"] = out["date_dt"].dt.month
    out["date"] = out["date_dt"].dt.strftime("%Y-%m")
    return out[["year", "month", "date", "SLA_observed_m", "SLA_mean_m",
                "SLA_month_status"]].reset_index(drop=True)


def _month_climatology(sla_monthly):
    """Month means from genuinely observed months only.

    A02 built the climatology from every row of a series whose gaps had already
    been linearly filled, so the sensitivity branch averaged interpolated values
    back into itself. Interpolated months are excluded here.
    """
    df = pd.DataFrame(sla_monthly)
    ok = df["SLA_mean_m"].notna()
    status_col = _sla_month_status_column(df)
    if status_col is not None:
        ok &= df[status_col].astype(str) == SLA_MONTH_OBSERVED
    clim = df.loc[ok].groupby("month")["SLA_mean_m"].mean().to_dict()
    return {int(k): float(v) for k, v in clim.items()}


def _sla_month_status_column(df):
    for name in ("SLA_month_status", "SLA_status"):
        if name in df.columns:
            return name
    return None


def _row_source_hash(parts):
    payload = "|".join("%r" % (p,) for p in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_event_twl_table(surge_df, sla_monthly, catalog, tc_event_meta,
                          scenario_id=SCENARIO_ID_BASELINE,
                          surge_wind_scale=1.0, slr_m=0.0,
                          astronomical_tide_m=0.0,
                          policies=SLA_POLICIES):
    """Build the normalized event water-level table for one catalogue.

    S_wind_scaled_m = S_wind_raw_m * surge_wind_scale
    TWL_m = S_IB_m + S_wind_scaled_m + SLA_used_m + SLR_m + astronomical_tide_m

    The wind scale, the SLA and the SLR are applied here and nowhere else.

    SLA provenance is explicit per row. `SLA_raw_m` carries a source value only;
    it stays empty for an interpolated month, for an outside-coverage month and
    for a climatology sensitivity row. The number actually used appears once, in
    `SLA_used_m`, and `SLA_status` says which of the five states applies. An
    unresolved month raises before any row is published.
    """
    if catalog not in {"hist", "synth"}:
        raise EventContractError("unknown catalogue %r" % catalog)
    bad = [p for p in policies if p not in SLA_POLICIES]
    if bad:
        raise EventContractError("unknown SLA policy %s" % bad)
    scale = float(surge_wind_scale)
    if not np.isfinite(scale) or scale <= 0:
        raise EventContractError("surge_wind_scale must be finite and positive")
    slr = float(slr_m)
    tide = float(astronomical_tide_m)
    if not np.isfinite(slr) or not np.isfinite(tide):
        raise EventContractError("SLR_m and astronomical_tide_m must be finite")

    keys = validate_event_keys(surge_df["event_id"].tolist(), "surge catalogue event_id")
    if len(keys) != len(surge_df):
        raise EventKeyError("surge catalogue row count changed during key validation")

    sla_df = pd.DataFrame(sla_monthly)
    sla_df.attrs.update(getattr(sla_monthly, "attrs", {}))
    if not {"year", "month", "SLA_mean_m"}.issubset(sla_df.columns):
        raise EventTableSchemaError("SLA month series needs year/month/SLA_mean_m")
    status_col = _sla_month_status_column(sla_df)
    exact = {}
    for i, row in sla_df.reset_index(drop=True).iterrows():
        y, m = int(row["year"]), int(row["month"])
        value = float(row["SLA_mean_m"])
        month_status = (str(row[status_col]) if status_col is not None
                        else (SLA_MONTH_OBSERVED if np.isfinite(value)
                              else SLA_STATUS_MISSING))
        exact[(y, m)] = (value, month_status)
    if len(exact) != len(sla_df):
        raise EventContractError("SLA series has duplicate months")
    clim = _month_climatology(sla_df)
    freq_map = frequency_by_key(tc_event_meta)

    frames = []
    interpolated_rows = []
    for policy in policies:
        rows = []
        for pos, (_, ev) in enumerate(surge_df.iterrows()):
            key = keys[pos]
            if key not in freq_map:
                raise EventKeyError("surge event %r absent from the TC catalogue" % key)
            et = pd.Timestamp(ev["event_time"])
            if et.tzinfo is not None:
                et = et.tz_convert("UTC").tz_localize(None)
            year, month = int(et.year), int(et.month)
            s_ib = float(ev["S_IB_m"])
            s_wind_raw = float(ev["S_wind_m"])
            if not np.isfinite(s_ib) or not np.isfinite(s_wind_raw):
                raise EventContractError(
                    "surge event %r carries a non-finite component (S_IB=%r, S_wind=%r)"
                    % (key, s_ib, s_wind_raw))
            s_wind_scaled = s_wind_raw * scale

            sla_raw = np.nan
            if (year, month) in exact:
                month_value, month_status = exact[(year, month)]
                if month_status == SLA_MONTH_INTERPOLATED:
                    if not np.isfinite(month_value):
                        raise EventTableSLAUnresolved(
                            "month %04d-%02d is marked interpolated but has no value" % (year, month))
                    sla_status = SLA_STATUS_INTERPOLATED
                    sla_used = month_value
                elif month_status == SLA_MONTH_OBSERVED and np.isfinite(month_value):
                    sla_status = SLA_STATUS_OBSERVED
                    sla_raw = month_value
                    sla_used = month_value
                else:
                    raise EventTableSLAUnresolved(
                        "month %04d-%02d is inside coverage but unresolved; publication stops"
                        % (year, month))
            elif policy == SLA_POLICY_PRIMARY:
                sla_status = SLA_STATUS_OUTSIDE_ZERO
                sla_used = 0.0
            else:
                if month not in clim:
                    raise EventTableSLAUnresolved(
                        "no observed climatology for month %02d and no coverage for %04d-%02d"
                        % (month, year, month))
                sla_status = SLA_STATUS_OUTSIDE_CLIM
                sla_used = float(clim[month])

            if not np.isfinite(sla_used):
                raise EventContractError("surge event %r resolved to a non-finite SLA" % key)
            twl = s_ib + s_wind_scaled + sla_used + slr + tide

            if sla_status == SLA_STATUS_INTERPOLATED:
                interpolated_rows.append({
                    "catalog": catalog, "event_key": key, "SLA_policy": policy,
                    "year": year, "month": month,
                    "SLA_raw_m": sla_raw, "SLA_used_m": sla_used,
                    "SLA_status": sla_status,
                })
            rows.append({
                "catalog": catalog,
                "event_key": key,
                "scenario_id": scenario_id,
                "SLA_policy": policy,
                "event_time_track": et.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "event_time_surge": "%04d-%02d-15" % (year, month),
                "S_IB_m": s_ib,
                "S_wind_raw_m": s_wind_raw,
                "surge_wind_scale": scale,
                "S_wind_scaled_m": s_wind_scaled,
                "SLA_raw_m": sla_raw,
                "SLA_used_m": sla_used,
                "SLA_status": sla_status,
                "SLR_m": slr,
                "astronomical_tide_m": tide,
                "TWL_m": twl,
                "vertical_datum": VERTICAL_DATUM_PENDING,
                "frequency": float(freq_map[key]),
                "source_hash": _row_source_hash([catalog, key, scenario_id, policy,
                                                 et.isoformat(), s_ib, s_wind_raw,
                                                 sla_raw, sla_used, sla_status, scale, slr, tide,
                                                 freq_map[key], surge_df.attrs.get("input_sha256"),
                                                 sla_df.attrs.get("input_sha256"),
                                                 tc_event_meta.attrs.get("input_sha256")]),
            })
        frames.append(pd.DataFrame(rows, columns=EVENT_TABLE_COLUMNS))

    out = pd.concat(frames, ignore_index=True)
    out = out.sort_values(EVENT_TABLE_KEY).reset_index(drop=True)
    out = out.reset_index(drop=True)

    validate_numeric_block(
        out, ["S_IB_m", "S_wind_raw_m", "surge_wind_scale", "S_wind_scaled_m",
              "SLA_used_m", "SLR_m", "astronomical_tide_m", "TWL_m", "frequency"],
        "event table %s/%s" % (catalog, scenario_id))
    recomputed = (out["S_IB_m"] + out["S_wind_scaled_m"] + out["SLA_used_m"]
                  + out["SLR_m"] + out["astronomical_tide_m"]).to_numpy(dtype=float)
    err = float(np.max(np.abs(out["TWL_m"].to_numpy(dtype=float) - recomputed)))
    if not np.isfinite(err) or err > FORMULA_TOLERANCE_M:
        raise EventTableFormulaError("TWL formula residual %.3e m" % err)
    if out.duplicated(EVENT_TABLE_KEY).any():
        raise EventKeyError("duplicate primary key in event table")
    out.attrs["formula_max_abs_error_m"] = err
    out.attrs["catalog"] = catalog
    out.attrs["scenario_id"] = scenario_id
    out.attrs["n_interpolated_sla_rows"] = len(interpolated_rows)
    return out


def validate_twl_policy(frame):
    """Check the frozen physical baseline and distinguish a missing observation from zero."""
    known = frame["SLA_status"].isin((SLA_STATUS_OBSERVED, SLA_STATUS_INTERPOLATED,
                                     SLA_STATUS_OUTSIDE_ZERO, SLA_STATUS_OUTSIDE_CLIM))
    if not known.all() or not frame["SLA_policy"].isin(SLA_POLICIES).all():
        raise EventContractError("unresolved or unrecognized SLA status/policy")
    raw_cells = frame["SLA_raw_m"]
    # In memory missing entries are NaN. The CSV reader preserves nonempty textual
    # sentinels so an explicit 'NaN' or 'inf' cannot be confused with an empty field.
    absent = raw_cells.isna() | raw_cells.eq("")
    observed = frame["SLA_status"].eq(SLA_STATUS_OBSERVED)
    if (observed & absent).any() or ((~observed) & (~absent)).any():
        raise EventContractError("observed SLA requires a value; filled SLA requires an empty raw cell")
    used = pd.to_numeric(frame["SLA_used_m"], errors="raise")
    raw = pd.to_numeric(raw_cells[observed], errors="raise").to_numpy(dtype=float)
    if not np.isfinite(raw).all() or not np.allclose(raw, used[observed], rtol=0,
                                                     atol=FORMULA_TOLERANCE_M):
        raise EventContractError("observed SLA_raw_m disagrees with SLA_used_m")
    outside_zero = frame["SLA_status"].eq(SLA_STATUS_OUTSIDE_ZERO)
    outside_clim = frame["SLA_status"].eq(SLA_STATUS_OUTSIDE_CLIM)
    if (outside_zero & (frame["SLA_policy"].ne(SLA_POLICY_PRIMARY) | used.ne(0))).any():
        raise EventContractError("outside primary SLA must be zero under outside_zero")
    if (outside_clim & frame["SLA_policy"].ne(SLA_POLICY_SENSITIVITY)).any():
        raise EventContractError("outside climatological SLA requires the sensitivity policy")
    if (frame["astronomical_tide_m"] != 0).any() or (frame["surge_wind_scale"] <= 0).any():
        raise EventContractError("astronomical tide must be zero and wind scale positive")
    base = frame["scenario_id"].eq(SCENARIO_ID_BASELINE)
    if (base & (frame["SLR_m"].ne(0) | frame["surge_wind_scale"].ne(1))).any():
        raise EventContractError("baseline_physical requires SLR=0 and wind scale=1")


def write_event_twl_table(table, path):
    """Write the published table; every column and every row is validated first."""
    path = Path(path)
    validate_numeric_block(
        table, ["S_IB_m", "S_wind_raw_m", "surge_wind_scale", "S_wind_scaled_m",
                "SLA_used_m", "SLR_m", "astronomical_tide_m", "TWL_m", "frequency"],
        "write_event_twl_table")
    validate_twl_policy(table)
    if table.duplicated(EVENT_TABLE_KEY).any():
        raise EventKeyError("refusing to write a table with duplicate primary keys")
    path.parent.mkdir(parents=True, exist_ok=True)
    out = table[EVENT_TABLE_COLUMNS].copy()
    out.to_csv(path, index=False, encoding="utf-8", float_format="%.17g")
    return path


def append_event_twl_table(table, path):
    """Merge rows for another scenario into the single published catalogue file.

    Rows already present for the same (catalog, event_key, scenario_id,
    SLA_policy) are refused rather than silently overwritten.
    """
    path = Path(path)
    if path.exists():
        existing = pd.read_csv(path, dtype={"event_key": str, "catalog": str,
                                           "scenario_id": str, "SLA_policy": str,
                                           "SLA_status": str, "vertical_datum": str},
                               float_precision="round_trip", keep_default_na=False,
                               converters={"SLA_raw_m": lambda text: text})
        clash = existing.merge(table[EVENT_TABLE_KEY].assign(_new=1),
                               on=EVENT_TABLE_KEY, how="inner")
        if len(clash):
            raise EventKeyError("append would duplicate %d key(s) already in %s"
                                % (len(clash), path.name))
        merged = pd.concat([existing[EVENT_TABLE_COLUMNS], table[EVENT_TABLE_COLUMNS]],
                           ignore_index=True)
    else:
        merged = table[EVENT_TABLE_COLUMNS].copy()
    merged = merged.sort_values(EVENT_TABLE_KEY).reset_index(drop=True)
    return write_event_twl_table(merged, path)


def read_event_twl(table_path, catalog, scenario_id, sla_policy, event_names,
                   expected_frequency=None, strict=True):
    """Keyed reader shared by the candidate C05 and C06 consumers.

    Validation order matters: raw keys, finite numbers and frequency legality are
    checked *before* any residual is computed, so no NaN can mask another row's
    error. Returns the TWL series ordered like `event_names` plus a metadata dict
    that also carries each event's UTC track time and month, which is the only
    month source the risk panel is allowed to use.
    """
    path = Path(table_path)
    if not path.exists():
        raise FileNotFoundError("event water-level table missing: %s" % path)
    df = pd.read_csv(path, dtype={"event_key": str, "catalog": str,
                                 "scenario_id": str, "SLA_policy": str,
                                 "SLA_status": str, "vertical_datum": str},
                     float_precision="round_trip", keep_default_na=False,
                     converters={"SLA_raw_m": lambda text: text})
    missing_cols = [c for c in EVENT_TABLE_COLUMNS if c not in df.columns]
    if missing_cols:
        raise EventTableSchemaError("event table lacks columns %s" % missing_cols)

    # --- 1. keys, both sides, before anything numeric -------------------
    # A published file holds one row per (catalog, event_key, scenario_id,
    # SLA_policy), so the event key repeats once per SLA policy; blanks and full
    # primary-key duplicates are both refused here.
    file_keys = validate_event_keys(df["event_key"].tolist(),
                                    "event table %s event_key" % path.name,
                                    allow_duplicates=True)
    df = df.assign(event_key=file_keys)
    if df.duplicated(EVENT_TABLE_KEY).any():
        raise EventKeyError("event table %s carries duplicate primary keys" % path.name)
    want = validate_event_keys(event_names, "driving hazard event_name")
    if expected_frequency is not None:
        expected_frequency = validate_frequencies(
            expected_frequency, "driving hazard frequency", len(want))

    # --- 2. selection ---------------------------------------------------
    for col in ("catalog", "scenario_id", "SLA_policy"):
        if df[col].isna().any():
            raise EventContractError("event table %s has blank %r" % (path.name, col))
    sel = df[(df["catalog"] == catalog)
             & (df["scenario_id"] == scenario_id)
             & (df["SLA_policy"] == sla_policy)]
    if sel.empty:
        present = sorted(df["scenario_id"].dropna().unique().tolist())
        raise EventTableScenarioMissing(
            "no rows for catalog=%r scenario_id=%r SLA_policy=%r in %s (present: %s)"
            % (catalog, scenario_id, sla_policy, path.name, present))
    if sel.duplicated("event_key").any():
        dup = sorted(sel.loc[sel.duplicated("event_key"), "event_key"].unique().tolist())[:5]
        raise EventKeyError("duplicate event_key in selection: %s" % dup)

    # --- 3. every number must be finite before a residual is taken -------
    validate_numeric_block(
        sel, ["S_IB_m", "S_wind_raw_m", "surge_wind_scale", "S_wind_scaled_m",
              "SLA_used_m", "SLR_m", "astronomical_tide_m", "TWL_m"],
        "event table selection %s/%s/%s" % (catalog, scenario_id, sla_policy))
    bad_status = sorted(set(sel["SLA_status"].astype(str)) - set(SLA_STATUSES))
    if bad_status:
        raise EventContractError("unknown SLA_status value(s) %s" % bad_status)
    if (sel["SLA_status"].astype(str) == SLA_STATUS_MISSING).any():
        raise EventContractError("missing_unresolved SLA on %d event(s); publication stops"
                                 % int((sel["SLA_status"] == SLA_STATUS_MISSING).sum()))

    # --- 4. key-set agreement and ordering ------------------------------
    got, exp = set(sel["event_key"]), set(want)
    missing, extra = sorted(exp - got), sorted(got - exp)
    if (missing or extra) and strict:
        raise EventKeyError("event_key set mismatch: missing=%s extra=%s"
                            % (missing[:5], extra[:5]))
    # Reorder the selected table by the driving event keys before extracting
    # the frequency. Extracting it before this operation makes a wrong-key
    # weight vector pass whenever row positions happen to align.
    sel = sel.set_index("event_key").loc[want]
    freq = validate_frequencies(sel["frequency"].to_numpy(dtype=float),
                                "event table frequency after keyed reorder", len(sel))

    twl = sel["TWL_m"].to_numpy(dtype=float)

    # --- 5. published formula, with the double-add guards ---------------
    recomputed = (sel["S_IB_m"] + sel["S_wind_scaled_m"] + sel["SLA_used_m"]
                  + sel["SLR_m"] + sel["astronomical_tide_m"]).to_numpy(dtype=float)
    formula_err = float(np.max(np.abs(twl - recomputed)))
    if not np.isfinite(formula_err) or formula_err > FORMULA_TOLERANCE_M:
        raise EventTableFormulaError("reader formula residual %.3e m" % formula_err)

    scale_resid = (sel["S_wind_scaled_m"].to_numpy(dtype=float)
                   - sel["S_wind_raw_m"].to_numpy(dtype=float)
                   * sel["surge_wind_scale"].to_numpy(dtype=float))
    scale_err = float(np.max(np.abs(scale_resid)))
    if not np.isfinite(scale_err) or scale_err > FORMULA_TOLERANCE_M:
        raise EventTableFormulaError("wind channel residual %.3e m" % scale_err)

    status = sel["SLA_status"].astype(str).to_numpy()
    validate_twl_policy(sel)
    # `astype(str)` turns a NaN cell into the text 'nan', so test the raw values.
    blank_datum = [v for v in sel["vertical_datum"].tolist() if is_blank_key(v)]
    if blank_datum:
        raise EventContractError("blank vertical_datum in the published table: %s"
                                 % blank_datum[:5])

    freq_dev = None
    if expected_frequency is not None:
        exp_f = np.asarray(expected_frequency, dtype=np.float64)
        if exp_f.shape != freq.shape:
            raise EventTableFrequencyError("frequency length mismatch")
        freq_dev = float(np.max(np.abs(freq - exp_f)))
        if not np.isfinite(freq_dev) or freq_dev > FREQUENCY_TOLERANCE:
            raise EventTableFrequencyError(
                "per-key frequency differs from the driving TC catalogue by %.3e"
                % freq_dev)

    time_track = sel["event_time_track"].astype(str).tolist()
    months, years, times = [], [], []
    for raw_time in time_track:
        ts = pd.Timestamp(raw_time)
        if ts.tzinfo is not None:
            ts = ts.tz_convert("UTC").tz_localize(None)
        times.append(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
        years.append(int(ts.year))
        months.append(int(ts.month))

    meta = {
        "table_path": str(path),
        "table_sha256": _hash_file(path),
        "catalog": catalog,
        "scenario_id": scenario_id,
        "SLA_policy": sla_policy,
        "n_rows_in_file": int(len(df)),
        "n_selected": int(len(sel)),
        "n_duplicate_keys": 0,
        "n_missing_keys": len(missing),
        "n_extra_keys": len(extra),
        "formula_max_abs_error_m": formula_err,
        "wind_channel_max_abs_error_m": scale_err,
        "frequency_max_abs_deviation": freq_dev,
        "frequency_sum": float(freq.sum()),
        "twl_min": float(np.min(twl)),
        "twl_max": float(np.max(twl)),
        "slr_m_unique": sorted({float(v) for v in sel["SLR_m"].unique()}),
        "astronomical_tide_m_unique": sorted({float(v) for v in sel["astronomical_tide_m"].unique()}),
        "surge_wind_scale_unique": sorted({float(v) for v in sel["surge_wind_scale"].unique()}),
        "sla_status_counts": {str(k): int(v) for k, v in
                              pd.Series(status).value_counts().items()},
        "vertical_datum_unique": sorted({str(v) for v in sel["vertical_datum"].unique()}),
        "event_time_utc": times,
        "event_year_utc": years,
        "event_month_utc": months,
        "month_source": "event_time_track (recent UTC closest approach)",
    }
    return pd.Series(twl, index=want, name="TWL_m"), meta



def build_surge_hazard(surge_df, twl_by_key, elev, centroids, batch_size,
                       logger=None, label="", coast_distance_m=None, config=None,
                       river_template=None, hybrid_zones=None, defense_profile=None,
                       tc_event_meta=None, *,
                       sla_lookup=None, slr_offset=None, surge_wind_scale=None):
    """Build CLIMADA Hazard(haz_type='SS') from a validated event water level.

    The SLA, the SLR and the wind scaling are already inside the water level
    passed in as `twl_by_key`; re-applying any of them here is refused.
    """
    from scipy import sparse
    from tqdm import tqdm
    from climada.hazard import Hazard

    if sla_lookup is not None or slr_offset is not None or surge_wind_scale is not None:
        raise EventContractError(
            "double-application guard: sla_lookup/slr_offset/surge_wind_scale must be "
            "applied once in the event table, not again when building the hazard")

    n_ev = len(surge_df)
    n_bldg = len(elev)
    event_keys = validate_event_keys(surge_df["event_id"].tolist(), "surge catalogue event_id")
    if len(event_keys) != n_ev:
        raise EventKeyError("surge catalogue row count changed during key validation")
    if not isinstance(twl_by_key, pd.Series):
        twl_by_key = pd.Series(dict(twl_by_key))
    absent = [k for k in event_keys if k not in twl_by_key.index]
    if absent:
        raise EventKeyError("water level missing for %d event(s): %s"
                            % (len(absent), absent[:5]))
    twl_vec = twl_by_key.loc[event_keys].to_numpy(dtype=float)
    if not np.isfinite(twl_vec).all():
        raise EventContractError("non-finite water level in the hazard input")

    freq = align_event_frequency(event_keys, tc_event_meta)
    if not np.isfinite(freq).all() or (freq <= 0).any():
        raise EventTableFrequencyError("hazard frequency must be finite and positive")

    ids, dates = [], []
    for idx, (_, ev) in enumerate(surge_df.iterrows()):
        y, m = int(ev["event_year"]), int(ev["event_month"])
        ids.append(event_keys[idx])
        dates.append(pd.Timestamp(year=y, month=m, day=15))

    if logger and n_ev > 0:
        logger.info("  [%s] TWL: min=%.3f, max=%.3f" % (label, twl_vec.min(), twl_vec.max()))

    mats = []
    for b0 in tqdm(range(0, n_ev, batch_size), desc="Inundation(%s)" % label, unit="batch"):
        b1 = min(b0 + batch_size, n_ev)
        twl_b = twl_vec[b0:b1]
        if coast_distance_m is not None and config is not None:
            h = compute_coastal_inundation_depth(
                twl_b, elev, coast_distance_m, config,
                river_template=river_template, hybrid_zones=hybrid_zones,
                defense_profile=defense_profile)
        else:
            h = np.maximum(0.0, twl_b[:, None] - elev[None, :])
        rows, cols, vals = [], [], []
        for i in range(h.shape[0]):
            nz = np.where(h[i] > 0)[0]
            if len(nz):
                rows.extend([i] * len(nz))
                cols.extend(nz.tolist())
                vals.extend(h[i, nz].tolist())
        mats.append(sparse.csr_matrix((vals, (rows, cols)), shape=(b1 - b0, n_bldg)))
        del h; gc.collect()

    intensity = sparse.vstack(mats, format="csr")

    haz = Hazard(haz_type="SS")
    haz.centroids = centroids
    haz.intensity = intensity
    haz.event_id = np.arange(1, n_ev + 1)
    haz.event_name = ids
    haz.date = np.array([d.toordinal() for d in dates])
    haz.frequency = freq
    haz.units = "m"
    haz.fraction = sparse.csr_matrix((intensity > 0).astype(float))
    if logger:
        logger.info("  [%s] Hazard: %d events, nnz=%s, freq_sum=%.12f"
                    % (label, n_ev, "{:,}".format(intensity.nnz), float(freq.sum())))
    return haz, twl_vec




# =====================================================================
# 9. East Sea coast distance
# =====================================================================

def compute_east_sea_coast_distance(point_lons, point_lats, config, logger=None):
    """Compute distance (m) from points to Shanghai's East Sea coastline.

    Derives coastline from DEM (water mask connected to domain edge) + admin boundary.
    """
    import geopandas as gpd
    from rasterio.features import shapes
    from scipy import ndimage
    from shapely.geometry import shape as shp_shape

    lons = np.asarray(point_lons, dtype=np.float64)
    lats = np.asarray(point_lats, dtype=np.float64)

    # Build admin land polygon.
    # NOTE (option A): district assignment, area/density and the basemap use
    # ADMIN_BOUNDARY_SHP (official GS(2024)0650 layer), but the shoreline is
    # decoupled onto COASTLINE_BOUNDARY_SHP. The generalised official layer only
    # yields 96.2 km of shoreline vs 347.9 km from the fine layer, which
    # suppressed surge inundation by ~13.7% (docs/_潮损偏移复核报告.md).
    _coast_shp = getattr(config, "COASTLINE_BOUNDARY_SHP", config.ADMIN_BOUNDARY_SHP)
    admin_raw = gpd.read_file(_coast_shp)
    sh = admin_raw[admin_raw["市"] == "上海市"].copy()
    sh["ds"] = sh["县"].replace(config.ADMIN_DISTRICT_RENAME)
    land = sh.dissolve().geometry.iloc[0]
    land_gs = gpd.GeoSeries([land], crs=sh.crs)

    # DEM water mask → ocean connected components
    with rasterio.open(str(config.DEM_SHANGHAI_TIF)) as src:
        dem = src.read(1).astype(np.float64)
        dem_t = src.transform
        dem_crs = src.crs
    if land_gs.crs != dem_crs:
        land_gs = land_gs.to_crs(dem_crs)

    water = np.isfinite(dem) & (dem <= 0.0)
    boundary = np.zeros_like(water)
    boundary[0, :] = water[0, :]
    boundary[-1, :] = water[-1, :]
    boundary[:, -1] = water[:, -1]
    labels, _ = ndimage.label(water, np.ones((3, 3), dtype=int))
    ocean_ids = np.unique(labels[boundary])
    ocean_ids = ocean_ids[ocean_ids > 0]
    ocean_mask = np.isin(labels, ocean_ids)

    polys = [shp_shape(g) for g, v in shapes(ocean_mask.astype(np.uint8),
             mask=ocean_mask, transform=dem_t) if int(v) == 1]
    ocean_union = gpd.GeoSeries(polys, crs=dem_crs).unary_union
    tol = max(abs(dem_t.a), abs(dem_t.e)) * 0.51
    shoreline = land_gs.iloc[0].boundary.intersection(ocean_union.buffer(tol))
    if shoreline.is_empty:
        shoreline = land_gs.iloc[0].boundary.intersection(ocean_union)

    metric_crs = "EPSG:32651"
    shore_m = gpd.GeoSeries([shoreline], crs=config.CRS_STANDARD).to_crs(metric_crs).iloc[0]
    pts_m = gpd.GeoSeries(gpd.points_from_xy(lons, lats), crs=config.CRS_STANDARD).to_crs(metric_crs)
    dists = pts_m.distance(shore_m).to_numpy(dtype=np.float64)
    if logger:
        logger.info(f"Coast distance: mean={dists.mean():.0f}m, max={dists.max():.0f}m")
    return dists


# =====================================================================
# 10. Huangpu river proximity template (simplified, no OSM dependency)
# =====================================================================

# Hardcoded Huangpu river centreline waypoints (WGS84)
_HUANGPU_RIVER_WAYPOINTS = [
    (121.52, 31.39),   # Mouth at Yangtze
    (121.51, 31.35),
    (121.50, 31.30),
    (121.49, 31.28),
    (121.50, 31.25),   # Yangpu
    (121.50, 31.23),   # Huangpu/Pudong
    (121.49, 31.21),
    (121.48, 31.19),
    (121.47, 31.17),
    (121.46, 31.15),
    (121.45, 31.13),
    (121.44, 31.11),   # South bend
    (121.42, 31.08),
    (121.40, 31.06),
    (121.38, 31.04),
    (121.36, 31.02),
    (121.35, 31.00),   # Upstream end
]


def build_huangpu_proximity_template(bldg_lons, bldg_lats, config, district_names=None,
                                     scenario_tag=None, logger=None):
    """Build Huangpu river overbank depth template via exponential distance decay.

    Uses hardcoded river centreline (no OSM dependency).
    """
    import geopandas as gpd
    from shapely.geometry import LineString

    lons = np.asarray(bldg_lons, dtype=np.float64)
    lats = np.asarray(bldg_lats, dtype=np.float64)

    tag = str(scenario_tag or "").lower()
    bankfull = float(getattr(config, "HYBRID_HUANGPU_BANKFULL_DEPTH_M", 2.0))
    if "nodef" in tag:
        decay_d = float(getattr(config, "HYBRID_HUANGPU_NODEF_DECAY_DISTANCE_M", 900.0))
        max_reach = float(getattr(config, "HYBRID_HUANGPU_NODEF_MAX_REACH_M", 2500.0))
    else:
        decay_d = float(getattr(config, "HYBRID_HUANGPU_DECAY_DISTANCE_M", 1500.0))
        max_reach = float(getattr(config, "HYBRID_HUANGPU_MAX_REACH_M", 5000.0))
    min_depth = float(getattr(config, "HYBRID_HUANGPU_MIN_RIVER_DEPTH_M", 0.05))

    metric_crs = "EPSG:32651"
    river_line = gpd.GeoSeries([LineString(_HUANGPU_RIVER_WAYPOINTS)],
                                crs="EPSG:4326").to_crs(metric_crs).iloc[0]
    pts = gpd.GeoSeries(gpd.points_from_xy(lons, lats),
                         crs="EPSG:4326").to_crs(metric_crs)
    dist = pts.distance(river_line).to_numpy(dtype=np.float64)

    template = bankfull * np.exp(-dist / decay_d)
    template[dist > max_reach] = 0.0
    template[template < min_depth] = 0.0

    # Restrict to priority districts
    priority = set(getattr(config, "HYBRID_HUANGPU_PRIORITY_DISTRICTS", []))
    if district_names is not None and priority:
        dn = np.asarray(district_names, dtype=object)
        template[~np.isin(dn, list(priority))] = 0.0

    if logger:
        nz = int((template > 0).sum())
        logger.info(f"Huangpu template: nonzero={nz}, max={template.max():.3f}m, "
                    f"bankfull={bankfull}, decay={decay_d}m, tag={tag or 'default'}")
    return template


def assign_surge_hybrid_zones(coast_dist, river_template=None, district_names=None, config=None):
    """Assign hybrid surge spatial zone labels to buildings."""
    n = len(coast_dist)
    labels = np.full(n, "other_inland", dtype=object)
    if config is not None:
        max_d = float(getattr(config, "HYBRID_ZONE_COASTAL_FRINGE_MAX_DISTANCE_M", np.inf))
        coastal = np.asarray(coast_dist) <= max_d
        coastal_ds = set(getattr(config, "HYBRID_ZONE_COASTAL_DISTRICTS", []))
        if district_names is not None and coastal_ds:
            coastal &= np.isin(np.asarray(district_names, dtype=object), list(coastal_ds))
        labels[coastal] = "coastal_fringe"
    if river_template is not None:
        rt = np.asarray(river_template, dtype=np.float64)
        labels[np.isfinite(rt) & (rt > 0)] = "huangpu_backflow_priority"
    return labels


# =====================================================================
# 11. Surge exposed value ratio
# =====================================================================

def compute_surge_exposed_value_ratio(floors, surge_classes, config):
    """Compute the fraction of building value exposed to surge."""
    floors = np.nan_to_num(np.asarray(floors, dtype=np.float64), nan=1.0)
    np.clip(floors, 1.0, None, out=floors)
    surge_classes = np.asarray(surge_classes, dtype=object)
    ratios = np.ones_like(floors, dtype=np.float64)
    floor_eq = getattr(config, "SURGE_EXPOSED_FLOOR_EQUIV", {})
    min_r = getattr(config, "SURGE_EXPOSED_VALUE_MIN_RATIO", {})
    max_r = getattr(config, "SURGE_EXPOSED_VALUE_MAX_RATIO", {})
    full_classes = {"low_rise"}
    for sc in np.unique(surge_classes):
        m = surge_classes == sc
        if sc in full_classes:
            ratios[m] = 1.0; continue
        eq = float(floor_eq.get(sc, 1.0))
        ratios[m] = np.clip(eq / floors[m], float(min_r.get(sc, 0.0)), float(max_r.get(sc, 1.0)))
    return np.clip(ratios, 0.0, 1.0)
