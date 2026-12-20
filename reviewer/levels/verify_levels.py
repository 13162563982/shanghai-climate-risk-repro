"""Recompute U22 from published flood areas and modelled district losses."""
import csv,gzip,math,sys
from pathlib import Path
D=Path(__file__).resolve().parent
def write(out):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 def save(n,r):
  with (out/n).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=r[0],lineterminator='\n');w.writeheader();w.writerows(r)
 with (D/'liang.csv').open(encoding='utf8') as f:areas=list(csv.DictReader(f))
 for r in areas:
  assert abs(float(r['slr_m'])+float(r['subsidence_m'])-float(r['relative_m']))<1e-9
  a,b=float(r['case2']),float(r['case3'])
  r.update(ratio=b/a,delta_km2=round(b-a,2))
 assert [round(r['ratio'],2) for r in areas]==[3.57,3.57,2.89]
 save('stage_area.csv',areas)
 groups={};seen={}
 with gzip.open(D/'loss.csv.gz','rt',encoding='utf8') as f:
  for r in csv.DictReader(f):
   y,cat,p,d=int(r['start']),r['catalogue'],r['profile'],r['district']
   e,w=float(r['exposure']),float(r['wind'])
   v=[float(r[str(i)]) for i in range(101)]
   assert e>0 and w>=0 and min(v)>=0 and v==sorted(v)
   assert seen.setdefault((y,cat,d),(e,w))==(e,w)
   g=groups.setdefault((y,cat,p),{})
   assert d not in g
   g[d]=(e,w,v)
 assert len(groups)==153
 rows=[];cross=[];district=[];lookup={}
 for (y,cat,p),g in sorted(groups.items()):
  assert len(g)==16
  w=math.fsum(r[1] for r in g.values())
  first=None
  for i in range(101):
   s=math.fsum(r[2][i] for r in g.values())
   if s>=w and first is None:first=i
   if p!='A':assert s<=lookup[y,cat,chr(ord(p)-1),i]+1e-4
   lookup[y,cat,p,i]=s
   meta=dict(start=y,catalogue=cat,profile=p)
   total={d:r[1]+r[2][i] for d,r in g.items()}
   rel={d:v/g[d][0] for d,v in total.items()}
   assert abs(math.fsum(total.values())-w-s)<.001
   rows.append(dict(**meta,cm=i,wind=w,surge=s,total=w+s,wind_pct=100*w/(w+s),first_abs=max(total,key=total.get),first_rel=max(rel,key=rel.get)))
   if i in (0,20,23,32,60,100):
    for d,(e,wd,v) in g.items():
     district.append(dict(**meta,cm=i,district=d,exposure=e,wind=wd,surge=v[i],total=total[d],per_mille=1000*rel[d],absolute_rank=1+sum(z>total[d] for z in total.values()),relative_rank=1+sum(z>rel[d] for z in rel.values())))
  bracket='above_at_zero' if first==0 else ('not_reached' if first is None else f'{first-1}-{first}')
  cross.append(dict(**meta,bracket_cm=bracket,first_cm=first,share60=rows[-41]['wind_pct'],share100=rows[-1]['wind_pct']))
 assert len(rows)==15453 and len(district)==14688
 assert [r['first_cm'] for r in cross if r['start']==1980 and r['profile']=='A' and r['catalogue'] in ('native','hourly','n10_s54')]==[22,None,17]
 save('stage_city.csv',rows);save('stage_brackets.csv',cross);save('stage_district.csv',district)
if __name__=='__main__':write(D.parent/'recomputed')
