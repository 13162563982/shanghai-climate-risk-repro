"""Reconstruct annual and monthly diagnostics from dimensionless inputs (Python 3.11+)."""
from pathlib import Path
from statistics import fmean as mean,median,correlation
from math import sqrt,log1p,isclose
from collections import defaultdict
import csv,gzip,sys,math
D=Path(__file__).resolve().parent
def read(path):
 with (gzip.open if path.suffix=='.gz' else open)(path,'rt',encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def rank(x):
 d=defaultdict(list)
 for i,k in enumerate(sorted(x)):d[k].append(i+1)
 z={k:mean(l) for k,l in d.items()}
 return [z[k] for k in x]
def rho(x,y,cut=5):
 if len(x)<cut or min(len(set(x)),len(set(y)))<2:return None
 return correlation(rank(x),rank(y))
def residual(x,y):
 x=[v-mean(x) for v in x];m=mean(y);s=sum(t*a for t,a in zip(x,y))/sum(t*t for t in x)
 return [a-m-s*t for t,a in zip(x,y)]
def quant(x,q):
 u=sorted(x);p=q*(len(x)-1);k=int(p);return u[k]+(p-k)*(u[min(k+1,len(u)-1)]-u[k])
def summary(t,x,y):
 a=rho(x,y)
 if a is None:return [len(x)]+[None]*9
 scale=median([z for z in y if z>0])
 r=residual(t,x)
 def detr(s):return rho(r,residual(t,[log1p(i/s) for i in y]))
 def delta(v):return [v[i]-v[i-1] for i in range(1,len(v)) if t[i]==t[i-1]+1]
 dx,dy=map(delta,(x,y))
 leave=[rho(x[:i]+x[i+1:],y[:i]+y[i+1:]) for i in range(len(y))]
 good=[z for z in leave if z is not None]
 rx,ry=[residual(rank(t),rank(v)) for v in (x,y)]
 partial=correlation(rx,ry) if min(max(q)-min(q) for q in [rx,ry])>1e-9 else None
 return [len(x),a,detr(scale),detr(1),partial,len(dx),rho(dx,dy),min(good,default=None),max(good,default=None),leave[y.index(max(y))]]
def avg(x,w):
 return [mean(x[i+1-w:i+1]) if i+1>=w else None for i in range(len(x))]
def damage(loss,a=.85,coef=.5,cap=1,q=1):
 v=0;series=[]
 for x in loss:
  v=a*v+(1-a)*log1p(x/mean(loss));series.append(v)
 mx=quant(series,q)
 assert mx>0
 return [1+coef*min(y/mx,cap) for y in series]
def annual(w,yr,mode):
 i=12*(yr-1993)
 if mode=='Dec':return w[i+11]
 if mode=='JunOct':return mean(w[i+5:i+10])
 return mean(w[i:i+12])
def write(out,root=None):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 root=Path(root or D.parent)
 def save(label,head,rows):
  with (out/('valid_'+label+'.csv')).open('w',encoding='utf8',newline='') as f:
   wr=csv.writer(f,lineterminator='\n');wr.writerow(head.split())
   for row in rows:wr.writerow([format(n,'.12g') if isinstance(n,float) else n for n in row])
 inputs=list(read(root/'cri/cri_monthly.csv'));f=list(read(root/'drivers/factors.csv'));v=list(read(D/'variants.csv'))
 assert len(inputs)==len(f)==len(v)==372 and all(i['date']==j['date']==k['date'] for i,j,k in zip(inputs,f,v))
 H,E,V,B,loss=[[float(r[k]) for r in inputs] for k in ['H','E','V','D','loss']]
 count,peak=[[float(r[k]) for r in f] for k in ['tc_frequency','tc_peak_wind']]
 product=lambda *x:[math.prod(i) for i in zip(*x)]
 assert max(abs(a-b) for a,b in zip(damage(loss),B))<1e-10
 obs={int(r['year']):float(r['amount']) for r in read(root/'data/bulletin.csv') if r['amount']}
 series={'marine':obs,'positive':{y:a for y,a in obs.items() if a>0},'occurrence':{y:int(a>0) for y,a in obs.items()}}
 impacts=list(read(D/'impacts.csv'));monthly={};detail=[]
 for key in ['amount','affected','crop','collapsed','damaged','fatal_missing']:
  for period,container in [('year',series),('month',monthly)]:
   bins=defaultdict(list)
   for r in impacts:
    y=int(r['year']);bins[y if period=='year' else (y-1993)*12+int(r['month'])-1].append(r[key])
   container[key]={i:sum(map(float,values)) for i,values in bins.items() if all(values)}
   for i,values in sorted(bins.items()):
    detail.append([key,period,i if period=='year' else inputs[i]['date'],len(values),sum(bool(k) for k in values),container[key].get(i)])
 assert [len(series[k]) for k in ('marine','positive','amount')]==[18,12,14]
 save('coverage','measure period date records available sum',detail)
 tc=[(a+b)/2 for a,b in zip(count,peak)]
 cases={'count':count,'peak':peak,'urban':product(E,V),'loss':loss}
 for n,x in [('TC',tc),('broad',H)]:
  cases.update({n:x,n+'_E':product(x,E),n+'_V':product(x,V),n+'_EV':product(x,E,V),n+'_EVD':product(x,E,V,B)})
 scores=[];pairs=[];month=[]
 for n,x in cases.items():
  for w in (1,3,6,12,18,24):
   a=avg(x,w)
   for mode in ['year','Dec','JunOct']:
    for k,s in series.items():
     t=sorted(s);signals=[annual(a,i,mode) for i in t];y=[s[i] for i in t]
     scores.append([n,w,mode,k]+summary(t,signals,y))
     if w in (1,12) and mode=='year':
      pairs.extend([n,w,k,i,val,r] for i,val,r in zip(t,signals,y))
   for k,s in monthly.items():
    t=sorted(s);month.append([n,w,k,len(t),rho([a[i] for i in t],[s[i] for i in t])])
 concord=[]
 for n,x in cases.items():
  for w in (1,12):
   z=avg(x,w);yes=[annual(z,i,'year') for i in obs if obs[i]>0];no=[annual(z,i,'year') for i in obs if obs[i]==0]
   concord.append([n,w,len(yes),len(no),mean(float(a>b)+.5*(a==b) for a in yes for b in no)])
 save('concordance','series window positive zero concordance',concord)
 save('months','series window measure n rho',month)
 save('pairs','series window measure year signal observed',pairs)
 save('association','series window mode measure n rho detrended legacy_log1p partial_rank adjacent_n adjacent_rho leave_low leave_high omit_max',scores)
 def test(n,w,k,b):
  a=next(r[5] for r in scores if r[:4]==[n,w,'year',k]);assert abs(a-b)<1e-8,(a,b)
 test('TC',1,'marine',.62498847267);test('TC_EVD',12,'marine',-.25963403728);test('broad_EVD',12,'marine',-.57392787187)
 test('broad_EVD',12,'amount',-.25274725275)
 # Historical changes under the same variants as the forward endpoint files.
 paths=defaultdict(list);at={}
 for r in read(root/'data/index_paired_endpoints.csv.gz'):
  if r['branch']=='dynamic_ev' and r['variant']=='pure':at[r['scenario'],int(r['path'])]=float(r['HSI_last']),float(r['CRI_last'])
 for r in read(D/'endpoints.csv.gz'):
  k,sc=r['case'],r['scenario'];z=float(r['CRI']);housing,base=at[sc,int(r['path'])]
  if k=='reference':assert abs(z-base)<1e-5
  paths[k,sc].append((z,sqrt(housing*z),int(r['clipped_months'])))
 results=[]
 for n in sorted({k for k,s in paths}):
  def col(k):return [float(r[k]) for r in v]
  x=col(n) if n in ('minmax','relative_rank','no_upper','p05') else H
  m=col(n) if n.endswith(('hist','synth')) else loss[:]
  if n=='omit_two':
   for i in sorted(range(len(m)),key=m.__getitem__)[-2:]:m[i]=0
  elif n.startswith('omit_'):m[(int(n[5:9])-1993)*12+int(n[9:])-1]=0
  d=damage(m,{'alpha70':.7,'alpha95':.95}.get(n,.85),{'off':0,'double':1}.get(n,.5),{'half_cap':.5,'no_cap':math.inf}.get(n,1),.95 if n=='p95_state' else 1)
  raw=product(x,E,V,d);cri=[100*mean(raw[max(0,i-11):i+1])/mean(raw[:6]) for i in range(len(raw))]
  yrs=list(range(1994,2024));ts=[annual(cri,y,'year') for y in yrs]
  slope=sum((y-mean(yrs))*value for y,value in zip(yrs,ts))/sum((y-mean(yrs))**2 for y in yrs)
  stats=[rho([annual(cri,i,'year') for i in series[k]],list(series[k].values())) for k in ['marine','amount']]
  lo,hi=[paths[n,k] for k in ('baseline','ssp585')]
  assert len(lo)==len(hi)==500
  C,A,L=zip(*hi);ref=median([r[1] for r in lo])
  results.append([n,sum(a>0 for a in m),cri[-1],slope,*stats,median(C),quant(C,.9),sum(L),median(A),ref,100*(median(A)/ref-1)])
 save('sensitivity','case loss_months CRI2023 slope marine CFDID CRI2050 q90 clipped CCHI2050 CCHI_ref contrast',results)
 # Replay all sixteen observed-factor substitutions on common paths.
 folds=list(read(D/'fold_components.csv'));ref=list(read(root/'data/folds.csv'))
 assert len(folds)==len(ref)==156
 draws=iter(read(D/'draws.csv.gz'));rows=[];full=[]
 for j,y in enumerate(range(2010,2023)):
  F=[{k:float(v) if v else None for k,v in r.items()} for r in folds[12*j:12*j+12]]
  assert F[0]['year']==y
  warm=[r['warm'] for r in F[:-1]];origin=F[0]['denominator']
  def score(vec):return [100*mean((warm+vec)[i:i+12])/origin for i in range(12)]
  actual=score([r['H1']*r['E1']*r['V1']*r['D1'] for r in F])
  a=[[] for _ in range(16)]
  for p in range(1000):
   raw=[next(draws) for i in range(12)]
   assert int(raw[0]['year'])==y and int(raw[-1]['path'])==p
   h=[float(t['hazard']) for t in raw];d=[float(t['feedback']) for t in raw]
   for mask in range(16):
    s=0.;out1=[]
    for i,r in enumerate(F):
     s+=(r['H1'] if mask&1 else h[i])*(r['E1'] if mask&2 else r['E'])*(r['V1'] if mask&4 else r['V'])*(r['D1'] if mask&8 else d[i])
     out1.append(100*(s+sum(warm[i:]))/origin/12)
    a[mask].append(out1)
  cases={str(m):[median(x) for x in zip(*a[m])] for m in range(16)}
  for l in ['seasonal_H','five_H']:cases[l]=score([r[l]*r['E']*r['V']*r['D'] for r in F])
  cases['cover_trend']=[a0+(o0-a0)*F[i]['V_alt']/F[i]['V'] for i,o0 in enumerate(cases['0']) for a0 in [100*sum(warm[i:])/12/origin]]
  cases['season_trend']=score([r['seasonal_H']*r['E']*r['V_alt']*r['D'] for r in F])
  cases['prior_raw']=score([r['prior_raw'] for r in F])
  cases['flat']=[F[0]['prior_mean']*100/origin]*12
  for k,vals in cases.items():
   rows.extend([[k,y,i+1,w,actual[i],w-actual[i]] for i,w in enumerate(vals)])
  for i,t in enumerate(zip(*a[0])):
   b=ref[j*12+i]
   item=[actual[i],cases['seasonal_H'][i],quant(t,.1),median(t),quant(t,.9)]
   assert all(abs(u-float(b[k]))<1e-7 for u,k in zip(item,'actual persistence p10 p50 p90'.split()))
   a0=100*sum(warm[i:])/12/origin
   full.append([y,i+1,*item,*[a0+(u-a0)*F[i]['V_alt']/F[i]['V'] for u in item[2:]]])
 assert next(draws,None) is None
 assert sum(t[-3]<=t[2]<=t[-1] for t in full)==111
 assert sum(t[4]<=t[2]<=t[6] for t in full)==73
 save('bands','origin lead actual persistence p10 p50 p90 trend10 trend50 trend90',full)
 save('folds','rule origin lead estimate actual error',rows)
 metrics=[]
 for rule in cases:
  r=[t[-1] for t in rows if t[0]==rule]
  metrics.append([rule,mean(r),mean(map(abs,r)),sqrt(mean(t*t for t in r)),sum(u>0 for u in r)])
 assert abs(metrics[0][3]-135.370416)<1e-5
 save('scores','rule bias MAE RMSE over',metrics)
if __name__=='__main__':write(D.parent/'recomputed',sys.argv[1] if len(sys.argv)>1 else None)
