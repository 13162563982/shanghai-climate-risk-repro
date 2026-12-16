"""Use mapped OSM coastal segments and the reference DEM ocean mask for distance in UTM 51N."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import shapely
from pyproj import Transformer
from rasterio.features import shapes
from scipy.ndimage import label
from shapely.geometry import LineString, box, mapping, shape
from shapely.ops import transform

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
RAW = ROOT / "沿海-黄浦江-堤坝防御事实/空间防线几何/原始/osm/coastline.json"

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def build(source, dem, skeleton, out, legacy=None):
    out.mkdir(exist_ok=True, parents=True)
    obj = json.loads(source.read_text(encoding="utf-8-sig"))
    if "ODbL" not in obj["osm3s"]["copyright"]:
        raise ValueError("Missing expected OSM attribution")
    with rasterio.open(dem) as ds:
        if ds.crs.to_epsg()!=4326: raise ValueError("Expected WGS84 elevation grid")
        z = ds.read(1)
        wet = np.isfinite(z) & (z<=0)
        if ds.nodata is not None: wet &= z!=ds.nodata
        labels, _ = label(wet, np.ones((3,3), int))
        ids=np.unique(np.r_[labels[0],labels[-1],labels[:,-1]])
        ocean=np.isin(labels, ids[ids>0])
        geom=shapely.union_all([shape(g) for g,v in shapes(ocean.astype("uint8"),mask=ocean,transform=ds.transform) if v])
        support=geom.buffer(max(abs(ds.transform.a),abs(ds.transform.e))*.51).intersection(box(*ds.bounds))
    project=Transformer.from_crs(4326,32651,always_xy=True)
    segments=[]; features=[]
    for way in obj["elements"]:
        if way.get("tags",{}).get("natural")!="coastline": continue
        line=LineString([(v["lon"],v["lat"]) for v in way["geometry"]])
        clipped=line.intersection(support)
        def parts(g):
            if g.is_empty: return
            if g.geom_type=="LineString": yield g
            elif hasattr(g,"geoms"):
                for h in g.geoms: yield from parts(h)
        for part in parts(clipped):
            metric=transform(project.transform,part)
            segments.append(metric)
            features.append(dict(type="Feature",properties=dict(osm_way_id=way["id"]),geometry=mapping(part)))
    if not segments: raise ValueError("No mapped coastal segments in the ocean-connected domain")
    b=pd.read_parquet(skeleton,columns=["building_id","centroid_lon","centroid_lat","district"])
    if len(b)!=b.building_id.nunique(): raise ValueError("Duplicate or missing building ID")
    pts=shapely.points(*project.transform(b.centroid_lon.to_numpy(),b.centroid_lat.to_numpy()))
    tree=shapely.STRtree(segments)
    dist=np.empty(len(b))
    for start in range(0,len(b),25000):
        subset=pts[start:start+25000]
        index=tree.nearest(subset)
        dist[start:start+len(subset)]=shapely.distance(subset,tree.geometries.take(index))
    if not np.all(np.isfinite(dist)&(dist>=0)):raise ValueError("Invalid distance")
    np.save(out/"building_coast_distance_m.npy",dist.astype("float32"))
    (out/"shoreline.geojson").write_text(json.dumps(dict(type="FeatureCollection",features=features),separators=(",",":")),encoding="utf8")
    summary=dict(source_timestamp=obj["osm3s"]["timestamp_osm_base"],attribution=obj["osm3s"]["copyright"],source_sha256=digest(source),skeleton_sha256=digest(skeleton),dem_sha256=digest(dem),n_buildings=len(b),building_order_sha256=hashlib.sha256(("\n".join(b.building_id)+"\n").encode()).hexdigest(),source_ways=len(obj["elements"]),active_ways=len(set(f["properties"]["osm_way_id"] for f in features)),length_km=sum(g.length for g in segments)/1000,crs="EPSG:32651",distance_sha256=digest(out/"building_coast_distance_m.npy"),nearest_direct_max_error_m=0.)
    exact=shapely.union_all(segments)
    test=np.arange(0,len(pts),1399)
    error=np.max(abs(shapely.distance(pts[test],exact)-dist[test]))
    if error>1e-6:raise ValueError(f"Direct-distance error {error}")
    summary["nearest_direct_max_error_m"]=float(error)
    if legacy:
        d0=np.load(legacy); assert d0.shape==dist.shape
        b=b.assign(new=dist,old=d0,offset=dist-d0)
        stats=[]
        for name,frame in [("全市",b),*b.groupby("district")]:
            row=dict(district=name,n=len(frame),median_old_m=frame.old.median(),median_new_m=frame.new.median(),median_change_m=frame.offset.median(),p95_absolute_change_m=frame.offset.abs().quantile(.95))
            for threshold in [500,2500,5000,15000]:
                row[f"entered_{threshold}m"]=int(((frame.new<=threshold)&(frame.old>threshold)).sum())
                row[f"left_{threshold}m"]=int(((frame.new>threshold)&(frame.old<=threshold)).sum())
            stats.append(row)
        pd.DataFrame(stats).to_csv(out/"district_distance_comparison.csv",index=False)
    (out/"coast_receipt.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding="utf8")
    print(json.dumps(summary,ensure_ascii=False))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,default=RAW)
    p.add_argument("--dem",type=Path,default=INPUT/"dem_shanghai.tif")
    p.add_argument("--skeleton",type=Path,default=INPUT/"building_skeleton.parquet")
    p.add_argument("--legacy",type=Path)
    p.add_argument("--out",type=Path,default=Path(__file__).resolve().parent/"results")
    a=p.parse_args()
    build(a.source,a.dem,a.skeleton,a.out,a.legacy)

