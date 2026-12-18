"""Author-side U26. Needs the private price inputs and upstream index runs, not distributed here."""
from pathlib import Path
import json,hashlib,sys,os
import numpy as np,pandas as pd,scipy
from scipy.linalg import solveh_banded
from scipy.optimize import minimize
from scipy.special import logsumexp,gammaln
from numpy.lib.stride_tricks import sliding_window_view
J=Path(__file__).resolve().parent
R=J.parents[3];I=R/'model_upgrade/run/indices';P=R/'portable/legacy'
Z=I.parent/'indices_diagnostics';H=P/'planner-executor-documentations/manifests/S5-direct-R01/hsi'
dest=J/'housing';dest.mkdir(exist_ok=True)
inputs={}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p,**kw):
 inputs[p.relative_to(R).as_posix()]=sha(p)
 return pd.read_csv(p,**kw)
def check(x,y,atol=1e-6):np.testing.assert_allclose(x,y,atol=atol,rtol=1e-8,equal_nan=True)
def save(n,data):
 pd.DataFrame(data).to_csv(dest/(n+'.csv'),index=False,float_format='%.14g',lineterminator='\n')
def hp(y):
 n=len(y)
 if n<=2:return y.copy()
 d=np.ones(n-2);b=np.zeros((3,n))
 b[0]=1+129600*np.convolve(d,[1,4,1])
 b[1,:n-1]=-259200*np.convolve(d,[1,1]);b[2,:n-2]=129600
 return solveh_banded(b,y,lower=True)
a=read(P/'Finance/output/results/shanghai_finance_risk_index.csv',parse_dates=['date'],index_col='date')
b=read(P/'二次返修_R02/independent/housing/housing_fullseries.csv',parse_dates=['month'],index_col='month')
s=a.price; y=np.log(s).diff()
b=b.iloc[1:];check(b.study_log_change,y.iloc[1:]);assert len(s)==174 and b.index.equals(s.index[1:])
check(hp(s.to_numpy()),a.price_trend,1e-4)
ref=read(I/'historical_housing.csv',parse_dates=['date'],index_col='date')
old=read(Z/'historical_pandemic_hsi.csv',parse_dates=['date']).pivot(index='date',columns='sample',values='HSI')
def feat(p):
 tr=pd.Series([hp(p.values[:i])[-1] for i in range(1,len(p)+1)],index=p.index)
 return pd.DataFrame(dict(gap=abs(p/tr-1),vol=np.log(p).diff().rolling(12,min_periods=6).std(),x=np.log(tr/p).shift(),r=np.log(p).diff()))
def means(f,cut):return f.loc[:cut,['gap','vol']].dropna().mean()
def parts(raw):
 raw=raw.where(raw.notna().all(axis=1),axis=0)
 v=raw.rolling(12,min_periods=6).mean().where(raw.notna())
 return v*(100/v.dropna().iloc[0].sum())
def comp(f,m):return parts(f[['gap','vol']]/m)
def total(v):return v.sum(axis=1,min_count=v.shape[1])
f=feat(s);m=means(f,'2023');u=means(f,'2019');cut='2023-02-01'
hist={}
legacy=a[['gap_norm','vol_norm','climate_norm']].copy();legacy.columns=['gap','vol','tail']
hist['original']=parts(legacy);hist['drop_tail']=parts(legacy[['gap','vol']])
hist['current']=comp(f,m)
hist['pre_scale']=comp(f,u)
masked=pd.concat([feat(s[:'2019']),feat(s['2024':])]).reindex(s.index)
hist['restart']=comp(masked,m);hist['restart_pre']=comp(masked,u)
check(total(hist['original']),a.fri_index); check(total(hist['current']),old.full)
check(total(hist['current']).reindex(ref.index),ref.pure)
check(total(hist['restart']),old.exclude_2020_2023)
assert len(total(hist['restart'])['2024':].dropna())==7
vonly={}
for key,months in [('apr',[4]),('may',[5]),('both',[4,5]),('linked',[])]:
 z=y.copy(); dates=[pd.Timestamp(2022,k,1) for k in months] if months else b.index
 z.loc[dates]=b.loc[dates,'comparison_log_change']
 if months:assert z.loc[dates].eq(0).all()
 p=s.iloc[0]*np.exp(z.fillna(0).cumsum());ff=feat(p)
 hist[key]=comp(ff,m)
 if key=='linked':
  hist[key]*=((ff[['gap','vol']]/m).dropna().iloc[:6].mean().sum()/(f[['gap','vol']]/m).dropna().iloc[:6].mean().sum())
 vonly[key]=hist[key].vol.loc[cut]+hist['current'].gap.loc[cut]
 if key=='linked': hist['linked_own']=comp(ff,means(ff,'2023'))
