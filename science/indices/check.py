"""Independent arithmetic checks. Does not import simulate.py or the portable reducer."""
from pathlib import Path
import math,sys,hashlib,os,json,tempfile,shutil,subprocess
A=Path(__file__).resolve().parent
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'): os.environ[key]='1'
P=A/'public';Q=A/'recomputed';ROOT=A.parent;I=ROOT/'model_upgrade/run/indices'
import pandas as pd,numpy as np
from scipy.stats import poisson,rankdata,spearmanr
def table(path):return pd.read_csv(path,float_precision='round_trip')
def read(name):return table(Q/(name+'.csv'))
def sha(n):return hashlib.sha256(n.read_bytes()).hexdigest()
cl=table(P/'catalogues.csv.gz');dr=table(P/'drifts.csv.gz')
hp=table(P/'housing.csv.gz');hist=table(P/'history.csv')
events=table(P/'events.csv.gz')
main=read('catalogue_indices');tails=read('housing_tail');temp=read('trend_sensitivity')
marg=read('annual_and_cap');detail=read('shortfall');ea=read('residential')
results={}
def check(label,x,y,tol=2e-6):
 z=float(np.max(np.abs(np.asarray(x)-np.asarray(y))))
 if not z<=tol:raise ValueError((label,z,tol))
 results[label]=max(z,results.get(label,0.))
def original():
 e=table(I/'endpoints.csv')
 for b,key in [('dynamic_ev','legacy'),('neutral_hazard_drift','common_drift'),('fixed_ev','fixed_city')]:
  c=e.query('branch==@b')
  for row in c.itertuples():
   if key!='legacy' and row.variant!='pure':continue
   sc='ref' if row.scenario=='baseline' else row.scenario;n=row.n_paths;seed=row.seed
   t=main if key=='legacy' and row.variant=='pure' else tails if key=='legacy' else temp
   x=t[(t.seed==seed)&(t.n==n)&(t.scenario==sc)&(t.case==key)&(t.housing==row.variant)&(t.profile=='C')&(t.pairing=='rematched')]
   assert len(x)==1
   for outcome in ['CRI','HSI','CCHI']:
    for q in (10,50,90):
     check('production_'+outcome,x[outcome+str(q)].iloc[0],getattr(row,outcome+'_p'+str(q)),1e-5)
   check('production_target',x.target.iloc[0],row.target_rho,1e-9)
   check('production_achieved',x.mean_rho.iloc[0],row.achieved_rho,1e-9)
 raw=table(I/'history.csv').query("branch=='dynamic_ev'")
 for k in ('H','E','V'):check('production_'+k,raw[k],hist[k],1e-10)
 check('production_C_loss',raw.loss,hist.native_C_loss,1e-3)
 check('production_housing',table(I/'historical_housing.csv').pure,hist.price_HSI.dropna(),1e-5)
