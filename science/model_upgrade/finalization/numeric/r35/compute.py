"""Paired exposure stress tests. Author-side restricted inputs. Run after overlay.py."""
import os,sys,itertools
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3];W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream'
A=R/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/assets'
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_losses import Replay,cache_input
from upgrade_vulnerability import _band,LOCAL_RATES,WIND_HALF
from physical import PROFILES,DISTRICT_NAMES
from numba import njit
assert os.environ['R05_NETWORK']=='disabled'
@njit
def event(ix,wind,h,d,unit,storey,use,cls,age):
 out=np.zeros((unit.shape[1],16,2))
 for i in ix:
  r=np.zeros(6)
  if wind[i]>25.7:
   for c in range(6):
    x=((wind[i]-25.7)/(WIND_HALF[c]-25.7))**3
    r[c]=x/(1+x)
  j=d[i];band=_band(h[i]);wet=2 if h[i]>3 else 1
  for k in range(unit.shape[1]):
   c=cls[i,k];p=age[i,k]
   w=r[c] if c>=4 else (1-p)*r[c]+p*r[c-1]
   out[k,j,0]+=unit[i,k]*storey[i,k]*w
   if h[i]>=.1:out[k,j,1]+=unit[i,k]*min(wet,storey[i,k])*LOCAL_RATES[use[i,k],band]*(1-w)
 return out
