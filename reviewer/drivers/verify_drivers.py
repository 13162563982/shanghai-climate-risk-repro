"""U25. Python 3.11+, standard library. See README for the counterfactuals."""
from pathlib import Path
import math, csv, gzip, random, sys
from statistics import fmean as avg, median
from math import prod, sqrt
D=Path(__file__).resolve().parent
def read(p):
 with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
  return list(csv.DictReader(f))
def close(a,b):
 if not math.isclose(a,b,abs_tol=1e-7,rel_tol=1e-10):raise ValueError((a,b))
def phi(v):
 return [sum((v[m|k]-v[m])/(4*math.comb(3,m.bit_count())) for m in range(16) if not m&k) for k in (1,2,4,8)]
def game(base,end):
 # All pairs of months factor into products of the two subset means.
 def part(rows,m):return avg(prod(x[j] for j in range(4) if m&(1<<j)) for x in rows)
 den=part(base,15)
 if den<=0:raise ValueError('Undefined base')
 v=[100*part(end,m)*part(base,15-m)/den for m in range(16)]
 a=phi(v);close(100+sum(a),v[15])
 return [v[-1]]+a,v
def trend(rows,x=None):
 x=range(len(rows)) if x is None else x
 z=[i-avg(x) for i in x];s=sum(i*i for i in z)
 return [sum(i*y for i,y in zip(z,c))/s for c in zip(*rows)]
def quant(x,p):
 v=sorted(x);i=(len(v)-1)*p;n=int(i)
 return v[n]+(i-n)*(v[n+1]-v[n])
def share(x):return 100*(x[2]+x[3])/x[0]
def blocks(label,r):
 s=trend(r);close(s[0],sum(s[1:]))
 n=len(r); loo=[share(trend(r[:i]+r[i+1:],[j for j in range(n) if j!=i])) for i in range(n)]
 residual=[[y-mean-slope*(i-(n-1)/2) for y,mean,slope in zip(row,means,s)] for means in [list(map(avg,zip(*r)))] for i,row in enumerate(r)]
 for length in (3,5,7):
  rng=random.Random(20261218+length);samples=[]
  for _ in range(2000):
   sim=[]
   while len(sim)<n:
    a=rng.randrange(n);sim.extend(residual[(a+j)%n] for j in range(length))
   samples.append([i+j for i,j in zip(s,trend(sim[:n]))])
  vals=[share(y) for y in samples if y[0]>0]
  yield [label,length,*s,share(s),min(loo),max(loo),quant(vals,.025),quant(vals,.975),len(samples)-len(vals)]
