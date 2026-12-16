"""Archive regional Sentinel-1 RTC tiles and compare water-change and overpass inundation."""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "证据/逐项终审/风和水位"
LEGACY = ROOT / "portable/legacy"
JOBS = {
    "huangpu_muifa": ("2022247N26147", "2022-09-05", "2022-09-17"),
    "huangpu_bebinca": ("2024253N11148", "2024-09-06", "2024-09-18"),
}
HUANGPU = (121.45, 31.18, 121.53, 31.26)


def acquire():
    from concurrent.futures import ThreadPoolExecutor
    sys.path.insert(0, str(LEGACY / "二次返修_R02/evidence/src"))
    old = importlib.import_module("sar")
    old.BBOX = HUANGPU
    old.STORE = ARCHIVE
    jobs, selected = {}, {}
    for name, (_, before, overpass) in JOBS.items():
        records = json.loads((ARCHIVE / f"{name}_stac_search.json").read_text("utf-8"))["payload"]["features"]
        pair = [next(f for f in records if f["properties"]["datetime"].startswith(date))
                for date in (before, overpass)]
        p, q = [f["properties"] for f in pair]
        assert (p["platform"], p["sat:relative_orbit"]) == (q["platform"], q["sat:relative_orbit"])
        selected[name] = [f["id"] for f in pair]
        jobs.update({(f["id"], band): (f, band) for f in pair for band in ("vv", "vh")})
    land = old.search("esa-worldcover", "2021-01-01T00:00:00Z/2022-01-01T00:00:00Z", [121.49,31.22])[0]
    (ARCHIVE / "huangpu_worldcover_stac.json").write_text(json.dumps(land, indent=2), "utf-8")
    jobs[(land["id"], "map")] = land, "map"
    with ThreadPoolExecutor(max_workers=3) as pool:
        sources = list(pool.map(old.cut, jobs.values()))
    (ARCHIVE / "sar_huangpu_sources.json").write_text(json.dumps(
        {"pairs": selected, "land_cover": land["id"], "rasters": sources}, indent=2), "utf-8")


