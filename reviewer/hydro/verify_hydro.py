"""Rebuild storm-balanced errors, conditional annual losses and matched omissions."""
import csv,gzip,math,statistics as st
from pathlib import Path
from collections import defaultdict
D=Path(__file__).resolve().parent
def read(n):
 with (gzip.open if n.endswith('.gz') else open)(D/n,'rt',encoding='utf-8-sig') as f:yield from csv.DictReader(f)
def write(out):
 out=Path(out);out.mkdir(exist_ok=True)
 def save(name,head,rows):
  with (out/('hydro_'+name+'.csv')).open('w',newline='',encoding='utf8') as f:
   w=csv.writer(f,lineterminator='\n');w.writerow(head.split());w.writerows(rows)
 rows=[];m=st.mean
 for model in ['closest','track','near','scalar','signed']:
  a=[r for r in read('station.csv') if r['model']==model];assert len(a)==12
  for add in [0,1]:
   by=[]
   for y in ['2019','2021','2022']:
    sel=[r for r in a if r['year']==y]
    e=[float(r['met'])+add*float(r['sla'])-float(r['observed']) for r in sel]
    t=[abs(float(r['time_error_h'])) for r in sel if r['time_error_h']]
    by.append((m(e),m(map(abs,e)),m(x*x for x in e),m(t) if t else None))
    rows.append([model,add,y,*by[-1][:2],math.sqrt(by[-1][2]),by[-1][3]])
   b,c,d,e=zip(*by);rows.append([model,add,'equal',m(b),m(c),math.sqrt(m(d)),m(e[1:])])
 save('scores','model sla year bias_m mae_m rmse_m timing_mae_h',rows)
 rows=[];ranks=[];loo=[];allvals={}
 for cat in ['native','hourly','n10_s54']:
  sets=defaultdict(lambda:defaultdict(list));seen=set()
  for r in read(cat+'.csv.gz'):
   event=r['event'];par=event.split('_gen')[0]
   if not 1945<=int(par[:4])<=2023:continue
   p=r['profile'];mth=r['view']
   assert (event,mth,p) not in seen
   seen.add((event,mth,p))
   values=list(r.values());ds=list(r)[7:];v=list(map(float,values[5:]))+[int(r['wet'])]
   assert len(ds)==16 and abs(v[0]+v[1]-sum(v[2:18]))<.02
   sets[mth,p][par].append(v)
  assert len(sets)==32
  for (view,p),q in sets.items():
   assert all(len(x)==(11 if cat=='n10_s54' else 1) for x in q.values())
   for y,n in [(1945,102),(1980,59),(1995,35)]:
    sel={k:list(map(m,zip(*x))) for k,x in q.items() if int(k[:4])>=y}
    assert len(sel)==n
    sums=list(map(math.fsum,zip(*sel.values())))
    vals=[t/(2024-y) for t in sums];wind,surge=vals[:2];total=wind+surge
    order=sorted(range(16),key=lambda i:-vals[i+2])
    assert p=='A' or abs(sums[0]-allvals[cat,y,view,'A'][0][0])<.01
    allvals[cat,y,view,p]=(sums,sel)
    ref=sum(allvals[cat,y,view,'A'][0][:2])/(2024-y)
    rows.append([cat,y,view,p,wind/1e6,surge/1e6,total/1e6,100*wind/total,vals[-1],100*(ref-total)/ref,ds[order[0]]])
    for i,j in enumerate(order):ranks.append([cat,y,view,p,ds[j],i+1,vals[2+j]/1e6])
 for (cat,y,view,p),(tot,sel) in allvals.items():
  if cat!='native' or p!='A':continue
  a,b=allvals['n10_s54',y,view,p]
  assert sel.keys()==b.keys()
  for k in sorted(sel):
   def share(t,x):return 100*(t[0]-x[0])/(t[0]+t[1]-x[0]-x[1])
   u=share(tot,sel[k]);v=share(a,b[k]);loo.append([y,view,k,u,v,v-u])
 save('annual','catalogue start view profile wind_m surge_m total_m wind_pct wet_annual avoided_pct first',rows)
 save('ranks','catalogue start view profile district rank total_m',ranks)
 save('omissions','start view family native_pct perturbed_pct difference_pp',loo)
 save('radar','profile db supported_candidates wet overlap candidate_only model_only',([r['profile'],r['db'],r['common_candidates'],r['wet'],r['hits'],int(r['common_candidates'])-int(r['hits']),int(r['wet'])-int(r['hits'])] for r in read('sar.csv')))
 control=[]
 for cat in ['native','hourly','n10_s54']:
  groups=defaultdict(dict)
  for r in read('null_'+cat+'.csv.gz'):
   e=r['event']
   if not 1945<=int(e[:4])<=2023:continue
   assert e not in groups[r['view']]
   groups[r['view']][e]=float(r['surge'])
  for view,ev in groups.items():
   for y in [1945,1980,1995]:
    sums,sel=allvals[cat,y,view,'A']
    base=defaultdict(list)
    for key,v in ev.items():
     if int(key[:4])>=y:base[key.split('_gen')[0]].append(v)
    assert base.keys()==sel.keys() and all(len(x)==(11 if cat=='n10_s54' else 1) for x in base.values())
    null=math.fsum(map(m,base.values()))
    control.append([cat,y,view,sums[1]/(2024-y)/1e6,null/(2024-y)/1e6,(sums[1]-null)/(2024-y)/1e6,100*null/sums[1],100*sums[0]/(sums[0]+sums[1]-null)])
 assert len(control)==81
 save('control','catalogue start phase full_m background_m difference_m fraction_pct incremental_wind_pct',control)
 assert len(rows)==288 and len(loo)==3136
if __name__=='__main__':write(D.parent/'recomputed')