def write(out,root=None):
 root=root or D.parent
 out.mkdir(parents=True,exist_ok=True)
 def emit(name,header,rows):
  with (out/('drivers_'+name+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.writer(f,lineterminator='\n');w.writerow(header.split())
   for r in rows:w.writerow([format(v,'.12g') if isinstance(v,float) else v for v in r])
 f=read(D/'factors.csv');c=read(root/'cri/cri_monthly.csv')
 assert len(c)==len(f)==372 and [i['date'] for i in c]==[i['date'] for i in f]
 def cols(x,names):return [[float(r[k]) for k in names.split()] for r in x]
 a=cols(f,'H0 E0 V0 D0');b=cols(c,'H E V D')
 h=cols(f,'sea wind rain heat')
 for i,y in enumerate(h):close(sum(y),b[i][0])
 checked=read(root/'data/cri_historical_components.csv.gz')
 assert len(checked)==367
 rows=[];slopes=[];monthly=[]
 def add(name,x,n=6):
  u,v=game(x[:n],x[-12:])
  rows.append([name,*u,100*sum(u[2:4])/(u[0]-100) if u[0]>100 else '',*[v[j] for j in (1,2,4,6,9,7)]])
  return u
 for label,x,target in [('V18',a,440.26186728),('R05',b,1377.74114792)]:
  close(add(label,x)[0],target)
  r=[game(x[:6],x[max(0,i-11):i+1])[0] for i in range(5,len(x))]
  for j,u in enumerate(r):
   if label=='R05':
    for k,y in zip(('CRI','H','E','V','D'),u):close(float(checked[j][k]),y)
   monthly.append([label,c[j+5]['date'],*u])
  ann=[list(map(avg,zip(*r[i:i+12]))) for i in range(7,len(r),12)]
  assert len(ann)==30
  slopes.extend(blocks(label,ann))
  s=trend([game(x[:12],x[j:j+12])[0] for j in range(0,372,12)])
  slopes.append([label+'_Dec',0,*s,share(s),'','','','',''])
 emit('monthly','edition date CRI H E V D',monthly)
 emit('trend','edition block total H E V D EV_pct loo_min loo_max low high excluded',slopes)
 bridges=[]
 for m in range(16):
  x=[[pair[(m>>j)&1][j] for j in range(4)] for pair in zip(a,b)]
  bridges.append(100*avg(map(prod,x[-12:]))/avg(map(prod,x[:6])))
 diff=phi(bridges);close(sum(diff),bridges[-1]-bridges[0])
 emit('bridge','mask endpoint H E V D',[[i,v,*(diff if i==15 else ['']*4)] for i,v in enumerate(bridges)])
 for n in (12,60):add('base_'+str(n),b,n)
 for k in ('tc_frequency','tc_peak_wind','tc_combined'):
  tc=[float(i[k]) if k!='tc_combined' else (float(i['tc_frequency'])+float(i['tc_peak_wind']))/2 for i in f]
  add(k,[[v,*z[1:]] for v,z in zip(tc,b)],60)
 for name,w in [('no_heat',[1/3]*3+[0]),('marine',[.35,.35,.2,.1])]+[('sla_'+str(k),[k]+[(1-k)/3]*3) for k in (.1,.2,.25,.35,.5)]:
  add(name,[[4*sum(l*j for l,j in zip(y,w)),*z[1:]] for y,z in zip(h,b)])
 add('no_feedback',[z[:3]+[1] for z in b])
 for key,q in [('hold',1),('CISC',45.63/47.85),('CLCD',38.79/37.65)]:
  x=[z[:] for z in b]
  for i in range(36):x[-36+i][2]=b[-48][2]*(1+(q-1)*min(1,(1+i//12)/2))
  add(key,x)
 functions={'beta_'+str(k/4):(lambda e,v,k=k:e*v**(k/4)) for k in range(6)}
 functions.update(arithmetic=lambda e,v:(e+v)/2,geometric=lambda e,v:sqrt(e*v),cover_only=lambda e,v:v,neither=lambda e,v:1)
 geo=[];origins={}
 for name,fn in functions.items():
  if name.startswith('beta'):add(name,[[t,e,fn(1,v),d] for t,e,v,d in b])
  y=[t*fn(e,v)*d for t,e,v,d in b]
  val=100*avg(y[-12:])/avg(y[:6]);geo.append([name,val]);origins[name]=val
 y=[(t+(v-1)*w[2])*e*d for (t,e,v,d),w in zip(b,h)]
 geo.append(['rain_only',100*avg(y[-12:])/avg(y[:6])])
 # For a changed aggregation recompute the game, including its interactions.
 for rec in geo:
  name,level=rec
  def mixed(i,j,m):
   a0,e0,v0,d0=[b[j if m&(1<<k) else i][k] for k in range(4)]
   if name=='rain_only':return (a0+h[j if m&1 else i][2]*(v0-1))*e0*d0
   return a0*functions[name](e0,v0)*d0
  game0=[avg(mixed(i,j,m) for i in range(6) for j in range(360,372)) for m in range(16)]
  parts=phi([100*v/game0[0] for v in game0])
  close(100+sum(parts),level)
  rec.extend([*parts,100*sum(parts[1:3])/(level-100)])
 emit('geometry','structure CRI H E V D EV_pct',geo)
 emit('levels','case CRI H E V D EV_pct H_only E_only V_only EV_only HD_only without_D',rows)
 # H margin is linear in H. Use one common denominator for all four pieces.
 pieces=[]
 for j,k in enumerate(['sea','wind','rain','heat']):
  def margin(start,end):
   v=[]
   for m in range(16):
    def part(i,mask):
     return prod((h[i][0:4][j] if q==0 else b[i][q]) for q in range(4) if mask&(1<<q))
    v.append(100*avg(part(i,m) for i in end)*avg(part(i,15-m) for i in start)/avg(prod(b[i]) for i in start))
   return phi(v)[0]
  points=margin(range(6),range(360,372))
  full=margin(range(12),range(360,372))
  pieces.append([k,points,full])
 close(sum(p[1] for p in pieces),rows[1][2]);close(sum(p[2] for p in pieces),rows[2][2])
 emit('weather','factor june_base december_base',pieces)
 endpoints=read(root/'data/index_paired_endpoints.csv.gz')
 future=[]
 for k,fn in functions.items():
  ref=None
  for g in read(D/'ratios.csv'):
   s=g['scenario'];e,v=float(g['E']),float(g['V'])
   mult=fn(e,v)/(e*v)
   pick=[r for r in endpoints if (r['seed'],r['branch'],r['variant'],r['n_paths'],r['scenario'])==('42','dynamic_ev','pure','500',s)]
   assert len(pick)==len(set(i['path'] for i in pick))==500
   cr=median(float(r['CRI_last'])*mult for r in pick)
   joint=median(sqrt(float(r['CRI_last'])*mult*float(r['HSI_last'])) for r in pick)
   if s=='baseline':ref=(cr,joint)
   if k=='beta_1.0' and s=='ssp585':close(round(joint,2),942.65)
   future.append([k,s,origins[k],cr,joint,100*(cr/ref[0]-1),100*(joint/ref[1]-1),100*(cr/origins[k]-1)])
 emit('future','structure scenario origin CRI CCHI CRI_vs_ref_pct CCHI_vs_ref_pct CRI_vs_origin_pct',future)
if __name__=='__main__':write(D.parent/'recomputed',Path(sys.argv[1]) if len(sys.argv)>1 else D.parent)