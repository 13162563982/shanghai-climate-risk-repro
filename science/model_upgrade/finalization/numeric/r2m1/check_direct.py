from pathlib import Path
import sys,argparse,json,time
J=Path(__file__).resolve().parent
sys.path.insert(0,str(J.parent))
from response_m3_scan import Replay,cache_input,RUN,UPSTREAM,sha,DISTRICT_NAMES,mean_depth
import pandas as pd,numpy as np
from upgrade_vulnerability import _band,WIND_HALF,LOCAL_RATES,USE_NAMES
assert sha(J/'protocol.md')=='8943cbc0d7138aa532cbe0551303696ef8fbe201b6085fd4bb714338bc6bb893'
dest=J/('repeat' if '--repeat' in sys.argv else 'aggregate')
dest.mkdir(exist_ok=True)
r=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
a=r.assets;groups=list(r.dataset.districts)
ok=a.domains[4][0]>0
assert ok.sum()==555111
names=dict(zip('2018199N18128 2018218N18134 2018226N23128 2019214N15134 2021197N17135 2022247N26147'.split(),'Ampil Yagi Rumbia Lekima In-fa Muifa'.split()))
checks=[];rows=[];tr=[];sets={};details=[];rates=[]
for cat in ['native','n10_s54']:
 tracks,wind,ix=cache_input(RUN/'winds',cat)
 keys=[str(q.sid) for q in tracks.data]
 sc='hist_replay' if cat=='native' else 'present_2023_baseline'
 cc=pd.read_parquet(RUN/'loss'/('event_'+cat+'.parquet'))
 dd=pd.read_parquet(RUN/'loss'/('district_'+cat+'.parquet'))
 dd=dd[(dd.scenario_id==sc)&(dd.method=='primary')].copy()
 dd['surge']=dd.base_surge+dd.interaction
 def arr(p,col):return dd[dd.profile==p].pivot(index='event_key',columns='district',values=col).loc[keys,groups].to_numpy()
 m=cc[(cc.method=='primary')&(cc.scenario_id==sc)&(cc.profile=='nodef')].set_index('event_key').loc[keys]
 lev=m.TWL_m.to_numpy();years=m.parent_year.to_numpy()
 assert np.isfinite(lev).all() and max(lev)<2.86
 def damage(i,h):
  idx=np.flatnonzero(ok&(h>=.1))
  z=h[idx]
  u=a.use[idx]
  vel=wind[i,ix[idx]]
  def frac(c):
   q=(np.maximum(vel-25.7,0)/(WIND_HALF[c[idx]]-25.7))**3
   return q/(1+q)
  wd=(1-a.p_old[idx])*frac(a.new_class)+a.p_old[idx]*frac(a.old_class)
  cost=a.floor_cost[idx]*np.minimum(a.floors[idx],np.where(z>3,2.,1.))
  assert (cost<=a.value[idx]+1e-4).all()
  rate=LOCAL_RATES[u,np.searchsorted([.5,1,1.5,2,2.5,3.0000000000000004],z,side='right')]
  return idx,z,cost,wd,rate
 for k,p in enumerate(['nodef','coastal_crest_only','full_defence']):
  pr='ABC'[k]
  expect=arr(p,'surge')
  for i,key in enumerate(keys):
   if years[i]>2023:continue
   special=cat=='native' and key in names
   for cm in ([-5,0,5] if special else [0]):
    level=lev[i]+cm/100
    stage=np.full(len(r.sites),level)
    if k==2:h=np.zeros(len(ok))
    else:h=r.depths(stage,level,'connected',pr)
    idx,z,cost,wd,rate=damage(i,h)
    remain=cost*(1-wd)
    vals=remain*rate
    district=np.bincount(a.district[idx],weights=vals,minlength=16)
    if cm==0:
     err=np.max(abs(district-expect[i]))
     assert err<.002,(key,pr,err)
     checks.append((cat,key,pr,err))
     for rr in np.unique(rate):
      rates.append((cat,key,years[i],pr,round(rr,3),remain[rate==rr].sum()))
    if special:
     ref=r.depths(stage,level,'connected',pr)
     np.testing.assert_array_equal(ref,h)
     D=a.evaluate(wind[i,ix],ref,family='tu',threshold=25.7).sum(axis=1)
     np.testing.assert_allclose(D[:,2]+D[:,3],district,rtol=1e-10,atol=.002)
     sea=mean_depth(stage,r.z,*r.routes['sea_open'],0,-np.inf) if k==0 else np.zeros(len(ok))
     river=mean_depth(stage,r.z,*r.routes['river_open'],1,-np.inf) if k<2 else np.zeros(len(ok))
     np.testing.assert_array_equal(h,np.maximum(sea,river))
     bysea=vals[sea[idx]>river[idx]].sum()
     byriver=vals[sea[idx]<river[idx]].sum()
     both=vals[sea[idx]==river[idx]].sum()
     tr.append((names[key],key,pr,cm,level,len(idx),min(z,default=0),max(z,default=0),np.sum(z<.5),np.sum(cost*rate),np.sum(cost*rate*wd),vals.sum(),bysea,byriver,both,DISTRICT_NAMES[groups[district.argmax()]] if len(idx) else 'none',district.max()))
     if cm==0 and k==0:
      sets[names[key]]=idx
      for j,b in enumerate(idx):details.append((names[key],b,z[j],a.use[b],rate[j],cost[j],wd[j],vals[j],r.z[b]))
 print(cat,len(checks),flush=True)
for n in ['In-fa','Lekima']:
 np.testing.assert_array_equal(sets['Yagi'],sets[n])
pd.DataFrame(details,columns='name internal_index depth use rate floor_value wind_fraction net ground'.split()).to_csv(dest/'private.csv',index=False)
pd.DataFrame(rates,columns='catalogue event year profile rate remaining_floor_value'.split()).to_csv(dest/'rates.csv',index=False,float_format='%.16g')
pd.DataFrame(tr,columns='name event profile cm level wet min_depth max_depth band1 gross deduction surge coast river tie lead_district district_surge'.split()).to_csv(dest/'trace.csv',index=False,float_format='%.16g')
pd.DataFrame(checks,columns='catalogue event profile max_error'.split()).to_csv(dest/'checks.csv',index=False)
print('done',max(x[-1] for x in checks))