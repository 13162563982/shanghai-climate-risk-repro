"""Aggregate matched water-level experiments using only the Python standard library."""
from pathlib import Path
import math,csv,gzip
D=Path(__file__).resolve().parent
def read(p):
 with (gzip.open(p,'rt',encoding='utf8') if p.suffix=='.gz' else p.open(encoding='utf8')) as f:return list(csv.DictReader(f))
def save(p,rows):
 with p.open('w',encoding='utf8',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
def metrics(x,base):
 w,s=x['A'];t=w+s
 assert all(math.isclose(v[0],w,abs_tol=.001) for v in x.values())
 assert 0<=x['C'][1]<=s+.001
 return dict(wind=w,surge=s,total=t,growth=100*(t/sum(base['A'])-1),share=100*s/t,multiple=s/base['A'][1],B_surge=x['B'][1] if 'B' in x else '',C_surge=x['C'][1],C_total=w+x['C'][1],cut_total=100*(s-x['C'][1])/t,cut_surge=100*(s-x['C'][1])/s)
def write(dest):
 dest=Path(dest);dest.mkdir(exist_ok=True,parents=True)
 old={}
 for r in read(D/'submitted.csv'):
  k=r['scenario'],r['setup'],float(r['offset'])
  old.setdefault(k,{})[{'baseline_nodef':'A','current_def_gap':'C'}[r['profile']]]=[float(r[m])/1e6 for m in ['wind','surge']]
 assert len(old)==9
 v=[dict(scenario=k[0],setup=k[1],offset=k[2],**metrics(x,old['historical','stored',0.])) for k,x in old.items()]
 assert round(v[0]['total'],3)==24203.512 and round(v[1]['total'],3)==33391.971 and round(v[5]['total'],3)==40297.778
 save(dest/'offset_submitted.csv',v)
 district={};info={}
 for r in read(D/'district.csv.gz'):
  k=tuple(r[t] for t in ('catalogue','start','scenario','treatment','level'))
  info[k]=float(r['factor']),float(r['offset'])
  z=district.setdefault(k,{}).setdefault(r['profile'],{})
  assert r['district'] not in z
  z[r['district']]=[float(r[m])/1e6 for m in ['wind','surge']]
 assert len(district)==402
 city={}
 for k,p in district.items():
  assert set(p)==set('ABC') and all(len(z)==16 for z in p.values())
  city[k]={b:tuple(map(math.fsum,zip(*z.values()))) for b,z in p.items()}
  assert city[k]['A'][1]+1.e-6>=city[k]['B'][1]>=city[k]['C'][1]-1.e-6
 rows=[];lookup={}
 for k,x in city.items():
  c,y,s,t,l=k
  m=metrics(x,city[c,y,'ref',t,'zero'])
  row=dict(catalogue=c,start=y,scenario=s,treatment=t,level=l,factor=info[k][0],offset=info[k][1],**m)
  rows.append(row);lookup[k]=row
 save(dest/'offset_current.csv',rows)
 contrasts=[];terms=[]
 for (c,y,s,t,l),r in lookup.items():
  if s=='ref' or l!='global50':continue
  q=lookup[c,y,s,t,'former']
  assert r['factor']==q['factor'] and r['wind']==q['wind'] and r['surge']<=q['surge']
  contrasts.append(dict(catalogue=c,start=y,scenario=s,treatment=t,old=q['offset'],median=r['offset'],surge_drop_pct=100*(1-r['surge']/q['surge']),total_drop_pct=100*(1-r['total']/q['total']),growth_drop_pp=q['growth']-r['growth'],share_drop_pp=q['share']-r['share'],cut_change_pp=r['cut_total']-q['cut_total']))
  if t!='raw':continue
  for level in ['global50','former']:
   for p in 'ABC':
    for component in ['total','surge']:
     def val(ss,ll):
      a=city[c,y,ss,t,ll][p]
      return sum(a) if component=='total' else a[1]
     z=val('ref','zero');w=val(s,'zero')-z;h=val('ref','level'+s+'_'+level)-z;both=val(s,level)-z
     terms.append(dict(catalogue=c,start=y,scenario=s,level=level,profile=p,component=component,reference=z,wind_forcing=w,level_only=h,remainder=both-w-h,joint=both))
 for s,target in [('245',96.206089),('585',109.733761)]:
  assert abs(lookup['n10_s54','1945',s,'raw','global50']['surge']-target)<1.e-6
 assert len(terms)==216 and len(contrasts)==96
 save(dest/'offset_effects.csv',terms);save(dest/'offset_pairs.csv',contrasts)
if __name__=='__main__':write(D.parent/'recomputed')
