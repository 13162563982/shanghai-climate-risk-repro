"""Matched offsets under fixed storm winds. Requires the author's local inputs."""
from pathlib import Path
import sys,os,time,json,argparse,hashlib
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import pandas as pd,numpy as np,h5py
from numba import njit
from upgrade_losses import Replay,cache_input,tidal_peaks,replay_constants,PROFILES
from upgrade_vulnerability import _band,WIND_HALF,LOCAL_RATES
from physical import DISTRICT_NAMES
RUN=R/'model_upgrade/run';UP=R/'work/closure-cold-author/upstream'
assert os.environ.get('R05_NETWORK')=='disabled'
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
t0=time.monotonic()
reg=R/'portable/legacy/二次返修_R02/independent/sea_level'
paths=[Path(__file__),J/'protocol.md',RUN/'flood/asset_routes.npz',RUN/'flood/sites.csv',UP/'results/cold/assets/assets.parquet',UP/'results/cold/water/sla_monthly.csv',R/'results/observations/hamtide_coastal_constituents.csv',R/'programs/upgrade_losses.py',R/'programs/upgrade_vulnerability.py',R/'programs/upgrade_water_forcing.py',reg/'regional_2050.csv']
regional=pd.read_csv(paths[-1])
settings={'245':dict(zero=0.,global50=.20,lower=.17,upper=.26,former=.30),'585':dict(zero=0.,global50=.23,lower=.20,upper=.29,former=.50)}
for row in regional.itertuples():
 p=reg/row.file;paths.append(p)
 with h5py.File(str(p),'r') as f:
  def ind(k,x):return np.flatnonzero(np.isclose(f[k][:],x,rtol=0,atol=1.e-6)).item()
  q=f['sea_level_change'][ind('quantiles',.5),ind('years',2050),ind('locations',row.location_id)]
  assert q==row.q50
  tag=('grid' if row.target=='nearest_grid' else 'lusi')+('_noBG' if row.file.startswith('novlm') else '')
  settings[row.scenario[-3:]][tag]=float(q)/1000
assert all(len(x)==9 for x in settings.values())
@njit
def frac(v,c):
 if v<=25.7:return 0.
 q=((v-25.7)/(WIND_HALF[c]-25.7))**3
 return q/(1+q)
@njit
def sweep(stages,wind,ix,ids,gates,z,sp,sd,si,rp,rd,ri,price,fl,use,dist,new,old,prob,value):
 n,m,k=stages.shape
 out=np.zeros((n,m,3,16))
 W=np.zeros((n,16))
 for i in range(n):
  damage=np.zeros(len(value))
  for a in range(len(value)):
   vel=wind[i,ix[a]]
   if vel>25.7 and value[a]>0:
    damage[a]=(1-prob[a])*frac(vel,new[a])+prob[a]*frac(vel,old[a])
    W[i,dist[a]]+=value[a]*damage[a]
  for j in range(m):
   mx=np.max(stages[i,j])
   for a in ids:
    if gates[a]>mx+1.e-10:break
    sea=0.;wall=0.;river=0.;prot=0.
    if si[a]>=0:
     w=stages[i,j,si[a]]
     if w>sp[a] and w-z[a]>=.1:
      reach=min(45000.,max(500.,w/.0001))
      if sd[a]<=reach:sea=(w-z[a])*np.exp(-3.*sd[a]/reach)
      if w>6.:
       reach=min(45000.,max(500.,(w-6.)/.0001))
       if sd[a]<=reach:wall=min(w-z[a],w-6.)*np.exp(-3.*sd[a]/reach)
    if ri[a]>=0:
     w=stages[i,j,ri[a]]
     if w>rp[a] and w-z[a]>=.1:
      u=max(0.,min(1.,w/4.03))
      v=max(0.,min(1.,(w-2.86)/(4.03-2.86)))
      f=2.*np.exp(-rd[a]/1500.)
      river=min(w-z[a],f*u*u*(3.-2.*u))
      if w>2.86:prot=min(w-z[a],w-2.86,f*v*v*(3.-2.*v))
    for k0,h in enumerate((max(sea,river),max(wall,river),max(wall,prot))):
     if h>=.1:out[i,j,k0,dist[a]]+=price[a]*(1-damage[a])*LOCAL_RATES[use[a],_band(h)]*min(fl[a],2. if h>3. else 1.)
 return W,out
