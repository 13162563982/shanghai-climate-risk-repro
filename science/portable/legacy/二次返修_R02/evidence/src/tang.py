"""Trial all seven Tang et al. (1990–2015) files on an explicit Shanghai support."""
from concurrent.futures import ThreadPoolExecutor
import json
import re
import zipfile
import geopandas as gpd
import h5py
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
from rasterio.io import MemoryFile
from rasterio.features import geometry_mask
from common import ROOT, STAGES, RAW, OUT, table, fetch, write_json


def main():
    metadata=RAW/"Tang_zenodo_metadata.json"
    fetch("https://zenodo.org/api/records/7953290",metadata)
    j=json.loads(metadata.read_text(encoding="utf8"))
    def acquire(rec):
        return fetch(rec["links"]["self"],RAW/("Tang_"+rec["key"]),rec["checksum"].split(":")[-1])
    with ThreadPoolExecutor(max_workers=4) as pool: meta=list(pool.map(acquire,j["files"]))
    write_json(OUT/"tang_sources.json",meta)
    prov=pd.read_excel(RAW/"Tang_Aggregated_Province_Scale.xlsx",dtype={"cnid":str})
    events=pd.read_excel(RAW/"Tang_Aggregated_TC_event_Scale.xlsx",dtype={"cnid":str})
    prov.cnid=prov.cnid.str.zfill(4);events.cnid=events.cnid.str.zfill(4)
    sh=prov[prov.Province=="Shanghai"].copy()
    sets=sh.merge(events,on=["cnid","year"],suffixes=("_shanghai","_all_affected"),validate="1:1")
    sets["share_of_event_DEL_reported"]=sets.DEL_shanghai/sets.DEL_all_affected
    xwalk=pd.read_csv(STAGES/"S3-direct-R01/catalog/tang_event_catalog_crosswalk.csv",dtype={"cnid":str}).query("provider=='usa'")[["cnid","event_key","storm","in_sealed_hist"]];xwalk.cnid=xwalk.cnid.str.zfill(4)
    sets=sets.merge(xwalk,on="cnid",validate="1:1")
    boundary=next((ROOT/"data/我国乡镇（街道）行政区划数据/_官方_天地图GS2024-0650").glob("*.shp"))
    polygons=gpd.read_file(boundary).to_crs(4326).geometry
    reference=None
    grid_stat=[]; city_by_key={}
    def cells(a):return a[reference[0] & np.isfinite(a)]
    # Wind and precipitation have unflagged zeros. Asset, income and building-type grids can contain tagged NoData.
    for zf in sorted(RAW.glob("Tang_Gridded_*.zip")):
        which=int(zf.name.split("_")[2])
        with zipfile.ZipFile(zf) as z:
            for n in sorted(k for k in z.namelist() if k.lower().endswith(".tif")):
                with MemoryFile(z.read(n)) as mf, mf.open() as ds:
                    a=ds.read(1,masked=True).astype("float64").filled(np.nan)
                    if reference is None:
                        mask=geometry_mask(polygons,transform=ds.transform,out_shape=a.shape,invert=True,all_touched=False)
                        reference=(mask,ds.transform,a.shape)
                    assert a.shape==reference[2] and np.allclose(tuple(ds.transform),tuple(reference[1]),atol=1e-10,rtol=0)
                    v=cells(a)
                    if v.min()<0 or (which==5 and v.max()>1):
                        raise ValueError(f"Invalid contributing values in {n}: {v.min()}, {v.max()}")
                    stat=dict(archive=zf.name,member=n,category=which,cell_count=len(v),unobserved_grid_centres=int(reference[0].sum()-len(v)),positive_cells=int((v>0).sum()),
                              maximum=float(v.max()),mean_including_zero=float(v.mean()),sum_including_zero=float(v.sum(dtype=np.float64)))
                    grid_stat.append(stat)
                    key=re.search(r"(\d{4})",n).group(1)
                    city_by_key[(which,key)]=stat
    gs=table("tang_shanghai_grid_trials.csv",grid_stat)
    for k,var in [(1,"wind_ms"),(2,"precip_mm")]:
        sets["grid_max_"+var]=[city_by_key[(k,key)]["maximum"] for key in sets.cnid]
        sets["grid_positive_cells_"+var]=[city_by_key[(k,key)]["positive_cells"] for key in sets.cnid]
    for k,var in [(3,"asset_native_raster_units"),(4,"GDP_per_capita_provider_grid_units")]:
        sets["grid_shanghai_"+var]=[city_by_key[(k,str(int(y)))]["sum_including_zero" if k==3 else "mean_including_zero"] for y in sets.year]
    sets["grid_2010_nonsteel_concrete_share"]=city_by_key[(5,"2010")]["mean_including_zero"]
    p=ROOT/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/haz_TC_hist.hdf5"
    with h5py.File(p) as h:
        xy=h["centroids/block0_values"][:]; keys=[s.decode() for s in h["event_name"]]
        m=h["intensity"]; matrix=csr_matrix((m["data"][:],m["indices"][:],m["indptr"][:]),shape=(len(keys),len(xy)))
    points=gpd.GeoSeries(gpd.points_from_xy(xy[:,0],xy[:,1]),crs=4326)
    domain=points.within(polygons.union_all()).to_numpy()
    sets["h10_historical_shanghai_max_ms_thresholded"]=[float(matrix[keys.index(k),domain].max()) if k in keys else np.nan for k in sets.event_key]
    table("tang_shanghai_event_comparison.csv",sets)
    bins=gs.groupby("category").size().to_dict()
    write_json(OUT/"tang_validation.json",dict(doi="10.5281/zenodo.7953290",licence=j["metadata"]["license"]["id"],publisher_checksums_verified=len(meta),event_records=len(events),province_records=len(prov),shanghai_records=len(sh),grid_band_counts={str(k):int(v) for k,v in bins.items()},shanghai_grid_centres=int(reference[0].sum()),grid_step=0.1,
        support="All TIFFs read and clipped by WGS84 grid-cell-centre inclusion in the public frozen Shanghai district polygons. Numeric NoData masked; zeros preserved. National event table checked against distinct Shanghai records. Wind/precipitation are gridded products; they are not station measurements. Metadata label aggregated K and I as CNY, but the asset raster has no unit tag and native sums are not comparable with K: no currency conversion assumed. All-assets capital and per-capita income are distinct denominators. Residential nonsteel-concrete fraction is a 2010 product and not an individual-building construction class. Province DEL price year and reporting chain unresolved; do not use these amounts for wind/surge building-cost fitting."))
    print(sets[["cnid","storm","W_shanghai","grid_max_wind_ms","h10_historical_shanghai_max_ms_thresholded"]].to_string(index=False))

if __name__=="__main__":main()
