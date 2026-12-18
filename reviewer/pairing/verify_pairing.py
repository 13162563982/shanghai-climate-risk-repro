"""Reproduce Table U21 and the data for Fig. S22 using Python 3.11+."""
from pathlib import Path
import math,csv,gzip,json,statistics as st
D=Path(__file__).resolve().parent
scenarios=['baseline','ssp245','ssp585']
def rows(f):
 with (gzip.open if f.suffix=='.gz' else open)(f,'rt',encoding='utf-8-sig',newline='') as h:
  yield from csv.DictReader(h)
def save(p,rs):
 with p.open('w',encoding='utf8',newline='') as h:
  w=csv.DictWriter(h,fieldnames=rs[0].keys(),lineterminator='\n');w.writeheader();w.writerows(rs)
def ranks(a):
 i=sorted(range(len(a)),key=a.__getitem__);v=[0]*len(a);j=0
 while j<len(a):
  end=j+1
  while end<len(a) and a[i[end]]==a[i[j]]:end+=1
  for k in i[j:end]:v[k]=(j+1+end)*.5
  j=end
 return v
def rho(a,b):return st.correlation(ranks(a),ranks(b))
def permute(a,b,t):
 # Use centred unit-variance ranks and the residual perpendicular to climate ranks.
 n=len(a)
 def norm(x):
  r=ranks(x);mu=st.fmean(r);sd=st.pstdev(r)
  return [(i-mu)/sd for i in r]
 x,y=norm(a),norm(b)
 r0=st.fmean(i*j for i,j in zip(x,y))
 e=[j-r0*i for i,j in zip(x,y)];sd=st.pstdev(e)
 e=[v/sd for v in e]
 ys=sorted(range(n),key=b.__getitem__)
 def fit(z):
  k=math.sqrt(max(0,1-z*z));per=[None]*n
  for i,j in zip(sorted(range(n),key=lambda l:z*x[l]+k*e[l]),ys):per[i]=j
  return per,st.fmean(x[i]*y[j] for i,j in enumerate(per))
 p,r=fit(t)
 if abs(r-t)>.001:
  lo,hi=-1,1
  for _ in range(32):
   mid=(lo+hi)/2
   pm,rm=fit(mid)
   if abs(rm-t)<abs(r-t):p,r=pm,rm
   if abs(r-t)<=.0005:break
   if rm<t:lo=mid
   else:hi=mid
 return p
def write(out):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 ref=next(r for r in rows(D.parent/'data/housing_association_blocks.csv') if r['block_months']=='12')
 target=float(ref['rho'])
 controls={'historical_path_means':target,'random_independent':None,'zero_path_rank':0.,'low_block_limit':float(ref['ci025']),'high_block_limit':float(ref['ci975'])}
 paths={}
 for r in rows(D.parent/'data/index_monthly_paths.csv.gz'):
  if r['branch']!='dynamic_ev' or r['variant']!='pure':continue
  c,h=paths.setdefault((r['scenario'],int(r['path'])),([],[]))
  assert len(c)+1==int(r['month']) and r['seed']=='42' and r['n_paths']=='500'
  c.append(float(r['CRI']));h.append(float(r['HSI']))
 assert len(paths)==1500
 stats={};months=[];scatter=[];pairs={}
 for s in scenarios:
  cs,hs=zip(*(paths[s,i] for i in range(1,501)))
  assert all(len(q)==324 for q in cs+hs)
  mc,mh=map(lambda a:list(map(st.fmean,a)),(cs,hs))
  rs=[rho(c,h) for c,h in zip(zip(*cs),zip(*hs))]
  ce,he=[c[-1] for c in cs],[h[-1] for h in hs]
  pairs[s]=(mc,mh,ce,he)
  stats[s]=dict(mean_path=rho(mc,mh),dec2050=rs[-1],monthly_mean=st.fmean(rs),monthly_median=st.median(rs),minimum=min(rs),maximum=max(rs),negative=sum(x<0 for x in rs))
  months.extend(dict(scenario=s,month=i+1,date=f'{2024+i//12}-{1+i%12:02}',rho=v) for i,v in enumerate(rs))
  for i,(a,b,c,h) in enumerate(zip(*map(ranks,pairs[s])),1):
   scatter.append(dict(scenario=s,path=i,mean_cri=a,mean_hsi=b,end_cri=c,end_hsi=h))
 assert abs(stats['ssp585']['dec2050']-.0537815271261085)<1e-10
 sets={}
 for r in rows(D/'simulated.csv'):
  q=sets.setdefault((int(r['seed']),r['scenario']),[])
  assert int(r['path'])==len(q)+1
  q.append(r)
 assert len(sets)==15 and all(len(q)==1000 for q in sets.values())
 results=[];base={}
 for (seed,s),q in sorted(sets.items()):
  for n in (500,1000):
   a,b,c,h=([float(r[k]) for r in q[:n]] for k in ['cbar','hbar','cend','hend'])
   for method,t in controls.items():
    p=permute(a,b,t) if t!=None else [int(r['random'+str(n)])-1 for r in q[:n]]
    assert sorted(p)==list(range(n))
    hb=[b[j] for j in p];he=[h[j] for j in p]
    achieved=rho(a,hb)
    if t!=None:assert abs(achieved-t)<.00101
    if n==500 and seed==42 and method=='historical_path_means':
     for x,y in zip((a,hb,c,he),pairs[s]):assert max(abs(i-j) for i,j in zip(x,y))<1e-8
    med=st.median(math.sqrt(i*j) for i,j in zip(c,he))
    tc,th=(st.quantiles(y,n=10,method='inclusive')[-1] for y in (c,h))
    count=sum(i>tc and j>th for i,j in zip(c,he))
    if s=='baseline':base[seed,n,method]=med
    change=100*(med/base[seed,n,method]-1)
    results.append(dict(seed=seed,n=n,scenario=s,method=method,target=t,rho=achieved,median=med,joint=count,contrast=change))
 high=[x for x in results if x['scenario']=='ssp585']
 assert len(high)==50 and round(min(r['contrast'] for r in high),2)==13.74 and round(max(r['contrast'] for r in high),2)==15.62
 save(out/'pair_monthly.csv',months);save(out/'pair_ranks.csv',scatter);save(out/'pair_controls.csv',results)
 (out/'pairing_U21.json').write_text(json.dumps(stats,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':write(D.parent/'recomputed')