def audit():
 assert len(main)==450 and len(tails)==2700 and len(marg)==150 and len(temp)==1710
 # Annual EAL calculated directly by parent totals with equal mass assigned to years.
 for r in ea.itertuples():
  d=events[(events.cat==r.catalogue)&(events.pr==r.profile)&(events.sc==r.scenario)]
  x=d.groupby('fam').mean(numeric_only=True)
  check('city_EAL',x.total.sum()/79,r.city_EAL,.05)
  check('residential_EAL',x.residential_loss.sum()/79,r.residential_EAL,.05)
  check('water',x.residential_net_water.sum()/79,r.net,.001)
  v=d[d.year>=2019]
  z=v.residential_loss.values/v.residential_exposure.values
  # Tail average using the minimization identity for expected shortfall.
  k=np.quantile(z,.95,method='inverted_cdf')
  direct=k+np.maximum(0,z-k).mean()/.05
  ref=detail[(detail.catalogue==r.catalogue)&(detail.profile==r.profile)&(detail.scenario==r.scenario)].iloc[0]
  check('event_ES',direct,ref.raw_forced,1e-12)
  check('ES_anchor',ref.anchor,ref['first'],1e-15)
 # Regenerate all 2050 event amounts without sampling from an event-level precomputed answer.
 base=events.query("cat=='native' and pr=='C' and sc=='ref'")
 st=events.query("cat=='perturbed' and pr=='C' and sc=='ref'")
 for seed in sorted(cl.seed.unique()):
  u=np.random.default_rng([seed,510,11]).uniform(size=(1000,324))
  takes=[]
  for month,t in base.groupby('month'):
   arr=poisson.ppf(u[:,month-1::12],len(t)/79).astype(int)
   path,yr=np.unravel_index(np.repeat(np.arange(arr.size),arr.flatten()),arr.shape)
   parents=np.random.default_rng([seed,510,20+month]).choice(t.fam.values,len(path))
   member=np.random.default_rng([seed,510,120+month]).choice(np.arange(11),len(path))
   kept=yr==26
   takes.append(pd.DataFrame(dict(path=path[kept]+1,fam=parents[kept],member=member[kept])))
  y=pd.concat(takes,ignore_index=True)
  for cat in ['native','hourly','perturbed','member']:
   k=cat if cat!='member' else 'perturbed'
   for sc in ['ref','ssp245','ssp585']:
    x=events[(events.cat==k)&(events.pr=='C')&(events.sc==sc)]
    a=y.assign(member=(0 if k!='perturbed' else y.member)).merge(x[['fam','member','total']],on=['fam','member'],validate='m:1',how='left')
    assert a.total.notna().all()
    z=a.groupby('path').total.sum().reindex(range(1,1001),fill_value=0)
    px=cl[(cl.seed==seed)&(cl.scenario==sc)&(cl.case==cat)].sort_values('path')
    check('annual_loss_replay',px.Y2050.values,z.values,.005)
 for x in (main,tails,temp):
  assert (x.CRI10<=x.CRI50).all() and (x.CRI50<=x.CRI90).all()
  assert (x.CCHI10<=x.CCHI50).all() and (x.CCHI50<=x.CCHI90).all()
  assert (x.HSI10<=x.HSI50).all() and (x.HSI50<=x.HSI90).all()
  xr=x.query("pairing=='rematched'")
  check('paired_rank_tolerance',xr.target,xr.mean_rho,.001)
  control=x.set_index(['seed','n','case','housing','profile','pairing','scenario']).CCHI50.unstack()
  for code in ['ssp245','ssp585']:
   ex=x[x.scenario==code].set_index(['seed','n','case','housing','profile','pairing']).CCHI_gap
   check('same_year_gap',ex.sort_index(),(control[code]/control.ref-1).sort_index()*100,1e-7)
  oo=x[x.housing!='dynamic']
  check('constant_marginal',oo.HSI_gap,0.,1e-8)
  check('time_gap',x.from2023,100*(x.CCHI50/x.CCHI2023-1),1e-7)
 # Recover independent path assignment with whitened ranks.
 paths=pd.concat([cl,dr],ignore_index=True)
 def perm(x,y,t):
  a,b=rankdata(x),rankdata(y)
  a=(a-a.mean())/a.std();b=(b-b.mean())/b.std()
  residual=b-a*np.dot(a,b)/len(a);residual/=residual.std()
  def f(q):
   p=b.argsort()[np.argsort(np.argsort(q*a+np.sqrt(1-q*q)*residual))]
   return p,np.mean(a*b[p])
  best,r=f(t)
  if abs(r-t)>.001:
   low=-1;high=1
   for j in range(32):
    m=(low+high)/2;ii,rr=f(m)
    if abs(rr-t)<abs(r-t):best,r=ii,rr
    if abs(r-t)<=.0005:break
    if rr>t:high=m
    else:low=m
  return best
 for seed,n in [(42,500),(7907,1000)]:
  hh=hp[(hp.seed==seed)&(hp.model=='price')].iloc[:n]
  rho=main.target.iloc[0]
  idx={}
  for code in ['ref','ssp245','ssp585']:
   x=paths[(paths.seed==seed)&(paths.scenario==code)&(paths.case=='legacy')].iloc[:n]
   idx[code]=perm(x['mean'],hh['mean'],rho)
  for (case,sc),m0 in paths[paths.seed==seed].groupby(['case','scenario']):
   m=m0.iloc[:n]
   new=perm(m['mean'],hh['mean'],rho)
   for label,seq in [('held',idx[sc]),('common',idx['ref']),('rematched',new)]:
    y=np.sqrt(m.end.values*hh.end.values[seq])
    tab=main if case in set(main.case) else temp
    r=tab[(tab.seed==seed)&(tab.n==n)&(tab.case==case)&(tab.scenario==sc)&(tab.pairing==label)].iloc[0]
    check('p10_50_90',np.quantile(y,[.1,.5,.9]),r[['CCHI10','CCHI50','CCHI90']].astype(float),1e-7)
if __name__=='__main__':
 audit()
 if '--production' in sys.argv:original()
 print(json.dumps(results,indent=2))
 (A/('verified_production.json' if '--production' in sys.argv else 'verified_independent.json')).write_text(json.dumps(results,indent=2)+'\n',encoding='utf8')
