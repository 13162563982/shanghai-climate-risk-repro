"""U64–U68. Standard-library replay of historical blocks and projection contrasts."""
import csv, math, statistics as st, gzip, runpy
from pathlib import Path
D=Path(__file__).resolve().parent
def write(out,root=D.parent):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 pairing=runpy.run_path(str(root/'pairing/verify_pairing.py'))
 read=pairing['rows']; rho=pairing['rho']; permute=pairing['permute']
 def save(name,rows):pairing['save'](out/('channel_'+name+'.csv'),rows)
 def get(file):return list(read(file))
 def col(rs,k):return [float(a[k]) for a in rs]
 def quant(x,q):
  t=sorted(x);u=(len(t)-1)*q;i=int(u)
  return t[i]+(u-i)*(t[i+1]-t[i])
 hist=get(root/'dependence/monthly.csv')
 hs=get(D/'housing.csv')
 months=[r['month'] for r in hs]
 assert len(hs)==145 and months==[r['month'] for r in hist]
 x={k:col(hist,k) for k in hist[0] if k!='month'}
 x.update({k:col(hs,k) for k in hs[0] if k!='month'})
 for u,v in [('listing_pure','current_h'),('official_pure','alt_h')]:
  assert max(abs(a-b) for a,b in zip(x[u],x[v]))<1e-6 and pairing["ranks"](x[u])==pairing["ranks"](x[v])
 cases={'early':('early_c','early_h'),'submitted':('submitted_c','submitted_h'),'price':('current_c','current_h'),'tail':('current_c','listing_dynamic'),'official':('current_c','alt_h')}
 serial=[]
 for name in sorted({k for u in cases.values() for k in u}):
  a=x[name];n=len(a);m=st.fmean(a);aa=[v-m for v in a];ss=sum(v*v for v in aa);Q=0.
  for j in range(1,13):
   ac=sum(u*v for u,v in zip(aa,aa[j:]))/ss
   Q+=n*(n+2)*ac**2/(n-j)
   if j in (1,6,12):serial.append(dict(series=name,lag=j,acf=ac,Q=Q))
 save('serial',serial)
 bands=[];rolling=[]
 for name,(u,v) in cases.items():
  for n in (36,60,84,97):
   for i in range(146-n):
    rolling.append(dict(series=name,n=n,start=months[i],end=months[i+n-1],rho=rho(x[u][i:i+n],x[v][i:i+n])))
 save('rolling',rolling)
 groups={6:[],12:[],24:[]}
 for r in read(D/'blocks.csv.gz'):
  n=int(r['length']);b=groups[n];assert int(r['replicate'])==len(b)
  start=list(map(int,r['starts'].split(',')))
  assert all(0<=i<=145-n for i in start)
  ix=[j for i in start for j in range(i,i+n)][:145];assert len(ix)==145
  b.append(ix)
 for n,group in groups.items():
  assert len(group)==2000
  def interval(k,f,est,z):
   bands.append(dict(series=k,method=f,months=n,estimate=est,low=quant(z,.025),high=quant(z,.975)))
  draws={}
  for name,(u,v) in cases.items():
   a,b=x[u],x[v];pr=[];sr=[]
   for ix in group:
    c=[a[i] for i in ix];h=[b[i] for i in ix]
    pr.append(st.correlation(c,h));sr.append(rho(c,h))
   interval(name,'Pearson',st.correlation(a,b),pr);interval(name,'Spearman',rho(a,b),sr)
   draws[name]=sr
  interval('tail_minus_price','Spearman',rho(x['current_c'],x['listing_dynamic'])-rho(x['current_c'],x['listing_pure']),[a-b for a,b in zip(draws['tail'],draws['price'])])
 save('blocks',bands)
 def detrend(y):
  a,b=st.linear_regression(range(len(y)),y)
  return [v-(i*a+b) for i,v in enumerate(y)]
 def diff(y):return [math.log(b)-math.log(a) for a,b in zip(y,y[1:])]
 factors=get(root/'cri/cri_monthly.csv')
 assert [r['date'][:7] for r in factors[-145:]]==months
 history=[]
 for d in (1,0):
  raw=[math.prod(float(q[k]) for k in ('HEVD' if d else 'HEV')) for q in factors]
  for w in (1,6,12,24):
   a=[st.fmean(raw[i-w:i]) for i in range(len(raw)-144,len(raw)+1)]
   if d and w==12:assert rho(a,x['current_c'])>.999999
   for h in ['listing_pure','listing_dynamic','official_pure','official_dynamic']:
    b=x[h]
    history.append(dict(feedback=d,window=w,housing=h,level=rho(a,b),detrended=rho(detrend(a),detrend(b)),changes=rho(diff(a),diff(b))))
 save('history',history)
 sets={};sims={}
 for r in read(root/'pairing/simulated.csv'):
  sets.setdefault((int(r['seed']),r['scenario']),[]).append(r)
 for r in read(D/'simulations.csv.gz'):
  sims.setdefault((r['source'],int(r['seed']),r['scenario']),[]).append(r)
 assert len(sets)==15 and len(sims)==20
 targets={k:rho(x['current_c'],x[v]) for k,v in [('listing','listing_pure'),('official','official_pure')]}
 ci=next(r for r in bands if r['series']=='price' and r['months']==12 and r['method']=='Spearman')
 scs=['baseline','ssp585'];end=[];proof=[];stress=[];inter=[]
 def evaluate(c,h,p):return st.median(math.sqrt(z*h[j]) for z,j in zip(c,p))
 def extreme(c,h,small):
  n=len(c);k=n//2+1
  a=sorted(range(n),key=c.__getitem__,reverse=not small)
  b=sorted(range(n),key=h.__getitem__,reverse=not small)
  p=[0]*n
  for i,j in zip(a,b[:k][::-1]+b[k:]):p[i]=j
  return p
 for seed in sorted({k[0] for k in sets}):
  for n in (500,1000):
   both=[sets[seed,sc][:n] for sc in scs]
   assert all([int(r['path']) for r in y]==list(range(1,n+1)) for y in both)
   C=[col(z,'cend') for z in both];A=[col(z,'cbar') for z in both]
   factors=[math.sqrt(b/a) for a,b in zip(*C)]
   for source in targets:
    data=[sims[source,seed,sc][:n] for sc in scs]
    assert all([int(r['path']) for r in y]==list(range(1,n+1)) for y in data)
    H=[col(z,'hmean') for z in data];off=[col(z,'noD') for z in data]
    hsims={v:[col(z,v) for z in data] for v in ['pure','fixed','dynamic']}
    assert H[0]==H[1] and hsims['pure'][0]==hsims['pure'][1] and hsims['fixed'][0]==hsims['dynamic'][0]
    if source=='listing':
     for j in range(2):
      assert max(abs(u-v) for u,v in zip(H[j],col(both[j],'hbar')))<1e-7
      assert max(abs(u-v) for u,v in zip(hsims['pure'][j],col(both[j],'hend')))<1e-7
     for name in ('down','up'):
      med=[];ranks=[]
      for j in range(2):
       p=extreme(C[j],hsims['pure'][j],j==(name=='down'));assert sorted(p)==list(range(n))
       med.append(evaluate(C[j],hsims['pure'][j],p))
       ranks.append(rho(A[j],[H[j][i] for i in p]))
      stress.append(dict(seed=seed,n=n,case=name,ref=med[0],high=med[1],gap=100*(med[1]/med[0]-1),rho_ref=ranks[0],rho_high=ranks[1]))
    rules={'history':targets[source]}
    if source=='listing':rules.update(random=None,zero=0,low=ci['low'],high=ci['high'])
    err=0.
    for label,target in rules.items():
     pair=[permute(a,h,target) if target!=None else [int(r['random'+str(n)])-1 for r in ys] for a,h,ys in zip(A,H,both)]
     for j,p in enumerate(pair):
      assert sorted(p)==list(range(n))
      if target!=None:assert abs(rho(A[j],[H[j][i] for i in p])-target)<.00101
     for mode,pp in [('separate',pair),('common',[pair[0]]*2)]:
      par=dict(source=source,seed=seed,n=n,rule=label,assignment=mode)
      ach=[rho(A[j],[H[j][i] for i in p]) for j,p in enumerate(pp)]
      gap={}
      for d,cl in [(1,C),(0,off)]:
       for v,prices in hsims.items():
        ref,high=[evaluate(c,h,p) for c,h,p in zip(cl,prices,pp)]
        delta=100*(high/ref-1);gap[d,v]=delta
        end.append(dict(**par,feedback=d,housing=v,reference=ref,high=high,gap=delta,rho_ref_on=ach[0],rho_high_on=ach[1]))
        if mode=='common' and v=='pure' and d:
         assert min(factors)-1e-10<=high/ref<=max(factors)+1e-10
         err=max(err,max(abs(math.sqrt(C[1][i]*prices[1][u])/math.sqrt(C[0][i]*prices[0][u])-factors[i]) for i,u in enumerate(pp[0])))
      a,b=[gap[j,'dynamic']-gap[j,'fixed'] for j in (1,0)]
      inter.append(dict(**par,tail_on=a,tail_off=b,interaction_pp=a-b,feedback_pure_pp=gap[1,'pure']-gap[0,'pure']))
    assert err<1e-12
    proof.append(dict(seed=seed,n=n,source=source,nonpositive=sum(v<=1 for v in factors),minimum=100*(min(factors)-1),maximum=100*(max(factors)-1),max_error=err))
 assert len(end)==720 and len(proof)==20 and len(inter)==120
 for name,r in [('matrix',end),('identity',proof),('stress',stress),('interaction',inter)]:save(name,r)
if __name__=='__main__':write(D.parent/'recomputed')

