"""Recalculate Table U26 from index values, simulation endpoints and fitted summaries."""
import csv,gzip,math,statistics as st,sys
from pathlib import Path
D=Path(__file__).resolve().parent
def read(p):
 with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def quant(x,q):
 a=sorted(x);z=(len(a)-1)*q;i=int(z);return a[i]+(z-i)*(a[i+1]-a[i])
def check(x,y):assert abs(float(x)-float(y))<1e-6,(x,y)
def write(out,root=D.parent):
 out=Path(out);out.mkdir(exist_ok=True,parents=True)
 data=Path(root)/'data'
 def emit(n,rows):
  with (out/('housing_'+n+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=rows[0],lineterminator='\n');w.writeheader()
   for r in rows:w.writerow({k:format(v,'.12g') if type(v)==float else v for k,v in r.items()})
 lv=read(D/'levels.csv');summary=read(D/'peaks.csv')
 for r in summary:
  d={v['date']:float(v['index']) for v in lv if v['case']==r['case']}
  assert r['peak']==max(d,key=d.get)
  check(r['maximum'],max(d.values()));check(r['dec24'],d['2024-12-01']);check(r['jun25'],d['2025-06-01'])
  r['feb23']=d.get('2023-02-01','');r['tail_pct']=''
  if r['feb23']:
   check(r['feb23'],sum(float(r[k]) for k in ['gap','vol','tail']))
   r['tail_pct']=100*float(r['tail'])/r['feb23']
  else:assert len([v for v in d if v>='2020'])==7 and '2024-11-01' not in d
 by={r['case']:r for r in summary}
 check(round(by['original']['tail_pct'],2),49.80)
 check(round(by['both']['feb23'],2),234.42)
 emit('history',summary)
 counts=read(D/'counts.csv')
 for r in counts:
  r['fraction']=int(r['hits'])/int(r['n']);r['period_share']=int(r['in_period'])/int(r['hits'])
 emit('thresholds',counts)
 rep=read(D/'replicates.csv');params=read(D/'legacy.csv')
 for r in params:
  key=r['parameter'];vals=[float(x[key]) for x in rep if x['block']==r['block'] and x[key]]
  assert len(vals)==int(r['eligible'])
  for k,val in [('SE',st.stdev(vals)),('lo',quant(vals,.025)),('hi',quant(vals,.975))]:
   check(r[k],val);r[k]=val
  if key=='rate':check(r['estimate'],counts[1]['fraction'])
 emit('bootstrap',params)
 influence=read(D/'influence.csv')
 for r in influence:
  r['worst_p']=float(r['p'])+float(r['unresolved'])/(1+int(r['null_n'])) if r['p'] else ''
  r['delta_lr']=float(r['LR'])-float(next(x['LR'] for x in influence if x['sample']==r['sample'] and x['omit']=='none'))
 emit('influence',influence)
 fits=[x for x in read(data/'housing_parameter_bootstrap.csv') if x['origin']=='2023-12-01' and x['block_months']=='12' and x['model']=='jump']
 assert len(fits)==12
 for r in fits:
  if r['parameter']=='lambda':check(r['estimate'],influence[8 if r['exclude_pandemic']=='True' else 0]['rate'])
 emit('fit',fits)
 sim={}
 for r in read(D/'simulated.csv'):sim.setdefault((r['seed'],r['case']),{})[int(r['path'])]=float(r['HSI'])
 rem={(r['seed'],r['case']):r for r in read(D/'rematched.csv')}
 cases=[]
 for (seed,case),v in sim.items():
  assert set(v)==set(range(1,1001))
  row=rem.get((seed,case));mid=st.median(v.values())
  cases.append(dict(seed=seed,case=case,lo=quant(v.values(),.1),median=mid,hi=quant(v.values(),.9),pct_change=100*(mid/st.median(sim[seed,'full'].values())-1),joint_pct=100*(float(row['high'])/float(row['ref'])-1) if row else ''))
 assert len(cases)==35 and len(rem)==10
 emit('scenarios',cases)
 pairs={(r['scenario'],int(r['path'])):r for r in read(data/'index_paired_endpoints.csv.gz') if r['variant']=='pure'}
 index={(r['scenario'],int(r['climate_path'])):int(r['simulation']) for r in read(D/'fixed.csv')}
 assert pairs.keys()==index.keys() and len(index)==1500
 for k,j in index.items():check(sim['42','full'][j],pairs[k]['HSI_last'])
 tab=[]
 for (seed,case),v in sim.items():
  if seed!='42' or case=='early_pre':continue
  row=dict(case=case,HSI=st.median(v[j] for j in range(1,501)))
  for s in ('baseline','ssp245','ssp585'):
   assert set(j for (sc,k),j in index.items() if sc==s)==set(range(1,501))
   row[s]=st.median(math.sqrt(float(pairs[k]['CRI_last'])*v[j]) for k,j in index.items() if k[0]==s)
  row['contrast']=100*(row['ssp585']/row['baseline']-1);tab.append(row)
 check(round(tab[0]['ssp585'],2),942.65)
 emit('fixed',tab)
if __name__=='__main__':write(D.parent/'recomputed',Path(sys.argv[1]) if len(sys.argv)>1 else D.parent)
