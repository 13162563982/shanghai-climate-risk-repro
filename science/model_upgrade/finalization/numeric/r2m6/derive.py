"""U28 author replay from the archive and the current physical-tail construction."""
from pathlib import Path
from types import SimpleNamespace
import sys,os,csv,json,hashlib
import pandas as pd,numpy as np
from scipy.stats import rankdata
J=Path(__file__).resolve().parent;R=J.parents[3];I=R/'model_upgrade/run/indices'
P=R/'portable/legacy';D=J/'composite'
D.mkdir(exist_ok=True)
sys.path.insert(0,str(R/'programs'))
import upgrade_index_model as m
from numpy.lib.stride_tricks import sliding_window_view
scenarios=['baseline','ssp245','ssp585']
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
inputs={}
def src(p):
 inputs[p.relative_to(R).as_posix()]=sha(p)
 return p
def read(p,**kw):return pd.read_csv(src(p),**kw)
def write(k,a):pd.DataFrame(a).to_csv(D/(k+'.csv'),index=False,float_format='%.17g',lineterminator='\n')
hist=read(P/'Finance/output/results/shanghai_finance_risk_index.csv')
cvar=read(P/'Finance/output/results/shanghai_climate_cvar_monthly.csv').dropna(subset=['cvar_12m'])
origin=read(P/'Composite/output/results/shanghai_cfci_historical.csv').iloc[-1]
assert cvar.date.iloc[-1]==origin.date=='2023-12-01'
power=100*cvar.cvar_12m.iloc[-1]/(3*hist.climate_risk.mean()*hist.fri_12m.dropna().iloc[0])
archive=read(P/'Composite/output/results/shanghai_cfci_projection.csv')
proj=read(P/'Climate/output/results/shanghai_city_cri_projection.csv')
shiftout=[];legacy={};legacy_month=[]
for sc,lab in zip(scenarios,['Historical Baseline','SSP2-4.5','SSP5-8.5']):
 c,h=[np.load(src(P/f'{m0}/output/results/{n}_mc_paths_{sc}.npz')) for m0,n in [('Climate','cri'),('Finance','fri')]]
 d=np.intersect1d(c['dates'],h['dates'])
 x,y=[v['all_sims'][:,np.isin(v['dates'],d)] for v in [c,h]]
 assert x.shape==y.shape==(500,306) and d[0]=='2025-07-01' and d[-1]=='2050-12-01'
 actual=proj[proj.scenario==lab].set_index('date').loc[d,'cri_index_p50'].to_numpy()
 np.testing.assert_allclose(np.median(x,axis=0),actual,rtol=1e-12,atol=1e-10)
 shift=np.convolve(power*(actual/origin.cri_index-1),np.ones(12)/12)[:len(d)]
 yfix=y-shift
 z=np.array([rankdata(x.mean(1)),rankdata(y.mean(1))])
 np.testing.assert_array_equal(rankdata(yfix.mean(1)),z[1])
 tr=np.linalg.cholesky([[1,.358],[.358,1]])@np.linalg.inv(np.linalg.cholesky(np.corrcoef(z)))
 ix=np.argsort(z[1])[np.argsort(np.argsort((tr@z)[1]))]
 joint=np.sqrt(x*y[ix]); fix=np.sqrt(x*yfix[ix])
 vals=np.percentile(joint,[10,50,90],axis=0).T
 legacy[sc]=float(abs(vals-archive[archive.scenario==lab][['cfci_p10','cfci_p50','cfci_p90']].values).max())
 assert legacy[sc]<1e-10
 shiftout.append(dict(scenario=sc,shift=shift[-1]))
 for v,a,b in [('linked',y,joint),('fixed',yfix,fix)]:
  for typ,paths in [('CRI',x),('HSI',a),('CCHI',b)]:
   for date,(q,p,s) in zip(d,np.percentile(paths,[10,50,90],axis=0).T):
    legacy_month.append([sc,v,typ,date,q,p,s])
write('v18_shift',shiftout)
pd.DataFrame(legacy_month,columns=['scenario','variant','index','date','p10','p50','p90']).to_csv(J/'legacy_monthly_author.csv',index=False,float_format='%.17g')
# Regenerate current physical tail, and calculate normalisations with the same valid price window.
m.configure(SimpleNamespace(legacy=P,monthly=None))
event=pd.read_parquet(src(I/'upgraded_events.parquet'))
prev,tail,diag=m.climate_tail(event)
refdiag=read(I/'tail_diagnostic.csv')
np.testing.assert_allclose(diag.select_dtypes('number'),refdiag.select_dtypes('number'),rtol=1e-10,atol=1e-12,equal_nan=True)
m.p.change_seed(42)
src(P/'Finance/output/results/shanghai_finance_risk_index.csv')
gap,vol,fg,fv,_=m.k.price_drivers(129600,12)
cl=prev.reindex(gap.index)
mean=cl[gap.notna()&vol.notna()].mean()
def first(raw):return raw.rolling(12,min_periods=6).mean().dropna().iloc[0]
bp=first((gap+vol)/2);bt=first((gap+vol+cl/mean)/3)
hp,hs,_=m.k.housing({},prev,tail)
ah=read(I/'historical_housing.csv').iloc[-1]
np.testing.assert_allclose([hp[v].iloc[-1] for v in ('pure','fixed','dynamic')],[ah[v] for v in ('pure','fixed','dynamic')],rtol=0,atol=1e-6)
q=read(I/'monthly_quantiles.csv');check=[]
for s in scenarios:
 for v in ('pure','fixed','dynamic'):
  z=q[(q.scenario==s)&(q.variant==v)&(q['index']=='HSI')]
  np.testing.assert_allclose(np.percentile(hs[v,s][:500],[10,50,90],axis=0).T,z[['p10','p50','p90']],rtol=0,atol=2e-6)
window=read(I.parent/'indices_diagnostics/housing_and_tail_endpoints.csv')
window=window[window.case.str.startswith('tail_')]
assert len(window)==120
write('support',window[['case','seed','scenario','CCHI_p50']])
for i in range(-10,325):
 dates=pd.date_range('2023-02-01',periods=335,freq='MS')
 row=dict(month=i,date=dates[i+10].strftime('%Y-%m-%d'))
 for s in scenarios:row[s]=cl.iloc[-11+i+10] if i<=0 else tail[s][i-1]
 check.append(row)
assert check[10]['date']=='2023-12-01' and check[-1]['date']=='2050-12-01'
write('tail',check)
meta=dict(legacy_origin={v:float(origin[k]) for v,k in [('CRI','cri_index'),('HSI','fri_index'),('CCHI','cfci')]},
 pure_scale=float(bp),tail_scale=float(bt),tail_mean=float(mean),tail_anchor=float(prev.iloc[-1]))
(D/'scales.json').write_text(json.dumps(meta,indent=2)+'\n','utf8')
print(meta,legacy)
(J/'author_replay.json').write_text(json.dumps(dict(inputs=inputs,outputs={q.name:sha(q) for q in D.iterdir() if q.suffix in ('.csv','.json')},legacy_max_error=legacy,protocol_sha256=sha(J/'protocol.md'),code_sha256=sha(Path(__file__)),python=sys.version,checks='V18 archived joint percentiles and all R05 HSI quantiles; author and public run all R05 joint percentiles'),indent=2,ensure_ascii=False),'utf8')