"""Offline sensitivity on the frozen routes. Aggregates only are distributable."""
from pathlib import Path
import sys,inspect,hashlib,json,itertools,time,argparse
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D.parent))
from response_m3_scan import RUN,UPSTREAM,ROOT,CATALOGUES,Replay,cache_input,sha,DISTRICT_NAMES
import numpy as np,pandas as pd
from numba import njit
import upgrade_inundation as ui
from upgrade_vulnerability import _band,_legacy_rate,LOCAL_RATES,WIND_HALF
import math
assert sha(D/'protocol.md')=='2513cb98c9411aa285aebb718bb867320d2926953843420de9b2b150ae456c7c'
openpars=np.array(list(itertools.product([3.53,4.03,4.53],[2500.,5000.,10000.],[900.,1500.,3000.]))+[(4.04,5000.,1500.)])
pairs=np.array([(t,f,r,l) for t in [2.36,2.86,3.36] for f,r,l in openpars[:-1]]+[(2.87,4.04,5000.,1500.)])
def extend():
 # Execute the original grid builder, changing only the post-route length filter.
 text=inspect.getsource(ui.build)
 assert text.count('river,5000.,')==2
 exec(text.replace('river,5000.,','river,10000.,'),ui.__dict__)
 ui.build(UPSTREAM,D/'extended',150)
def routes(r):
 with np.load(D/'extended/asset_routes.npz') as m:
  idx=pd.Index(m['building_id']).get_indexer(r.dataset.b.index.astype(str))
  assert idx.min()>=0
  z=m['z'][idx]
  np.testing.assert_equal(z,r.z)
  p=m['river_open_pass'][idx]
  d=m['river_open_distance'][idx]
  for a,b in zip((p,d),r.routes['river_open'][:2]):np.testing.assert_equal(np.where(d<=5000,a,np.inf),b)
  np.testing.assert_equal(np.maximum(np.where(d<=5000,p,np.inf),2.86),r.routes['river_crest'][0])
  ids=np.flatnonzero((r.assets.domains[4][0]>0)&(d<=10000))
  ids=ids[np.argsort(p[ids])]
  print('extended, <=5km, <=4.494km',len(ids),(d[ids]<=5000).sum(),(d[ids]<=4493.6).sum(),flush=True)
  return p,d,ids
@njit
def frac(v,c,t):
 if v<=t:return 0.
 q=((v-t)/(WIND_HALF[c]-t))**3
 return q/(1.+q)
@njit
def resp(x,a,b):
 u=min(1.,max(0.,(x-a)/(b-a)))
 return u*u*(3.-2.*u)
@njit
def depth(h,x):
 return min(h,x) if h>=.10 and x>=.10 else 0.
@njit
def sweep(levels,winds,index,ids,p,d,z,sp,sd,use,price,floors,dist,prob,new,old,theta,ss,opc,cp,years,fact):
 # A is a delta from its audited baseline where the river can change max(sea,river).
 # B and C are reconstructed directly. Coastal overtopping is absent at W<6.
 n=len(levels)
 out=np.zeros((n,2*len(opc)+len(cp),16))
 extra=np.zeros((3,len(opc),3,3))
 for i in range(n):
  w=levels[i]
  if w<=0 or resp(w,0.,3.53)*2.<.10:continue
  op=np.zeros((len(opc),67))
  cl=np.zeros((len(cp),67))
  for k,(f,b,l) in enumerate(opc):
   for j in range(67):
    if j*150<=b:op[k,j]=2.*np.exp(-j*150./l)*resp(w,0.,f)
  if w>=2.46:
   for k,(t,f,b,l) in enumerate(cp):
    for j in range(67):
     if j*150<=b:cl[k,j]=min(w-t,2.*np.exp(-j*150./l)*resp(w,t,f))
  reach=min(45000.,max(500.,w/.0001))
  for a in ids:
   if p[a]>=w:break
   av=w-z[a]
   if av<.10:continue
   j=int(d[a]/150.)
   if op[8,j]<.10:continue
   g=dist[a]
   v=winds[i,index[a]]
   cost=price[a]
   ww=(1-prob[a])*frac(v,new[a],25.7)+prob[a]*frac(v,old[a],25.7)
   weight=cost*(1.-ww)
   sea=depth(1.e9,av*np.exp(-3.*sd[a]/reach)) if sp[a]<w and sd[a]<=reach else 0.
   base=max(sea,depth(av,op[13,j]))
   rate0=LOCAL_RATES[use[a],_band(base)] if base>=.1 else 0.
   for k in range(len(opc)):
    h=depth(av,op[k,j])
    rr=LOCAL_RATES[use[a],_band(h)] if h>=.1 else 0.
    out[i,k+len(opc),g]+=rr*weight
    ha=max(sea,h)
    if ha==base:continue
    ra=LOCAL_RATES[use[a],_band(ha)] if ha>=.1 else 0.
    out[i,k,g]+=(ra-rate0)*weight
    if fact and 1945<=years[i]<=2023:
     de=theta[a]*floors[a]*((_legacy_rate(ha,ss[a]) if ha>=.1 else 0.)-(_legacy_rate(base,ss[a]) if base>=.1 else 0.))
     for tid,t in enumerate((23.,25.7,28.5)):
      remain=cost*(1.-(1-prob[a])*frac(v,new[a],t)-prob[a]*frac(v,old[a],t))
      for m,s in enumerate((1945,1980,1995)):
       if years[i]>=s:
        extra[m,k,tid,0]+=remain*(ra-rate0)
        extra[m,k,tid,1]+=remain*de
        extra[m,k,tid,2]+=remain*de/.176
   if w>=2.46:
    for k in range(len(cp)):
     h=depth(av,cl[k,j])
     if h>=.10:out[i,k+2*len(opc),g]+=LOCAL_RATES[use[a],_band(h)]*weight
 return out,extra
