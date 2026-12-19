"""Paired water-loss accounting from event and district amounts. Standard library."""
from pathlib import Path
import math,csv,gzip
from collections import defaultdict
D=Path(__file__).resolve().parent
def read(p):
 with gzip.open(p,'rt',encoding='utf8') as f:yield from csv.DictReader(f)
def write(out,prior=None):
 out=Path(out);out.mkdir(exist_ok=True)
 prior=Path(prior or D.parent/'hydro')
 def save(n,cols,rows):
  with (out/('barrier_'+n+'.csv')).open('w',newline='',encoding='utf8') as f:
   w=csv.writer(f,lineterminator='\n');w.writerow(cols.split());w.writerows(rows)
 city=[];district=[];tests=[]
 for cat,m in [('native',1),('hourly',1),('n10_s54',11)]:
  hydro={}
  for fn,forcing in [('', 'full'),('null_','back')]:
   for r in read(prior/(fn+cat+'.csv.gz')):
    if r['view'].startswith('p'):
     hydro[r['event'],r['view'],forcing,r['profile']]=r
  sums=defaultdict(lambda:[0.]*17);seen=set();wind=defaultdict(float);events=set()
  for r in read(D/(cat+'.csv.gz')):
   e,q,f,p=(r[k] for k in ('event','phase','forcing','profile'))
   ds=list(r)[6:]
   key=(e,q,f,p);assert key not in seen;seen.add(key);events.add(e)
   vals=list(map(float,list(r.values())[5:]))
   assert len(ds)==16 and min(vals)>=0 and abs(vals[0]-sum(vals[1:]))<.01
   if key in hydro:
    h=hydro[key]
    assert abs(float(h['maxstage'])-float(r['peak']))<1e-8 and abs(float(h['surge'])-vals[0])<.02,(key,h['surge'],vals[0])
   if f=='back' and p=='C':assert vals[0]==0 and float(r['peak'])<2.86
   if int(e[:4])>2023:continue
   for y in (1945,1980,1995):
    if int(e[:4])<y:continue
    dest=sums[y,q,f,p]
    for j,v in enumerate(vals):dest[j]+=v
    if f=='full' and p=='A':wind[y,q]+=float(hydro[key]['wind'])
  assert len(events)==107*m and len(seen)==95*len(events) and set(hydro)<=seen
  for y,n in [(1945,102),(1980,59),(1995,35)]:
   families=defaultdict(int)
   for e in events:
    if y<=int(e[:4])<=2023:families[e.split('_gen')[0]]+=1
   assert len(families)==n and set(families.values())=={m}
   div=(2024-y)*m*1e6
   for j in range(9):
    q='p'+str(j);w=wind[y,q]/div
    def loss(f,p,i=0):return sums[y,q,f,p][i]/div
    for i,d in enumerate(['City']+ds):
     a,b,c,l=[loss('full',k,i) for k in 'ABCD'];na,nb,nc,nl=[loss('back',k,i) for k in 'ABCD']
     for mode,(x,u,v,z) in [('gross',(a,b,c,l)),('background',(na,nb,nc,nl)),('increment',(a-na,b-nb,c-nc,l-nl))]:
      if mode!='increment':assert x+.00001>=max(u,z) and v<=min(u,z)+.00001
      core=[cat,y,q,mode,x,u,v,z,x-u,u-v,x-z,z-v,x-v]
      if i:district.append([d,*core])
      else:city.append([*core,w,100*(x-v)/(w+x) if mode!='background' else '',100*(x-v)/x if x else ''])
    if j==0:
     for f in ('full','back','stress'):
      for k in ('A B C D JS JF HP HP_PD joint five seven odd even' if f!='stress' else 'C five seven odd even').split():
       tests.append([cat,y,f,k,loss(f,k),loss(f,k)-loss(f,'C'),*[loss(f,k,i) for i in range(1,17)]])
 assert len(city)==243 and len(district)==3888 and len(tests)==279
 head='catalogue start phase mode A B C D coast_first river_second river_first coast_second combined'
 save('city',head+' wind total_pct water_pct',city)
 save('district','district '+head,district)
 save('tests','catalogue start forcing case water change_vs_C '+' '.join(ds),tests)
if __name__=='__main__':write(D.parent/'recomputed')
