"""Rebuild C03, DEM, elevation and distance for all 585,033 buildings in isolated outputs."""
from contextlib import ExitStack
from pathlib import Path
import json,os,shutil,subprocess,sys
import numpy as np
import pandas as pd
import rasterio
from rasterio.merge import merge
from rasterio.warp import reproject,Resampling
from rasterio.transform import from_bounds
from replay_stage import ROOT,MODEL,MF,digest,module
from physical_sweep import save,utc


def main():
    started=utc()
    out=MODEL/"results/cold/exposure"
    code=out/"Climate";code.mkdir(exist_ok=True,parents=True)
    # The original C03 derives its raw data and output paths from the script location.
    # Redirect the single raw-data root in a private copy; leave other source bytes untouched.
    for name in ["03_exposure.py","climate_functions.py","district_price_data.py"]:
        shutil.copyfile(ROOT/"Climate"/name,code/name)
    src=(ROOT/"Climate/00_config.py").read_text(encoding="utf-8-sig")
    old='DATA_DIR = PROJECT_ROOT / "data"'
    assert src.count(old)==1
    (code/"00_config.py").write_text(src.replace(old,"DATA_DIR = Path("+repr(str(ROOT/"data"))+")"),encoding="utf8")
    subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(code/"03_exposure.py")],check=True)
    cfg=module("c03_isolated_config",code/"00_config.py")
    skel=pd.read_parquet(cfg.BUILDING_SKELETON_PARQUET)
    sys.path.insert(0,str(MF/"S1-direct-R01/candidate_code/Climate"))
    from climate_functions import compute_east_sea_coast_distance
    with ExitStack() as stack:
        readers=[stack.enter_context(rasterio.open(p)) for p in cfg.FABDEM_TILES_SHANGHAI]
        merged,transform=merge(readers,nodata=-9999);crs=readers[0].crs
    merged=merged.astype(np.float32)
    merged[merged<=cfg.FABDEM_NODATA_VALUE+1]=np.nan
    x0,y0,x1,y1=cfg.SHANGHAI_BBOX
    res=cfg.MODEL_RESOLUTION_DEG
    nx,ny=int((x1-x0)/res),int((y1-y0)/res)
    tf=from_bounds(x0,y0,x1,y1,nx,ny)
    data=np.full((1,ny,nx),np.nan,dtype=np.float32)
    reproject(source=merged,destination=data,src_transform=transform,src_crs=crs,dst_transform=tf,
              dst_crs=cfg.CRS_STANDARD,resampling=Resampling.bilinear,src_nodata=np.nan,dst_nodata=np.nan)
    data[data< -100]=np.nan
    with rasterio.open(cfg.DEM_SHANGHAI_TIF,"w",driver="GTiff",height=ny,width=nx,count=1,dtype=np.float32,
                       crs=cfg.CRS_STANDARD,transform=tf,nodata=-9999.) as f:f.write(np.nan_to_num(data,nan=0))
    lon=skel.centroid_lon.to_numpy();lat=skel.centroid_lat.to_numpy()
    with rasterio.open(cfg.DEM_SHANGHAI_TIF) as dem:
        elev=np.fromiter((v[0] for v in dem.sample(zip(lon,lat))),dtype=np.float32,count=len(skel))
    elev=np.where(np.isnan(elev)|(elev<=-100),0.,elev)
    dist=compute_east_sea_coast_distance(lon,lat,cfg)
    np.save(cfg.INTERMEDIATE_DIR/"building_elevation.npy",elev)
    np.save(cfg.INTERMEDIATE_DIR/"building_coast_distance_m.npy",dist.astype(np.float32))
    archived=ROOT/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    tested=[]
    for p in [cfg.BUILDING_SKELETON_PARQUET,cfg.DEM_SHANGHAI_TIF,cfg.INTERMEDIATE_DIR/"building_elevation.npy",cfg.INTERMEDIATE_DIR/"building_coast_distance_m.npy"]:
        ref=archived/p.name
        if p.suffix==".parquet":
            pd.testing.assert_frame_equal(pd.read_parquet(ref),skel,check_exact=True)
        elif p.suffix==".tif":
            with rasterio.open(p) as a,rasterio.open(ref) as b:
                assert a.transform==b.transform and a.crs==b.crs
                np.testing.assert_array_equal(a.read(1),b.read(1))
        else:np.testing.assert_array_equal(np.load(p),np.load(ref))
        tested.append(dict(file=p.name,sha256=digest(p),reference=digest(ref),values_equal=True))
    save(out/"r02_receipt.json",dict(start=started,end=utc(),buildings=len(skel),files=tested,
         input_hashes={p.relative_to(ROOT).as_posix():digest(p) for p in [*cfg.FABDEM_TILES_SHANGHAI,cfg.COASTLINE_BOUNDARY_SHP,cfg.ADMIN_BOUNDARY_SHP]}))


if __name__=="__main__":
    main()
