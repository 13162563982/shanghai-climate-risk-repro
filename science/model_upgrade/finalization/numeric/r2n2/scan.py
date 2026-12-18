"""Uniform water-stage experiment in the full scientific environment."""
from pathlib import Path
import sys,argparse,json,time
J=Path(__file__).resolve().parent
sys.path.insert(0,str(J.parent))
from response_m3_scan import Replay,cache_input,RUN,UPSTREAM,sha,DISTRICT_NAMES
import pandas as pd,numpy as np
from numba import njit
from upgrade_vulnerability import _band,WIND_HALF,LOCAL_RATES
assert sha(J/'protocol.md')=='4b727b20ecae4968199062004d817773a8aaa43d241a3e345b05b0cfa7da3ea9'
extra='--extended' in sys.argv
dest=J/('extension' if extra else ('repeat' if '--repeat' in sys.argv else 'aggregate'))
dest.mkdir(exist_ok=True)
@njit
def frac(v,c):
 if v<=25.7:return 0.
 q=((v-25.7)/(WIND_HALF[c]-25.7))**3
 return q/(1+q)
@njit
def sweep(lev,wind,ix,ids,gates,z,sp,sd,rp,rd,price,fl,use,dist,new,old,prob):
 # In this scan all event stages stay below the 6 m coastal crest.
 out=np.zeros((len(lev),101,3,16))
 for i,w0 in enumerate(lev):
  for j in range(101):
   w=w0+j/100.
   reach=min(45000.,max(500.,w/.0001))
   u=max(0.,min(1.,w/4.03))
   v=max(0.,min(1.,(w-2.86)/(4.03-2.86)))
   for a in ids:
    if gates[a]>w+1e-10:break
    avail=w-z[a]
    if avail<.10:continue
    sea=avail*np.exp(-3.*sd[a]/reach) if sp[a]<w and sd[a]<=reach else 0.
    river=0.;prot=0.
    if rp[a]<w:
     f=2.*np.exp(-rd[a]/1500.)
     river=min(avail,f*u*u*(3.-2.*u))
     if w>2.86:prot=min(avail,w-2.86,f*v*v*(3.-2.*v))
    if max(sea,river,prot)<.1:continue
    vel=wind[i,ix[a]]
    damage=(1-prob[a])*frac(vel,new[a])+prob[a]*frac(vel,old[a])
    remain=price[a]*(1-damage)
    for k,h in enumerate((max(sea,river),river,prot)):
     if h>=.1:
      out[i,j,k,dist[a]]+=remain*LOCAL_RATES[use[a],_band(h)]*min(fl[a],2. if h>3. else 1.)
 return out
r=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
a=r.assets;groups=list(r.dataset.districts)
sp,sd,si=r.routes['sea_open'];rp,rd,ri=r.routes['river_open']
np.testing.assert_equal(r.routes['river_crest'][0],np.maximum(2.86,rp))
np.testing.assert_equal(r.routes['river_crest'][1],rd)
assert ((ri>=0)|~np.isfinite(rp)).all() and ((si>=0)|~np.isfinite(sp)).all()
gates=np.maximum(np.minimum(sp,rp),r.z+.1)
ids=np.flatnonzero((a.domains[4][0]>0)&np.isfinite(gates))
ids=ids[np.argsort(gates[ids])]
ex=a.domains[4][1].sum(axis=1)
checks=[];rows=[]
catalogues=[f'n{n}_s{seed}' for n in (10,30,50) for seed in (54,1501,2843,4181,7907)] if extra else ['native','hourly','n10_s54']
for cat in catalogues:
 t=time.time()
 tracks,wind,ix=cache_input(RUN/'winds',cat)
 keys=[str(q.sid) for q in tracks.data]
 sc='hist_replay' if cat=='native' else 'present_2023_baseline'
 cc=pd.read_parquet(RUN/'loss'/('event_'+cat+'.parquet'))
 dd=pd.read_parquet(RUN/'loss'/('district_'+cat+'.parquet'))
 dd=dd[dd.scenario_id==sc].copy()
 dd['surge']=dd.base_surge+dd.interaction
 def arr(method,p,col):return dd[(dd.method==method)&(dd.profile==p)].pivot(index='event_key',columns='district',values=col).loc[keys,groups].to_numpy()
 m=cc[(cc.method=='primary')&(cc.scenario_id==sc)&(cc.profile=='nodef')].set_index('event_key').loc[keys]
 lev=m.TWL_m.to_numpy();years=m.parent_year.to_numpy()
 assert np.isfinite(lev).all() and max(lev)+1<6.
 W=arr('primary','nodef','wind')
 out=sweep(lev,wind,ix,ids,gates,r.z,sp,sd,rp,rd,a.floor_cost,a.floors,a.use,a.district,a.new_class,a.old_class,a.p_old)
 assert np.all(np.diff(out,axis=1)>=-.001) and np.all(np.diff(out,axis=2)<=.001)
 for cm,method in [(0,'primary'),(50,'stage_higher_0p5m'),(100,'stage_higher_1m')]:
  for k,p in enumerate(['nodef','coastal_crest_only','full_defence']):
   if extra and cm and cat!='n10_s54':continue
   exp=arr(method,p,'surge')
   np.testing.assert_allclose(out[:,cm,k],exp,atol=.002,rtol=1e-11)
   np.testing.assert_allclose(W+out[:,cm,k],arr(method,p,'total'),atol=.002,rtol=1e-11)
   checks.append([cat,cm,p,len(keys),np.max(abs(out[:,cm,k]-exp))])
 print(cat,'checked',time.time()-t,flush=True)
 count=int(cat[1:].split('_')[0])+1 if '_s' in cat else 1
 for start,n in [(1945,102),(1980,59),(1995,35)]:
  mask=(years>=start)&(years<=2023)
  assert len(m[mask])==n*count and (m[mask].groupby('parent_event_key').size()==count).all()
  den=count*(2024-start)
  w=W[mask].sum(axis=0)/den
  ss=out[mask].sum(axis=0)/den
  for k,profile in enumerate('ABC'):
   for cm in range(101):
    for g,x in enumerate(groups):
     rows.append([start,cat,profile,cm,DISTRICT_NAMES[x],ex[g],w[g],ss[cm,k,g]])
 del out,wind,dd,cc,tracks
pd.DataFrame(rows,columns='start catalogue profile cm district exposure wind surge'.split()).to_csv(dest/'district.csv',index=False,float_format='%.16g')
pd.DataFrame(checks,columns='catalogue cm profile events max_abs_error_cny'.split()).to_csv(dest/'checks.csv',index=False)
