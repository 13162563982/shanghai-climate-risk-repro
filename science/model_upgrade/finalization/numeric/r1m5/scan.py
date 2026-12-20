"""Recover stand-alone water damage on the frozen U18 routes using zero wind in the damage kernel only."""
from pathlib import Path
import sys,hashlib
J=Path(__file__).resolve().parent
sys.path.insert(0,str(J.parent/'river4'))
from scan import *
assert sha(J/'protocol.md')=='f8b332243125da027f6d278a24099b779ef97d231d5db3b2ab2d45077919b4d7'
assert sha(D/'extended/asset_routes.npz')=='80ac75ae76bea9f441575a2ec4aec6a07bb9762d50aa03c0dfeba3ba0051ff7f'
r=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
p,d,ids=routes(r)
a=r.assets
groups=list(r.dataset.districts)
city=[];fac=[]
u5=pd.read_csv(RUN/'factorial/city.csv').query("propagation=='connected'").set_index(['catalogue','start_year','onset','curve'])
for cat in ('native','hourly','n10_s54')+CATALOGUES[1:]:
 sc='hist_replay' if cat=='native' else 'present_2023_baseline'
 small=cat in ['native','hourly','n10_s54']
 cc=pd.read_parquet(RUN/'loss'/('event_'+cat+'.parquet'))
 m=cc[(cc.method=='primary')&(cc.scenario_id==sc)&(cc.profile=='nodef')].set_index('event_key')
 lev=m.TWL_m.to_numpy();yr=m.parent_year.to_numpy()
 count=int(cat.split('_')[0][1:])+1 if '_s' in cat else 1
 assert max(lev)<6 and np.isfinite(lev).all() and m.index.is_unique
 # The frozen water stages and storm fields do not change. With zero wind damage,
 # the U18 difference from the nominal river route is a stand-alone water-loss difference.
 out,extra=sweep(lev,np.zeros((len(lev),1)),np.zeros(len(p),dtype=np.int64),ids,p,d,r.z,*r.routes['sea_open'][:2],a.use,a.floor_cost,a.floors,a.district,a.p_old,a.new_class,a.old_class,a.theta,a.ss_class,openpars,pairs,yr,small)
 assert (out[:,13]==0).all()
 base=m.base_surge.to_numpy()
 for start,nf in zip([1945,1980,1995],[102,59,35]):
  mask=(yr>=start)&(yr<=2023)
  assert mask.sum()==nf*count
  den=count*(2024-start)
  sums=(base[mask].sum()+out[mask,:28].sum(axis=(0,2)))/den
  for k,(f,b,l) in enumerate(openpars[:-1]):
   city.append((cat,start,f,int(b),int(l),sums[k]))
  if small:
   name='expanded' if count>1 else cat
   for tid,t in enumerate([23.,25.7,28.5]):
    for ci,c in enumerate(['Tu','legacy_scaled','legacy_unscaled']):
     orig=u5.loc[name,start,t,c]
     for k,(f,b,l) in enumerate(openpars[:-1]):
      ss=orig.base_surge+extra[[1945,1980,1995].index(start),k,tid,ci]/den
      if ci==0:np.testing.assert_allclose(sums[k],ss,atol=.01,rtol=1e-9)
      fac.append((name,start,t,c,f,int(b),int(l),ss))
 print(cat,'ok',flush=True)
for nm,rows,cols in [('water',city,'catalogue start full cap decay base'),('water_factorial',fac,'catalogue start wind_onset curve full cap decay base')]:
 pd.DataFrame(rows,columns=cols.split()).to_csv(J/(nm+'.csv'),index=False,float_format='%.15g')
