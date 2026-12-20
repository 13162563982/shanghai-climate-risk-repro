"""Offline standard-library recalculation of U72-U74 from event totals and unpaired path statistics."""
from pathlib import Path
import csv,gzip,math,statistics as st,sys,hashlib,json,itertools
from collections import defaultdict
HERE=Path(__file__).resolve().parent
SC=('ref','ssp245','ssp585')
CAT=('native','hourly','perturbed')
CORE=(*CAT,'member','legacy')
WINDOWS=(5,7,8,9,10,11,12,15,20,25,30,31)
CASES=(*CORE,*('fit'+str(i) for i in WINDOWS if i!=10),'common_drift','zero_drift','fixed_city','fixed_city_common','fixed_city_zero','no_feedback')
SEEDS=(42,1501,2843,4181,7907)
def require(cond,msg):
 if not cond: raise ValueError(msg)
def read(n):
 path=HERE/n
 opener=gzip.open if n.endswith('gz') else open
 with opener(path,'rt',encoding='utf-8-sig',newline='') as f: yield from csv.DictReader(f)
def save(d,n,r):
 def value(x):
  if isinstance(x,float):
   require(math.isfinite(x),str((n,x)))
   return format(x,'.12g')
  return x
 with (d/(n+'.csv')).open('w',encoding='utf8',newline='') as f:
  w=csv.writer(f,lineterminator='\n'); w.writerow(list(r[0]))
  for row in r:
   require(list(row)==list(r[0]),n+' columns')
   w.writerow([value(a) for a in row.values()])
def pct(a,b):
 require(b>0,'nonpositive denominator')
 return 100*(a/b-1)
def quantile(z,q):
 h=q*(len(z)-1);i=int(h);return z[i]+(z[min(i+1,len(z)-1)]-z[i])*(h-i)
def qs(v):
 z=sorted(v);return [quantile(z,q) for q in [.1,.5,.9]]
def ranks(v):
 n=len(v);p=sorted(range(n),key=v.__getitem__);r=[0.]*n
 k=0
 while k<n:
  j=k+1
  while j<n and v[p[j]]==v[p[k]]:j+=1
  for i in p[k:j]:r[i]=(j+k+1)/2.
  k=j
 return r
def unit(y):
 mu=sum(y)/len(y)
 sd=math.sqrt(sum((a-mu)**2 for a in y)/len(y));require(sd>0,'constant path statistic')
 return [(a-mu)/sd for a in y]
def dot(x,y):return math.fsum(a*b for a,b in zip(x,y))/len(x)
def corr(x,y):return dot(unit(ranks(x)),unit(ranks(y)))
def ordered(a,b,p):
 return dot(a,[b[j] for j in p])
def reorder(x,y,t):
 """Rank whitening and re-ranking. Only scalar path means are matched."""
 n=len(x);pre=dot(x,y);res=unit([b-pre*a for a,b in zip(x,y)])
 yord=sorted(range(n),key=y.__getitem__)
 def it(c):
  s=math.sqrt(max(0,1-c*c));o=sorted(range(n),key=lambda j:c*x[j]+s*res[j])
  ix=[0]*n
  for j,k in zip(o,yord):ix[j]=k
  return ix,ordered(x,y,ix)
 best,rr=it(t)
 if abs(rr-t)>.001:
  lo,hi=-1.,1.
  for _ in range(32):
   mid=(lo+hi)/2;p,r=it(mid)
   if abs(r-t)<abs(rr-t):best,rr=p,r
   if abs(rr-t)<=.0005:break
   if r<t:lo=mid
   else:hi=mid
 require(abs(rr-t)<.01 and sorted(best)==list(range(n)),'pairing')
 return best
def avg(x):
 return math.fsum(x)/len(x)
def trailing(z):
 return [avg(z[max(0,t-11):t+1]) for t in range(5,len(z))]
def es(v):
 """All records have equal conditional weight. Split any mass tied at the cutoff."""
 if not v:raise ValueError('empty event support')
 z=sorted(v,reverse=True);k=len(z)*.05
 i=int(k);return (math.fsum(z[:i])+(k-i)*z[i])/k
