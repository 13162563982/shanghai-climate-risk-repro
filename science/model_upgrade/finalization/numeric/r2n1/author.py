"""Regenerate simulated summaries for Supplementary Table U21 in the full author environment."""
import sys,os,hashlib,json
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).resolve().parent
root=J.parents[3]
os.chdir(root)
sys.path.insert(0,str(root/'programs'))
import upgrade_index_model as m
src=Path('work/closure-cold-author')
run=Path('model_upgrade/run/indices')
out=J/('replicate' if '--repeat' in sys.argv else 'aggregate')
out.mkdir(exist_ok=True)
geo=src/'geography/annual_inputs.csv'
monthly=src/'historic/s5-rebuilt/cri_base_inputs.csv'
event=run/'upgraded_events.parquet'
for f in [geo,monthly]:
 assert hashlib.sha256(f.read_bytes()).hexdigest()==json.loads((run/'receipt.json').read_text('utf8'))['inputs'][f.name]
# Event archive fingerprint verified against the migrated author run.
assert hashlib.sha256(event.read_bytes()).hexdigest()=='85c2dc7ecb8799e07ebdf2c255f230d7cda972b782ec487487835f157c75f829'
m.configure(SimpleNamespace(legacy=m.LEGACY,monthly=monthly))
pd,np,k,p=m.pd,m.np,m.k,m.p
g=pd.read_csv(geo)
base=pd.read_csv(monthly,index_col=0,parse_dates=[0],float_precision="round_trip")
b=base.copy()
v=g.query("scenario=='baseline' and year<=2023").set_index("year")
for col,key in [('E','population'),('V','isr')]:
 b[col]=v.loc[b.index.year,key].to_numpy()/v.loc[1993,key]
ev=pd.read_parquet(event)
old=p.history(base,ev,{})
hist=p.history(b,ev,{})
past,future,_=m.climate_tail(ev)
cat=k.Catalog(ev.query("profile=='full_defence' and catalog=='synth'").rename(columns={'total':'total_cny'}).assign(configuration='C'),'asof','C')
ep=pd.read_csv(run/'endpoints.csv').query("branch=='dynamic_ev' and variant=='pure'")
ctrl=pd.read_csv(run/'dependence_controls.csv').query("variant=='pure'")
rows=[];tests=[]
for seed in m.SEEDS:
 p.change_seed(seed)
 histories,housing,_=k.housing({},past,future)
 target=hist.cri_index.corr(histories['pure'],method='spearman')
 assert abs(target-.461246260431428)<1e-10
 for s,drift in zip(m.SCENARIOS,(1.,1.25,2.)):
  c=next(m.r04.scenario_paths(hist,old,g[g.scenario==s],cat,s,drift,('dynamic_ev',)))[1]
  h=housing['pure',s]
  assert c.shape==h.shape==(1000,324)
  rows.append(pd.DataFrame(dict(seed=seed,scenario=s,path=np.arange(1000)+1,cbar=c.mean(1),hbar=h.mean(1),cend=c[:,-1],hend=h[:,-1],random500=np.r_[k.rng(841).permutation(500)+1,np.zeros(500,dtype=int)],random1000=k.rng(841).permutation(1000)+1)))
  for n in (500,1000):
   C,H=c[:n],h[:n]
   for method,r in [('historical_path_means',target),('random_independent',None),('zero_path_rank',0.),('low_block_limit',-.119718315487609),('high_block_limit',.732150262474022)]:
    perm=k.rng(841).permutation(n) if r is None else k.map_paths(C.mean(1),H.mean(1),r)[0]
    rho=m.spearmanr(C.mean(1),H[perm].mean(1)).statistic
    med=np.median(np.sqrt(C[:,-1]*H[perm,-1]))
    num=int(((C[:,-1]>np.quantile(C[:,-1],.9))&(H[perm,-1]>np.quantile(H[:,-1],.9))).sum())
    tests.append([seed,n,s,method,rho,med,num])
    if seed==42 and n==500:
     z=ctrl.query("scenario==@s and pairing==@method").iloc[0]
     np.testing.assert_allclose([rho,med,num],[z.achieved,z.CCHI_p50,z.joint_above_marginal_p90*500],rtol=0,atol=1e-8)
    if method=='historical_path_means' and (n==1000 or seed==42):
     z=ep.query("scenario==@s and n_paths==@n and seed==@seed").iloc[0]
     np.testing.assert_allclose([rho,med],[z.achieved_rho,z.CCHI_p50],rtol=0,atol=1e-8)
 print('checked seed',seed,flush=True)
pd.concat(rows).to_csv(out/'simulated.csv',index=False,float_format='%.17g')
pd.DataFrame(tests,columns=['seed','n','scenario','method','rho','median','joint']).to_csv(out/'numpy_check.csv',index=False)
