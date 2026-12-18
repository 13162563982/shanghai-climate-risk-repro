"""Reconstruct U28 and the monthly series in S27 using Python 3.11+."""
from pathlib import Path
import statistics as st
import math,json,csv,gzip
D=Path(__file__).resolve().parent
root=D.parent
scenarios=['baseline','ssp245','ssp585']
variants=['pure','fixed','dynamic']
def read(p):
 with (gzip.open if p.suffix=='.gz' else open)(p,'rt',newline='',encoding='utf-8-sig') as f:yield from csv.DictReader(f)
def save(p,a):
 with p.open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=a[0].keys(),lineterminator='\n');w.writeheader();w.writerows(a)
def quant(a):
 x=sorted(a)
 def one(q):
  j=(len(x)-1)*q;i=int(j)
  return x[i]+(j-i)*(x[min(i+1,len(x)-1)]-x[i])
 return one(.1),one(.5),one(.9)
def old_perm(a,b):
 r=st.correlation(a,b);t=.358
 y=[t*x+math.sqrt((1-t*t)/(1-r*r))*(z-r*x) for x,z in zip(a,b)]
 u=sorted(range(500),key=y.__getitem__);v=sorted(range(500),key=b.__getitem__)
 p=[None]*500
 for i,j in zip(u,v):p[i]=j
 assert sorted(p)==list(range(500))
 return p
