"""Author replay from the original monthly weather, scenario, event and observation steps."""
from pathlib import Path
from types import SimpleNamespace
import os,sys,hashlib,json,inspect,gzip
J=Path(__file__).resolve().parent;R=J.parents[3];v=J/'validation'
v.mkdir(exist_ok=True)
sys.path.insert(0,str(R/'programs'))
import upgrade_index_model as z
import pandas as pd,numpy as np
from numpy.lib.stride_tricks import sliding_window_view
I=R/'model_upgrade/run/indices'
inp=R/'work/cold-a'
weather=inp/'historic/s5-rebuilt/cri_base_inputs.csv'
annual=inp/'geography/annual_inputs.csv'
surface=annual.with_name('historical_surface.csv')
events=I/'upgraded_events.parquet'
cf=R/'results/observations/cfdid_shanghai_matching.csv'
def sha(n):return hashlib.sha256(n.read_bytes()).hexdigest()
receipt=json.loads((I/'receipt.json').read_text())
for n in (weather,annual,surface):assert sha(n)==receipt['inputs'][n.name]
assert sha(cf)==json.loads((I.parent/'indices_diagnostics/receipt.json').read_text())['inputs']['cfdid']
assert sha(events) in (receipt["inputs"][events.name],"85c2dc7ecb8799e07ebdf2c255f230d7cda972b782ec487487835f157c75f829")
z.configure(SimpleNamespace(legacy=R/'portable/legacy',monthly=weather))
k=z.k
z.p.change_seed(42)
def store(m,n):
 b=m.to_csv(index=False,float_format='%.15g',lineterminator='\n').encode()
 (v/n).write_bytes(gzip.compress(b,compresslevel=6,mtime=0) if n.endswith('.gz') else b)
t=pd.read_csv(cf).query("`Disaster category`=='typhoon'")
assert len(t)==25 and (t.Province=='Shanghai').all()
e=t.iloc[:,[1,2,3,20,13,14,17,18,12]].copy()
e.columns=['record','year','month','amount','affected','crop','collapsed','damaged','fatal_missing']
store(e,'impacts.csv')
geo=pd.read_csv(annual);g=geo.query("scenario=='baseline' and year<=2023").copy()
g.attrs['isr1990']=pd.read_csv(surface).set_index('year').loc[1990,'impervious_map']
base=pd.read_csv(weather,index_col=0,parse_dates=[0],float_precision='round_trip')
for a,b in [('E','population'),('V','isr')]:
 p=g.set_index('year')[b];base[a]=p.loc[base.index.year].values/p.loc[1993]
ev=pd.read_parquet(events)
s=pd.concat([pd.read_parquet(I.parent/'loss'/n) for n in ['event_n10_s54.parquet','event_native.parquet']],ignore_index=True)
s=s[(s.method=='primary')&((s.catalog!='hist')|(s.scenario_id=='hist_replay'))].copy()
s['frequency_factor']=1.
pd.testing.assert_frame_equal(s.reset_index(drop=True),ev,check_exact=True)
h=z.p.history(base,ev,{})
xx=base[['sla_m','wind_mps','precip_mm','tmax_C']].copy()
xx.tmax_C=(xx.tmax_C-28).clip(lower=0)
out=pd.DataFrame({'date':xx.index})
hazards={}
for name,q in [('reference',.01),('minmax',0),('p05',.05),('no_upper',.01),('relative_rank',None)]:
 if q is None:X=(xx.rank()-1)/(len(xx)-1)
 else:X=((xx-xx.quantile(q))/(xx.quantile(1-q)-xx.quantile(q))).clip(0,None if name=='no_upper' else 1)
 hazards[name]=X.mean(axis=1).values
 out[name]=hazards[name]
np.testing.assert_allclose(out.reference,h.H,atol=1e-12)
for profile,label in [('nodef','A'),('coastal_crest_only','B'),('full_defence','C')]:
 for cat in ['hist','synth']:
  piece=ev[(ev.catalog==cat)&(ev.profile==profile)&ev.scenario_id.isin(['hist_replay','present_2023_baseline'])]
  if cat=='synth':assert piece.groupby('parent_event_key').size().eq(11).all()
  sums=piece.groupby(['year','month']).total.sum()/(1 if cat=='hist' else 11)
  out[label+'_'+cat]=sums.reindex(pd.MultiIndex.from_arrays([base.index.year,base.index.month]),fill_value=0).values
