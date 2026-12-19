"""Author replay of submitted profiles and paired sea-level changes."""
from pathlib import Path
from importlib.util import spec_from_file_location,module_from_spec
import sys, os, pickle, hashlib, json, time
J=Path(__file__).absolute().parent
R=J.parents[3]
P=R/'portable/legacy/Climate'
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(P),str(J.parent)]
import sitecustomize
import numpy as np
import pandas as pd

from climate_functions import (compute_coastal_inundation_depth, build_huangpu_proximity_template,
                               assign_surge_hybrid_zones,compute_surge_exposed_value_ratio)
from climada.hazard import Hazard
from climada.entity.exposures import Exposures
import geopandas as gpd

t0=time.monotonic()
assert os.environ.get('R05_NETWORK')=='disabled'
spec=spec_from_file_location('config_v18',P/'00_config.py')
c=module_from_spec(spec)
spec.loader.exec_module(c)
I=P/'output/intermediate'
provenance={}
def source(p):
    with p.open('rb') as f:provenance[p.relative_to(R).as_posix()]=hashlib.file_digest(f,'sha256').hexdigest()
    return p
def z(n):return np.load(source(I/n))
def raw(n):return pd.read_csv(source(I/n))
def func(n,h):
    with source(I/n).open('rb') as f:
        obj=pickle.load(f)
    return {f.id:f for f in obj.get_func(haz_type=h)}
s=pd.read_parquet(source(I/'building_skeleton.parquet'))
V=s['value'].to_numpy(dtype=float)
ids=s['impf_TC'].to_numpy(dtype=int)
ss=s['impf_SS'].to_numpy(dtype=int)
dist=s['district'].fillna('unknown').astype(str).to_numpy()
names, ix = np.unique(dist,return_inverse=True)
assert len(names)==16 and len(s)==585033
cls=s.building_category.fillna('B_new').map(c.CATEGORY_TO_SURGE_CLASS).fillna('mid_rise').map(
    dict(low_rise=0,mid_rise=1,high_rise=2,commercial=3)).to_numpy(dtype=int)
exposed=V*compute_surge_exposed_value_ratio(s.estimated_floors.fillna(1).to_numpy(dtype=float),
          s.surge_class.fillna('mid_rise').astype(str).to_numpy(),c)
isr=raw('delta_isr_by_district.csv').set_index('district').delta_isr.to_dict()
mult=1+np.array([isr.get(d,0.) for d in dist])
svi=raw('svi_by_district.csv').set_index('district').SVI
alpha=raw('alpha_temp_series.csv')
acol=[a for a in alpha if 'alpha' in a.lower()][0]
corr=(1+c.GAMMA_SVI*svi.reindex(names).to_numpy())*float(np.mean(alpha[acol].tolist()))
elev=z('building_elevation.npy');coast=z('building_coast_distance_m.npy');twl=z('twl_vec_synth.npy')
wind_fs=func('impf_set_TC.pkl','TC');surge_fs=func('impf_set_SS.pkl','SS')
haz=Hazard.from_hdf5(str(source(I/'haz_TC_synth.hdf5')))
freq=haz.frequency
geo=gpd.GeoDataFrame({'value':V},geometry=gpd.points_from_xy(s.centroid_lon,s.centroid_lat),crs=c.CRS_STANDARD)
exp=Exposures(geo);exp.assign_centroids(haz)
assert len(freq)==len(twl)==1177
wfield=haz.intensity.tocsr()
cent=exp.gdf['centr_TC'].to_numpy()
assert np.all(cent>=0)
base=source(P/'output/results/defense_sensitivity/defense_profile_eal.csv')
base2=source(R/'portable/legacy/output_archive/boundary_official_A_20261016_230820/Climate/output/results/defense_sensitivity/defense_profile_eal.csv')
archive=pd.read_csv(base).query("scenario=='historical'").set_index(['defense_profile','district'])
archive2=pd.read_csv(base2).query("scenario=='historical'").set_index(['defense_profile','district']).loc[archive.index]
np.testing.assert_allclose(archive.select_dtypes('number'),archive2.select_dtypes('number'),rtol=1e-12)
kap=np.asarray([c.KAPPA[n] for n in ('low_rise','mid_rise','high_rise','commercial')])[cls]
assert all(z0.calc_mdr(np.array([0.])).item()==0 for z0 in (*wind_fs.values(),*surge_fs.values()))
def agg(x,mask=None):
    return np.bincount(ix if mask is None else ix[mask],x,minlength=16)
templates=[]
for p in c.DEFENSE_PROFILES:
    t=build_huangpu_proximity_template(s.centroid_lon,s.centroid_lat,c,district_names=dist,scenario_tag=p['huangpu_template_scenario_tag'])
    templates.append((p,t,assign_surge_hybrid_zones(coast,river_template=t,district_names=dist,config=c)))
