"""Rebuild Tables U34 and U35 from district wind and paired family means."""
from pathlib import Path
import csv, gzip, math, itertools, collections
D=Path(__file__).resolve().parent
def read(f):
 with (gzip.open if f.suffix=='.gz' else open)(f,'rt',encoding='utf-8-sig') as h:return list(csv.DictReader(h))
def write(out,root=D.parent):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 def save(n,rows):
  with (out/('influence_'+n+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
 C=read(D/'cases.csv')
 cases=[]
 for r in read(out/'trace_cases.csv'):
  rows=[x for x in C if x['parent']==r['key'] and x['district']==r['region']]
  assert len(rows)==len({(x['catalogue'],x['model'],x['onset']) for x in rows})==30
  for t in (23,25.7,28.5):
   a=[x for x in rows if float(x['onset'])==t]
   assert {(x['catalogue'],x['model']) for x in a}==set(itertools.product(('native','hourly'),('H10','H08','CMA','reported','wide')))
   assert all((float(x['wind'])>0)==(float(x['peak_ms'])>t)==(int(x['above_onset'])>0) for x in a)
   p=[x for x in a if float(x['wind'])>0]
   def val(c):return next(float(x['wind']) for x in a if x['model']=='H10' and x['catalogue']==c)
   if t==25.7:assert math.isclose(val('native'),float(r['district']),abs_tol=.001)
   cases.append(dict(storm=r['storm'],district=r['region'],onset=t,positive=len(p),total=len(a),positive_models=' '.join(sorted(set(x['model'] for x in p))),native_H10=val('native'),hourly_H10=val('hourly'),peak_max=max(float(x['peak_ms']) for x in a)))
 assert len(C)==150 and len(cases)==15
 save('reports',cases)
 F=collections.defaultdict(dict);names={}
 for r in read(D/'families.csv.gz'):
  k=(r['propagation'],float(r['onset']),r['curve']);sid=r['parent'];names[sid]=r['storm']
  a=F[k].setdefault(sid,{})
  cat=r['catalogue']
  assert cat not in a and int(r['members'])=={'native':1,'n10_s54':11}[cat]
  a[cat]=(float(r['wind']),float(r['base_surge'])+float(r['overlap']))
 assert len(F)==18 and len(names)==102
 refs=collections.defaultdict(list)
 for r in read(root/'data/factorial_district.csv'):
  if r['catalogue']=='hourly':continue
  refs[int(r['start_year']),r['propagation'],float(r['onset']),r['curve'],r['catalogue']].append(r)
 loo=[];summary=[]
 for y in (1945,1980,1995):
  for k,d in sorted(F.items()):
   assert set(d)==set(names) and all(len(a)==2 for a in d.values())
   ids=sorted(x for x in d if y<=int(x[:4])<=2023)
   def stats(drop):
    vals=[math.fsum(d[i][cat][j] for i in ids if i!=drop)/(2024-y) for cat in ('native','n10_s54') for j in range(2)]
    w,s,u,v=vals
    assert w+s>0 and u+v>0
    n=w/(w+s);e=u/(u+v)
    return dict(native_wind=w,native_surge=s,expanded_wind=u,expanded_surge=v,native_pct=100*n,expanded_pct=100*e,delta_pp=100*(e-n),cross=int(n<.5<e))
   base=stats(None)
   for cat in ['native','expanded']:
    rr=refs[y,*k,cat];assert len(rr)==len(set(u['district'] for u in rr))==16
    for channel,cols in [('wind',['wind']),('surge',['base_surge','overlap'])]:
     assert math.isclose(base[cat+'_'+channel],math.fsum(float(u[c]) for u in rr for c in cols),rel_tol=1e-8,abs_tol=.001)
   cfg=dict(start=y,routing=k[0],onset=k[1],curve=k[2])
   rows=[dict(**cfg,omit=i,storm=names[i],**stats(i)) for i in ids]
   loo.extend(rows)
   summary.append(dict(**cfg,**base,parents=len(ids),positive=sum(x['delta_pp']>0 for x in rows),crossings=sum(x['cross'] for x in rows),**{m+'_'+q:fn(x[m] for x in rows) for m in ['native_pct','expanded_pct','delta_pp'] for q,fn in [('min',min),('max',max)]}))
 assert len(summary)==54 and sum(s['cross'] for s in summary)==24
 save('deletions',loo);save('summary',summary)
 return cases,loo,summary
if __name__=='__main__':write(D.parent/'recomputed')
