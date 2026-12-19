"""Run inside the complete R05 author environment using run_author.py."""
import os,sys,hashlib,json,gzip
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_factorial import Replay,cache_input,block,replay_constants,DISTRICT_NAMES
from upgrade_wind import validate_tracks,regularize
from climada.hazard import TCTracks,Hazard,TropCyclone
assert os.environ['R05_NETWORK']=='disabled'
W=R/'model_upgrade/run'; U=R/'work/closure-cold-author/upstream'
out=J/'influence';out.mkdir(exist_ok=True)
r=Replay(SimpleNamespace(work=W,upstream=U));a=r.assets
assert (a.use<4).sum()==555111
levels=(23.,25.7,28.5); curves=('Tu','legacy_scaled','legacy_unscaled')
def calc(v,h):
 return block(v,h,a.use,a.value,a.floors,a.district,a.ss_class,a.theta,a.new_class,a.old_class,a.p_old)
def families():
 rows=[]
 for name in ('native','n10_s54'):
  ts,v,ix=cache_input(r.winds,name)
  snap=r.cf.compute_surge_for_tracks(ts,*replay_constants(r.engine.cfg),label=name)
  stage=snap.S_IB_m.to_numpy()+snap.S_wind_m.to_numpy()+np.array([r.sla.get((yr,mo),0.) for yr,mo in zip(snap.event_year,snap.event_month)])
  parents=[str(x.sid).split('_gen')[0] for x in ts.data]
  labels={str(x.sid):str(x.attrs.get('name','')) for x in ts.data}
  assert list(snap.event_id)==[str(x.sid) for x in ts.data]
  for routing in ('connected','legacy'):
   vals=np.array([calc(v[i,ix],r.depths(np.full(len(r.sites),m),m,routing,'A')).sum(axis=2) for i,m in enumerate(stage)])
   for key in sorted(set(parents)):
    y=int(key[:4])
    if not 1945<=y<=2023:continue
    sel=vals[np.array(parents)==key]
    assert len(sel)==(1 if name=='native' else 11)
    for i,t in enumerate(levels):
     for k,c in enumerate(curves):
      rows.append([name,key,labels[key],len(sel),routing,t,c,*sel[:,i,k].mean(axis=0)])
   print(name,routing,len(rows),flush=True)
 df=pd.DataFrame(rows,columns='catalogue parent storm members propagation onset curve wind base_surge overlap'.split())
 df.to_csv(out/'families.csv.gz',index=False,float_format='%.17g',compression=dict(method='gzip',mtime=0),lineterminator='\n')
def cases():
 cases=pd.DataFrame([("Yagi","2018218N18134","Hongkou",0),("Yagi","2018218N18134","Songjiang",0),("Lekima","2019214N15134","Songjiang",4614993.085255743),("In-fa","2021197N17135","Yangpu",0),("Muifa","2022247N26147","Jing'an",0)],columns=['storm','key','region','district'])
 ids=cases.key.unique().tolist()
 os.environ['R05_WIND_TMP']=str(Path.cwd()/'wind')
 usa,cma,raw=validate_tracks(ids,U/'results/cold/wind/tc_tracks_shanghai.pkl')
 grid=Hazard.from_hdf5(str(r.winds/'native/wind.hdf5')).centroids
 zones=[DISTRICT_NAMES[d] for d in r.dataset.districts]; rows=[]
 for name in ('native','hourly'):
  tracks,v,ix=cache_input(r.winds,name)
  for model in ('H10','H08','reported','CMA','wide'):
   source=cma if model=='CMA' else usa
   tr=TCTracks([source[k].copy(deep=True) if name=='native' else regularize(source[k],1.) for k in ids])
   hazard=TropCyclone.from_tracks(tr,centroids=grid,model='H08' if model=='H08' else 'H10',model_kwargs={'vmax_from_cen':False} if model=='reported' else {},max_memory_gb=.75,intensity_thres=.0001,max_dist_eye_km=450 if model=='wide' else 300)
   assert list(hazard.event_name)==ids
   for row in cases.itertuples():
    k=zones.index(row.region);mask=(a.use<4)&(a.district==k)
    w=hazard.intensity.toarray()[ids.index(row.key),ix]
    if model=='H10':
     j=[x.sid for x in tracks.data].index(row.key)
     np.testing.assert_allclose(w,v[j,ix],atol=1e-6,rtol=1e-7)
    loss=calc(w,np.zeros(len(w)))[:,0,k,0]
    if name=='native' and model=='H10':np.testing.assert_allclose(loss[1],row.district,atol=.0001)
    for t,x in zip(levels,loss):
     rows.append([row.storm,row.key,row.region,name,model,t,w[mask].max(),int((w[mask]>t).sum()),x])
   print(name,model,flush=True)
 pd.DataFrame(rows,columns='storm parent district catalogue model onset peak_ms above_onset wind'.split()).to_csv(out/'cases.csv',index=False,float_format='%.17g',lineterminator='\n')
if __name__=='__main__':
 if os.environ.get('R31_ONLY')!='cases':families()
 if os.environ.get('R31_ONLY')!='families':cases()
