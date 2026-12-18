"""Aggregate reproduction of the Huangpu sensitivity, Python 3.11+."""
from pathlib import Path
import collections as co,csv,json,math,sys
D=Path(__file__).resolve().parent
def read(name):return list(csv.DictReader((D/(name+'.csv')).open(encoding='utf8',newline='')))
def key(r):
 return (r['catalogue'],int(r['offset']),int(r['start']),r['profile'],float(r['onset']),float(r['full']),int(r['cap']),int(r['decay']))
def sumv(rows,key):return math.fsum(float(j[key]) for j in rows)
def near(x,y):
 assert math.isclose(x,y,abs_tol=.002,rel_tol=1e-12),(x,y)
def rank(rows,metric):
 t={i['district']:metric(i) for i in rows}
 return {k:1+sum(vv>v for vv in t.values()) for k,v in t.items()}
def report():
 c0=read('city');d0=read('district');f0=read('factorial')
 old=read('curve_ensemble')
 assert len(old)==45
 assert len(c0)==8280 and len(d0)==16*len(c0) and len(f0)==3*3*9*28,(len(c0),len(d0),len(f0))
 d=co.defaultdict(list);c={}
 for r in d0:d[key(r)].append(r)
 for r in c0:
  k=key(r)
  w,s=float(r['wind']),float(r['surge'])
  assert k not in c and len(d[k])==len({j['district'] for j in d[k]})==16 and w>0 and s>=0
  near(w,sumv(d[k],'wind'));near(s,sumv(d[k],'surge'))
  n=1 if '_s' not in k[0] else 1+int(k[0].split('_')[0][1:])
  assert int(r['events'])=={1945:102,1980:59,1995:35}[k[2]]*n
  c[k]=(w,s)
 assert len(c)==len(d)
 def side(k,profile,onset=0):
  a,b,s,_,_,f,r,l=k
  return (a,b,s,profile,onset,f,r,l)
 def cut(k):
  w,s=c[k]
  wa,a=c[side(k,'A')]
  _,b=c[side(k,'B')]
  near(w,wa)
  assert a+.002>=b>=s-.002
  return [(a-b)/1e6,(b-s)/1e6,100*(a-s)/(w+a),100*(a-s)/a,s/1e6,a/1e6]
 def bounds(vals): vals=list(vals); return [min(vals),max(vals)]
 pairs=[];wsp={}
 for k,(w,s) in c.items():
  cat,off,start,pro,t,f,r,l=k
  if l<=1500 and r==10000:
   other=(*k[:-2],5000,l)
   near(s,c[other][1])
   for v,z in zip(sorted(d[k],key=lambda x:x['district']),sorted(d[other],key=lambda x:x['district'])):
    near(float(v['surge']),float(z['surge']))
  if pro!='A' or off or f==4.04:continue
  share=100*w/(w+s)
  wsp[(cat,start,f,r,l)]=share
  if '_s' in cat:
   h=c[('native',off,start,pro,t,f,r,l)]
   pairs.append((share-100*h[0]/sum(h),100*h[0]/sum(h)<50<share))
 fac=co.defaultdict(dict)
 for x in f0:
  if float(x['full'])==4.04:continue
  k=tuple(x[z] for z in ['start','wind_onset','curve','full','cap','decay'])
  w,s=float(x['wind']),float(x['surge'])
  fac[k][x['catalogue']]=w/(w+s)
 assert len(fac)==729 and all(set(x)=={'native','hourly','expanded'} for x in fac.values())
 crossed=lambda a:sum(r['native']<.5<r['expanded'] for r in a)
 increases=lambda a:sum(r['expanded']>r['native'] for r in a)
 basefac=[v for k,v in fac.items() if k[3:]==('4.03','5000','1500')]
 assert len(basefac)==27
 for k in c:
  if k[0] in ('native','hourly','n10_s54') and k[3]=='A' and k[1]==0 and k[-3]!=4.04:
   cat,start,f,r,l=k[0],k[2],*k[-3:]
   v=fac[(str(start),'25.7','Tu',str(f),str(r),str(l))]
   near(v['expanded' if cat=='n10_s54' else cat],wsp[(cat,start,f,r,l)]/100)
 res={'aggregate_rows':{'city':len(c),'district':len(d0),'factorial':len(f0)},'bound_1500_m':1500*math.log(2/.10),
      'depth_at_5km_m':2*math.exp(-5000/1500),'primary_paired':[len(pairs),sum(i>0 for i,j in pairs),sum(j for i,j in pairs),min(i for i,j in pairs)],
      'connected_factorial':[len(fac),increases(fac.values()),crossed(fac.values()),min(100*(v['expanded']-v['native']) for v in fac.values())],
      'connected_factorial_baseline':[len(basefac),increases(basefac),crossed(basefac)],
      'connected_crossings_by_window':{i:crossed(v for k,v in fac.items() if k[0]==str(i)) for i in (1945,1980,1995)}}
 res['shares_pct']={str(i):{cat:bounds(v for k,v in wsp.items() if k[0]==cat and k[1]==i) for cat in ('native','hourly','n10_s54')} for i in (1945,1980,1995)}
 for off in (0,1):
  ref=('n10_s54',off,1945,'C',2.86,4.03,5000,1500)
  rr=[k for k in c if k[:4]==ref[:4] and k[5]!=4.04]
  v=[cut(k) for k in rr]
  results={name:bounds(row[i] for row in v) for i,name in enumerate(['AB_M','BC_M','pct_total','pct_surge','C_M','A_M'])}
  results['ref']=dict(zip(['AB_M','BC_M','pct_total','pct_surge','C_M','A_M'],cut(ref)))
  for name,metric in [('abs',lambda i:float(i['wind'])+float(i['surge'])),('rel',lambda i:(float(i['wind'])+float(i['surge']))/float(i['exposure']))]:
   ranks=[rank(d[k],metric) for k in rr]
   baseline=rank(d[ref],metric)
   results[name+'_top']=sorted({n for m in ranks for n,v in m.items() if v==1})
   results[name+'_max_shift']=max(abs(v-baseline[n]) for m in ranks for n,v in m.items())
  results['arithmetic_check']=(c[(*ref[:4],2.87,4.04,5000,1500)][1]/1e6,c[(*side(ref,'A')[:5],4.04,5000,1500)][1]/1e6)
  results['single_changes']={}
  for idx,tag in enumerate(['onset','full','cap','decay'],4):
   results['single_changes'][tag]=sorted((k[idx],c[k][1]/1e6) for k in rr if k[:idx]+k[idx+1:]==ref[:idx]+ref[idx+1:])
  res[str(off)]=results
 active=[r for r in old if int(r['affected_events'])]
 assert len(active)==1
 row=active[0];cat=row['catalogue']
 res['old_curve']={k:float(row[k]) for k in ['legacy_surge','current_surge','current_avoided_surge_fraction','legacy_avoided_surge_fraction','changed_surge_ranks','changed_absolute_ranks','changed_relative_ranks']}
 res['old_curve']['catalogue']=cat
 near(float(row['current_surge']),c[(cat,0,1945,'C',2.86,4.03,5000,1500)][1])
 return res
if __name__=='__main__':
 r=report()
 out=Path(sys.argv[1]) if len(sys.argv)>1 else D/'summary.json'
 out.write_text(json.dumps(r,indent=2)+'\n',encoding='utf8')
 print('Huangpu tables verified from district aggregates and matched catalogue totals.')