def share(rows,losses):
 mass=len(rows)*.05
 boundary=sorted(losses,reverse=True)[math.ceil(mass)-1]
 n0=sum(v>boundary for v in losses);n1=losses.count(boundary)
 weights=[(1 if v>boundary else (mass-n0)/n1 if v==boundary else 0)/mass for v in losses]
 require(abs(sum(weights)-1)<1e-10,'mass')
 contrib=defaultdict(float)
 for r,t,w in zip(rows,losses,weights):
  if t*w>0:contrib[r[0]]+=t*w
 water=sum(r[6]*w/r[3] for r,w in zip(rows,weights))
 return len(contrib),max(contrib.values(),default=0)/sum(contrib.values()) if contrib else 0,water,contrib
def inspect_events():
 # Columns: family, member, absolute calendar month, valuation base, wind, gross water, net water, overlap, wet buildings, total city loss.
 books=defaultdict(list);moved=[];exposure=set()
 for r in read('events.csv.gz'):
  key=(r['cat'],r['pr'],r['sc']); yr,m=int(r['year']),int(r['month'])
  z=(int(r['fam']),int(r['member']),yr*12+m,*[float(r[k]) for k in ('residential_exposure','residential_wind','residential_gross_water','residential_net_water','residential_overlap','residential_wet_buildings','total')])
  require(1945<=yr<=2023 and 1<=m<=12 and all(math.isfinite(t) and t>=-1e-6 for t in z),'invalid event')
  require(abs(z[5]-z[7]-z[6])<1e-3 and abs(z[4]+z[6]-float(r['residential_loss']))<1e-3,'residential components')
  exposure.add(z[3])
  if key==('perturbed','C','ref') and m!=int(r['parent_month']):moved.append(z[0])
  books[key].append(z)
 require(len(moved)==20 and len(set(moved))==5 and len(exposure)==1,'month or exposure')
 require(set(books)==set(itertools.product(CAT,'ABC',SC)),'incomplete scenarios')
 for (k,pr,sc),rows in books.items():
  expected=list(itertools.product(range(102),range(11 if k=='perturbed' else 1)))
  require([r[:2] for r in rows]==expected,k+' event keys')
  require([r[:4] for r in rows]==[r[:4] for r in books[k,pr,'ref']],'scenario mismatch')
  require([r[:4] for r in rows]==[r[:4] for r in books[k,'C',sc]],'profile mismatch')
 return books
def historical(records):
 weather=[float(r['H']) for r in records];y=[float(r['native_C_loss']) for r in records]
 require(len(records)==372 and len(y)==372 and min(y)>=0,'historical support')
 den=avg(y);z=0;states=[]
 for v in y:z=.85*z+.15*math.log1p(v/den);states.append(z)
 scale=max(states)
 products=[a*float(r['E'])*float(r['V'])*(1+.5*min(1,z/scale)) for a,r,z in zip(weather,records,states)]
 raw=trailing(products)
 c=[100*v/raw[0] for v in raw][-145:]
 p=[float(r['price_HSI']) for r in records if r['price_HSI']]
 require(len(p)==145 and min(p)>0,'housing support')
 annual=[avg(weather[i:i+12]) for i in range(0,len(weather),12)]
 slopes={i:st.linear_regression(range(i),annual[-i:]).slope for i in WINDOWS}
 unboosted=[a*float(r['E'])*float(r['V']) for a,r in zip(weather,records)]
 return c,p,slopes,100*avg(unboosted[-12:])/avg(unboosted[:6])
