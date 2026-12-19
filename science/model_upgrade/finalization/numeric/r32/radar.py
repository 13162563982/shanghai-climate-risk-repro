"""Paired storm histories and stage sensitivity. Requires author-side inputs."""
import os,sys,zlib,hashlib,json,gzip,csv
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_losses import Replay,cache_input,replay_constants,_sites,_stage_arrays,CONSTITUENTS,ZERO_KAPPA,PROFILES
from physical import DISTRICT_NAMES
assert os.environ['R05_NETWORK']=='disabled'
W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream';O=J/'hydro'
import importlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd


ROOT = R
ARCHIVE = ROOT / "证据/逐项终审/风和水位"
LEGACY = ROOT / "portable/legacy"
JOBS = {
    "huangpu_muifa": ("2022247N26147", "2022-09-05", "2022-09-17"),
    "huangpu_bebinca": ("2024253N11148", "2024-09-06", "2024-09-18"),
}
HUANGPU = (121.45, 31.18, 121.53, 31.26)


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
            import upgrade_inundation as ui
            from upgrade_losses import mean_depth
            from shapely.geometry import shape
            from shapely.ops import transform
            _,_,_,project,gt,z,ocean=ui.input_grid(upstream,150)
            terr=np.where(ocean,np.nan,z).astype(float)
            sy,sx=map(np.array,rasterio.transform.rowcol(gt,x,y))
            good=np.isfinite(terr[sy,sx])
            assert len(sy)==239732
            river=[transform(project,shape(f['geometry'])) for f in json.loads(ui.RIVER.read_text('utf8'))['features'] if f['properties'].get('geometry_id')=='osm_way_47088277']
            coast=ui.read_geometry(inputs/'coast/shoreline.geojson',project)
            parts=[]
            for name,geo,reach in [('coast',coast,45000.),('river',river,5000.)]:
                seed=ui.source_cells(geo,terr,ocean,gt,ui.SITES,project,name)
                p,d,k=ui.flood_path(terr,seed,150.,np.inf,-np.inf)
                use=(d[sy,sx]<=reach)&good
                parts.append((p[sy,sx],d[sy,sx],np.where(use,k[sy,sx],-1)))
            obs={key:band[valid] for key,band in obs.items()}
            print(twl,good.sum(),flush=True)
            assert abs(twl-.50958061995)<1e-7
            for profile in 'ABC':
                dep=[mean_depth(np.full(9,twl),terr[sy,sx],*part,i,barrier) for i,(part,barrier) in enumerate(zip(parts,[-np.inf if profile=='A' else 6.,2.86 if profile=='C' else -np.inf]))]
                wet=np.maximum(*dep)>=.10
                for threshold in (-14, -16, -18):
                    water = (obs["event","vv"] < threshold) & (obs["prior","vv"] >= threshold) & (
                        obs["event","vv"] - obs["prior","vv"] < -3) & (obs["event","vh"] - obs["prior","vh"] < -1)
                    candidates.append([profile,threshold,twl,len(good),good.sum(),water.sum(),(water&good).sum(),wet.sum(),(wet&water).sum(),len(set(zip(sy[good],sx[good])))])
    pd.DataFrame(candidates,columns='profile db stage valid common all_candidates common_candidates wet hits terrain_cells'.split()).to_csv(output/'sar.csv',index=False,lineterminator='\n')
evaluate(U,O)