summary=[];trajectory=[]
for k,v in hist.items():
 w=total(v); peak=w.idxmax()
 summary.append(dict(case=k,peak=str(peak.date()),maximum=w.max(),gap=v.gap[cut],vol=v.vol[cut],tail=v['tail'][cut] if 'tail' in v else 0,
  dec24=w.loc['2024-12-01'],jun25=w.iloc[-1],vol_only_total=vonly.get(k)))
 for date in w.dropna().index:trajectory.append(dict(case=k,date=str(date.date()),index=w[date]))
save('peaks',summary);save('levels',trajectory)
print(pd.DataFrame(summary).round(3).to_string(index=False),flush=True)
# Original threshold model. Block bootstrap resamples returns, then reruns the two-sided trend.
def prior(r):
 p=np.exp(np.r_[0,r.cumsum()]); g=p/hp(p)-1
 theta=max(-np.cov(g[:-1],np.diff(g),ddof=0)[0,1]/np.var(g[:-1]),.01)
 flags=abs(r-r.mean())>2*r.std()
 return [theta,r[~flags].std(),flags.mean(),r[flags].mean() if flags.sum()>=2 else np.nan,r[flags].std() if flags.sum()>=2 else np.nan]
stats=[];flags=[];replicates=[]
for cutname,r in [('v18',y.dropna()),('train',y[:'2023'].dropna()),('pre',y[:'2019'].dropna())]:
 for th in (1.5,2,2.5):
  hits=r[abs(r-r.mean())>th*r.std(ddof=0)]
  flags.append(dict(sample=cutname,threshold=th,n=len(r),hits=len(hits),in_period=len(hits.loc['2020':'2023'])))