def tail_details(books,hist,price,b0):
 tail={}; detail=[]; annual=[]; month=2023*12+12
 for cat,pr in itertools.product(CAT,'ABC'):
  ref=books[cat,pr,'ref']
  
  def val(row):return (row[4]+row[6])/row[3]
  raw=[es([val(r) for r in ref if k-60<r[2]<=k]) for k in range(2010*12+1,month+1)]
  prior=trailing(raw)[-150:]
  scale=avg(prior);require(scale>0,'undefined tail scale')
  norm=[a/scale for a in prior];smooth=trailing(norm)
  denom=b0+smooth[0]; a=b0/denom
  h=[a*v+100*w/denom for v,w in zip(price,smooth)]
  target=corr(hist,h)
  sample=[r for r in ref if month-60<r[2]<=month];v=[val(r) for r in sample]
  for sc in SC:
   data=books[cat,pr,sc]
   eff=79*(11 if cat=='perturbed' else 1)
   rec=dict(catalogue=cat,profile=pr,scenario=sc,rows=len(data),parent_years=79,member_weight=1/eff,city_EAL=sum(r[9] for r in data)/eff,wind=sum(r[4] for r in data)/eff,gross=sum(r[5] for r in data)/eff,overlap=sum(r[7] for r in data)/eff,net=sum(r[6] for r in data)/eff,positive_water=sum(r[6]>0 for r in data),wet=sum(r[8] for r in data),nonzero=sum(r[4]+r[6]>0 for r in data))
   rec['residential_EAL']=rec['wind']+rec['net']
   annual.append(rec)
   members=[r for r in data if month-60<r[2]<=month]
   forced=[val(r) for r in members];require(len(v)==len(forced)>0,'recent sample')
   n,share1,water,by=share(members,forced)
   prior_by=share(sample,v)[3]
   effects={fam:by.get(fam,0)-prior_by.get(fam,0) for fam in set(by)|set(prior_by)}
   effect=sum(effects.values());leader=max(effects,key=effects.get) if effects and effect>0 else None
   wind_es=es([r[4]/r[3] for r in members])
   def increment(t):return es([v0+t*(v1-v0) for v0,v1 in zip(v,forced)])-es(v)
   inc=[increment(t/323.) for t in range(324)]
   fut=[prior[-1]+x for x in trailing([0.]*11+inc)[6:]]
   require(len(fut)==324 and fut[0]==prior[-1] and min(fut)>=0,'anchoring')
   for variant,tail_series in [('fixed',[prior[-1]]*324),('dynamic',fut)]:
    shift=[100*x/denom for x in trailing(norm[-11:]+[v/scale for v in tail_series])[6:]]
    require(len(shift)==324,'smoothing')
    tail[cat,pr,sc,variant]=(a,shift[-1],target,h[-1],avg(shift))
   detail.append(dict(catalogue=cat,profile=pr,scenario=sc,events=len(members),families=len(set(r[0] for r in members)),positive_tail_families=n,top_family_fraction=share1,top_change_fam=leader,top_change_fraction=effects[leader]/effect if leader is not None else None,delta_net=effect,tail_mass_members=.05*len(members),wet=sum(r[8] for r in members),positive_water=sum(r[6]>0 for r in members),raw_ref=es(v),raw_forced=es(forced),selected_tail_net_water=water,wind_alone_ES=wind_es,ES_change_from_water=es(forced)-wind_es,normalizer=scale,HSI_raw_base_sum=denom,anchor=prior[-1],first=fut[0],end=fut[-1],HSI2023=h[-1],target=target))
 for rec in annual:
  cat,pr,sc=[rec[k] for k in ('catalogue','profile','scenario')]
  current=books[cat,pr,sc]
  for name,k,t in [('catalogue','native',sc),('forcing',cat,'ref')]:
   reference=books[k,pr,t]
   def grouped(rows):
    a=defaultdict(list)
    for row in rows:a[row[0]].append(row[4]+row[6])
    return {j:avg(v)/79 for j,v in a.items()}
   before=grouped(reference);after=grouped(current)
   delta={j:after[j]-before[j] for j in before}
   order=sorted(delta,key=delta.get,reverse=True)
   net=math.fsum(delta.values())
   rec[name+'_delta']=net
   rec[name+'_top3']=' '.join(str(j) for j in order[:3]) if net else ''
   rec[name+'_fraction']=sum(delta[j] for j in order[:3])/net if net else None
 return tail,detail,annual
def verify_inputs():
 inputs=json.loads((HERE/'inputs.json').read_text(encoding='utf8'))
 require(set(inputs)==set('events.csv.gz history.csv arrivals.csv housing.csv.gz catalogues.csv.gz drifts.csv.gz settings.json'.split()),'input inventory')
 for n,digest in inputs.items():
  path=HERE/n
  require(path.is_file(),'missing '+n)
  require(hashlib.sha256(path.read_bytes()).hexdigest()==digest,'SHA-256 mismatch '+n)
