"""Repeat the matched 90-m Pudong stress test with the actual R03 coast at each grid centre."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform

ROOT=Path(__file__).resolve().parents[2]
SOURCE=ROOT/"planner-executor-documentations/manifests/S1-direct-R01"
sys.path.insert(0,str(SOURCE/"candidate_code/Climate"))
import climate_functions as cf

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shoreline",type=Path,required=True);ap.add_argument("--out",type=Path,required=True)
    args=ap.parse_args()
    spec=importlib.util.spec_from_file_location("r03_grid_config",SOURCE/"candidate_code/Climate/00_config.py")
    cfg=importlib.util.module_from_spec(spec);spec.loader.exec_module(cfg)
    d=pd.read_parquet(SOURCE/"T07/v6_structure_matched_cells.parquet")
    project=Transformer.from_crs(4326,32651,always_xy=True)
    segments=[transform(project.transform,shape(f["geometry"])) for f in json.loads(args.shoreline.read_text(encoding="utf8"))["features"]]
    tree=shapely.STRtree(segments);pts=shapely.points(*project.transform(d.lon_deg,d.lat_deg))
    dist=shapely.distance(pts,tree.geometries.take(tree.nearest(pts)))
    dist_r=d.distance_river_m.to_numpy()
    t=cfg.HYBRID_HUANGPU_BANKFULL_DEPTH_M*np.exp(-dist_r/cfg.HYBRID_HUANGPU_NODEF_DECAY_DISTANCE_M)
    t[(dist_r>cfg.HYBRID_HUANGPU_NODEF_MAX_REACH_M)|(t<cfg.HYBRID_HUANGPU_MIN_RIVER_DEPTH_M)]=0.
    def wet(dist):return cf.compute_coastal_inundation_depth([4.5],d.elevation_input_m.to_numpy(),dist,cfg,
                                     river_template=t,defense_profile=cf.s1_profile("nodef"))[0]
    old=wet(d.distance_coast_m.to_numpy())
    # Propagation is monotone in instantaneous water level; the archived triangular
    # pulse reaches 4.5 m. Its archived full time sequence must give the same maximum.
    np.testing.assert_allclose(old,d.max_depth_s1_nodef_m,rtol=1e-12,atol=1e-10)
    new=wet(dist);other=d.max_depth_v6_nodef_m
    rows=[]
    for threshold in [.10,.30,.50]:
        a,b=new>=threshold,other>=threshold
        rows.append(dict(threshold_m=threshold,n_cells=len(d),r03_wet_cells=int(a.sum()),old_wet_cells=int((old>=threshold).sum()),
                 v6_wet_cells=int(b.sum()),both_wet=int((a&b).sum()),either_wet=int((a|b).sum()),peak_stage_m=4.5,
                 comparison="model structural contrast; same cells and imposed peak; no observed inundation"))
    pd.DataFrame(rows).to_csv(args.out/"pudong_4p5m_structure.csv",index=False)
    print(pd.DataFrame(rows).to_string(index=False))

if __name__=="__main__":main()
