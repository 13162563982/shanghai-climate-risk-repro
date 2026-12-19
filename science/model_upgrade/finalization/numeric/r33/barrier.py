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
W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream';O=J/'barriers';O.mkdir(exist_ok=True)
r=Replay(SimpleNamespace(work=W,upstream=U))
assert (r.use<4).sum()==555111
cfg=replay_constants(r.engine.cfg)
ll,lo,rd,b,rho,g,cd,f,air,L,H=cfg
print(cfg,flush=True)
t=pd.read_csv(R/'results/observations/hamtide_coastal_constituents.csv').set_index(['site','constituent'])
nms=['Luchaogang_coast']*3+['Pudong_offshore']+['Yangtze_estuary_offshore']*5
amp,ph=[np.array([[t.at[(s,c),k] for c in CONSTITUENTS] for s in nms]) for k in ['amplitude_m','phase_native']]
speed=np.asarray(list(CONSTITUENTS.values()))
def astro(hours):
 return np.sum(amp*np.cos(np.deg2rad(hours[:,None,None]*speed-ph)),axis=-1)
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
for cat in ('native','hourly','n10_s54'):
 tr,v,ix=cache_input(r.winds,cat)
 snap=r.cf.compute_surge_for_tracks(tr,*cfg,label=cat)
 with (O/(cat+'.csv.gz')).open('wb') as fh,gzip.GzipFile(filename='',mode='wb',fileobj=fh,mtime=0,compresslevel=5) as gz:
  def wr(row):gz.write((','.join(map(str,row))+'\n').encode())
  wr(['event','phase','forcing','profile','peak','water',*ds])
  for i,t in enumerate(tr.data):
   sid=str(t.sid);parent=sid.split('_gen')[0];ts=pd.DatetimeIndex(t.time.values);mid=ts[len(ts)//2]
   sla=r.sla.get((snap.event_year.iloc[i],snap.event_month.iloc[i]),0.)
   sc=_stage_arrays(t,_sites(r.sites),1.,55.,550000.)['scalar_stage_m']
   if cat=='native':
    start=(pd.Timestamp(2010,mid.month,1)-pd.Timestamp(2000,1,1)).total_seconds()/3600
    dates[parent]=[]
    for j in range(9):
     rng=np.random.default_rng(zlib.crc32(parent.encode('ascii'),20261216+j))
     dates[parent].append(start+(int(rng.integers(1,29))-1)*24+int(rng.integers(0,24)))
   stages=[]
   for base in dates[parent]:
    tide=astro(base+(ts-mid).total_seconds().to_numpy()/3600)
    stages.extend([np.nanmax(sc+tide,axis=0)+sla,np.nanmax(np.where(np.isfinite(sc),tide,np.nan),axis=0)+sla])
   stages=np.array(stages+[stages[0]+4.])
   assert np.isfinite(stages).all()
   wind=v[i,ix]
   vals=compute(np.column_stack((stages,stages.max(1))),wind,indices[:np.searchsorted(limits,stages.max())],r.z,cp,cl,cs,rp,rl,rs,a.district,a.use,a.floor_cost,a.floors,a.old_class,a.new_class,a.p_old,ds.index('Huangpu'),ds.index('Pudong'))
   for q,stage in enumerate(stages):
    for k,pr in enumerate(profiles if q in (0,1,18) else profiles[:4]):
     if q==18 and k not in (2,9,10,11,12):continue
     value=vals[q,k]
     if i%100==0 and q in (0,1,18) and pr in 'ABC':
      dep=r.depths(stage,stage.max(),'connected',pr)
      orig=a.evaluate(wind,dep)[:,:,2:4].sum(axis=(1,2))
      assert np.allclose(orig,value,rtol=1.e-10,atol=.01),(sid,pr,q,orig,value)
     wr([sid,'p'+str(q//2 if q<18 else 0),'stress' if q==18 else ('full' if q%2==0 else 'back'),pr,stage.max(),value.sum(),*value])
   if i%100==0:print(cat,i,flush=True)
