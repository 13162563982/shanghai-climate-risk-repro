"""Water lookup change vs shared damage, with standalone wind frozen."""
from pathlib import Path
import sys
J=Path(__file__).resolve().parent
sys.path.insert(0,str(J.parent/'river4'))
from scan import *
from kappa_scan import class_scan
from upgrade_vulnerability import LEGACY_KAPPA, _band
@njit
def split(ix,winds,depth,use,price,floors,prob,new,old,ss,kappas,delta):
 mat=np.zeros((len(kappas),3))
 for i in ix:
  h=depth[i]
  v=winds[i]
  cost=min(floors[i],2. if h>3. else 1.)*price[i]
  raw=LOCAL_RATES[use[i],_band(h)]*cost
  for c,p in ((new[i],1-prob[i]),(old[i],prob[i])):
   if not p:continue
   w=frac(v,c,25.7)
   for j in range(len(kappas)):
    modified=h*(1.+(delta[i] if j==len(kappas)-1 else 0.))*(1.+kappas[j,ss[i]]*w)
    val=LOCAL_RATES[use[i],_band(modified)]*cost
    mat[j,0]+=raw*p
    mat[j,1]+=(val-raw)*p
    mat[j,2]+=val*w*p
 return mat
cfg=class_scan()
names=[x['config'] for x in cfg]+['runoff_and_legacy_kappa']
ks=np.array([[c[k] for k in ('kappa_low','kappa_mid','kappa_high','kappa_nonres')] for c in cfg]+[list(LEGACY_KAPPA)])
r=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
a=r.assets
out=[]
audit=pd.read_csv(J.parent/'kappa_city.csv').set_index(['catalogue','profile','config','start_year'])
for cat in ('native','hourly','n10_s54'):
 tracks,wind,index=cache_input(RUN/'winds',cat)
 keys=[str(t.sid) for t in tracks.data]
 sc='hist_replay' if cat=='native' else 'present_2023_baseline'
 cc=pd.read_parquet(RUN/'loss'/('event_'+cat+'.parquet'))
 for pr,prof in zip('ABC',['nodef','coastal_crest_only','full_defence']):
  def sel(n):return cc[(cc.method==n)&(cc.scenario_id==sc)&(cc.profile==prof)].set_index('event_key').loc[keys]
  m=sel('primary')
  vals=np.zeros((len(keys),len(ks),3))
  for i,t in enumerate(m.TWL_m):
   if t<=0 or m.wet_buildings.iloc[i]==0:continue
   h=r.depths(np.full(len(r.sites),t),t,'connected',pr)
   ix=np.flatnonzero((h>=.10)&(a.domains[4][0]>0))
   vals[i]=split(ix,wind[i,index],h,a.use,a.floor_cost,a.floors,a.p_old,a.new_class,a.old_class,a.ss_class,ks,r.dataset.delta)
  np.testing.assert_allclose(vals[:,0,0],m.base_surge,atol=.01,rtol=1.e-9)
  np.testing.assert_allclose(vals[:,0,2],-m.interaction,atol=.01,rtol=1.e-9)
  aux=cc[(cc.method=='local_runoff_kappa')&(cc.scenario_id==sc)&(cc.profile==prof)]
  if len(aux):np.testing.assert_allclose(vals[:,-1,1]-vals[:,-1,2],sel('local_runoff_kappa').interaction,atol=.01,rtol=1.e-9)
  for yr in [1945,1980,1995]:
   mask=(m.parent_year>=yr)&(m.parent_year<=2023)
   den=(2024-yr)*(11 if cat=='n10_s54' else 1)
   w=m.wind.loc[mask].sum()/den
   for name,(s,g,d) in zip(names,vals[mask].sum(axis=0)/den):
    if name!=names[-1]:
     np.testing.assert_allclose(w+s+g-d,audit.loc[(cat,pr,name,yr)].total_eal_cny_per_year,atol=.01,rtol=1.e-9)
    out.append((cat,yr,pr,name,w,s,g,d))
  print(cat,pr,'verified',len(aux),flush=True)
pd.DataFrame(out,columns='catalogue start profile design wind base depth_change deduction'.split()).to_csv(J/'amplification.csv',index=False,float_format='%.15g')
