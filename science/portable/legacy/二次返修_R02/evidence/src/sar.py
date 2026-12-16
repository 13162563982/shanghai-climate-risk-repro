"""Repeat-orbit calibrated radar cutouts for Jinshan during In-fa; keep evidence support explicit."""
import io
import json
import math
import os
import time
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests
import rasterio
from rasterio.windows import from_bounds, Window
from rasterio.warp import transform_bounds, reproject, Resampling
from rasterio.transform import from_origin
from rasterio.features import rasterize
from scipy.ndimage import median_filter
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from common import RAW, OUT, STAGES, ROOT, table, write_json, digest

# Fixed before inspecting imagery. Half-width ~4 km, excludes distant tidal estuary.
BBOX = (121.31,30.72,121.39,30.78)
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1/search"
STORE = RAW/"sentinel1_cutouts"; STORE.mkdir(exist_ok=True)


class Ranges(io.RawIOBase):
    """Random access to a COG over HTTP Range; GDAL receives a seekable file."""
    def __init__(self,url,length):
        self.url=url
        self.length=length
        self.position=0
        self.cache={}
        self.http=requests.Session()
    def seekable(self):return True
    def readable(self):return True
    def tell(self):return self.position
    def seek(self,offset,whence=0):
        self.position={0:offset,1:self.position+offset,2:self.length+offset}[whence]
        return self.position
    def read(self,size=-1):
        if size<0:size=self.length-self.position
        size=min(size,self.length-self.position)
        if size<=0:return b""
        start=self.position;end=start+size;self.position=end
        chunks=[]
        chunk_size=1024*1024
        for block in range(start//chunk_size,(end-1)//chunk_size+1):
            if block not in self.cache:
                lo=block*chunk_size;hi=min(self.length-1,lo+chunk_size-1)
                rr=self.http.get(self.url,headers={"Range":f"bytes={lo}-{hi}"},timeout=45)
                rr.raise_for_status()
                if rr.status_code!=206 or len(rr.content)!=hi-lo+1:raise OSError(f"Invalid range {rr.status_code}")
                self.cache[block]=rr.content
            lo=block*chunk_size;chunks.append(self.cache[block][max(start-lo,0):min(end-lo,chunk_size)])
        return b"".join(chunks)


def search(collection,dates,point=None):
    params=dict(collections=collection,datetime=dates,limit=100,intersects=json.dumps(dict(type="Point",coordinates=point or [121.35,30.75])))
    r=requests.get(STAC,params=params,timeout=50);r.raise_for_status()
    rows=r.json()["features"]
    return rows


def positions(ds):
    left,bottom,right,top=transform_bounds("EPSG:4326",ds.crs,*BBOX)
    w=from_bounds(left,bottom,right,top,ds.transform)
    return Window(math.floor(w.col_off),math.floor(w.row_off),math.ceil(w.width)+2,math.ceil(w.height)+2)


def cut(job):
    f,k=job;dest=STORE/(f["id"]+"_"+k+".tif")
    prop=f["assets"][k];url=prop["href"]
    if not dest.exists():
        for attempt in range(4):
            token=requests.get("https://planetarycomputer.microsoft.com/api/sas/v1/sign",params={"href":url},timeout=30)
            if token.status_code!=429:break
            time.sleep(max(20,min(60,int(token.headers.get("Retry-After","30")))))
        token.raise_for_status()
        signed=token.json()["href"]
        # Use Python range-backed GDAL VSI plugin; ordinary rasterio file-object wrapping can materialize the whole blob.
        head=requests.get(signed,headers={"Range":"bytes=0-0"},stream=True,timeout=25);head.raise_for_status()
        length=int(head.headers["Content-Range"].split("/")[-1]);head.close()
        def open_blob(path,mode="rb"):
            if str(path).split("/")[-1]!=dest.name:raise FileNotFoundError(str(path))
            return Ranges(signed,length)
        with rasterio.open(dest.name,opener=open_blob) as ds:
            window=positions(ds);block=ds.read(1,window=window);transform=ds.window_transform(window)
            crs=ds.crs;nodata=ds.nodata
        tmp=dest.with_suffix(".partial.tif")
        with rasterio.open(tmp,"w",driver="GTiff",width=block.shape[1],height=block.shape[0],
                           count=1,dtype=block.dtype,crs=crs,transform=transform,nodata=nodata,compress="deflate") as output:
            output.write(block,1)
        os.replace(tmp,dest)
    return dict(item=f["id"],timestamp=f["properties"]["datetime"],asset=k,original_href=url,
                provider_file_checksum=prop.get("file:checksum"),path=dest.name,sha256=digest(dest),bbox_wgs84=BBOX)


def align(p,profile):
    with rasterio.open(p) as src:
        z=np.full((profile["height"],profile["width"]),np.nan,np.float32)
        reproject(source=rasterio.band(src,1),destination=z,src_transform=src.transform,src_crs=src.crs,
                  src_nodata=src.nodata,dst_transform=profile["transform"],dst_crs=profile["crs"],dst_nodata=np.nan,
                  resampling=Resampling.nearest)
        return z


def main():
    # The pilot rectangle intersects a fourth border slice; identify this explicitly.
    pilot=RAW/"sentinel1_stac"/"search.json"
    if pilot.is_file():
        catalogue=json.loads(pilot.read_text(encoding="utf8"))
        table("sentinel1_smoke_inventory.csv",[dict(id=f["id"],datetime=f["properties"]["datetime"],orbit=f["properties"]["sat:relative_orbit"],platform=f["properties"]["platform"],collection="sentinel-1-rtc",scope="initial rectangle; detailed experiment selects footprint containing point 121.35E,30.75N") for f in catalogue["features"]])
    radio=search("sentinel-1-rtc","2021-06-01T00:00:00Z/2021-07-29T00:00:00Z")
    land=search("esa-worldcover","2021-01-01T00:00:00Z/2022-01-01T00:00:00Z")
    if not land: raise RuntimeError("No ESA WorldCover tile")
    for f in radio+land:write_json(STORE/(f["id"]+".json"),f)
    # Record the three distinct event observations; require a previous scene from the same orbit AND platform within 24 days.
    matched=[];sources=[];jobs=[]
    for item in radio:
        dt=pd.Timestamp(item["properties"]["datetime"]);pr=item["properties"]
        if dt < pd.Timestamp("2021-07-24",tz="UTC"):continue
        pool=[f for f in radio if f["properties"]["sat:relative_orbit"]==pr["sat:relative_orbit"] and f["properties"]["platform"]==pr["platform"]
              and pd.Timedelta(days=2)<dt-pd.Timestamp(f["properties"]["datetime"])<=pd.Timedelta(days=25)]
        prior=max(pool,key=lambda f:f["properties"]["datetime"]) if pool else None
        matched.append(dict(item=item["id"],time=dt,orbit=pr["sat:relative_orbit"],reference=prior["id"] if prior else "",local_time=dt.tz_convert("Asia/Shanghai"),
                            hours_relative_to_model_regional_closest=(dt-pd.Timestamp("2021-07-26T03:00:00Z")).total_seconds()/3600,
                            hours_relative_to_observed_Jinshanzui_residual_peak=(dt-pd.Timestamp("2021-07-25T20:00:00+08:00")).total_seconds()/3600,
                            hours_relative_to_observed_Jinshanzui_total_high_water=(dt-pd.Timestamp("2021-07-26T00:55:00+08:00")).total_seconds()/3600,
                            timing_source="2021 China Marine Disaster Bulletin p.16; S1 T07/surge_validation_results.csv; station water peaks, site flood peak unknown"))
        if prior: jobs.extend([(item,k) for k in ("vv","vh")]+[(prior,k) for k in ("vv","vh")])
    table("sar_orbit_time_pairs.csv",matched)
    # Also retain the latest available in-event VV cutout even if the RTC collection lacks a matched baseline.
    events=sorted([f for f in radio if f["properties"]["datetime"].startswith(("2021-07-24","2021-07-25"))],key=lambda f:f["properties"]["datetime"])
    jobs += [(events[-1],"vv"),(land[0],"map")]
    jobs=list({(f["id"],k):(f,k) for f,k in jobs}.values())
    with ThreadPoolExecutor(max_workers=4) as pool: sources=list(pool.map(cut,jobs))
    write_json(OUT/"sar_cutout_sources.json",sources)
    pair=next(x for x in matched if x["reference"])
    measure=STORE/(pair["item"]+"_vv.tif")
    with rasterio.open(measure) as ds: profile=ds.profile.copy()
    z={}
    for label,item in [("event",pair["item"]),("before",pair["reference"])]:
        for k in ["vv","vh"]:
            a=align(STORE/(item+"_"+k+".tif"),profile)
            # RTC uses linear gamma naught. Retain original radiometry in the cutouts.
            valid=a[np.isfinite(a)]; assert np.median(valid)>0 and (valid>=0).mean()>.999,(k,np.quantile(valid,[.01,.5,.99]))
            with np.errstate(invalid="ignore",divide="ignore"): db=10*np.log10(np.where(a>0,a,np.nan))
            z[label+k]=median_filter(db,size=3)
    lc=align(STORE/(land[0]["id"]+"_map.tif"),profile)
    land_mask=np.isin(lc,[10,20,30,40,60,90,95,100])
    valid=land_mask
    for x in z.values():valid=valid & np.isfinite(x)
    # WorldCover classes 50, 80 excluded (built-up, permanent water); land-mask sensitivities and decision thresholds explicit.
    result=[]; central=None
    for cut_db in [-14,-16,-18]:
        cm=valid & (z["eventvv"]<cut_db) & (z["beforevv"]>=cut_db) & (z["eventvv"]-z["beforevv"]<-3) & (z["eventvh"]-z["beforevh"]<-1)
        result.append(dict(vv_db_threshold=cut_db,minimum_vv_decrease_db=3,minimum_vh_decrease_db=1,valid_pixels=int(valid.sum()),candidate_pixels=int(cm.sum()),candidate_km2=float(cm.sum()*abs(profile["transform"].a*profile["transform"].e)/1e6),fraction_of_interpretable=cm.sum()/max(valid.sum(),1)))
        if cut_db==-16: central=cm
    table("sar_screening_thresholds.csv",result)
    mask=np.where(valid,central,255).astype("uint8")
    out=OUT/"sar_open_land_water_change.tif"
    with rasterio.open(out,"w",**dict(profile,dtype="uint8",nodata=255)) as d:d.write(mask,1)
    # Event depth is a maximum across time for each building. Only center samples landing on valid observed pixels are compared.
    T6=STAGES/"S1-direct-R01/T06"; sid="2021197N17135"
    b=pd.read_parquet(STAGES/"S2-direct-R01/assets/assets.parquet",columns=["building_id","centroid_lon","centroid_lat"])
    b=b[b.centroid_lon.between(BBOX[0],BBOX[2]) & b.centroid_lat.between(BBOX[1],BBOX[3])].merge(pd.read_parquet(T6/"asset_index.parquet",columns=["building_id","building_index"]),validate="1:1")
    import pyproj
    tr=pyproj.Transformer.from_crs("EPSG:4326",profile["crs"],always_xy=True)
    xx,yy=tr.transform(b.centroid_lon,b.centroid_lat); rr,cc=rasterio.transform.rowcol(profile["transform"],xx,yy)
    b["sar_code"]=mask[np.asarray(rr),np.asarray(cc)]
    keys=pd.read_parquet(T6/"event_depth_index.parquet").query("catalog=='hist' and SLA_policy=='outside_zero' and event_key==@sid")
    spatial=[]
    for d in keys.itertuples(index=False):
        depth=pd.read_parquet(T6/"defense_profile_event_depths.parquet",filters=[("depth_id","==",int(d.depth_id))],columns=["building_index","depth_m"])
        cmp=b.merge(depth,how="left",validate="1:1");wet=cmp.depth_m.fillna(0)>0
        spatial.append(dict(profile=d.profile,buildings_bbox=len(cmp),valid_radar_center=int((cmp.sar_code!=255).sum()),builtup_water_or_unobserved=int((cmp.sar_code==255).sum()),model_wet_all=int(wet.sum()),
                            model_wet_within_valid=int((wet & (cmp.sar_code!=255)).sum()),water_change_center=int((cmp.sar_code==1).sum()),both=int((wet & (cmp.sar_code==1)).sum())))
    table("sar_model_support.csv",spatial)
    fig,axs=plt.subplots(1,3,figsize=(10,3.6))
    for ax,a,title in zip(axs,[z["beforevv"],z["eventvv"],np.where(valid,central.astype(float),np.nan)],["12 Jul 2021 VV (dB)","24 Jul 2021 VV (dB)","Open-land water-change screen"]):
        ax.imshow(a,cmap="gray" if "(dB)" in title else "Blues",vmin=-24 if "(dB)" in title else 0,vmax=1 if "(dB)" not in title else 0)
        ax.set_title(title,fontsize=10);ax.set_axis_off()
    fig.tight_layout();fig.savefig(OUT/"sar_jinshan_comparison.png",dpi=180);plt.close(fig)
    write_json(OUT/"sar_validation.json",dict(bbox=BBOX,comparison="same-platform same-orbit 10 m C-band radiometrically terrain corrected gamma0 before and during In-fa; 3x3 median of dB. ESA WorldCover 2021 masks built-up, open water and unmapped areas. Darkening may also reflect rainfall, agricultural management or tidal mud; candidate pixels are not confirmed surge or observed building damage.",timing="Primary paired radar image precedes the model closest approach. Peak time and observed flood depths unknown. No peak-event IoU estimable; comparison of model wet building centres and radar proxy reported over common support.",crop_sha256=digest(out),threshold_count=len(result)))
    print(result);print(spatial)

if __name__=="__main__": main()
