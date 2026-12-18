"""Reconcile legacy nominal targets, rounded-parameter replays and current cases."""
from pathlib import Path
import math,csv,gzip,json,statistics,sys
D=Path(__file__).resolve().parent
def read(p):
 with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def write(out,root=D.parent):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 def save(k,ls):
  with (out/('trace_'+k+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=ls[0].keys(),lineterminator='\n');w.writeheader();w.writerows(ls)
 cat=next(x for x in json.loads((root/'manifest.json').read_text('utf8'))['catalogues'] if x['name']=='native')
 cfg,=[str(i) for i,v in enumerate(cat['configurations']) if v[3:6]==['hist_replay','primary','nodef']]
 events=[x for x in read(root/cat['event_path']) if x['configuration']==cfg]
 districts={x['event_key']:x for x in read(root/'data/native_districts.csv.gz') if x['configuration']==cfg}
 series=read(D/'replay.csv')
 annual=[]
 for r,o in zip(series,read(root/'data/bulletin.csv'),strict=True):
  y=int(r['year']);assert y==int(o['year'])
  factor=float(r['cpi_ratio'])
  real=float(o['amount']) if o['amount'] else None
  revised=round(real/factor) if real!=None else None
  if real!=None:assert abs(real-revised*factor)<.01
  old=150000000 if y==2000 else revised if r['cell'][0].isupper() else None
  target=round((old or 0)/10000)*10000
  status='missing' if revised==None else 'positive' if revised else 'inferred' if 'inferred' in o['scope'] else 'zero'
  surge=sum(float(t['total'])-float(t['wind']) for t in events if int(t['year'])==y)
  annual.append(dict(year=y,cell=r['cell'],unit_cny=10000 if y>=2020 else 100000000,old_cny=old,target_cny=target,fit_cny=r['m104_26'],status=status,revised_cny=revised,cpi_ratio=factor,cny2019=real,A_surge_cny2019=surge,source=o['source_url'],locator=o['source_locator']))
 assert [a['year'] for a in annual]==list(range(1995,2024))
 assert sum(int(x['n']) for x in series)==35
 assert [sum(a[k] or 0 for a in annual) for k in ('old_cny','target_cny','revised_cny')]==[2612210700,2612210000,2616210700]
 assert [sum(a['status']==s for a in annual) for s in ('positive','inferred','zero','missing')]==[12,5,1,11]
 assert sum(a['old_cny']!=None for a in annual)==12
 save('annual',annual)
 scores=[]
 for v in ('112_8','104_26','104_255','104_265'):
  for subset in ('29 old','12 entries','11 positive'):
   pairs=[(float(t['m'+v])/1e6,a['target_cny']/1e6) for t,a in zip(series,annual) if subset=='29 old' or (a['old_cny']!=None if subset=='12 entries' else a['target_cny']>0)]
   mu=statistics.mean(y for x,y in pairs);avg=statistics.mean(x for x,y in pairs)
   ss=sum((x-y)**2 for x,y in pairs)
   scores.append(dict(base=v.replace('_','.'),subset=subset,n=len(pairs),model=avg,target=mu,ratio=avg/mu,bias=avg-mu,rmse=math.sqrt(ss/len(pairs)),r2=1-ss/sum((y-mu)**2 for x,y in pairs)))
 assert round(scores[3]['ratio'],4)==.9999
 assert all(scores[k]['rmse']<scores[k+i]['rmse'] for k in range(3) for i in [3,6,9])
 save('scores',scores)
 missed=[a for a in annual if a['target_cny']>0 and float(a['fit_cny'])==0]
 assert [a['year'] for a in missed]==[1997,2000,2002,2011,2012,2015]
 prod=[]
 for pf in ['baseline_nodef','current_def_gap']:
  rs=[r for r in read(D/'production.csv') if r['profile']==pf]
  assert len(rs)==len(set(r['district'] for r in rs))==16
  vals={k:sum(float(r[k]) for r in rs)/1e9 for k in ('wind','surge','total')}
  assert abs(vals['wind']+vals['surge']-vals['total'])<1e-8
  prod.append(dict(profile=pf,**vals,wind_pct=100*vals['wind']/vals['total']))
 save('production',prod)
 cases=[]
 for storm,key,region,channel in [('Yagi','2018218N18134','Hongkou','Roof panel uplift'),('Yagi','2018218N18134','Songjiang','Branch impact on tiles'),('Lekima','2019214N15134','Songjiang','Roof collapse and water entry'),('In-fa','2021197N17135','Yangpu','Awnings and flower stands'),('Muifa','2022247N26147',"Jing'an",'Roof and tile reports in rain')]:
  case=next(t for t in events if t['event_key']==key)
  cases.append(dict(storm=storm,key=key,region=region,mechanism=channel,city=float(case['wind']),district=float(districts[key][region+'_wind'])))
 assert [c['district']>0 for c in cases]==[False,False,True,False,False]
 save('cases',cases)
 bins=[(34,0,100),(11,150,200),(4,300,300),(1,500,500),(2,600,600)]
 n=sum(a for a,b,c in bins)
 result=dict(unmatched_cny=sum(a['target_cny'] for a in missed),unmatched_pct=100*sum(a['target_cny'] for a in missed)/2612210000,cpi_sum=sum(a['cny2019'] or 0 for a in annual),fululi_n=n,fululi_pct=100*n/340,low=sum(a*b for a,b,c in bins),high=sum(a*c for a,b,c in bins),reduction=100*(1-prod[1]['total']/prod[0]['total']))
 assert result['unmatched_cny']==775000000 and n==52
 save('summary',[result])
 return result
if __name__=='__main__':write(D.parent/'recomputed',Path(sys.argv[1]) if len(sys.argv)>1 else D.parent)