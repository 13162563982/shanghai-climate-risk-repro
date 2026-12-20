"""R06 author-only simulation. Produces portable, unpaired summaries, no restricted raw inputs."""
from pathlib import Path
import argparse, csv, gzip, hashlib, io, json, os, sys
A=Path(__file__).resolve().parent
for key in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'): os.environ[key]='1'
for key in ('TEMP','TMP'): os.environ[key]=str(A)
os.environ['NUMBA_CACHE_DIR']=str(A/'numba')
sys.dont_write_bytecode=True
import numpy as np,pandas as pd, scipy
from scipy.signal import lfilter
from scipy.linalg import solveh_banded
from scipy.stats import poisson, spearmanr, rankdata
from numpy.lib.stride_tricks import sliding_window_view
from openpyxl import load_workbook
R=A.parent;D=R;L=D/'portable/legacy';U=R/'model_upgrade/run';G=D/'work/cold-a/geography'
dates=pd.date_range('1993-01','2023-12',freq='MS')
scenarios=('ref','ssp245','ssp585')
catalogues=('native','hourly','perturbed')
windows=(5,7,8,9,10,11,12,15,20,25,30,31)
seeds=(42,1501,2843,4181,7907)
profiles={'nodef':'A','coastal_crest_only':'B','full_defence':'C'}
def sha(file):
 with open(file,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def mat(x):return np.asarray(x,dtype=float)
def csvfile(dest,obj):
 data=pd.DataFrame(obj).to_csv(index=False,float_format='%.16g',lineterminator='\n').encode()
 if str(dest).endswith('.gz'):data=gzip.compress(data,compresslevel=6,mtime=0)
 Path(dest).write_bytes(data)
def roll(x):return sliding_window_view(x,12,axis=-1).mean(-1)
def rng(seed,k):return np.random.default_rng([seed,510,k])
def filtered(x,den,initial=0.):
 m=lfilter([1-.85],[1.,-.85],np.log1p(x/den),axis=-1)
 return m+initial*(.85**np.arange(1,x.shape[-1]+1))
def events(folder):
 data=[]; manifest={}
 for key,fil in zip(catalogues,('native','hourly','n10_s54')):
  path=folder/f'event_{fil}.parquet';manifest[path.name]=sha(path)
  frame=pd.read_parquet(path,filters=[('method','=','primary'),('parent_year','<=',2023)])
  assert frame.parent_year.eq(frame.year).all() and frame.parent_year.between(1945,2023).all()
  frame['cat']=key;frame['pr']=frame.profile.map(profiles)
  frame['sc']=frame.scenario_id.map({('hist_replay' if key=='native' else 'present_2023_baseline'):'ref','ssp245_ar6_primary':'ssp245','ssp585_ar6_primary':'ssp585'})
  assert frame.pr.notna().all() and frame.sc.notna().all()
  data.append(frame)
 x=pd.concat(data,ignore_index=True)
 parents=sorted(x.parent_event_key.unique()); assert len(parents)==102
 x['fam']=x.parent_event_key.map(dict(zip(parents,range(102))))
 x['member']=x.member_id.astype(int)
 assert not x.duplicated(['cat','fam','member','sc','pr']).any()
 x=x.sort_values(['cat','pr','sc','fam','member'])
 for cat in catalogues:
  piece=x[x.cat==cat]
  n=11 if cat=='perturbed' else 1
  assert len(piece)==9*102*n and set(piece.member)==set(range(n))
  assert (piece.groupby(['sc','pr','fam']).size()==n).all()
  for name in ['year','month','event_key']:
   assert piece.groupby(['fam','member'])[name].nunique().eq(1).all()
  assert piece.sc.nunique()==piece.pr.nunique()==3
  assert (piece.month.between(1,12)).all()
 for col in ['total','residential_loss','residential_exposure','residential_wind','residential_gross_water','residential_net_water','residential_overlap','residential_wet_buildings']:
  assert np.isfinite(x[col]).all() and x[col].min()>=-1e-6,col
 np.testing.assert_allclose(x.residential_net_water,x.residential_gross_water-x.residential_overlap,atol=.0001,rtol=1e-11)
 np.testing.assert_allclose(x.residential_loss,x.residential_wind+x.residential_net_water,atol=.0001,rtol=1e-11)
 assert x.residential_exposure.nunique()==1
 assert (x.residential_loss<=x.total+.0001).all()
 compare=x[x.cat=='hourly'];orig=x[(x.cat=='perturbed')&(x.member==0)]
 for key in ['fam','year','month','total','residential_loss','residential_net_water','residential_wind','residential_wet_buildings']:
  np.testing.assert_allclose(compare[key],orig[key],rtol=1e-10,atol=1e-4)
 x['parent_month']=x.fam.map(x.query("cat=='native' and pr=='C' and sc=='ref'").set_index('fam').month)
 assert x[x.cat!='perturbed'].month.eq(x[x.cat!='perturbed'].parent_month).all()
 moved=x.query("cat=='perturbed' and sc=='ref' and pr=='C' and month!=parent_month")
 assert len(moved)==20 and moved.fam.nunique()==5
 print('event summaries',len(x),'moved',len(moved),'families',moved.fam.nunique())
 return x,manifest
def historic(x,base,geo):
 env=base[['sla_m','wind_mps','precip_mm','tmax_C']].copy()
 env.tmax_C=np.maximum(env.tmax_C-28,0)
 lo,hi=np.quantile(env,[.01,.99],axis=0)
 H=np.clip((env.values-lo)/(hi-lo),0,1).mean(1)
 g=geo[geo.scenario=='baseline'].set_index('year')
 E=g.loc[dates.year,'population'].values/g.loc[1993,'population']
 V=g.loc[dates.year,'isr'].values/g.loc[1993,'isr']
 Y=x.query("cat=='native' and sc=='ref' and pr=='C'").groupby(['year','month']).total.sum().reindex(pd.MultiIndex.from_arrays([dates.year,dates.month]),fill_value=0.).values
 mean=Y.mean();S=filtered(Y,mean);maximum=S.max();boost=1+.5*S/maximum
 raw=H*E*V*boost
 h=pd.Series(raw,index=dates).rolling(12,min_periods=6).mean()*100/raw[:6].mean()
 print('historical CRI',h.iloc[-1],'D positive months',sum(Y>0),'mean',mean)
 return H,E,V,Y,mean,S,maximum,raw,h
def hp_end(n):
 w=np.eye(n)
 for k in range(3,n+1):
  d=np.ones(k-2);A=np.zeros((3,k));A[0]=1+129600*np.convolve(d,[1,4,1])
  A[1,:-1]=-259200*np.convolve(d,[1,1]);A[2,:-2]=129600
  w[k-1,:k]=solveh_banded(A,w[k-1,:k],lower=True,check_finite=False)
 return w
class Housing:
 def __init__(self,path):
  book=load_workbook(path,read_only=True,data_only=True)
  header,row=list(book.active.values);book.close()
  assert pd.to_datetime(header[4:160]).equals(pd.date_range('2011-01','2023-12',freq='MS'))
  p=mat(row[4:160]); assert np.isfinite(p).all() and p.min()>0 and len(p)==156
  self.p=p;self.weights=hp_end(480)
  tr=self.weights[:156,:156]@p
  r=np.diff(np.log(p))
  gap=np.abs(p/tr-1)
  vol=np.r_[np.nan,pd.Series(r).rolling(12,min_periods=6).std().values]
  self.gap=gap[6:].mean();self.vol=vol[6:].mean()
  self.raw=gap/self.gap+vol/self.vol
  self.denom=self.raw[6:12].mean()
  self.history=100*pd.Series(self.raw).rolling(12,min_periods=6).mean().dropna().values/self.denom
  assert len(self.history)==145
  assert np.polyfit(np.log(tr/p)[:-1],r,1)[0]<0
  self.trend=r.mean();self.sd=r.std()
 def draw(self,seed,drift=True):
  s=np.random.SeedSequence([seed,501]).spawn(1)[0];n=1000
  y=self.sd*np.random.default_rng(s).standard_normal((n,324))+drift*self.trend
  p=self.p[-1]*np.exp(y.cumsum(1))
  gap=np.abs(p/(np.c_[np.broadcast_to(self.p,(n,156)),p]@self.weights[156:,:].T)-1)
  vol=sliding_window_view(np.c_[np.broadcast_to(np.diff(np.log(self.p))[-11:],(n,11)),y],12,axis=1).std(2,ddof=1)
  return 100*roll(np.c_[np.broadcast_to(self.raw[-11:],(n,11)),gap/self.gap+vol/self.vol])/self.denom
def shocks(seed,H):
 a=H[-60:].reshape(5,12).mean(0);mu=a.mean();a-=mu
 y=H[-120:]-np.tile(a,10)
 intercept,slope=np.linalg.lstsq(np.c_[np.ones(119),y[:-1]],np.diff(y),rcond=None)[0]
 theta=np.clip(-slope,.001,1.99);sigma=(np.diff(y)-intercept-slope*y[:-1]).std(ddof=1)
 slow=pd.Series(H).rolling(36,min_periods=12).mean().diff().std()
 noise=lfilter([slow],[1.,-.974],rng(seed,2).normal(size=(1000,324)),axis=1)
 n=np.arange(1,325)
 zero=lfilter([1.],[1.,theta-1],theta*(mu+noise)+sigma*rng(seed,1).normal(size=(1000,324)),axis=1)+(1-theta)**n*y[-1]+np.tile(a,27)
 unit=lfilter([theta],[1.,theta-1],n/12)
 return zero,unit,dict(mean=mu,theta=theta,sigma=sigma,slow=slow)
def arrivals(x,seed):
 """Same Poisson family counts and IDs. Year labels in [0,26] correspond to 2024 through 2050."""
 base=x.query("sc=='ref' and pr=='C'")
 orig=base.query("cat=='native'").sort_values('fam')
 pert=base.query("cat=='perturbed'").sort_values('event_key')
 cal=base.query("cat=='perturbed'").sort_values(['fam','member']).month.values
 draws=rng(seed,11).random((1000,324)); matched=[];legacy=[]
 for m in range(1,13):
  uniform=draws[:,m-1::12]
  for option in ['matched','legacy']:
   records=orig if option=='matched' else pert
   z=records[records.month==m]
   if z.empty: continue
   rate=len(z)/(79*(1 if option=='matched' else 11))
   cnt=poisson.ppf(uniform,rate).astype(int)
   path,year=np.unravel_index(np.repeat(np.arange(cnt.size),cnt.ravel()),cnt.shape)
   picks=rng(seed,20+m).integers(0,len(z),size=len(path))
   family=z.fam.values[picks]
   if option=='matched':
    member=rng(seed,120+m).integers(0,11,size=len(path))
    matched.append(np.c_[path,year,np.full(len(path),m),family,member,cal[family*11+member]])
   else:
    member=z.member.values[picks]
    legacy.append(np.c_[path,year,np.full(len(path),m),family,member,cal[family*11+member]])
 joint=np.vstack(matched);prior=np.vstack(legacy)
 assert np.all(prior[:,2]==prior[:,5])
 return joint,prior
def totals(x,sc,cat,timing,ids):
 n=11 if cat=='perturbed' else 1
 px,yr,mo,fam,member,own=ids.T
 k=fam*n+member*(n==11)
 if timing=='member':mo=own
 base=x[(x.cat==cat)&(x.pr=='C')]
 now=base[base.sc=='ref'].total.values[k]
 end=base[base.sc==sc].total.values[k]
 severity=now+(end-now)*(yr+1)/27
 m=np.bincount(px*324+12*yr+mo-1,weights=severity,minlength=324000).reshape(1000,324)
 y2050=np.bincount(px[yr==26],weights=severity[yr==26],minlength=1000)
 np.testing.assert_allclose(m[:,-12:].sum(1),y2050,atol=.0001,rtol=1e-12)
 return m
def append(out,seed,sc,key,p,boost=None,loss=None):
 n=len(p);info=dict(seed=seed,scenario=sc,case=key,path=np.arange(1,n+1),mean=p.mean(1),end=p[:,-1])
 if boost is not None:
  info.update(Y2050=loss[:,-12:].sum(1),clip2050=(boost[:,-12:]>1).sum(1),clip324=(boost>1).sum(1),positive2050=(loss[:,-12:]>0).sum(1),positive324=(loss>0).sum(1),D2050=(1+.5*np.clip(boost[:,-12:],0,1)).mean(1),D324=(1+.5*np.clip(boost,0,1)).mean(1))
 out.append(pd.DataFrame(info))
def run(out,folder,history_path,geo_path):
 out.mkdir(parents=True,exist_ok=True)
 x,inputs=events(folder)
 geo=pd.read_csv(geo_path)
 base=pd.read_csv(history_path,parse_dates=[0],index_col=0,float_precision='round_trip')
 assert base.index.equals(dates)
 H,E,V,Y,mu,S,mx,raw,hist=historic(x,base,geo)
 prices=next((L/'data/Exposure_data/房屋').glob('2011-*/*/上海全市二手房价.xlsx'))
 house=Housing(prices)
 inputs.update({p.name:sha(p) for p in (history_path,geo_path,prices)})
 cols=['cat','pr','sc','fam','member','year','month','parent_month','total','residential_loss','residential_exposure','residential_wind','residential_gross_water','residential_overlap','residential_net_water','residential_wet_buildings']
 csvfile(out/'events.csv.gz',x[cols])
 csvfile(out/'history.csv',dict(month=dates.strftime('%Y-%m'),H=H,E=E,V=V,native_C_loss=Y,price_HSI=np.r_[np.full(227,np.nan),house.history]))
 annual=H.reshape(31,12).mean(1)
 slopes={k:np.polyfit(np.arange(k),annual[-k:],1)[0] for k in windows}
 years=[]; paths=[]; counts=[]
 ev={}
 for key,sc in zip(('baseline','ssp245','ssp585'),scenarios):
  g=geo[(geo.scenario==key)&(geo.year>2023)].sort_values('year')
  ev[sc]=np.repeat((g.population.values/geo.population.iloc[0])*(g.isr.values/geo.isr.iloc[0]),12)
 for seed in seeds:
  m,legacy=arrivals(x,seed)
  for mode,ids in [('common',m),('legacy',legacy)]:
   for n in (500,1000):
    v=ids[ids[:,0]<n]
    counts.append(dict(seed=seed,n=n,mode=mode,arrivals=len(v),shifts=(v[:,2]!=v[:,5]).sum(),parents=len(set(v[:,3])),year2050=sum(v[:,1]==26)))
  p=house.draw(seed);zero_price=house.draw(seed,False)
  for name,val in [('price',p),('flat_price',zero_price)]:
   years.append(pd.DataFrame(dict(seed=seed,model=name,path=np.arange(1,1001),mean=val.mean(1),end=val[:,-1])))
  hz,drift,pars=shocks(seed,H)
  for sc,forcing in zip(scenarios,(1.,1.25,2.)):
   level=ev[sc]
   def climate(beta,feedback,urban=level,history=raw):
    weather=np.clip(hz+drift*beta,0,1)
    prod=weather*feedback*urban
    return 100*roll(np.c_[np.broadcast_to(history[-11:],(1000,11)),prod])/history[:6].mean()
   prior=None
   for label,cat,timing,arr in [('native','native','parent',m),('hourly','hourly','parent',m),('perturbed','perturbed','parent',m),('member','perturbed','member',m),('legacy','perturbed','member',legacy)]:
    amount=totals(x,sc,cat,timing,arr)
    if label=='perturbed':prior=amount.reshape(1000,27,12).sum(axis=2)
    if label=='member':np.testing.assert_allclose(prior,amount.reshape(1000,27,12).sum(2),atol=.0001,rtol=1e-12)
    z=filtered(amount,mu,S[-1])/mx
    fb=1+.5*z.clip(0,1)
    append(paths,seed,sc,label,climate(slopes[10]*forcing,fb),z,amount)
   # Legacy target is the reference design for sensitivity to historical drift.
   for length in windows:
    if length==10:continue
    append(paths,seed,sc,f'fit{length}',climate(slopes[length]*forcing,fb))
   append(paths,seed,sc,'common_drift',climate(slopes[10],fb))
   append(paths,seed,sc,'zero_drift',climate(0.,fb))
   append(paths,seed,sc,'fixed_city',climate(slopes[10]*forcing,fb,E[-1]*V[-1]))
   append(paths,seed,sc,'fixed_city_common',climate(slopes[10],fb,E[-1]*V[-1]))
   append(paths,seed,sc,'fixed_city_zero',climate(0.,fb,E[-1]*V[-1]))
   append(paths,seed,sc,'no_feedback',climate(slopes[10]*forcing,1.,level,H*E*V))
  print('simulated',seed,flush=True)
 csvfile(out/'arrivals.csv',counts)
 csvfile(out/'housing.csv.gz',pd.concat(years,ignore_index=True))
 allrows=pd.concat(paths,ignore_index=True)
 cat=allrows[allrows.Y2050.notna()]
 csvfile(out/'catalogues.csv.gz',cat)
 csvfile(out/'drifts.csv.gz',allrows[allrows.Y2050.isna()].iloc[:,:6])
 config={'price_raw_base':house.denom,'price_return_drift':house.trend,'price_return_sd':house.sd,**pars}
 (out/'settings.json').write_text(json.dumps(config,indent=2,sort_keys=True)+'\n',encoding='utf8')
 names='events.csv.gz history.csv arrivals.csv housing.csv.gz catalogues.csv.gz drifts.csv.gz settings.json'.split()
 hashes={n:sha(out/n) for n in names}
 (out/'inputs.json').write_text(json.dumps(hashes,indent=2,sort_keys=True)+'\n',encoding='utf8')
 (out.parent/'simulation.json').write_text(json.dumps(dict(author_inputs=inputs,code=sha(Path(__file__)),python=sys.version,versions=dict(numpy=np.__version__,pandas=pd.__version__,scipy=scipy.__version__),public=hashes,projected_paths=len(allrows),hazard_slopes=slopes),indent=2,ensure_ascii=False)+'\n',encoding='utf8')
if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('--loss',type=Path,default=U/'loss')
 parser.add_argument('--out',type=Path,default=A/'public')
 parser.add_argument('--weather',type=Path,default=D/'work/cold-a/historic/s5-rebuilt/cri_base_inputs.csv')
 parser.add_argument('--geo',type=Path,default=G/'annual_inputs.csv')
 args=parser.parse_args()
 run(args.out,args.loss,args.weather,args.geo)
