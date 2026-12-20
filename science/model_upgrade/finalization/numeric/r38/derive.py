"""Author replay from the original monthly weather, scenario, event and observation steps."""
from pathlib import Path
from types import SimpleNamespace
import os,sys,hashlib,json,inspect,gzip
J=Path(__file__).resolve().parent;R=J.parents[3];v=J/'channels'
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
 b=m.to_csv(index=False,float_format='%.17g',lineterminator='\n').encode()
 (v/n).write_bytes(gzip.compress(b,compresslevel=6,mtime=0) if n.endswith('.gz') else b)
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
assert sha(J/'protocol.md')==(J/'protocol.sha256').read_text().strip() if (J/'protocol.sha256').is_file() else True
past,future,_=z.climate_tail(ev)
cat=k.Catalog(ev.query("profile=='full_defence' and catalog=='synth'").rename(columns={'total':'total_cny'}).assign(configuration='C'),'asof','C')
sims=pd.read_csv(J.parent/'r2n1/aggregate/simulated.csv',float_precision='round_trip')
ends=pd.read_csv(I/'endpoints.csv')
history=pd.read_csv(I/'historical_housing.csv')
t=pd.DatetimeIndex(history.date)
month=t.to_period('M').asi8
starts=[]
for length in (6,12,24):
 a=k.calendar_blocks(month,length)
 for i,x in enumerate(a[:,::length]):starts.append([length,i,','.join(map(str,x))])
store(pd.DataFrame(starts,columns=['length','replicate','starts']),'blocks.csv.gz')
series=pd.DataFrame({'month':t.strftime('%Y-%m')})
rows=[];checks=0;getter=k.read_prices
for source,reader in [('listing',getter),('official',z.p.read_nbs)]:
 k.read_prices=reader
 for seed in z.SEEDS:
  z.p.change_seed(seed);k.price_drivers.cache_clear()
  hist,house,_=k.housing({},past,future)
  if seed==42:
   for opt in ('pure','dynamic'):
    series[source+'_'+opt]=hist[opt].loc[t].to_numpy()
    if source=='listing':np.testing.assert_allclose(series[source+'_'+opt],history[opt],rtol=1e-10)
  np.testing.assert_array_equal(house['pure','baseline'],house['pure','ssp585'])
  np.testing.assert_array_equal(house['fixed','baseline'],house['dynamic','baseline'])
  for sc,drift in [('baseline',1.),('ssp585',2.)]:
   sel=sims.query('seed==@seed and scenario==@sc').sort_values('path')
   fact=geo.query('scenario==@sc and year==2050').iloc[0]
   h12=k.diffuse(h,324,drift)[0][0][:,-12:]
   noD=100*h12.mean(axis=1)*fact.E*fact.V/(h.H*h.E*h.V).iloc[:6].mean()
   C=next(z.r04.scenario_paths(h,h,geo.query('scenario==@sc'),cat,sc,drift,('dynamic_ev',)))[1]
   assert C.shape==(1000,324)
   np.testing.assert_allclose(C[:,-1],sel.cend,rtol=1e-10)
   np.testing.assert_allclose(C.mean(1),sel.cbar,rtol=1e-10)
   X=house['pure',sc]
   if source=='listing':
    np.testing.assert_allclose(X[:,-1],sel.hend,rtol=1e-10)
    np.testing.assert_allclose(X.mean(1),sel.hbar,rtol=1e-10)
   assert np.all(C[:,-1]>=noD-1e-8)
   for opt in ['pure','fixed','dynamic']:
    H=house[opt,sc]
    r=h.cri_index.corr(hist[opt],method='spearman')
    br='dynamic_ev' if source=='listing' else 'NBS_linked_price'
    for u in ends.query("branch==@br and variant==@opt and scenario==@sc and seed==@seed").itertuples():
     n=u.n_paths;perm=k.map_paths(C[:n].mean(1),H[:n].mean(1),r)[0]
     np.testing.assert_allclose(np.median(np.sqrt(C[:n,-1]*H[perm,-1])),u.CCHI_p50,rtol=1e-9);checks+=1
   rows.append(pd.DataFrame(dict(source=source,seed=seed,scenario=sc,path=range(1,1001),noD=noD,hmean=X.mean(1),pure=X[:,-1],fixed=house['fixed',sc][:,-1],dynamic=house['dynamic',sc][:,-1])))
  print('replayed',source,seed,flush=True)
store(pd.concat(rows,ignore_index=True),'simulations.csv.gz')
store(series,'housing.csv')
(J/'author_receipt.json').write_text(json.dumps(dict(inputs={str(n.relative_to(R)):sha(n) for n in [weather,annual,surface,events,I/'endpoints.csv',I/'historical_housing.csv',J.parent/'r2n1/aggregate/simulated.csv']},outputs={n.name:sha(n) for n in v.iterdir() if n.suffix in ['.csv','.gz']},events_matched=len(ev),protocol=sha(J/'protocol.md'),old_CCHI_medians=checks,listed_climate_price_summaries=10000,records=20000),indent=2),'utf8')
print('passed',checks)