def main():
 model=Replay(SimpleNamespace(work=W,upstream=U));a=model.dataset;b=a.b
 raw=pd.read_parquet(A/'assets.parquet')
 ix=pd.Index(raw.building_id).get_indexer(b.index)
 assert min(ix)>=0 and np.all(raw.use.to_numpy()[ix]==b.use.to_numpy())
 flags=np.load(J/'flags.npz')
 tag=flags['target'][ix];ind=flags['industrial'][ix];hom=flags['residential'][ix]
 edge=pd.read_parquet(A/'asset_spatial_checks.parquet').set_index('building_id').loc[b.index].district_nearest_fallback.to_numpy()
 tail=pd.read_parquet(A/'price_tail_district_replacement.parquet').set_index('building_id').market_2019_outlier_to_district
 costs=pd.read_csv(A/'valuation_source_ledger.csv').set_index('use').loc[['Residence','Office','Business','Industry']]
 u=a.use;dom=u<4;off=u==1;res=u==0
 core=b.source_file.str.contains('shanghai').to_numpy()
 assert dom.sum()==555111 and core.sum()==471297
 names=['primary','no_tiny','no_edge','core','floor28','floor33','by_use','cap25','cap100','no_cap','tagged','tags3','tags7','industrial_zone','housing_zone','office_industry','office_retail','home_office','office_home','low','high','listing','district','city','trim','fixed9800','retail9800','age_reverse','industry_shell']
 names+=['joint'+''.join(map(str,v)) for v in itertools.product(range(2),repeat=6)]
 n=len(names);unit=np.zeros((len(b),n));fl=np.zeros_like(unit,dtype=np.int16);use=np.zeros_like(unit,dtype=np.int8);cls=use.copy();age=unit.copy()
 exp=[];order=[DISTRICT_NAMES[d] for d in a.districts]
 for k,name in enumerate(names):
  fh,cap,drop,rev,high,swap=map(int,name[5:]) if name.startswith('joint') else [0]*6
  v=u.copy()
  if name in ('tagged','tags3','tags7'):
   lab=tag if name=='tagged' else flags[name][ix];v[(lab>=0)&dom]=lab[(lab>=0)&dom]
  if name=='industrial_zone' or swap:v[ind&off]=3
  if name=='housing_zone':v[hom&off]=0
  if name=='office_industry':v[off]=3
  if name=='office_retail':v[off]=2
  if name=='home_office':v[res]=1
  if name=='office_home':v[off]=0
  v[~dom]=0
  keep=dom.copy()
  if drop or name=='core':keep &=core
  if name=='no_tiny':keep &= a.foot>=1.
  if name=='no_edge':keep &= ~edge
  limit={'cap25':2500,'cap100':10000,'no_cap':np.inf}.get(name,np.inf if cap else 5000)
  ft=np.where(v==0,a.foot,np.minimum(a.foot,limit))
  height=np.take([3.,3.6,4.,6.],v) if name=='by_use' or fh else {'floor28':2.8,'floor33':3.3}.get(name,3.)
  floors=np.maximum(1,np.ceil(np.nan_to_num(a.height)/height))
  if name=='industry_shell':floors[v==3]=1
  c=np.where(v!=0,5,np.where(floors<=6,1,np.where(floors<=30,3,4)))
  c[(v==0)&~np.isfinite(a.height)]=3
  cm,co=b.old_cmab,b.old_community
  old=(co.fillna(cm) if rev or name=='age_reverse' else cm.fillna(co)).fillna(False).to_numpy(dtype=float)
  old[(c>=4)|~np.isfinite(a.height)]=0
  rate='center'
  if name in ('low','high'):rate=name
  if name.startswith('joint'):rate='high' if high else 'low'
  price=costs[rate+'_CNY_m2'].to_numpy()[v]
  if name in ('listing','district','city','trim'):
   price[res]=b[{'district':'market_district2019','city':'market_city2019'}.get(name,'market2019')].to_numpy()[res]
   if name=='trim':
    jj=b.index.get_indexer(tail.index);assert min(jj)>=0 and res[jj].all()
    price[jj]=tail.to_numpy()
  if name=='fixed9800':price[~res]=9800
  if name=='retail9800':price[v==2]=9800
  price[~keep]=0;val=ft*price*floors
  assert np.isfinite(val).all()
  unit[:,k]=ft*price;fl[:,k]=floors;use[:,k]=v;cls[:,k]=c;age[:,k]=old
  if not k:
   np.testing.assert_allclose(val,model.assets.value*dom)
   np.testing.assert_allclose(old[dom],model.assets.p_old[dom])
  for j,d in enumerate(order):
   m=(a.dist==j)&keep
   exp.append([name,d,m.sum(),((v!=u)&m).sum(),val[m].sum(),(ft[m]*floors[m]).sum()])
 print('cases',n,flush=True)
 pd.DataFrame(exp,columns=['design','district','n','changed','value','area']).to_csv(J/'basis.csv',index=False)
 rows=[]
 for cat,sc in [('native','hist_replay'),('hourly','present_2023_baseline'),('n10_s54','present_2023_baseline')]:
  tracks,winds,index=cache_input(W/'winds',cat)
  ids=np.array([str(t.sid) for t in tracks.data]);yrs=np.array([int(x[:4]) for x in ids])
  e,d=[pd.read_parquet(W/'loss'/f'{s}_{cat}.parquet').query('method=="primary" and scenario_id==@sc',local_dict={"sc":sc}) for s in ('event','district')]
  for profile,key in PROFILES.items():
   stage=e.loc[e.profile==profile].set_index('event_key').TWL_m
   di=d.loc[d.profile==profile]
   expected=np.stack([di.pivot(index='event_key',columns='district',values=x).loc[ids[yrs<=2023],a.districts].to_numpy() for x in ['wind','base_surge','interaction']],axis=2)
   out=np.zeros((3,n,16,2))
   for j,i in enumerate(np.flatnonzero(yrs<=2023)):
    twl=stage.loc[ids[i]];w=winds[i,index];h=model.depths(np.full(len(model.sites),twl),twl,'connected',key)
    z=event(np.flatnonzero(dom&((w>25.7)|(h>=.10))),w,h,a.dist,unit,fl,use,cls,age)
    np.testing.assert_allclose(z[0],np.column_stack((expected[j,:,0],expected[j,:,1:].sum(axis=1))),atol=.002,rtol=1.e-10)
    out[int(yrs[i]>=1980)+int(yrs[i]>=1995)]+=z
   for yi,y in enumerate([1945,1980,1995]):
    for k,name in enumerate(names):
     for j,dist in enumerate(order):rows.append([cat,key,y,name,dist,*out[yi,k,j]])
   print(cat,key,len(rows),flush=True)
 pd.DataFrame(rows,columns=['catalogue','profile','era','design','district','wind','water']).to_csv(J/'loss.csv.gz',index=False,compression={'method':'gzip','mtime':0})
if __name__=='__main__':main()
