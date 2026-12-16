"""Verified private reproduction entry for the upstream field and portfolio supports."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
OLD=ROOT/"二次返修_R02/model"
STAGES=ROOT/"planner-executor-documentations/manifests"
def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("step",choices=["exposure","geometry","historic-fields","evidence"])
    parser.add_argument("--work",type=Path,required=True)
    args=parser.parse_args()
    work=args.work.resolve()
    work.mkdir(exist_ok=True,parents=True)
    sys.path.insert(0,str(OLD))
    if args.step=="exposure":
        # Rebuild the fixed geometry/valuation inventory and DEM from author-held inputs.
        # D20 is unnecessary here: its original distance is tested only by the private legacy regression.
        import shutil
        import numpy as np
        import pandas as pd
        import rasterio
        from rasterio.merge import merge
        from rasterio.warp import reproject,Resampling
        from rasterio.transform import from_bounds
        from contextlib import ExitStack
        from replay_stage import module,digest
        directory=work/"exposure/Climate";directory.mkdir(parents=True,exist_ok=True)
        for name in ["03_exposure.py","climate_functions.py","district_price_data.py"]:
            shutil.copyfile(ROOT/"Climate"/name,directory/name)
        cfgfile=ROOT/"Climate/00_config.py"
        source=cfgfile.read_text(encoding="utf-8-sig")
        target='DATA_DIR = PROJECT_ROOT / "data"'
        assert source.count(target)==1
        (directory/"00_config.py").write_text(source.replace(target,"DATA_DIR = Path("+repr(str(ROOT/"data"))+")"),encoding="utf8")
        subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(directory/"03_exposure.py")],check=True)
        cfg=module("r03_exposure_input",directory/"00_config.py")
        with ExitStack() as stack:
            readers=[stack.enter_context(rasterio.open(p)) for p in cfg.FABDEM_TILES_SHANGHAI]
            z,tf=merge(readers,nodata=-9999);crs=readers[0].crs
        z=z.astype(np.float32);z[z<=cfg.FABDEM_NODATA_VALUE+1]=np.nan
        x0,y0,x1,y1=cfg.SHANGHAI_BBOX;res=cfg.MODEL_RESOLUTION_DEG
        nx,ny=int((x1-x0)/res),int((y1-y0)/res)
        target_tf=from_bounds(x0,y0,x1,y1,nx,ny);dem=np.full((1,ny,nx),np.nan,np.float32)
        reproject(source=z,destination=dem,src_transform=tf,src_crs=crs,dst_transform=target_tf,dst_crs=cfg.CRS_STANDARD,
                  resampling=Resampling.bilinear,src_nodata=np.nan,dst_nodata=np.nan)
        dem[dem< -100]=np.nan
        with rasterio.open(cfg.DEM_SHANGHAI_TIF,"w",driver="GTiff",height=ny,width=nx,count=1,dtype=np.float32,
                           crs=cfg.CRS_STANDARD,transform=target_tf,nodata=-9999.) as dst:dst.write(np.nan_to_num(dem,nan=0))
        skel=pd.read_parquet(cfg.BUILDING_SKELETON_PARQUET)
        with rasterio.open(cfg.DEM_SHANGHAI_TIF) as ds:
            elev=np.fromiter((v[0] for v in ds.sample(zip(skel.centroid_lon,skel.centroid_lat))),dtype=np.float32,count=len(skel))
        np.save(cfg.INTERMEDIATE_DIR/"building_elevation.npy",np.where(np.isnan(elev)|(elev<=-100),0.,elev))
        archive=ROOT/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
        pd.testing.assert_frame_equal(pd.read_parquet(archive/"building_skeleton.parquet"),skel,check_exact=True)
        np.testing.assert_array_equal(np.load(archive/"building_elevation.npy"),np.load(cfg.INTERMEDIATE_DIR/"building_elevation.npy"))
        coast_path=ROOT/"终审_R03/coast/build.py"
        spec=importlib.util.spec_from_file_location("r03_shoreline",coast_path);coast=importlib.util.module_from_spec(spec);spec.loader.exec_module(coast)
        coast.build(coast.RAW,cfg.DEM_SHANGHAI_TIF,cfg.BUILDING_SKELETON_PARQUET,work/"coast",None)
    elif args.step=="geometry":
        target=STAGES/"S1-direct-R01/T05/build_templates.py"
        subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(target),"--out",str(work/"templates")],check=True)
    elif args.step=="historic-fields":
        # Reconstruct CRI raw inputs from monthly gridded sources, retaining the independent evidence.
        s=STAGES/"S5-direct-R01/cri"
        sys.path.insert(0,str(s))
        os.environ["S5_OUT"]=str(work/"s5-rebuilt")
        import inputs
        inputs.DEST.mkdir(exist_ok=True,parents=True)
        from history import history
        frame,annual,events=inputs.prepare_inputs()
        frame.to_csv(work/"s5-rebuilt/cri_base_inputs.csv")
        # Compare upstream components independently of the revised event losses.
        import pandas as pd
        import numpy as np
        baseline=pd.read_csv(s/"monthly_components.csv")
        for key in ("sla_m","wind_mps","precip_mm","tmax_C","E","V"):
            np.testing.assert_allclose(frame[key].to_numpy(),baseline[key].to_numpy(),rtol=2e-12,atol=1e-12)
    else:
        folder=ROOT/"二次返修_R02/evidence/src"
        for name in ["catalogue","cma_wind","wind","tang","sar","tide_process"]:
            subprocess.run([sys.executable,"-B",str(ROOT/"env/bootstrap.py"),str(folder/(name+".py"))],check=True)
if __name__=="__main__":run()