def evaluate(upstream, output):
    from climada.hazard import TCTracks
    from scipy.ndimage import median_filter
    import geopandas as gpd
    from pyproj import Transformer
    import rasterio
    from rasterio.warp import reproject, Resampling
    import shapely
    from observations import read_tracks

    sys.path.insert(0, str(LEGACY / "planner-executor-documentations/manifests/S1-direct-R01/candidate_code/Climate"))
    cfg = importlib.import_module("00_config")
    kernel = importlib.import_module("climate_functions")
    constants = [getattr(cfg, x) for x in ("RMAX_DEFAULT_KM", "HOLLAND_B_DEFAULT", "RHO_WATER", "G",
                                         "CD_MAX", "FETCH_RMAX_FACTOR", "RHO_AIR", "L_SHELF_M", "H_SHELF_M")]
    sources = json.loads((ARCHIVE / "sar_huangpu_sources.json").read_text("utf-8"))
    for source in sources["rasters"]:
        with (ARCHIVE / source["path"]).open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest().lower() != source["sha256"].lower():
                raise ValueError(f"Checksum failed: {source['path']}")
    sar_data = LEGACY / "二次返修_R02/evidence/raw/sentinel1_cutouts"
    inputs = upstream / "results/cold"
    dem_path = inputs / "coast/dem_shanghai.tif"
    if not dem_path.is_file():
        dem_path = LEGACY / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/dem_shanghai.tif"
    coast = gpd.read_file(inputs / "coast/shoreline.geojson").to_crs(32651).union_all()
    corridor_lines = gpd.read_file(LEGACY / "planner-executor-documentations/manifests/S1-direct-R01/T05/corridor_centrelines.geojson").to_crs(32651)
    corridor = corridor_lines.loc[corridor_lines.geometry_id.eq("osm_way_47088277")].geometry.union_all()
    tracks = read_tracks(LEGACY, upstream)

    def aligned(path, grid, *, is_dem=False):
        with rasterio.open(path) as raster:
            array = np.full(grid.shape, np.nan, dtype=np.float32)
            reproject(rasterio.band(raster, 1), array, src_crs=raster.crs, src_transform=raster.transform,
                      src_nodata=raster.nodata, dst_crs=grid.crs, dst_transform=grid.transform, dst_nodata=np.nan,
                      resampling=Resampling.bilinear if is_dem else Resampling.nearest)
        return array

    candidates = []
    scope = []
    local_sla = pd.read_csv(inputs / "water/sla_monthly.csv").set_index(["year", "month"]).SLA_mean_m
    all_pairs = [("jinshan_infa", "2021197N17135", sar_data,
                  "S1A_IW_GRDH_1SDV_20210712T095500_20210712T095525_038743_04925C_rtc",
                  "S1A_IW_GRDH_1SDV_20210724T095512_20210724T095537_038918_049797_rtc",
                  "ESA_WorldCover_10m_2021_v200_N30E120_map.tif")]
    all_pairs.extend((name, JOBS[name][0], ARCHIVE, *pair, sources["land_cover"] + "_map.tif")
                     for name, pair in sources["pairs"].items())
    for name, sid, source_dir, before, overpass, worldcover in all_pairs:
        instant = pd.Timestamp(json.loads((source_dir / (overpass + ".json")).read_text("utf-8"))["properties"]["datetime"]) if source_dir == sar_data else pd.Timestamp(next(
            x["timestamp"] for x in sources["rasters"] if x["item"] == overpass))
        hour = instant.round("h")
        tc = TCTracks([tracks[sid].copy(deep=True)])
        tc.equal_timestep()
        tr = tc.data[0]
        times = pd.DatetimeIndex(tr.time.values, tz="UTC")
        with rasterio.open(source_dir / (overpass + "_vv.tif")) as grid:
            obs = {}
            for mark, scene in (("event", overpass), ("prior", before)):
                for band in ("vv", "vh"):
                    raw = aligned(source_dir / f"{scene}_{band}.tif", grid)
                    with np.errstate(divide="ignore", invalid="ignore"):
                        obs[mark, band] = median_filter(10*np.log10(np.where(raw > 0, raw, np.nan)), size=3)
            cover = aligned(source_dir / worldcover, grid)
            elevation = aligned(dem_path, grid, is_dem=True)
            valid = np.isin(cover, [10,20,30,40,60,90,95,100]) & np.isfinite(elevation)
            for band in obs.values():
                valid &= np.isfinite(band)
            scope.append(dict(area=name, sid=sid, before=before, overpass=overpass, utc=instant,
                              hours_rounding=(instant-hour).total_seconds()/3600, grid_pixels=grid.width*grid.height,
                              valid_open_land_pixels=valid.sum(), in_track_time=hour in times))
            if hour not in times or not valid.any():
                continue
            index = times.get_loc(hour)
            one_time = TCTracks([tr.isel(time=slice(index, index + 1))])
            forcing = kernel.compute_surge_for_tracks(one_time, cfg.SHANGHAI_CENTER_LAT, cfg.SHANGHAI_CENTER_LON,
                                                     *constants, label=name).iloc[0]
            if forcing.skip_reason:
                raise ValueError(f"{name}: {forcing.skip_reason}")
            twl = forcing.S_e_m + local_sla.get((hour.year, hour.month), 0.0)
            rr, cc = np.where(valid)
            xy = rasterio.transform.xy(grid.transform, rr, cc)
            x, y = Transformer.from_crs(grid.crs, 32651, always_xy=True).transform(*xy)
            points = shapely.points(x, y)
            sea_distance = shapely.distance(points, coast)
            river_distance = shapely.distance(points, corridor)
            obs = {key: band[valid] for key, band in obs.items()}
            profile_names = ("nodef", "coastal_crest_only", "full_defence")
            for profile in profile_names:
                defended = profile == "full_defence"
                decay, reach = (1500,5000) if defended else (900,2500)
                river = np.where(river_distance <= reach, 2*np.exp(-river_distance/decay), 0.0) if name.startswith("huangpu") else np.zeros(len(x))
                river[river < 0.10] = 0.0
                depth = kernel.compute_coastal_inundation_depth([twl], elevation[valid], sea_distance, cfg,
                                        river_template=river, defense_profile=kernel.s1_profile(profile))[0]
                wet = depth >= 0.10
                for threshold in (-14, -16, -18):
                    water = (obs["event","vv"] < threshold) & (obs["prior","vv"] >= threshold) & (
                        obs["event","vv"] - obs["prior","vv"] < -3) & (obs["event","vh"] - obs["prior","vh"] < -1)
                    hits, false_positives, misses = (int(x.sum()) for x in (water & wet, ~water & wet, water & ~wet))
                    denominator = hits + false_positives + misses
                    candidates.append(dict(area=name, profile=profile, utc=instant, water_level_proxy_m=twl,
                        vv_db=threshold, common_pixels=len(wet), radar_candidate_pixels=int(water.sum()),
                        model_wet_pixels=int(wet.sum()), hits=hits, false_positives=false_positives, misses=misses,
                        apparent_iou=hits/denominator if denominator else np.nan,
                        apparent_recall=hits/(hits+misses) if hits+misses else np.nan,
                        scope="Open-land water-change screening at overpass. Source attribution and peak flood extent are unresolved."))
    pd.DataFrame(scope).to_csv(output / "sar_overpass_coverage.csv", index=False)
    pd.DataFrame(candidates).to_csv(output / "sar_overpass_scores.csv", index=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acquire", action="store_true")
    parser.add_argument("--upstream", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.acquire:
        acquire()
        return
    if args.upstream is None or args.out is None:
        parser.error("Provide --upstream and --out for offline evaluation")
    args.out.mkdir(parents=True, exist_ok=True)
    evaluate(args.upstream, args.out)


if __name__ == "__main__":
    main()
