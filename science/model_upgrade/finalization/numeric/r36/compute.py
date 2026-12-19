"""Paired exposure stress tests. Author-side restricted inputs. Run after overlay.py."""
import math,os,sys,itertools
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3];W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream'
A=R/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/assets'
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_losses import Replay,cache_input
from upgrade_vulnerability import _legacy_rate,_band,LOCAL_RATES,WIND_HALF
from physical import PROFILES,DISTRICT_NAMES
from numba import njit
assert os.environ['R05_NETWORK']=='disabled'
from pathlib import Path
P=J.parent/'r35'
D=J/'damage'
@njit
def kernel(w,h,ix,d,unit,storey,use,cls,age,theta,ss,mat,npf,nw):
 z=np.zeros((npf,16,nw+1,25))
 layers=np.zeros((4,16,2))
 x=np.zeros(nw+1);y=np.zeros(25)
 for i in ix:
  j=d[i];v=w[i];g=h[i]
  for k in range(npf):
   if unit[i,k]<=0:continue
   p=age[i,k];c=cls[i,k];f=storey[i];val=f*unit[i,k]
   x[:]=0.;y[:]=0.
   if v>23.:
    for l in range(nw):
     t=(25.7,23.,28.5)[l//7]
     if v<=t:continue
     a=l%7
     for old in range(2):
      wt=p if old else 1.-p
      if wt==0:continue
      half=WIND_HALF[c-old]
      if a==1:half=112.8
      if a==2:half=(half+112.8)/2
      if a==3:half=80.2
      r=(v-t)/(half-t)
      b=r**3
      if a==4:b=r*r
      if a==5:b=r**4
      x[l]+=wt*(1.-math.exp(-math.log(2.)*b) if a==6 else b/(1.+b))
     z[k,j,l,0]+=val*x[l]
   if g>=.1:
    for u in range(4):
     depth=g-(0.,.15,.30,.50)[u]
     if depth<.1:continue
     floor=min(f,2. if depth>3. else 1.)/f
     rr=_legacy_rate(depth,ss[i])
     for a in range(3):
      rate=LOCAL_RATES[use[i,k],_band(depth)] if a==0 else (rr if a==1 else rr/.176)
      for b in range(2):
       col=1+u*6+a*2+b
       y[col]=val*rate*(theta[i] if b else floor)
       z[k,j,nw,col]+=y[col]
       if v>23.:
        for l in range(nw):z[k,j,l,col]+=y[col]*x[l]
   if k==0:
    layers[mat[i],j,0]+=val*x[0];layers[mat[i],j,1]+=y[1]*(1-x[0])
 return z,layers
def main():
 D.mkdir(exist_ok=True)
 model=Replay(SimpleNamespace(work=W,upstream=U));a=model.dataset;b=a.b;asset=model.assets
 raw=pd.read_parquet(A/'assets.parquet')
 ix=pd.Index(raw.building_id).get_indexer(b.index)
 assert min(ix)>=0 and np.all(raw.use.to_numpy()[ix]==b.use.to_numpy())
 flags=np.load(P/'flags.npz')
 tag=flags['target'][ix];ind=flags['industrial'][ix]
 costs=pd.read_csv(A/'valuation_source_ledger.csv').set_index('use').loc[['Residence','Office','Business','Industry']].center_CNY_m2.to_numpy()
 u=a.use;dom=u<4;off=u==1;order=[DISTRICT_NAMES[d] for d in a.districts]
 matnames=['Reinforced concrete','M','Steel','Wood']
 mat=pd.Categorical(raw.structure.to_numpy()[ix],categories=matnames).codes.copy()
 assert mat.min()>=0 and dom.sum()==555111
 names=['base','tagged','zone','stock'];n=len(names)
 use=np.tile(u[:,None],(1,n));keep=(tag>=0)&dom
 use[keep,1]=tag[keep];use[ind&off,2]=3;use[~dom]=0
 assert ((use[dom,1]!=u[dom]).sum(),(use[dom,2]!=u[dom]).sum())==(1694,35984)
 unit=costs[use]*np.where(use==0,a.foot[:,None],np.minimum(5000,a.foot[:,None]))
 unit[~dom]=0
 df=pd.read_csv(P/'portfolio/strata.csv')
 ratio=df.pivot(index='district',columns='design',values='ratio').loc[order].to_numpy()
 unit[:,3]*=ratio[a.dist,use[:,3]]
 fl=asset.floors
 cls=np.where(use!=0,5,np.where(fl[:,None]<=6,1,np.where(fl[:,None]<=30,3,4)))
 cls[~np.isfinite(a.height)[:,None]&(use==0)]=3
 age=np.where((cls<4)&np.isfinite(a.height)[:,None],b.old_cmab.fillna(b.old_community).fillna(False).to_numpy(dtype=float)[:,None],0.)
 np.testing.assert_allclose(cls[dom,0],asset.new_class[dom]);np.testing.assert_allclose(age[dom,0],asset.p_old[dom])
 np.testing.assert_allclose(unit[:,0]*fl,asset.value*dom)
 raw=raw.iloc[ix].iloc[dom].copy()
 raw['district']=[order[i] for i in a.dist[dom]]
 raw['era']=np.where(raw.age_year.isna(),'unknown',np.where(raw.age_year<=2001,'through2001','after2001'))
 for field in ('use','era','district'):
  raw.groupby([field,'structure'],observed=True).value_rebuild_2019.agg(['size','sum']).reset_index().to_csv(J/f'material_{field}.csv',index=False)
 exposure=pd.DataFrame({'district':order,**{name:np.bincount(a.dist,weights=unit[:,k]*fl) for k,name in enumerate(names)}})
 exposure.to_csv(D/'capital.csv',index=False)
 rows=[];family=[];layers=[]
 for cat,sc in [('native','hist_replay'),('hourly','present_2023_baseline'),('n10_s54','present_2023_baseline')]:
  tracks,winds,index=cache_input(W/'winds',cat)
  ids=np.array([str(t.sid) for t in tracks.data]);yrs=np.array([int(x[:4]) for x in ids])
  e=pd.read_parquet(W/'loss'/f'event_{cat}.parquet').query('method=="primary" and scenario_id==@sc',local_dict={'sc':sc})
  for profile,key in list(PROFILES.items())+[('nodef','L')]:
   stage=e.loc[e.profile==profile].set_index('event_key').TWL_m
   npf=4 if key=='A' else 1;nw=21
   out=np.zeros((3,npf,16,nw+1,25));ly=np.zeros((3,4,16,2));fam={}
   for i in np.flatnonzero(yrs<=2023):
    twl=stage.loc[ids[i]];w=winds[i,index]
    h=model.depths(np.full(len(model.sites),twl),twl,'legacy' if key=='L' else 'connected','A' if key=='L' else key)
    z,l=kernel(w,h,np.flatnonzero(dom&((w>23.)|(h>=.10))),a.dist,unit,fl,use,cls,age,asset.theta,asset.ss_class,mat,npf,nw)
    y=int(yrs[i]>=1980)+int(yrs[i]>=1995)
    out[y]+=z;ly[y]+=l
    if key in ['A','L'] and cat!='hourly':
     parent=ids[i].split('_gen')[0]
     if parent not in fam:fam[parent]=np.zeros((nw+1,25))
     fam[parent]+=z[0].sum(axis=0)
   for parent,block in fam.items():
    for m in range(22):
     if block[m].any():family.append([cat,key,parent,m,*block[m]])
   for yi,y in enumerate([1945,1980,1995]):
    for j,d in enumerate(order):
     if key=='A':
      for k,na in enumerate(matnames):layers.append([cat,y,d,na,*ly[yi,k,j]])
     for k in range(npf):
      for m in range(22):
       rows.append([cat,key,y,names[k],d,m,*out[yi,k,j,m]])
   print(cat,key,len(rows),flush=True)
 for name,head,data in [('loss',['cat','profile','era','portfolio','district','m'],rows),('families',['cat','profile','parent','m'],family)]:
  pd.DataFrame(data,columns=head+['wind']+[f'h{a}' for a in range(24)]).to_csv(D/(name+'.csv.gz'),compression={'method':'gzip','mtime':0},index=False)
 pd.DataFrame(layers,columns=['cat','era','district','material','wind','water']).to_csv(J/'materials.csv',index=False)
if __name__=='__main__':main()