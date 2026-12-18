"""U27 author checks. Requires the local legacy archives and processed U21/U26 inputs."""
from pathlib import Path
import numpy as np,pandas as pd,hashlib,json,sys
from scipy.stats import rankdata,spearmanr
from scipy.linalg import solveh_banded
from numpy.lib.stride_tricks import sliding_window_view
J=Path(__file__).resolve().parent;N=J.parent;R=J.parents[3]
P=R/'portable/legacy';I=R/'model_upgrade/run/indices';Z=I.parent/'indices_diagnostics'
D=J/'dependence';D.mkdir(exist_ok=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
inputs={}
def src(p):
 inputs[p.relative_to(R).as_posix()]=sha(p)
 return p
def read(p,**kw):return pd.read_csv(src(p),**kw)
def save(name,rows):
 pd.DataFrame(rows).to_csv(D/(name+'.csv'),index=False,float_format='%.17g',lineterminator='\n')
v18=P/'Composite/output/results'
early=read(J/'early.csv')
old=read(v18/'shanghai_cfci_historical.csv')
series=read(I/'historical_housing.csv')
prices=read(P/'Finance/output/results/shanghai_finance_risk_index.csv')
cc=read(P/'Climate/output/results/shanghai_city_monthly_climate_hazard.csv')
hist=prices[['date','fri_index']].dropna().merge(cc[['date','cri_index']].dropna(),on='date',validate='1:1')
pd.testing.assert_frame_equal(hist,old[hist.columns])
u26=read(N/'r2m4/housing/levels.csv')
nbs=u26[u26.case=='linked_own'].set_index('date')['index'].loc[series.date]
assert old.date.equals(early.date) and old.date.equals(series.date) and len(series)==145
save('monthly',dict(month=series.date.str[:7],early_c=early.cri_index,early_h=early.fri_index,submitted_c=old.cri_index,submitted_h=old.fri_index,current_c=series.CRI,current_h=series.pure,alt_h=nbs.values))
print(series.CRI.corr(nbs.reset_index(drop=True),method='spearman'))
proj=read(v18/'shanghai_cfci_projection.csv')
previous=[];errors={}
for sc,label in zip(['baseline','ssp245','ssp585'],['Historical Baseline','SSP2-4.5','SSP5-8.5']):
 a,b=[np.load(src(P/f'{mod}/output/results/{name}_mc_paths_{sc}.npz')) for mod,name in [('Climate','cri'),('Finance','fri')]]
 dates=np.intersect1d(a['dates'],b['dates'])
 x,y=[v['all_sims'][:,np.isin(v['dates'],dates)] for v in [a,b]]
 assert x.shape==y.shape==(500,306)
 X,Y=x.mean(1),y.mean(1)
 z=np.array([rankdata(X),rankdata(Y)])
 trans=np.linalg.cholesky([[1,.358],[.358,1]])@np.linalg.inv(np.linalg.cholesky(np.corrcoef(z)))
 idx=np.argsort(Y)[np.argsort(np.argsort((trans@z)[1]))]
 preds=np.percentile(np.sqrt(x*y[idx]),[10,50,90],axis=0).T
 archived=proj[proj.scenario==label]
 assert (pd.to_datetime(dates)==pd.to_datetime(archived.date).values).all()
 errors[sc]=float(np.max(abs(preds-archived[['cfci_p10','cfci_p50','cfci_p90']].values)))
 assert errors[sc]<1e-10
 previous.extend([[sc,i+1,int(z[0,i]),int(z[1,i]),x[i,-1],y[i,-1]] for i in range(500)])
save('submitted',pd.DataFrame(previous,columns='scenario path cbar_rank hbar_rank cend hend'.split()))
# Expand the one-sided HP endpoint filter for all 324 simulated months.
def hp(a):
 n=len(a)
 if n<3:return a.copy()
 d=np.ones(n-2);b=np.zeros((3,n))
 b[0]=1+129600*np.convolve(d,[1,4,1])
 b[1,:n-1]=-259200*np.convolve(d,[1,1]);b[2,:n-2]=129600
 return solveh_banded(b,a,lower=True)
p=prices.loc[prices.date<'2024','price'].values
returns=np.diff(np.log(p));weights=np.zeros((len(p)+324,324))
for t in range(324):
 q=len(p)+t+1;unit=np.zeros(q);unit[-1]=1;weights[:q,t]=hp(unit)
trend=np.array([hp(p[:i])[-1] for i in range(1,len(p)+1)])
gap=abs(p/trend-1)
vol=pd.Series(np.log(p)).diff().rolling(12,min_periods=6).std().values
g0=gap[np.isfinite(vol)].mean();v0=np.nanmean(vol)
raw=gap/g0+vol/v0;base=raw[np.isfinite(raw)][:6].mean()
u21=read(N/'r2n1/aggregate/simulated.csv')
u26ends=read(N/'r2m4/housing/simulated.csv')
fit=read(Z/'housing_parameter_contrasts.csv')
pre=[];checks={}
for seed in sorted(u21.seed.unique()):
 seed=int(seed)
 shocks=np.random.default_rng(np.random.SeedSequence([seed,501]).spawn(3)[0]).standard_normal((1000,324))
 for case,n in [('full',155),('exclude',107)]:
  r=returns[:n];mu=r.mean();sigma=r.std()
  row=fit[fit.returns==n].iloc[0]
  np.testing.assert_allclose([mu,sigma,0],[row.diffusion_mu,row.diffusion_sigma_month,row.diffusion_theta],atol=1e-10)
  rr=mu+sigma*shocks
  val=np.exp(np.log(p[-1])+rr.cumsum(1));allp=np.column_stack((np.broadcast_to(p,(1000,len(p))),val))
  g=abs(val/(allp@weights)-1)/g0
  v=sliding_window_view(np.column_stack((np.broadcast_to(returns[-11:],(1000,11)),rr)),12,axis=1).std(axis=2,ddof=1)/v0
  h=100/base*sliding_window_view(np.column_stack((np.broadcast_to(raw[-11:],(1000,11)),g+v)),12,axis=1).mean(axis=2)
  ref=u26ends[(u26ends.seed==seed)&(u26ends.case==case)].HSI.values
  np.testing.assert_allclose(h[:,-1],ref,atol=2e-6,rtol=0)
  if case=='full':
   err=max(float(abs(h.mean(1)-sub.hbar.values).max()) for _,sub in u21[u21.seed==seed].groupby('scenario'))
   assert err<1e-5,err
   checks[seed]=err
  else:pre.extend([[seed,i+1,v] for i,v in enumerate(h.mean(1))])
save('pre',pd.DataFrame(pre,columns=['seed','path','hbar']))
rec=dict(inputs=inputs,outputs={q.name:sha(q) for q in D.glob('*.csv')},code=sha(Path(__file__)),protocol=sha(J/'protocol.md'),legacy_max_error=errors,full_mean_max_errors=checks,python=sys.version)
(J/'author_replay.json').write_text(json.dumps(rec,indent=2,ensure_ascii=False),encoding='utf8')
print(errors,checks)