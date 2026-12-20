"""Aggregate exposure stresses. Python 3.11+, no third-party packages."""
from pathlib import Path
import math,csv,gzip,itertools
from collections import defaultdict
D=Path(__file__).absolute().parent
def read(n):
 with (gzip.open if n.endswith('.gz') else open)(D/n,'rt',encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def write(path):
 path=Path(path);path.mkdir(exist_ok=True,parents=True)
 def emit(name,rows):
  with (path/('portfolio_'+name+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
 reg={r['district']:r for r in read('region.csv')}
 p={(r['district'],r['design']):r for n in ('basis.csv','strata.csv') for r in read(n)}
 districts=list(reg);designs=list(dict.fromkeys(r['design'] for r in read('basis.csv')))
 assert len(p)==94*16 and len(designs)==90 and len(districts)==16
 weights={};uses=['only'+str(i) for i in range(4)]
 for v in uses:
  weights[v]=sum(float(p[d,v]['reported']) for d in districts)/sum(float(p[d,v]['area']) for d in districts)
 def w(d,n):return float(reg[d][n])/float(reg[d][{'gross':'volume','surface':'roof'}[n]])
 def value(d,k):return float(p[d,k]['value'])
 total=sum(value(d,'primary') for d in districts)
 norms={n:total/sum(w(d,n)*value(d,'primary') for d in districts) for n in ['surface','gross']}
 tests=designs+['mix10','mix25','mix50','yb_local','yb_city','yb_bound','surface','surface_fixed','gross','gross_fixed']
 def parts(d,t):
  if t in designs:return [(t,1.)]
  if t.startswith('mix'):
   u=float(t[3:])/100;return [('primary',1-u),('office_industry',u)]
  if t.startswith('yb'):
   ratios={k:float(p[d,k]['reported'])/float(p[d,k]['area']) for k in uses}
   if t=='yb_bound':ratios={k:min(2,max(.5,v)) for k,v in ratios.items()}
   return list((weights if t=='yb_city' else ratios).items())
  n=t.split('_')[0];return [('primary',w(d,n)*(norms[n] if '_' in t else 1))]
 data={}
 for n in ('loss.csv.gz','strata.csv.gz'):
  for r in read(n):
   key=(r['catalogue'],r['profile'],int(r['era']),r['district'],r['design'])
   assert key not in data
   data[key]=float(r['wind']),float(r['water'])
 assert len(data)==94*16*27
 city=[];dist=[];baseline={}
 for cat,y,pr in itertools.product(['native','hourly','n10_s54'],[1945,1980,1995],'ABC'):
  den=(2024-y)*(11 if cat=='n10_s54' else 1)
  def pair(d,k):
   return tuple(math.fsum(data[cat,pr,h,d,k][i] for h in [1945,1980,1995] if h>=y)/den for i in [0,1])
  for d in districts:
   for i in [0,1]:assert math.isclose(pair(d,'primary')[i],sum(pair(d,k)[i] for k in uses),abs_tol=.001,rel_tol=1e-10)
  for t in tests:
   base=dict(cat=cat,start=y,profile=pr,test=t)
   def score(d):
    lst=parts(d,t)
    v=sum(value(d,k)*f for k,f in lst)
    a,b=[sum(pair(d,k)[i]*f for k,f in lst) for i in [0,1]]
    return dict(**base,district=d,exposure=v,wind=a,water=b,total=a+b,rate=1000*(a+b)/v if v else None)
   rows=[score(d) for d in districts]
   for r in rows:
    for l in ['total','rate']:r[l+'_rank']=1+sum(x['exposure']>0 and x[l]>r[l] for x in rows) if r['exposure'] else None
   dist.extend(rows)
   v,a,b=[math.fsum(r[l] for r in rows) for l in ['exposure','wind','water']]
   c=dict(**base,exposure=v,wind=a,water=b,total=a+b,share=100*a/(a+b))
   if t=='primary':ref=rows
   for l in ['total','rate']:
    c[l+'_leader']=max((r for r in rows if r['exposure']),key=lambda x:x[l])['district']
    c[l+'_changes']=sum(r[l+'_rank']!=f[l+'_rank'] for r,f in zip(rows,ref)) if all(r['exposure'] for r in rows) else ''
   if pr=='A':baseline[t]=(a+b,b)
   c.update(reduction=100*(1-(a+b)/baseline[t][0]),water_reduction=100*(1-b/baseline[t][1]) if baseline[t][1] else '')
   city.append(c)
 emit('city',city);emit('district',dist)
 audits=[]
 for r in read('overlay.csv'):
  audits.append(dict(metric=r['group'],key=r['key'],num=r['n'],den=r['den'],pct=100*int(r['n'])/int(r['den'])))
 for k,t in [('surface','roof'),('gross','volume')]:
  a,b=[sum(float(x[n]) for x in reg.values()) for n in (t,k)]
  audits.append(dict(metric=t,key=k,num=a,den=b,pct=100*a/b))
 for yr in ['V18','2019']:
  rows=[r for r in read('tiers.csv') if r['basis']==yr and r['tier']!='fixed']
  for level in sorted({r['tier'] for r in rows}|({'city'} if yr=='V18' else set())):
   for key in ['n','area','value']:
    b=sum(float(r[key]) for r in rows);a=sum(float(r[key]) for r in rows if r['tier']==level)
    audits.append(dict(metric=yr+'_'+key,key=level,num=a,den=b,pct=100*a/b))
 emit('audit',audits)
 prices=read('u49_display.csv')
 assert [r['design'] for r in prices]==['listing','district','city','trim']
 ref=float(prices[0]['total_m'])
 for r in prices:
  assert abs(float(r['wind_m'])+float(r['water_m'])-float(r['total_m']))<.0151
  r['change_pct_from_rounded']=round(100*(float(r['total_m'])/ref-1),2)
 emit('u49_display_check',prices)
if __name__=='__main__':write(D.parent/'recomputed')

