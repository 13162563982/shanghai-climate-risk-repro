"""Paired storm histories and stage sensitivity. Requires author-side inputs."""
import os,sys,zlib,hashlib,json,gzip,csv
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_losses import Replay,cache_input,replay_constants,_sites,_stage_arrays,CONSTITUENTS,ZERO_KAPPA,PROFILES
from physical import DISTRICT_NAMES
assert os.environ['R05_NETWORK']=='disabled'
W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream';O=J/'generated';O.mkdir(exist_ok=True)
seed2=int(os.environ.get('EXTRA_DRAW','54'))
if seed2!=54:
 O=J/f'draw{seed2}';O.mkdir(exist_ok=True)
if __name__=='__main__':
 r=Replay(SimpleNamespace(work=W,upstream=U))
 assert (r.use<4).sum()==555111
 cfg=replay_constants(r.engine.cfg)
 ll,lo,rd,b,rho,g,cd,f,air,L,H=cfg
 print(cfg,flush=True)
 from numba import njit
 from upgrade_vulnerability import _band,LOCAL_RATES,WIND_HALF
 @njit
 def compute(stages,wind,indices,z,cpass,cdist,csite,rpass,rdist,rsite,dist,use,price,floors,old,new,prob,hd,pd_id):
  # Output water loss by district. Different routes share their threshold-free minimax path.
  out=np.zeros((len(stages),13,16))
  for i in indices:
   ck=csite[i];rk=rsite[i];j=dist[i]
   v=wind[i];ratio=0.
   if v>25.7:
    for c,p in ((old[i],prob[i]),(new[i],1.-prob[i])):
     u=((v-25.7)/(WIND_HALF[c]-25.7))**3
     ratio+=p*u/(1.+u)
   cash=price[i]*(1.-ratio)
   for t in range(len(stages)):
    if stages[t,9]<=min(cpass[i],rpass[i]):continue
    stress=t==18
    sea=0.;c6=0.;c5=0.;c7=0.;riv=0.;defr=0.
    if ck>=0 and stages[t,ck]>cpass[i]:
     w=stages[t,ck]
     for b in (0.,5.,6.,7.):
      if w<=b and b>0.:continue
      reach=min(45000.,max(500.,max(0.,w-b)/.0001))
      if cdist[i]>reach:continue
      h=max(w-z[i],0.)
      if b>0.:h=min(h,w-b)
      h*=np.exp(-3.*cdist[i]/reach)
      if b==0.:sea=h
      if b==5.:c5=h
      if b==6.:c6=h
      if b==7.:c7=h
    if rk>=0 and stages[t,rk]>rpass[i]:
     w=stages[t,rk];f=2.*np.exp(-rdist[i]/1500.)
     u=min(1.,max(0.,w/4.03))
     riv=min(max(w-z[i],0.),f*u*u*(3.-2.*u))
     if w>2.86:
      u=min(1.,(w-2.86)/(4.03-2.86))
      defr=min(w-z[i],w-2.86,f*u*u*(3.-2.*u))
    if max(riv,sea,defr,c5)<.1:continue
    wide=sea if ck==0 or ck==1 else c6
    rw=riv if j==hd or j==pd_id else defr
    # A B C D followed by service removals and crest tests
    vals=(max(sea,riv),max(c6,riv),max(c6,defr),max(sea,defr),
       max(sea if ck==0 else c6,defr),max(wide,defr),max(c6,riv if j==hd else defr),max(c6,rw),max(wide,rw),
       max(c5,defr),max(c7,defr),max(c5 if ck%2==0 else c7,defr),max(c7 if ck%2==0 else c5,defr))
    for k in range(13 if t<2 or stress else 4):
     h=vals[k]
     if h>=.1:out[t,k,j]+=cash*min(floors[i],2. if h>3. else 1.)*LOCAL_RATES[use[i],_band(h)]
  return out
 a=r.assets
 cp,cl,cs=r.routes['sea_open'];rp,rl,rs=r.routes['river_open']
 for key,ps,ds0,ss,val in [('sea_crest',cp,cl,cs,6.),('river_crest',rp,rl,rs,2.86)]:
  pt,dt0,st0=r.routes[key]
  assert np.array_equal(np.maximum(ps,val),pt) and np.array_equal(ds0,dt0) and np.array_equal(ss,st0)
 assert np.all(rs[rs>=0]==8) and cs.max()<8
 active=np.flatnonzero((a.use<4)&(a.value>0)&np.isfinite(r.z)&np.isfinite(np.minimum(cp,rp)))
 indices=active[np.argsort(np.minimum(cp,rp)[active])]
 limits=np.minimum(cp,rp)[indices]
 profiles='A B C D JS JF HP HP_PD joint five seven odd even'.split()


 ds=[DISTRICT_NAMES[q] for q in r.dataset.districts];dates={}
 import pickle
 from climada.hazard import Centroids,TCTracks
 from climada.hazard.trop_cyclone import TropCyclone
 from physical_catalogue_experiment import TrackPool
 with (O/'extra.pkl').open('rb') as h: tr=pickle.load(h)
 if seed2!=54:
  tr.data=[t for t in tr.data if np.min(np.hypot(t.lat.values-31.23,t.lon.values-121.47))<3]
 left,bottom,right,top=r.engine.cfg.SHANGHAI_BBOX
 step=r.engine.cfg.MODEL_RESOLUTION_DEG
 lon,lat=np.meshgrid(np.arange(left,right+step/2,step),np.arange(bottom,top+step/2,step))
 used,ix=np.unique(r.engine.a.pts.gdf.centr_TC,return_inverse=True)
 assert np.array_equal(ix,np.load(W/'winds/native/asset_wind_index.npy'))
 grid=Centroids(lat=lat.ravel(),lon=lon.ravel())
 cent=Centroids(lat=grid.lat[used],lon=grid.lon[used])
 cent.gdf['dist_coast']=grid.get_dist_coast()[used]
 path=O/'fields.npy'
 if not path.exists():
  pool=TrackPool(4)
  try:
   haz=TropCyclone.from_tracks(tr,centroids=cent,model='H10',pool=pool,max_memory_gb=.75,intensity_thres=.0001,max_dist_eye_km=300)
   assert list(haz.event_name)==[t.sid for t in tr.data]
   np.save(path,haz.intensity.toarray())
  finally:pool.close()
 print('fields done',flush=True)
 v=np.load(path,mmap_mode='r')
 snap=r.cf.compute_surge_for_tracks(tr,*cfg,label="outer")
 assert list(snap.event_id)==[t.sid for t in tr.data]
 zero=np.zeros(len(ix))
 with (O/'loss.csv').open('w',newline='') as h:
  out=csv.writer(h)
  out.writerow(['event','metric',*ds])
  for i,t in enumerate(tr.data):
   sid=t.sid
   sla=r.sla.get((snap.event_year.iloc[i],snap.event_month.iloc[i]),0.)
   w=snap.S_IB_m.iloc[i]+snap.S_wind_m.iloc[i]+sla
   assert np.isfinite(w)
   wind=v[i,ix] if np.max(v[i])>25.7 else zero
   ww=a.evaluate(wind,zero)[:,:,1].sum(axis=1) if wind is not zero else np.zeros(16)
   out.writerow([sid,'wind',*ww])
   vals=compute(np.full((1,10),w),wind,indices[:np.searchsorted(limits,w)],r.z,cp,cl,cs,rp,rl,rs,a.district,a.use,a.floor_cost,a.floors,a.old_class,a.new_class,a.p_old,ds.index('Huangpu'),ds.index('Pudong'))
   for k,pr in enumerate('ABC'):
    if i%100==0 or ww.sum()>0:
     orig=a.evaluate(wind,r.depths(np.full(9,w),w,'connected',pr))[:,:,2:4].sum(axis=(1,2))
     np.testing.assert_allclose(vals[0,k],orig,rtol=1.e-10,atol=.01)
    out.writerow([sid,pr,*vals[0,k]])
   if i%200==0:print(i,flush=True)
 print('done',len(snap),flush=True)
