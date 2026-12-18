"""Author replay of the submitted historical synthetic loss and its kappa scan."""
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
from kappa_scan import class_scan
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
designs=class_scan()
klist=np.array([[a['kappa_'+k] for k in ['low','mid','high','nonres']] for a in designs])
np.testing.assert_array_equal(klist[1],[c.KAPPA[n] for n in ('low_rise','mid_rise','high_rise','commercial')])
assert all(z0.calc_mdr(np.array([0.])).item()==0 for z0 in (*wind_fs.values(),*surge_fs.values()))
def agg(x,mask=None):
    return np.bincount(ix if mask is None else ix[mask],x,minlength=16)
templates=[]
for p in c.DEFENSE_PROFILES:
    t=build_huangpu_proximity_template(s.centroid_lon,s.centroid_lat,c,district_names=dist,scenario_tag=p['huangpu_template_scenario_tag'])
    templates.append((p,t,assign_surge_hybrid_zones(coast,river_template=t,district_names=dist,config=c)))
wind=np.zeros(16)
surge=np.zeros((2,len(designs),16))
s0=np.zeros((2,16))
for e in range(len(twl)):
    grid=wfield[e].toarray().ravel()
    g=grid[cent]
    wind_mdr=np.zeros(len(s))
    for i,f in wind_fs.items():
        a=(g>0)&(ids==i)
        wind_mdr[a]=f.calc_mdr(g[a])
    fw=freq[e]
    wind+=fw*agg(wind_mdr*V)
    for jj,(p,t,hz) in enumerate(templates):
        h=compute_coastal_inundation_depth(twl[e:e+1],elev,coast,c,t,hz,p)[0]
        for i,f in surge_fs.items():
            a=(h>0)&(ss==i)
            hh=h[a]
            sw=(1-wind_mdr[a])*exposed[a]
            adjusted=hh*mult[a]
            baseline=f.calc_mdr(adjusted)*sw
            zero=agg(baseline,a)
            s0[jj]+=fw*agg(f.calc_mdr(hh)*exposed[a],a)
            surge[jj]+=fw*zero
            pos=np.flatnonzero(a&(wind_mdr>0))
            if len(pos):
                bh=h[pos]*mult[pos]
                bw=wind_mdr[pos]
                scale=(1-bw)*exposed[pos]
                without=f.calc_mdr(bh)*scale
                for k,vec in enumerate(klist[1:],1):
                    extra=f.calc_mdr(bh*(1+vec[cls[pos]]*bw))*scale-without
                    surge[jj,k]+=fw*np.bincount(ix[pos],extra,minlength=16)
    if (e+1)%150==0:print('V18 events',e+1,flush=True)
surge*=corr
wind*=corr
s0*=corr
errs={}
out=[]
for j,(p,_,__) in enumerate(templates):
    profile=p['profile_name']
    ref=archive.loc[profile].loc[names]
    for k,a in [('EAL_wind',wind),('EAL_base_surge_only',s0[j]),('EAL_surge',surge[j,1]),('EAL_compound',wind+surge[j,1])]:
        err=float(np.max(np.abs(a-ref[k].to_numpy())))
        errs[profile+'/'+k]=err
        print(profile,k,err,'city',a.sum(),ref[k].sum(),flush=True)
        np.testing.assert_allclose(a,ref[k],rtol=5e-8,atol=1.,err_msg=profile+'/'+k)
    for k,d in enumerate(designs):
        for i,dist0 in enumerate(names):
            out.append(dict(profile=profile,config=d['config'].replace('baseline','legacy_vector'),
                            district=dist0,wind=wind[i],surge=surge[j,k,i],base_surge=s0[j,i]))
for n in ('00_config.py','06_defense_sensitivity.py','climate_functions.py'):source(P/n)
df=pd.DataFrame(out)
df.to_csv(J/'v18_district_author.csv',index=False,float_format='%.17g')
pub=J/'interaction';pub.mkdir(exist_ok=True)
df.groupby(['profile','config'],sort=False)[['wind','surge','base_surge']].sum().reset_index().to_csv(
    pub/'v18_profiles.csv',index=False,float_format='%.17g',lineterminator='\n')
rec=dict(status='passed',members=len(twl),frequency_total=float(sum(freq)),frequency_min=float(min(freq)),
         frequency_max=float(max(freq)),buildings=len(s),districts=len(names),settings=len(designs),
         largest_absolute_archive_errors_cny=errs,seconds=round(time.monotonic()-t0,2),inputs=provenance)
(J/'v18_receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n','utf8')