def run():
 tic=time.time()
 if '--reuse' not in sys.argv:extend()
 r=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
 p,d,ids=routes(r)
 a=r.assets
 groups=list(r.dataset.districts)
 city=[]; districts=[]; fac=[];check=[]
 u5=pd.read_csv(RUN/'factorial/city.csv').query("propagation=='connected'").set_index(['catalogue','start_year','onset','curve'])
 for cat in ('native','hourly','n10_s54')+CATALOGUES[1:]:
  tracks,wind,ix=cache_input(RUN/'winds',cat)
  keys=[str(t.sid) for t in tracks.data]
  scenario='hist_replay' if cat=='native' else 'present_2023_baseline'
  small=cat in ['native','hourly','n10_s54']
  dd=pd.read_parquet(RUN/'loss'/('district_'+cat+'.parquet'))
  cc=pd.read_parquet(RUN/'loss'/('event_'+cat+'.parquet'))
  count=int(cat.split('_')[0][1:])+1 if '_s' in cat else 1
  for off,method in ([(0,'primary'),(1,'stage_higher_1m')] if small else [(0,'primary')]):
   sel=dd[(dd.method==method)&(dd.scenario_id==scenario)].copy()
   sel['ss']=sel.base_surge+sel.interaction
   def arr(profile,col='ss'):return sel[sel.profile==profile].pivot(index='event_key',columns='district',values=col).loc[keys,groups].to_numpy()
   m=cc[(cc.method==method)&(cc.scenario_id==scenario)&(cc.profile=='nodef')].set_index('event_key').loc[keys]
   lev=m.TWL_m.to_numpy();yr=m.parent_year.to_numpy()
   assert max(lev)<6 and np.isfinite(lev).all()
   out,extra=sweep(lev,wind,ix,ids,p,d,r.z,*r.routes['sea_open'][:2],a.use,a.floor_cost,a.floors,a.district,a.p_old,a.new_class,a.old_class,a.theta,a.ss_class,openpars,pairs,yr,small and off==0)
   vals=[out[:,:28],out[:,28:56],out[:,56:]]
   base=arr('nodef')
   vals[0][:]+=base[:,None,:]
   vwind=arr('nodef','wind')
   for vv,pf,k in zip(vals,['nodef','coastal_crest_only','full_defence'],[13,13,40]):
    orig=arr(pf)
    np.testing.assert_allclose(vv[:,k],orig,atol=.002,rtol=1e-10)
    np.testing.assert_allclose(vv[:,k].sum(axis=1),arr(pf,'total').sum(axis=1)-vwind.sum(axis=1),atol=.02,rtol=1e-10)
    check.append((cat,off,pf,len(lev),float(abs(vv[:,k]-orig).max())))
    assert vv.min()>-.002
    vv[abs(vv)<.0001]=0.
   assert np.all(vals[0]+.01>=vals[1])
   assert np.all(vals[1][:,list(range(27))*3+[27]]+.01>=vals[2])
   for start,nf in zip([1945,1980,1995],[102,59,35]):
    mask=(yr>=start)&(yr<=2023)
    assert mask.sum()==nf*count
    den=count*(2024-start)
    winds=vwind[mask].sum(axis=0)/den
    exposure=a.domains[4][1].sum(axis=1)
    for profile,vv,par in zip('ABC',vals,[np.column_stack([np.zeros(28),openpars])]*2+[pairs]):
     sums=vv[mask].sum(axis=0)/den
     wet=(vv[mask].sum(axis=2)>.001).sum(axis=0)
     for k,(t,f,b,l) in enumerate(par):
      meta=(cat,off,start,profile,t,f,int(b),int(l))
      city.append((*meta,int(mask.sum()),int(wet[k]),winds.sum(),sums[k].sum()))
      for j,x in enumerate(groups):districts.append((*meta,DISTRICT_NAMES[x],exposure[j],winds[j],sums[k,j]))
    if small and off==0:
     name='expanded' if count>1 else cat
     for tid,t in enumerate([23.,25.7,28.5]):
      for ci,c in enumerate(['Tu','legacy_scaled','legacy_unscaled']):
       orig=u5.loc[name,start,t,c]
       for k,(f,b,l) in enumerate(openpars):
        ss=orig.surge+extra[[1945,1980,1995].index(start),k,tid,ci]/den
        assert ss>=-.01
        fac.append((name,start,t,c,f,int(b),int(l),orig.wind,ss))
   print(cat,off,'verified',round(time.time()-tic,2),flush=True)
 cols='catalogue offset start profile onset full cap decay'.split()
 for name,rows,fields in [('city',city,cols+['events','positive','wind','surge']),('district',districts,cols+['district','exposure','wind','surge']),('factorial',fac,'catalogue start wind_onset curve full cap decay wind surge'.split()),('checks',check,'catalogue offset profile events max_abs_CNY'.split())]:
  pd.DataFrame(rows,columns=fields).to_csv(D/(name+'.csv'),index=False,float_format='%.15g')
 print('completed in',time.time()-tic,flush=True)
if __name__=='__main__':run()