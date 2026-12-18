"""Reconstruct the retrospective temporal comparisons (standard library only)."""
import csv,gzip,math,json,statistics as st,sys
from collections import defaultdict,Counter
from pathlib import Path
D=Path(__file__).resolve().parent
def read(p):
 with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
  yield from csv.DictReader(f)
def score(ys,pred,obs):
 x=[pred[y] for y in ys];y=[obs[i] for i in ys]
 e=[a-b for a,b in zip(x,y)];ss=sum(v*v for v in e);sst=sum((v-st.mean(y))**2 for v in y)
 return dict(n=len(ys),reported=st.mean(y),model=st.mean(x),bias=st.mean(e),rmse=(ss/len(ys))**.5,
             r2=1-ss/sst if sst else None,mae=st.mean(map(abs,e)))
def fit(x,y,ys):
 den=sum(x[t] for t in ys)
 if not den:return {}
 return {'mean':sum(y[t] for t in ys)/den,'ls':max(0,sum(x[t]*y[t] for t in ys)/sum(x[t]**2 for t in ys))}
def write(out,root=D.parent):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 def save(k,r):
  with (out/('transfer_'+k+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(r[0]),lineterminator='\n');w.writeheader();w.writerows(r)
 obs={int(r['year']):float(r['amount'])/1e6 for r in read(root/'data/bulletin.csv') if r['amount']}
 inf={int(r['year']) for r in read(root/'data/bulletin.csv') if 'inferred' in r['scope']}
 first=[y for y in obs if y<2015];last=[y for y in obs if y>=2015]
 assert len(first)==len(last)==9 and len(inf)==5
 bounded={(r['catalogue'],r['event'],r['profile']):[float(r[c])/1e6 for c in ('raw','mean','ls')] for r in read(D/'bounded.csv')}
 years=range(1945,2024)
 events={};acc=defaultdict(float);win=[]
 for cat in json.loads((root/'manifest.json').read_text('utf8'))['catalogues']:
  name=cat['name'];m=cat['members_per_family']
  cfg={str(i):{'nodef':'A','coastal_crest_only':'B','full_defence':'C'}[v[5]] for i,v in enumerate(cat['configurations']) if v[4]=='primary' and v[3] in ('hist_replay','present_2023_baseline')}
  counts=Counter()
  for r in read(root/cat['event_path']):
   if r['configuration'] not in cfg:continue
   y=int(r['parent_year'])
   if y not in years:continue
   k=cfg[r['configuration']];key=r['event_key']
   counts[k,r['parent_event_key']]+=1
   w=float(r['wind'])/1e6;s=(float(r['total'])-float(r['wind']))/1e6
   assert abs(s-(float(r['base_surge'])+float(r['interaction']))/1e6)<1e-7
   acc[name,k,y,'wind']+=w/m
   acc[name,k,y,'raw']+=s/m
   if name=='native':
    assert y==int(r['year'])
    events[key,k]=(s,w,int(float(r['wet_buildings'])),float(r['TWL_m']))
   if name in ('native','n10_s54'):
    v=bounded.pop((name,key,k),[0.,0.,0.])
    assert abs(v[0]-s)<1e-7,(key,s,v)
    for rule,c in zip(('mean','ls'),v[1:]):acc[name,k,y,rule]+=c/m
  assert len(counts)==306 and set(counts.values())=={m}
  for lo,hi in ((1945,2023),(1995,2014),(2015,2023)):
   def avg(p,r):return st.mean(acc[name,p,t,r] for t in range(lo,hi+1))
   w=avg('A','wind')
   assert abs(w-avg('C','wind'))<1e-7 and abs(w-avg('B','wind'))<1e-7
   for rule in (('raw','mean','ls') if name in ('native','n10_s54') else ('raw',)):
    sa,sb,sc=[avg(k,rule) for k in 'ABC'];a,b,c=w+sa,w+sb,w+sc
    assert a>=b-1.e-7 and b>=c-1.e-7
    win.append(dict(catalogue=name,rule=rule,start=lo,end=hi,wind=w,A=a,B=b,C=c,sA=sa,sB=sb,sC=sc,wind_pct=100*w/a,AB_pct=100*(a-b)/a,AC_pct=100*(a-c)/a,AC_surge_pct=100*(sa-sc)/sa if sa else None))
 assert not bounded and len(win)==63
 save('windows',win)
 def annual(k,rule):return {y:acc['native',k,y,rule] for y in years}
 x=annual('A','raw')
 factors=fit(x,obs,first)
 assert abs(factors['mean']-25.42948384)<1e-6
 assert all(annual('C','raw')[y]==0 for y in obs)
 stats=[];loo=[];paths=[]
 for k in 'ABC':
  xx=annual(k,'raw')
  for label,v in [('fixed',xx),('early_mean',{y:st.mean(obs[i] for i in first) for y in years}),('zero',dict.fromkeys(years,0.))]:
   for block,ys in [('early',first),('late',last),('all',first+last)]:
    stats.append(dict(profile=k,source='none',method=label,gain=None,period=block,**score(ys,v,obs)))
  for basis in (['A','B'] if k=='B' else ['A']):
   for method,g in fit(annual(basis,'raw'),obs,first).items():
    for label,v in [(method,{y:g*xx[y] for y in years})]+([('cap_'+method,annual(k,method))] if basis=='A' else []):
     for block,ys in [('early',first),('late',last)]:
      stats.append(dict(profile=k,source=basis,method=label,gain=g,period=block,**score(ys,v,obs)))
     if basis=='A':
      for y in range(1995,2024):
       paths.append(dict(profile=k,method=label,year=y,reported=obs.get(y),fixed=xx[y],scaled=v[y],scaled_error=v[y]-obs[y] if y in obs else None))
  for drop in list(obs)+['observed','no_inferred','positive_only','missing_zero','1995_zero']:
   oo={y:v for y,v in obs.items() if y!=drop and not (drop=='no_inferred' and y in inf) and not (drop=='positive_only' and v==0)}
   if drop=='missing_zero':oo={y:oo.get(y,0.) for y in range(1995,2024)}
   if drop=='1995_zero':oo[1995]=0.
   train=sorted(y for y in oo if y<2015);test=sorted(y for y in oo if y>=2015)
   for rule,g in dict(fixed=1.,**fit(xx,oo,train)).items():
    for period,yy in [('early',train),('late',test),('all',train+test)]:
     loo.append(dict(profile=k,change=drop,method=rule,gain=g,period=period,**score(yy,{y:xx[y]*g for y in years},oo)))
 save('scores',stats);save('influence',loo);save('annual',paths)
 reg={r['name']:r for r in read(D/'cfdid.csv')}
 assert len(reg)==7 and [float(reg[k]['nominal_million_CNY']) for k in ('Ampil','Rumbia','Yagi','Lekima','In-fa','Muifa','Jongdari')]==[40,20,10,40,780,70,20]
 trace=[]
 for r in read(D/'events.csv'):
  key=r['event'];pf=r['profile'];cm=int(r['cm']);net=float(r['surge'])
  assert abs(net-(float(r['gross'])-float(r['deduction'])))<.002
  assert abs(net-sum(float(r[x]) for x in ['coast','river','tie']))<.002
  s,w,n,h=events[key,pf]
  assert abs(h+cm/100-float(r['level']))<1.e-8
  if not cm:
   assert abs(net-s*1e6)<.002 and n==int(r['wet']),(key,n,r['wet'])
  yr=int(key[:4]);nominal={'Yagi':54,'Lekima':3,'In-fa':51.4269,'Muifa':.7368}.get(r['name'])
  report=(obs[yr]*nominal/51.4739 if yr==2021 else obs[yr]) if nominal else None
  trace.append(dict(**r,annual_pct=100*net/1e6/annual(pf,'raw')[yr] if not cm and pf!='C' and annual(pf,'raw')[yr] else None,report_m=report,wind_m=w,cfdid_id=reg[r['name']]['record_id'],typhoon_nominal_m=reg[r['name']]['nominal_million_CNY']))
 assert len(trace)==54
 assert abs(sum(t['annual_pct'] for t in trace if t['name'] in ('Ampil','Rumbia') and t['profile']=='A' and t['cm']=='0')-99.99455522)<1.e-6
 save('events',trace)
if __name__=='__main__':write(D.parent/'recomputed',Path(sys.argv[1]) if len(sys.argv)>1 else D.parent)
