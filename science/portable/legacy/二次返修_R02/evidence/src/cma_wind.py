"""Recompute the CMA historical H10 wind catalogue and S2 direct reconstruction costs."""
from pathlib import Path
import sys
import tempfile
import shutil
import numpy as np
import pandas as pd
from climada.hazard import Hazard, TCTracks
from climada.hazard.trop_cyclone import TropCyclone
from common import STAGES, ROOT, RAW, OUT, table, write_json, digest
from catalogue import SOURCE
sys.path.insert(0,str(STAGES/"S2-direct-R01/engine"))
from model import Buildings, Locked, Catalogue, grouped_wind
from scenarios import STANDARD


def losses(haz, buildings, params):
    class WindCatalogue:
        wind_table=Catalogue.wind_table
    c=WindCatalogue()
    buildings.pts.assign_centroids(haz,overwrite=True)
    cells=np.asarray(buildings.pts.gdf.centr_TC,dtype=int)
    assert np.all(cells>=0)
    keep,c.cent_idx=np.unique(cells,return_inverse=True)
    gusts=haz.intensity.tocsc()[:,keep].toarray()
    c.velocity_nodes, idx=np.unique(gusts,return_inverse=True)
    c.velocity_idx=idx.reshape(gusts.shape)
    c.n=gusts.shape[0]; c.cent_count=len(keep); c.cache={}
    foot,floors=buildings.area(params)
    cost=buildings.valuations(params,foot,floors)
    new,old,_,p,_=buildings.vulnerability(params,floors)
    g=grouped_wind(buildings,c,c.wind_table(buildings,params),new,old,p,cost)
    grouped=g.reshape(c.n,len(buildings.districts),-1).sum(axis=2)
    return pd.DataFrame(grouped,index=haz.event_name,columns=buildings.districts)


def main():
    assert (OUT/"catalogue_agency_event_crosswalk.csv").is_file()
    ids=pd.read_csv(OUT/"catalogue_agency_event_crosswalk.csv").query("cma_operational").sid
    lock=Locked()
    us=Hazard.from_hdf5(str(lock.source("haz_TC_hist.hdf5")))
    cma_haz=RAW/"CMA_H10_historical_137.hdf5"
    known_hash="8c8c869d4f8d860f0fe3a36741cfd1a6219955b16e58bf3d04ba3014320aad7e"
    if not cma_haz.exists() or digest(cma_haz)!=known_hash:
        with tempfile.TemporaryDirectory() as tmp:
            p=shutil.copyfile(SOURCE,str(Path(tmp)/"wp.nc"))
            tracks=TCTracks.from_ibtracs_netcdf(provider="cma",basin="WP",estimate_missing=True,correct_pres=True,file_name=p)
            cma=TCTracks([t for t in tracks.data if t.attrs["sid"] in set(ids)])
            assert cma.size==len(ids)==137
            hz=TropCyclone.from_tracks(cma,centroids=us.centroids,model="H10",max_memory_gb=2.0)
            hz.frequency=np.full(hz.size,1/81)
            assert abs(hz.frequency.sum()-137/81)<1e-10
            hz.write_hdf5(str(cma_haz))
    cma=Hazard.from_hdf5(str(cma_haz)); assert set(cma.event_name)==set(ids)
    b=Buildings(lock,STAGES/"S2-direct-R01/assets/assets.parquet")
    usloss=losses(us,b,STANDARD); cnloss=losses(cma,b,STANDARD)
    ref=pd.read_csv(STAGES/"S2-direct-R01/outputs/S3_historical_events_2019.csv").query("profile=='nodef'").set_index("event_key").wind_cny
    delta=(usloss.sum(axis=1)-ref).abs().max()
    assert delta<0.02,delta
    union=usloss.copy()
    only=cnloss[~cnloss.index.isin(usloss.index)]
    union=pd.concat([union,only])
    rows=[];district=[];events=[]
    for name,frame in (("USA reference",usloss),("CMA alternative",cnloss),("USA priority + CMA-only",union)):
        eal=frame.sum()/81.
        rows.append(dict(catalogue=name,parents=len(frame),positive_wind_events=int((frame.sum(axis=1)>0).sum()),historical_wind_eal_cny2019=eal.sum(),relative_USA=eal.sum()/(usloss.sum().sum()/81.)-1))
        for k,v in eal.items():district.append(dict(catalogue=name,district=k,historical_wind_eal_cny2019=v))
        for k,v in frame.sum(axis=1).items():events.append(dict(catalogue=name,sid=k,event_wind_cny2019=v,weight=1/81))
    table("historical_wind_agency_sensitivity.csv",rows);table("historical_wind_agency_districts.csv",district);table("historical_wind_agency_events.csv",events)
    write_json(OUT/"agency_wind_validation.json",dict(usa_base_max_event_error_cny=float(delta),cma_sha256=digest(cma_haz),ibtracs_sha256=digest(SOURCE),method="Each agency separately through CLIMADA IBTrACS provider-aware preprocessing, H10, common 0.01° grid, fixed S2 2019 assets and six vulnerability classes. /81 years. Union uses CMA only for SIDs missing from USA. The sensitivity includes changes in track position, intensity conversions and observation coverage. Historical wind only; no synthetic-member, surge, joint-index or real-world damage inference.",n_catalogue=len(rows)))
    print(pd.DataFrame(rows).to_string(index=False))

if __name__=="__main__": main()