def write(out):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 prm=json.loads((D/'scales.json').read_text('utf8'))
 delta={r['scenario']:float(r['shift']) for r in read(D/'v18_shift.csv')}
 origin={}
 for r in read(root/'data/index_origin_2023.csv'):
  if r['branch']=='dynamic_ev':
   origin[r['scenario'],r['variant']]={k:float(r[k+'_2023']) for k in ('CRI','HSI','CCHI')}
 t=list(read(D/'tail.csv'))
 assert all(int(r['month'])==i-10 for i,r in enumerate(t)) and len(t)==335
 assert all(float(t[10][s])==float(t[11][s])==prm['tail_anchor'] for s in scenarios)
 assert all(float(r['baseline'])==prm['tail_anchor'] for r in t[11:])
 ends={};mat={};legacy={}
 for r in read(root/'dependence/submitted.csv'):legacy.setdefault(r['scenario'],[]).append(r)
 for r in read(root/'data/index_paired_endpoints.csv.gz'):ends.setdefault((r['scenario'],r['variant']),[]).append(r)
 for r in read(root/'data/index_monthly_paths.csv.gz'):
  if r['branch']!='dynamic_ev' or r['variant']!='pure':continue
  k=r['scenario'],int(r['path'])
  a,b=mat.setdefault(k,([],[]))
  assert int(r['month'])==len(a)+1
  a.append(float(r['CRI']));b.append(float(r['HSI']))
 assert len(mat)==1500 and all(len(a)==len(b)==324 for a,b in mat.values())
 endpoint=[];monthly=[];identity=[];ref={}
 def summary(version,s,v,c,h,j,o,when):
  for typ,a in [('CRI',c),('HSI',h),('CCHI',j)]:
   lo,mid,hi=quant(a)
   key=version,v,typ
   if s=='baseline':ref[key]=mid
   endpoint.append(dict(version=version,scenario=s,variant=v,index=typ,date=when,origin=o[typ],p10=lo,p50=mid,p90=hi,since2023=100*(mid/o[typ]-1),sameyear=100*(mid/ref[key]-1)))
  xc,yh,jj=[quant(x)[1] for x in (c,h,j)]
  identity.append(dict(version=version,scenario=s,variant=v,matched=jj,plug_in=math.sqrt(xc*yh)))
 for s in scenarios:
  q=legacy[s]
  a,b,c,h=([float(r[k]) for r in q] for k in ('cbar_rank','hbar_rank','cend','hend'))
  ix=old_perm(a,b)
  assert round(st.correlation(a,[b[j] for j in ix]),6)==dict(baseline=.328388,ssp245=.341388,ssp585=.341379)[s]
  for v in ['linked','fixed']:
   g=[h[j]-(delta[s] if v=='fixed' else 0) for j in ix]
   summary('V18',s,v,c,g,[math.sqrt(x*y) for x,y in zip(c,g)],prm['legacy_origin'],'2050-12-01')
  cs,ps=zip(*(mat[s,i] for i in range(1,501)))
  assert all(int(r['path'])==i+1 and abs(float(r['HSI_last'])-ps[i][-1])<1e-7 for i,r in enumerate(ends[s,'pure']))
  rng=sorted(range(500),key=lambda i:ps[i][-1])
  assert len({p[-1] for p in ps})==500
  for v in variants:
   o=origin[s,v]
   assert abs(math.sqrt(o['CRI']*o['HSI'])-o['CCHI'])<2e-6
   if v=='pure':path=ps
   else:
    q=ends[s,v]
    assert len(q)==500 and all(int(r['path'])==i+1 for i,r in enumerate(q))
    order=sorted(range(500),key=lambda i:float(q[i]['HSI_last']))
    assert len({float(r['HSI_last']) for r in q})==500
    perm=[None]*500
    for i,j in zip(order,rng):perm[i]=j
    w=([float(r[s]) for r in t] if v=='dynamic' else
        [float(r[s]) for r in t[:11]]+[prm['tail_anchor']]*324)
    intercept=[100*st.fmean(w[i:i+12])/(3*prm['tail_mean']*prm['tail_scale']) for i in range(324)]
    slope=2*prm['pure_scale']/(3*prm['tail_scale'])
    path=[[slope*x+z for x,z in zip(ps[j],intercept)] for j in perm]
   q=ends[s,v]
   assert max(abs(p[-1]-float(r['HSI_last'])) for p,r in zip(path,q))<2e-6
   assert max(abs(st.fmean(p)-float(r['HSI_mean'])) for p,r in zip(path,q))<2e-6
   assert max(abs(c[-1]-float(r['CRI_last'])) for c,r in zip(cs,q))<2e-6
   err=0.;outside=0
   for i,(a,b) in enumerate(zip(zip(*cs),zip(*path))):
    j=[math.sqrt(x*y) for x,y in zip(a,b)]
    x0,y0,z0=o['CRI'],o['HSI'],math.sqrt(o['CRI']*o['HSI'])
    for x,y,z in zip(a,b,j):
     x,y,z=x/x0,y/y0,z/z0
     err=max(err,abs(math.log(z)-.5*(math.log(x)+math.log(y))))
     outside+=z<min(x,y)-1e-12 or z>max(x,y)+1e-12
    date=t[i+11]['date']
    for typ,vals in [('CRI',a),('HSI',b),('CCHI',j)]:
     lo,mid,hi=quant(vals)
     monthly.append(dict(scenario=s,variant=v,index=typ,date=date,p10=lo,p50=mid,p90=hi,
                         p10pct=100*(lo/o[typ]-1),p50pct=100*(mid/o[typ]-1),p90pct=100*(hi/o[typ]-1)))
    if i==323:summary('R05',s,v,a,b,j,o,date)
   assert err<1e-12 and outside==0
   identity[-1].update(max_log_error=err,monthly_path_checks=500*324,outside=outside)
 # Fixed and dynamic series share their historical and reference conditions.
 for s in scenarios:
  a,b=([r for r in monthly if r['scenario']==s and r['index']=='CCHI' and r['variant']==v] for v in ('fixed','dynamic'))
  n=324 if s=='baseline' else 1
  assert all(abs(x['p50']-y['p50'])<1e-9 for x,y in zip(a[:n],b[:n]))
 q=[r for r in endpoint if r['scenario']=='ssp585' and r['index']=='CCHI']
 assert [round(r['sameyear'],2) for r in q]==[19.99,12.11,14.23,14.44,66.32]
 assert [round(r['p50'],2) for r in q]==[478.90,406.46,942.65,2014.80,2928.28]
 z={}
 for r in read(D/'support.csv'):z[r['case'],int(r['seed']),r['scenario']]=float(r['CCHI_p50'])
 support=[]
 for case in sorted({k[0] for k in z}):
  a=[100*(z[case,i,'ssp585']/z[case,i,'baseline']-1) for i in [42,1501,2843,4181,7907]]
  support.append(dict(case=case,seed42=a[0],min=min(a),max=max(a)))
 assert len(support)==8
 for k,x in [('endpoints',endpoint),('monthly',monthly),('identity',identity),('support',support)]:
  keys=list(dict.fromkeys(k for r in x for k in r))
  save(out/f'composite_{k}.csv',[{k:r.get(k,'') for k in keys} for r in x])
if __name__=='__main__':write(root/'recomputed')