from climate_functions import compute_surge_for_tracks
with source(I/'tc_tracks_all.pkl').open('rb') as f:tracks=pickle.load(f)
snap=compute_surge_for_tracks(tracks,c.SHANGHAI_CENTER_LAT,c.SHANGHAI_CENTER_LON,c.RMAX_DEFAULT_KM,c.HOLLAND_B_DEFAULT,
 c.RHO_WATER,c.G,c.CD_MAX,c.FETCH_RMAX_FACTOR,c.RHO_AIR,c.L_SHELF_M,c.H_SHELF_M,label='all')
sla=raw('sla_monthly.csv').set_index(['year','month']).SLA_mean_m.to_dict()
np.testing.assert_allclose(snap.S_IB_m+snap.S_wind_m+np.array([sla.get((y,m),0.) for y,m in zip(snap.event_year,snap.event_month)]),twl,atol=1.e-10,rtol=0.)
sw=snap.S_wind_m.to_numpy()
del tracks
out=[];errors={};ratios={}
for sc,key,hi,med in [('historical','synth',0.,0.),('SSP2-4.5','ssp245',.30,.20),('SSP5-8.5','ssp585',.50,.23)]:
    ar=pd.read_csv(base).query('scenario==@sc').set_index(['defense_profile','district'])
    other=pd.read_csv(base2).query('scenario==@sc').set_index(['defense_profile','district']).loc[ar.index]
    np.testing.assert_allclose(ar.select_dtypes('number'),other.select_dtypes('number'),rtol=1e-12)
    hf=Hazard.from_hdf5(str(source(I/('haz_TC_'+key+'.hdf5'))))
    wf=hf.intensity.tocsr()
    np.testing.assert_allclose(hf.frequency,freq)
    np.testing.assert_array_equal(wf.indices,wfield.indices)
    np.testing.assert_array_equal(wf.indptr,wfield.indptr)
    factor=float(np.median(wf.data[wfield.data>0]/wfield.data[wfield.data>0]))
    np.testing.assert_allclose(wf.data,wfield.data*factor,rtol=2e-6)
    ratios[sc]=factor
    print(sc,factor,flush=True)
    cases=[('stored',hi)] if not hi else [('stored',hi),('stored',med),('scaled',hi),('scaled',med)]
    stages=np.array([twl+h+(factor**2-1)*sw*(method=='scaled') for method,h in cases])
    W=np.zeros(16);S=np.zeros((len(cases),2,16))
    for e in range(len(twl)):
        g=wf[e].toarray().ravel()[cent]
        wm=np.zeros(len(s))
        for i,f in wind_fs.items():
            a=(g>0)&(ids==i)
            wm[a]=f.calc_mdr(g[a])
        W+=freq[e]*agg(wm*V)
        for jj,(p,t,hz) in enumerate(templates):
            known={}
            for j,lev in enumerate(stages[:,e]):
                if lev not in known:
                    h=compute_coastal_inundation_depth(np.array([lev]),elev,coast,c,t,hz,p)[0]
                    vals=np.zeros(16)
                    for i,f in surge_fs.items():
                        a=(h>0)&(ss==i)
                        if not np.any(a):continue
                        adj=h[a]*mult[a]*(1+kap[a]*wm[a])
                        vals+=agg(f.calc_mdr(adj)*(1-wm[a])*exposed[a],a)
                    known[lev]=freq[e]*vals
                S[j,jj]+=known[lev]
        if (e+1)%200==0:print(sc,e+1,flush=True)
    W*=corr;S*=corr
    for jj,(p,t,hz) in enumerate(templates):
        profile=p['profile_name']
        ref=ar.loc[profile].loc[names]
        for k,x in [('EAL_wind',W),('EAL_surge',S[0,jj]),('EAL_compound',W+S[0,jj])]:
            errors[sc+'/'+profile+'/'+k]=float(np.max(np.abs(x-ref[k].to_numpy())))
            np.testing.assert_allclose(x,ref[k],rtol=5e-8,atol=1.)
        for j,(mode,h) in enumerate(cases):
            print(sc,mode,h,profile,W.sum(),S[j,jj].sum(),flush=True)
            for i,n in enumerate(names):out.append([sc,mode,h,profile,n,W[i],S[j,jj,i]])
    df=pd.DataFrame(out,columns='scenario setup offset profile district wind surge'.split())
    df.to_csv(J/'v18_private.csv',index=False)
for n in ('00_config.py','06_defense_sensitivity.py','climate_functions.py','01_hazard_tc.py','02_hazard_surge.py'):source(P/n)
pub=J/'offset';pub.mkdir(exist_ok=True)
df.groupby(['scenario','setup','offset','profile'],sort=False)[['wind','surge']].sum().reset_index().to_csv(pub/'submitted.csv',index=False,float_format='%.17g',lineterminator='\n')
rec=dict(status='passed',wind_ratios=ratios,members=len(twl),errors=errors,seconds=time.monotonic()-t0,inputs=provenance)
(J/'v18_receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2),'utf8')