def write(out):
 verify_inputs()
 out=Path(out);out.mkdir(parents=True,exist_ok=True)
 books=inspect_events()
 conf=json.loads((HERE/'settings.json').read_text(encoding='utf8'))
 history,price,slopes,no_feedback_origin=historical(list(read('history.csv')))
 target=corr(history,price)
 tail,td,annual=tail_details(books,history,price,conf['price_raw_base'])
 eals={(v['catalogue'],v['scenario']):v['city_EAL'] for v in annual if v['profile']=='C'}
 save(out,'residential',annual);save(out,'shortfall',td)
 cl=defaultdict(list);hp=defaultdict(list)
 for f in ('catalogues','drifts'):
  for r in read(f+'.csv.gz'):
   key=(int(r['seed']),r['scenario'],r['case']);a=cl[key]
   require(int(r['path'])==len(a)+1 and len(a)<1000,'bad climate path ID')
   z=(float(r['mean']),float(r['end']))
   if f=='catalogues':z+=tuple(float(r[k]) for k in ('Y2050','clip2050','clip324','positive2050','positive324','D2050','D324'))
   require(all(math.isfinite(x) and x>=0 for x in z) and min(z[:2])>0,'bad climate trajectory')
   a.append(z)
 for r in read('housing.csv.gz'):
  a=hp[int(r['seed']),r['model']]
  require(int(r['path'])==len(a)+1,'bad housing path ID')
  a.append((float(r['mean']),float(r['end'])))
 require(set(cl)==set(itertools.product(SEEDS,SC,CASES)) and all(len(a)==1000 for a in cl.values()),'climate design')
 require(set(hp)==set(itertools.product(SEEDS,['price','flat_price'])) and all(len(a)==1000 for a in hp.values()),'housing design')
 arrivals={(int(r['seed']),int(r['n']),r['mode']):r for r in read('arrivals.csv')}
 require(len(arrivals)==20,'arrival design')
 main=[];alt=[];drifts=[];margins=[]
 for seed,n in itertools.product(SEEDS,(500,1000)):
  hbar,hend=map(list,zip(*hp[seed,'price'][:n]))
  hm,he=unit(ranks(hbar)),unit(ranks(hend))
  refpair={}
  for sc in SC:
   x=cl[seed,sc,'legacy'][:n]
   refpair[sc]=reorder(unit(ranks([r[0] for r in x])),hm,target)
  for key in (*CASES,'flat_price'):
   isprice=(key=='flat_price')
   if isprice:
    hbar,hend=map(list,zip(*hp[seed,'flat_price'][:n]))
    hm,he=unit(ranks(hbar)),unit(ranks(hend))
   for sc in SC:
    x=cl[seed,sc,'legacy' if isprice else key][:n]
    cm=unit(ranks([r[0] for r in x]));ce=unit(ranks([r[1] for r in x]));end=[r[1] for r in x]
    c10,c50,c90=qs(end)
    if key in CORE:
     annual_y=[r[2] for r in x];q1,q2,q3=qs(annual_y)
     physical=key if key in CAT else 'perturbed'
     arr=arrivals[seed,n,'legacy' if key=='legacy' else 'common']
     eal=eals[physical,sc]
     margins.append(dict(seed=seed,n=n,case=key,scenario=sc,EAL=eal,annual_sample_mean=avg(annual_y),annual_sample_se=st.stdev(annual_y)/math.sqrt(n),annual_p10=q1,annual_p50=q2,annual_p90=q3,annual_zero=sum(y==0 for y in annual_y),clip_2050=sum(r[3] for r in x),clip_324=sum(r[4] for r in x),clip_2050_pct=100*avg([r[3] for r in x])/12,clip_324_pct=100*avg([r[4] for r in x])/324,positive_months_2050=sum(r[5] for r in x),positive_months_all=sum(r[6] for r in x),mean_D_2050=avg([r[7] for r in x]),mean_D_all=avg([r[8] for r in x]),median_D_2050=st.median(r[7] for r in x),arrivals=arr['arrivals'],shift_candidates=arr['shifts'],arrivals_2050=arr['year2050']))
     if key=='member':require(annual_y==[r[2] for r in cl[seed,sc,'perturbed'][:n]] or max(abs(a-r[2]) for a,r in zip(annual_y,cl[seed,sc,'perturbed'][:n]))<.001,'annual loss changed with timing')
    cache={}
    def calc(variant,profile,scale,shift,rho,h0):
     if rho not in cache:cache[rho]=reorder(cm,hm,rho)
     hh=[scale*y+shift for y in hend];h10,h50,h90=qs(hh)
     for mode,p in [('held',refpair[sc]),('common',refpair['ref']),('rematched',cache[rho])]:
      j=[math.sqrt(v*hh[k]) for v,k in zip(end,p)];lo,med,hi=qs(j);origin=no_feedback_origin if key=='no_feedback' else history[-1];base=math.sqrt(origin*h0)
      r=dict(seed=seed,n=n,case=key,profile=profile,housing=variant,scenario=sc,pairing=mode,target=rho,mean_rho=ordered(cm,hm,p),end_rho=ordered(ce,he,p),both90=sum(v>c90 and hh[k]>h90 for v,k in zip(end,p)),CRI2023=origin,HSI2023=h0,CCHI2023=base,CRI10=c10,CRI50=c50,CRI90=c90,HSI10=h10,HSI50=h50,HSI90=h90,CCHI10=lo,CCHI50=med,CCHI90=hi,from2023=pct(med,base))
      if variant!='pure':alt.append(r)
      elif key in CORE:main.append(r)
      if variant=='pure' and (key=='legacy' or key not in CORE):
       w=int(key[3:]) if key.startswith('fit') else 10
       b=slopes[w]
       b*=1 if key in ('common_drift','fixed_city_common') else 0 if key in ('zero_drift','fixed_city_zero') else dict(ref=1.,ssp245=1.25,ssp585=2.)[sc]
       drifts.append(dict(**r,years=w,slope=b))
    calc('pure','C',1.,0.,target,price[-1])
    if key in CORE:
     for pr,var in itertools.product('ABC',('fixed','dynamic')):
      fac,extra,rho,last,_=tail[physical,pr,sc,var]
      calc(var,pr,fac,extra,rho,last)
 def gaps(rows):
  def idx(r):return tuple(r[k] for k in ('seed','n','case','profile','housing','pairing'))
  base={idx(r):r for r in rows if r['scenario']=='ref'}
  for r in rows:
   b=base[idx(r)]
   for typ in ('CRI','HSI','CCHI'):
    r[typ+'_gap']=pct(r[typ+'50'],b[typ+'50'])
   if r['housing']=='fixed' or r['housing']=='pure': require(abs(r['HSI_gap'])<1e-10,'shared housing marginal')
 for label,rows in [('catalogue_indices',main),('housing_tail',alt),('trend_sensitivity',drifts)]:
  gaps(rows);save(out,label,rows)
 save(out,'annual_and_cap',margins)
 changes=[]
 for seed,n,sc in itertools.product(SEEDS,(500,1000),SC):
  prior=cl[seed,sc,'legacy'][:n]
  y=hp[seed,'price'][:n]
  perm=reorder(unit(ranks([a[0] for a in prior])),unit(ranks([a[0] for a in y])),target)
  for origin,case in [('native','hourly'),('native','perturbed'),('hourly','perturbed'),('perturbed','member'),('member','legacy')]:
   left=cl[seed,sc,origin][:n];right=cl[seed,sc,case][:n]
   diff=[b[1]-a[1] for a,b in zip(left,right)]
   effects=[math.sqrt(y[j][1])*(math.sqrt(b[1])-math.sqrt(a[1])) for a,b,j in zip(left,right,perm)]
   cy=[b[2]-a[2] for a,b in zip(left,right)]
   before=[math.sqrt(a[1]*y[j][1]) for a,j in zip(left,perm)]
   after=[math.sqrt(a[1]*y[j][1]) for a,j in zip(right,perm)]
   changes.append(dict(seed=seed,n=n,scenario=sc,origin=origin,case=case,common_draws=case!='legacy',annual_shift_mean=avg(cy),annual_shift_se=st.stdev(cy)/math.sqrt(n),CRI_rise=sum(x>1e-8 for x in diff),CRI_fall=sum(x<-1e-8 for x in diff),CRI_same=sum(abs(x)<=1e-8 for x in diff),CRI_mean=avg(diff),CRI_median=st.median(diff),CRI_shift_p50=st.median(r[1] for r in right)-st.median(r[1] for r in left),CRI_exact_up=sum(x>0 for x in diff),CRI_exact_down=sum(x<0 for x in diff),CRI_exact_equal=sum(x==0 for x in diff),CRI_largest_abs=max(map(abs,diff)),CCHI_mean=avg(effects),CCHI_median=st.median(effects),CCHI_shift_p50=st.median(after)-st.median(before),CCHI_shift_pct=pct(st.median(after),st.median(before))))
 save(out,'paired_changes',changes)

 print('U72-U74:',len(main),'catalogue rows,',len(alt),'tail rows,',len(drifts),'drift rows,',len(margins),'marginal rows')
if __name__=='__main__':write(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'recomputed')