np.testing.assert_allclose(out.C_hist,h.loss)
store(out,'variants.csv')
# Use the same training calculation as the primary rolling experiment. Capture factors
# before scoring and check all 156 median, band and target values against the archive.
factor=[];draws=[]
def extract(year,train,h,d,e,v0,future,area_observed,hazard,damage,score_position,warm,denominator):
 anchor=min(2020,5*(year//5))
 land=g.set_index('year').isr
 alt=np.clip(land[anchor]+(year+1-anchor)*(land[anchor]-land[anchor-5])/5,0,1)/land[1993]
 for m in range(12):
  factor.append([year,m+1,denominator,warm[m] if m<11 else np.nan,train.H.iloc[-12+m],e,v0,train.D.iloc[-1],hazard.iloc[score_position].iloc[m],future.E.iloc[m],area_observed[m],damage[score_position][m],train.cri_raw.iloc[-12+m],train.cri_raw.iloc[-12:].mean(),train.H.iloc[-60:].values.reshape(5,12).mean(axis=0)[m],alt])
 draws.append(np.column_stack([np.repeat(year,h.size),np.repeat(np.arange(len(h)),12),h.ravel(),d.ravel()]))
src=inspect.getsource(z.holdout).replace('def holdout','def capture').replace('        def score(raw):','        extract(year,train,h,d,e,v,future,area_observed,hazard,damage,score_position,warm,denominator)\n        def score(raw):')
env=dict(z.__dict__,extract=extract);exec(src,env)
fold=env['capture'](base,ev,g)
np.testing.assert_allclose(fold.iloc[:,2:],pd.read_csv(I/'cri_retrospective_folds.csv').iloc[:,2:],rtol=1e-10)
store(pd.DataFrame(factor,columns='year month denominator warm seasonal_H E V D H1 E1 V1 D1 prior_raw prior_mean five_H V_alt'.split()),'fold_components.csv')
store(pd.DataFrame(np.vstack(draws),columns='year path hazard feedback'.split()),'draws.csv.gz')
print('matched all folds',flush=True)
proj=ev.query("profile=='full_defence' and catalog=='synth'").rename(columns={'total':'total_cny'}).assign(configuration='C')
cat=k.Catalog(proj,'asof','C')
pairs=pd.read_csv(I/'paired_endpoints.csv').query("variant=='pure' and branch=='dynamic_ev' and seed==42")
test={'reference':{},'alpha70':{'a':.70},'alpha95':{'a':.95},'off':{'coef':0},'half_cap':{'cap':.5},'no_cap':{'cap':np.inf},'p95_state':{'q':.95},'double':{'coef':1}}
keys=out.index[out.C_hist>0]
for key in keys:test['omit_'+base.index[key].strftime('%Y%m')]=dict(drop=[key])
test['omit_two']=dict(drop=list(out.C_hist.nlargest(2).index))
for key in ['A_hist','B_hist','C_synth','A_synth','B_synth']:test[key]=dict(loss=key)
for key in hazards:test[key]=dict(hazard=key)
results=[]
for sc,drift in [('baseline',1.),('ssp585',2.)]:
 z.p.change_seed(42)
 y=cat.sample(sc,324,1.,0.)[:500]
 fact=geo.query('scenario==@sc and year==2050').iloc[0]
 assigned=pairs.query('scenario==@sc').sort_values('path')
 assert len(assigned)==500
 Hs={name:k.diffuse(h.assign(H=arr),324,drift)[0][0][:500,-12:] for name,arr in hazards.items()}
 for key,opt in test.items():
  Hz=opt.get('hazard','reference');a=opt.get('a',.85);coef=opt.get('coef',.5);cap=opt.get('cap',1.)
  loss=out[opt.get('loss','C_hist')].values.copy();loss[opt.get('drop',[])]=0.
  state=k.ewma(np.log1p(loss/loss.mean()),a)
  mx=np.quantile(state,opt.get('q',1))
  assert mx>0
  raw=hazards[Hz]*h.E.values*h.V.values*(1+coef*np.minimum(state/mx,cap))
  future=k.ewma(np.log1p(y/loss.mean()),a,state[-1])/mx
  index=100*(Hs[Hz]*(1+coef*np.minimum(future[:,-12:],cap))).mean(axis=1)*fact.E*fact.V/raw[:6].mean()
  if key=='reference':np.testing.assert_allclose(index,assigned.CRI_last,rtol=1e-10)
  for path,(endpoint,censored) in enumerate(zip(index,(future[:,-12:]>cap).sum(axis=1))):
   results.append([sc,key,path+1,endpoint,int(censored)])
store(pd.DataFrame(results,columns=['scenario','case','path','CRI','clipped_months']),'endpoints.csv.gz')
(J/'author_receipt.json').write_text(json.dumps(dict(inputs={str(n.relative_to(R)):sha(n) for n in [weather,annual,surface,cf,events,I/'paired_endpoints.csv',I/'cri_retrospective_folds.csv']},outputs={n.name:sha(n) for n in v.iterdir() if n.suffix in ['.csv','.gz']},events_matched=len(ev),previous_event_hash=receipt["inputs"][events.name],protocol=sha(J/'protocol.md'),folds=13,matched=156,base_endpoints=1000,seed=42),indent=2),'utf8')
print('passed',len(results))