save('counts',flags)
r=y.dropna().values;point=prior(r)
check(point,[.0635,.01776,.04624,.00570,.08572],2e-5)
for block in [6,12,24]:
 rng=np.random.default_rng([2604,block])
 draws=np.array([prior(sliding_window_view(r,block)[rng.integers(0,len(r)-block+1,size=(len(r)+block-1)//block)].ravel()[:len(r)]) for _ in range(2000)])
 replicates.extend([[block,*v] for v in draws])
 for i,param in enumerate(['theta','sigma','rate','muJ','sigmaJ']):
  obs=draws[:,i];obs=obs[np.isfinite(obs)]
  stats.append(dict(block=block,parameter=param,estimate=point[i],SE=obs.std(ddof=1),lo=np.quantile(obs,.025),hi=np.quantile(obs,.975),eligible=len(obs)))
save('legacy',stats)
save('replicates',pd.DataFrame(replicates,columns=['block','theta','sigma','rate','muJ','sigmaJ']))
save('comparison',[dict(month=str(t.date())[:7],asking_pct=round(100*np.expm1(y[t]),2),published_pct=round(100*np.expm1(b.loc[t,'comparison_log_change']),2)) for t in pd.date_range('2022-04-01',periods=2,freq='MS')])
# Likelihood and case deletion, fixed historical regressors. Analytic score.
def null(x,r):
 theta=np.clip(np.cov(x,r,ddof=0)[0,1]/np.var(x),0,1.5)
 mu=r.mean()-theta*x.mean();sig=(r-theta*x).std()
 return mu,theta,sig
def mixture(z):
 x=z.x.values;r=z.r.values
 a,t,unit=null(x,r);x=x/unit;r=r/unit
 kk=np.arange(12)[None,:];lnf=gammaln(kk+1)
 def loss(p):
  d,b,s,l,m,v=p
  inv=1/(s*s+kk*v*v);delta=(r-d-b*x)[:,None]-m*kk
  e=kk*np.log(l)-l-lnf+.5*np.log(inv)-.5*(delta**2)*inv
  den=logsumexp(e,axis=1)
  w=np.exp(e-den[:,None]);g=w*delta*inv;h=w*((delta*inv)**2-inv)
  return -den.sum(),-np.array([g.sum(),(g*x[:,None]).sum(),s*h.sum(),(w*(kk/l-1)).sum(),(kk*g).sum(),v*(kk*h).sum()])
 res=r-a/unit-t*x;q=res[abs(res)>2]
 starts=[(np.clip(q.mean(),-5,5),np.clip(q.std(),.4,5),.08) if len(q)>=2 else (0,2.5,.08),(0,2,.15),(-2.1,1.2,.07),(2,1,.07),(res[np.argmax(abs(res))],.5,.03)]
 def one(v):
  m,s,l=v
  return minimize(loss,[a/unit,t,.75,l,m,s],jac=True,method='L-BFGS-B',bounds=[(-3,3),(0,1.5),(.08,4),(.00001,.5),(-12,12),(.05,12)],options=dict(ftol=1e-12,maxiter=600,maxls=60))
 fits=[one(v) for v in starts];best=min(fits,key=lambda j:j.fun)
 assert best.success,best
 return dict(n=len(x),theta=t,sigma=unit,LR=max(0.,len(x)-2*best.fun),rate=best.x[3],mean_jump=best.x[4]*unit,jump_sd=best.x[5]*unit,floor=best.x[5]<.05001,starts_ok=sum(i.success for i in fits))
training=f.loc[:'2023'].dropna(subset=['x','r'])
dates=training.index[abs(training.r-training.r.mean())>2*training.r.std(ddof=0)]
tests=read(H/'likelihood_ratio.csv');sens=[]
for end in ('2023','2019'):
 z=training.loc[:end]; events=list(dates.intersection(z.index))
 for label,drop in [('none',[])]+[(d.strftime('%Y-%m'),[d]) for d in events]+([('all six',events)] if len(events)>1 else []):
  val=mixture(z.drop(drop));row=dict(sample=end,omit=label,**val)
  if not drop:
   test=tests[(tests.origin=='2023-12-01')&(tests.exclude_pandemic==(end=='2019'))].iloc[0]
   check(val['LR'],test.lr,.0001)
   row.update(null_n=test.parametric_bootstrap_n,unresolved=round((1-test.lr_solver_converged_fraction)*test.parametric_bootstrap_n),p=test.p_boot)
  sens.append(row)
save('influence',sens)
print(pd.DataFrame(sens).round(5).to_string(index=False),flush=True)

# The last 12 gaps and volatility windows suffice for December 2050.
pairs=read(I/'paired_endpoints.csv')
pairs=pairs[pairs.variant=='pure']
refcases=read(Z/'housing_and_tail_endpoints.csv')
future=[];matched=[];controls=[]
def constant(scale):
 return (f[['gap','vol']]/scale).dropna().iloc[:6].mean().sum()
def forecast(seed,origin,fit,drift):
 p=s[:str(origin)].values
 z=f[:str(fit)].dropna(subset=['x','r']);mu,theta,sigma=null(z.x.values,z.r.values)
 assert theta==0
 months=(2050-origin)*12
 rng=np.random.default_rng(np.random.SeedSequence([seed,501]).spawn(3)[0])
 rr=mu*drift+sigma*rng.standard_normal((1000,months))
 prices=np.column_stack((np.broadcast_to(p,(len(rr),len(p))),np.exp(np.log(p[-1])+np.cumsum(rr,axis=1))))
 n=prices.shape[1];mat=np.zeros((n,12))
 for i in range(12):
  j=n-11+i;e=np.zeros(j);e[-1]=1;mat[:j,i]=hp(e)
 gaps=abs(prices[:,-12:]/(prices@mat)-1).mean(axis=1)
 vols=sliding_window_view(rr[:,-23:],12,axis=1).std(axis=2,ddof=1).mean(axis=1)
 return gaps,vols
for seed in (42,1501,2843,4181,7907):
 sims={}
 for case,origin,fit,drift in [('full',2023,2023,1),('exclude',2023,2019,1),('half',2023,2023,.5),('zero',2023,2023,0),('early',2019,2019,1)]:
  gap,vol=forecast(seed,origin,fit,drift)
  for label,scale in [('common',m),('early',u)]:
   if case in ('half','zero') and label!='common' or case=='early' and label=='common':continue
   name=case+('_pre' if label=='early' else '')
   vals=100*(gap/scale.gap+vol/scale.vol)/constant(scale)
   sims[name]=vals
   for i,v in enumerate(vals):future.append([seed,name,i+1,v])
   if name in ('full','exclude'):
    ctrl=refcases[(refcases.seed==seed)&(refcases.case==('diffusion_full' if name=='full' else 'diffusion_pre2020'))]
    assert len(ctrl)==3
    high=ctrl[ctrl.scenario=='ssp585'].iloc[0]
    check(np.quantile(vals,[.1,.5,.9]),[high.HSI_p10,high.HSI_p50,high.HSI_p90])
    controls.append([seed,name,ctrl[ctrl.scenario=='baseline'].iloc[0].CCHI_p50,high.CCHI_p50])
 if seed==42:
  src=sims['full'][:500]
  for scenario,rows in pairs.groupby('scenario'):
   rows=rows.sort_values('path')
   idx=abs(src[:,None]-rows.HSI_last.values).argmin(axis=0)
   assert len(set(idx))==500
   check(src[idx],rows.HSI_last.values)
   for i,j in enumerate(idx):matched.append([scenario,i+1,j+1])
save('simulated',pd.DataFrame(future,columns=['seed','case','path','HSI']))
save('fixed',pd.DataFrame(matched,columns=['scenario','climate_path','simulation']))
save('rematched',pd.DataFrame(controls,columns=['seed','case','ref','high']))
print(pd.DataFrame(future,columns=['seed','case','path','HSI']).pivot_table(index='seed',columns='case',values='HSI',aggfunc='median').round(3).to_string())
(J/'author_replay.json').write_text(json.dumps(dict(inputs=inputs,outputs={p.name:sha(p) for p in dest.glob('*.csv')},protocol=sha(J/'protocol.md'),code=sha(Path(__file__)),python=sys.version,numpy=np.__version__,scipy=scipy.__version__,pandas=pd.__version__,checks='V18 parameters, HSI full history and restart, 2 likelihood statistics, 5 paired seeds p10/50/90, 1500 matched paths'),indent=2,ensure_ascii=False),encoding='utf8')
