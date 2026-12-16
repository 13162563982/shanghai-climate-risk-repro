"""Compare H10 winds at the two airport coordinates to quality-coded ISD observations."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import pickle
import numpy as np
import pandas as pd
import h5py
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from climada.hazard import TCTracks, Centroids
from climada.hazard.trop_cyclone import TropCyclone
from common import ROOT, RAW, STAGES, OUT, table, write_json, fetch, digest

STATIONS = {"Hongqiao":"583670", "Pudong":"583211"}
NAMES = {"WINNIE":1997,"MATSA":2005,"KHANUN":2005,"MORAKOT":2009,"HAIKUI":2012,"CHAN-HOM":2015,"YAGI":2018,"LEKIMA":2019,"IN-FA":2021,"MUIFA":2022,"BEBINCA":2024}
FROZEN = ROOT / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"


def parse(inputs):
    airport, yr = inputs
    key = STATIONS[airport]
    url = f"https://www.ncei.noaa.gov/pub/data/noaa/{yr}/{key}-99999-{yr}.gz"
    file = RAW / f"{airport}_{yr}_NOAA.gz"
    try:
        metadata = fetch(url,file)
    except RuntimeError as e:
        return [],dict(url=url,status="unavailable",reason=str(e),airport=airport,year=yr)
    rows = []
    for line in gzip.decompress(file.read_bytes()).decode("ascii",errors="replace").splitlines():
        if len(line)<65: continue
        speed=int(line[65:69]); q=line[69:70]
        if speed==9999 or q not in ("0","1","4","5","9","A","C","I","M","P","R","U"): continue
        rows.append(dict(airport=airport,utc=line[15:27],lat=int(line[28:34])/1000,lon=int(line[34:41])/1000,
                         report=line[41:46].strip(),wind_type=line[63:64],quality=q,wind_ms=speed/10))
    return rows,dict(metadata,airport=airport,year=yr,count=len(rows))


def main():
    # NOAA ISD fixed width byte positions (zero based); manual archive accompanies the parser.
    docs=fetch("https://www.ncei.noaa.gov/data/global-hourly/doc/isd-format-document.pdf",RAW/"NOAA_ISD_format_document.pdf")
    jobs=[(s,y) for s in STATIONS for y in sorted(set(NAMES.values()))]
    with ThreadPoolExecutor(max_workers=7) as pool: downloads=list(pool.map(parse,jobs))
    write_json(OUT/"wind_sources.json",[docs]+[d for _,d in downloads])
    obs=pd.DataFrame([r for records,_ in downloads for r in records])
    obs["utc"]=pd.to_datetime(obs.utc,format="%Y%m%d%H%M",utc=True)
    trpath=FROZEN/"tc_tracks_shanghai.pkl"
    with trpath.open("rb") as f: all_tracks=pickle.load(f)
    his=pd.read_csv(STAGES/"S3-direct-R01/catalog/catalog_events.csv")
    archive=his[(his.catalog=="hist") & his.apply(lambda r:NAMES.get(r.storm_name)==r.nearest_local_year,axis=1)].copy()
    peaks=[];pairs=[];wins=[];series=[]
    wind_file=FROZEN/"haz_TC_hist.hdf5"
    with h5py.File(wind_file) as fh:
        names=[i.decode() for i in fh["event_name"]];xy=fh["centroids/block0_values"][:]
        assert [k.decode() for k in fh["centroids/block0_items"][:]]==["geometry.x","geometry.y"]
        from scipy.sparse import csr_matrix
        h=fh["intensity"]
        hmatrix=csr_matrix((h["data"][:],h["indices"][:],h["indptr"][:]),shape=(len(names),len(xy)))
    for row in archive.itertuples(index=False):
        instant=pd.Timestamp(row.nearest_utc)
        near=obs[(obs.utc>=instant-pd.Timedelta(hours=36)) & (obs.utc<=instant+pd.Timedelta(hours=36)) & obs.report.isin(["FM-15","FM-16"])]
        if near.empty: continue
        pos=near.groupby("airport")[["lat","lon"]].median()
        # Signal fixed in time for each comparison: the nearest grid centroid and the exact airport.
        idx=[int(np.argmin(np.hypot((xy[:,0]-v.lon)*np.cos(np.deg2rad(v.lat)),xy[:,1]-v.lat))) for v in pos.itertuples()]
        points=Centroids(lat=np.r_[pos.lat,np.asarray(xy)[idx,1]],lon=np.r_[pos.lon,np.asarray(xy)[idx,0]])
        tr=next(t for t in all_tracks.data if t.attrs["sid"]==row.event_key)
        only=TCTracks([tr])
        haz=TropCyclone.from_tracks(only,centroids=points,model="H10",store_windfields=True,intensity_thres=.0001)
        times=pd.DatetimeIndex(tr.time.values,tz="UTC")
        ws=np.linalg.norm(haz.windfields[0].toarray().reshape(len(times),len(idx)*2,2),axis=2)
        for j, key in enumerate(pos.index):
            window=near[near.airport==key].copy()
            window.insert(0,"sid",row.event_key)
            wins.extend(window.to_dict("records"))
            # QC 1 and 5 = passed all checks; 0/4 = only gross-limits checks, available in source window.
            good=window[window.quality.isin(["1","5"])].sort_values("utc").drop_duplicates("utc")
            for t,v in zip(times,ws[:,j]):
                if abs(t-instant)>pd.Timedelta(hours=36):continue
                series.append(dict(sid=row.event_key,storm=row.storm_name,airport=key,utc=t,model_1min_10m_ms=v))
                if good.empty:continue
                k=(good.utc-t).abs().idxmin(); delta=abs((good.loc[k,"utc"]-t).total_seconds()/60)
                if delta>10:continue
                g=float(good.loc[k,"wind_ms"])
                pairs.append(dict(sid=row.event_key,storm=row.storm_name,airport=key,model_utc=t,obs_utc=good.loc[k,"utc"],
                                  time_offset_min=delta,model_1min_10m_ms=v,observed_report_wind_ms=g,difference_ms=v-g))
            wmask=(times>=instant-pd.Timedelta(hours=36)) & (times<=instant+pd.Timedelta(hours=36))
            max3=float(ws[wmask,j].max()) if wmask.any() else np.nan
            archived=float(hmatrix[names.index(row.event_key),idx[j]])
            fullgrid=float(ws[:,j+len(idx)].max())
            # Archived values below the published 17.5 m/s default are encoded as 0.
            if abs(archived-(fullgrid if fullgrid>=17.5 else 0))>0.01:
                raise ValueError((row.event_key,key,archived,fullgrid))
            peaks.append(dict(sid=row.event_key,storm=row.storm_name,airport=key,nearest_utc=instant,site_lat=pos.loc[key,"lat"],
                              site_lon=pos.loc[key,"lon"],n_reports_full_qc=len(good),model_native_times_in_window=int(wmask.sum()),
                              station_wind_max_ms=good.wind_ms.max(),model_peak_station_ms=max3,
                              model_minus_report_max_ms=max3-good.wind_ms.max(),
                              archived_grid_peak_ms=archived,replayed_grid_peak_before_threshold_ms=fullgrid,
                              archived_grid_lon=xy[idx[j],0],archived_grid_lat=xy[idx[j],1],time_window_hours=72))
    df=table("airport_event_peaks.csv",peaks);paired=table("airport_wind_same_time.csv",pairs)
    table("airport_model_timeseries.csv",series);table("airport_raw_event_windows.csv",wins)
    summary=[]
    for key,x in paired.groupby("airport"):
        summary.append(dict(airport=key,n=len(x),events=x.sid.nunique(),mean_difference_ms=x.difference_ms.mean(),
                            mae_ms=x.difference_ms.abs().mean(),rmse_ms=np.sqrt(x.difference_ms.pow(2).mean())))
    table("airport_comparand_diagnostics.csv",summary)
    fig,ax=plt.subplots(figsize=(6.3,4.8))
    for key,x in df.groupby("airport"):
        ax.scatter(x.station_wind_max_ms,x.model_peak_station_ms,label=key)
    ax.plot([0,36],[0,36],"--",color="0.5");ax.set(xlabel="Reported airport wind maximum (m/s)",ylabel="H10 1-minute wind maximum (m/s)",title="Matched 72-hour windows");ax.legend()
    fig.tight_layout();fig.savefig(OUT/"airport_event_winds.png",dpi=180);plt.close(fig)
    write_json(OUT/"wind_validation.json",dict(sources=[dict(path=p.relative_to(ROOT).as_posix(),sha256=digest(p)) for p in (trpath,wind_file)],window="±36 hours around frozen Shanghai nearest approach",time_pair="native track winds at exact station coordinates; FM-15/16 observations within 10 minutes",quality=["1","5"],model="H10 one-minute sustained 10 m; pre-threshold 0.0001 m/s rerun. Original grid peaks checked to 0.01 m/s after 17.5 m/s censoring.",comparison="Reported airport sustained wind; observation-specific averaging duration and anemometer height not supplied by mandatory ISD fields. No universal conversion assumed. Event peaks may occur at different times; same-time diagnostic separately supplied.",unavailable_events=sorted(set(NAMES)-set(df.storm)),n_sites_events=len(df),matched_rows=len(paired)))
    print(df[["storm","airport","n_reports_full_qc","station_wind_max_ms","model_peak_station_ms"]].to_string(index=False))

if __name__=="__main__": main()