r=Replay(argparse.Namespace(work=RUN,upstream=UP))
a=r.assets;groups=list(r.dataset.districts)
sp,sd,si=r.routes['sea_open'];rp,rd,ri=r.routes['river_open']
np.testing.assert_equal(r.routes['river_crest'][0],np.maximum(2.86,rp))
np.testing.assert_equal(r.routes['river_crest'][1],rd)
gates=np.maximum(np.minimum(sp,rp),r.z+.1)
ids=np.flatnonzero((a.domains[4][0]>0)&np.isfinite(gates))
ids=ids[np.argsort(gates[ids])]
x=pd.DataFrame([(y,m,s) for (y,m),s in r.sla.items()],columns=['y','m','s'])
assert len(x)==372 and len(x.query("1995<=y<=2014"))==240
mu=float(x.query("1995<=y<=2014").s.mean())
x['date']=x.y+(x.m-.5)/12
demean=x[['date','s']]-x.groupby('m')[['date','s']].transform('mean')
slope=float(demean.date.dot(demean.s)/demean.date.dot(demean.date))
clim=x.groupby('m').s.mean().to_dict()
print('SLA',mu,slope,settings,flush=True)
rows=[];checks=[];counts={}
for cat in ['native','hourly','n10_s54']:
 tracks,wind,ix=cache_input(RUN/'winds',cat)
 keys=[str(q.sid) for q in tracks.data]
 snap=r.cf.compute_surge_for_tracks(tracks,*replay_constants(r.engine.cfg),label=cat)
 assert list(snap.event_id)==keys
 parents=snap.event_id.str.split('_gen').str[0]
 years=parents.str[:4].astype(int).to_numpy()
 f=RUN/'loss'/('district_'+cat+'.parquet')
 paths.extend([f]+[RUN/'winds'/cat/p for p in ('tracks.pkl','wind.hdf5','asset_wind_index.npy','wind.json')])
 dd=pd.read_parquet(f)
 def arr(sc,method,p,col):
  return dd[(dd.scenario_id==sc)&(dd.method==method)&(dd.profile==p)].pivot(index='event_key',columns='district',values=col).loc[keys,groups].to_numpy()
 y=snap.event_year.to_numpy();m=snap.event_month.to_numpy()
 obs=np.array([r.sla.get(k,np.nan) for k in zip(y,m)])
 counts[cat]=[len(obs),int(np.isfinite(obs).sum())]
 sla=dict(raw=np.nan_to_num(obs),centred=np.nan_to_num(obs-mu),detrended=np.nan_to_num(obs-mu-slope*(y+(m-.5)/12-2005.)),none=np.zeros(len(obs)),fill=np.where(np.isfinite(obs),obs,[clim[i] for i in m]))
 for sc,factor in [('ref',1.),('245',1.0324),('585',1.0442)]:
  regstage=snap.S_IB_m.to_numpy()+factor**2*snap.S_wind_m.to_numpy()
  tide=tidal_peaks(tracks,r.sites,factor) if cat=='n10_s54' else None
  labels=[];stages=[]
  def add(kind,tag,h):
   if kind=='tide':v=tide+sla['raw'][:,None]+h
   else:v=np.repeat((regstage+sla[kind]+h)[:,None],len(r.sites),axis=1)
   labels.append((kind,tag,h));stages.append(v)
  if sc=='ref':
   for k in sla:add(k,'zero',0.)
   for ss,vals in settings.items():
    for tag in ('global50','former'):add('raw','level'+ss+'_'+tag,vals[tag])
   if tide is not None:add('tide','zero',0.)
  else:
   for tag,h in settings[sc].items():add('raw',tag,h)
   for k in list(sla)[1:]+(['tide'] if tide is not None else []):
    for tag in ('global50','former'):add(k,tag,settings[sc][tag])
  mat=np.stack(stages,axis=1)
  assert np.isfinite(mat).all() and mat.max()<6.
  W,S=sweep(mat,wind*factor,ix,ids,gates,r.z,sp,sd,si,rp,rd,ri,a.floor_cost,a.floors,a.use,a.district,a.new_class,a.old_class,a.p_old,a.domains[4][0])
  assert np.all(np.diff(S,axis=2)<=.001)
  if sc=='ref' or cat=='n10_s54':
   ref=('hist_replay' if cat=='native' else 'present_2023_baseline') if sc=='ref' else 'ssp'+sc+'_ar6_primary'
   for j,(k,tag,h) in enumerate(labels):
    if k not in ('raw','tide') or tag!=('zero' if sc=='ref' else 'global50'):continue
    for b,p in enumerate(PROFILES.values()):
     method='primary' if k=='raw' else 'paired_offshore_tide'
     for col,data in [('total',W+S[:,j,b]),('wind',W)]:
      expected=arr(ref,method,p,col)
      np.testing.assert_allclose(data,expected,rtol=1.e-11,atol=.002)
      checks.append([cat,sc,k,p,col,len(keys),float(np.max(abs(data-expected)))])
  for start,n in [(1945,102),(1980,59),(1995,35)]:
   mask=(years>=start)&(years<=2023)
   ct=11 if cat=='n10_s54' else 1
   assert mask.sum()==ct*n and (parents[mask].value_counts()==ct).all()
   den=ct*(2024-start)
   w=W[mask].sum(axis=0)/den
   s=S[mask].sum(axis=0)/den
   for j,(kind,tag,h) in enumerate(labels):
    for b,p in enumerate('ABC'):
     for g,d in enumerate(groups):
      rows.append([cat,start,sc,factor,kind,tag,h,p,DISTRICT_NAMES[d],w[g],s[j,b,g]])
  print(cat,sc,mat.shape,mat.max(),time.monotonic()-t0,flush=True)
out=J/'offset';out.mkdir(exist_ok=True)
df=pd.DataFrame(rows,columns='catalogue start scenario factor treatment level offset profile district wind surge'.split())
df.to_csv(out/'district.csv.gz',index=False,float_format='%.17g',lineterminator='\n',compression=dict(method='gzip',mtime=0))
rec=dict(status='passed',seconds=time.monotonic()-t0,rows=len(df),source_mean=mu,slope=slope,coverage=counts,offsets=settings,checks=checks,inputs={p.relative_to(R).as_posix():sha(p) for p in paths},output=sha(out/'district.csv.gz'))
(J/'author_receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2),'utf8')
