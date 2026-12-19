"""Derived track-level and district quantities, standard library only."""
import gzip,math,random,json,csv,statistics
from pathlib import Path
from collections import defaultdict,Counter
here=Path(__file__).resolve().parent
def read(p):
 with gzip.open(p,'rt',encoding='utf-8-sig',newline='') as f:yield from csv.DictReader(f)
def q(a,f):return sorted(a)[math.ceil(len(a)*f)-1] if a else None
def write(dest,base=None):
 base=Path(base) if base else here.parent
 m=json.loads((base/'manifest.json').read_text('utf8'))
 ds=m['districts']
 paths=defaultdict(dict)
 for x in read(here/'paths.csv.gz'):
  k=x['sample']; sid=x['event']
  assert sid not in paths[k]
  paths[k][sid]=(int(sid[:4]),int(x['ring']),x['inside']=='True',float(x['distance']),float(x['entry'] or 'inf'),float(x['peak'] or 0),int(x['month']))
 ol=defaultdict(dict)
 for x in read(here/'outer_loss.csv.gz'):
  ol[x['draw'],x['event']][x['metric']]=tuple(float(x[d]) for d in ds)
 assert {i for k,i in ol if k=='54'}==set(paths['outer54'])
 assert all(set(r)==set(['wind','A','B','C']) for r in ol.values())
 vals={'region':[],'city':[],'district':[],'leverage':[],'paired':[]}
 freq={}
 def region(name,start,keys,geo,n):
  y=2024-start;den=n*y
  a=[geo[i] for i in keys if geo[i][2]]
  b=[geo[i][4] for i in keys if math.isfinite(geo[i][4])]
  pk=[i[5] for i in a]
  assert all(t>=0 for t in pk)
  years=Counter(i[0] for i in a)
  counts=[years[i]/n for i in range(start,2024)]
  mon=Counter(i[6] for i in a)
  rate=lambda v:sum(v)/den
  entry=[geo[i][0] for i in keys if math.isfinite(geo[i][4])]
  freq[name,start]=([years[i]/n for i in range(start,2024)],[entry.count(i)/n for i in range(start,2024)])
  r=dict(sample=name,start=start,members=len(keys),in_zone=len(a),entries=len(b),passage=len(a)/den,crossing=len(b)/den,
   zero_mass_years=counts.count(0),annual_sd=statistics.stdev(counts),added=sum(i[1]>=3 for i in a),
   exits=sum(geo[i][1]==0 and not geo[i][2] for i in keys),JAS=sum(7<=i[6]<=9 for i in a)/len(a),
   peak50=q(pk,.5),peak90=q(pk,.9),peak95=q(pk,.95),peak_max=max(pk),peak327=rate(t>=32.7 for t in pk),
   joint=rate(i[3]<=100 and i[5]>=32.7 for i in a),approach50=q([i[3] for i in a],.5),entry_median=q(b,.5),entry_p90=q(b,.9))
  for j,u in enumerate(counts):r['year'+str(start+j)]=u
  for d in range(1945,start):r['year'+str(d)]=''
  for d in [25,50,100,200,300]:
   r['near'+str(d)]=rate(i[3]<=d for i in a)
   r['entry'+str(d)]=rate(i<=d for i in b)
  for d in range(1,13):r['month'+str(d)]=mon[d]/len(a)
  vals['region'].append(r)
 def test(k,geo,loss,n,gateonly=False):
  for start in [1945,1980,1995]:
   keys=sorted(i for i,s in geo.items() if s[0]>=start)
   family=Counter(i.split('_')[0] for i in keys)
   assert all(v==n for v in family.values())
   if k.startswith('buffer'):assert sum(geo[i][1]==0 for i in keys)==11*{1945:102,1980:59,1995:35}[start]
   region(k,start,keys,geo,n)
   if not loss:continue
   years=2024-start
   inside=[i for i in keys if geo[i][2]]
   selected=Counter(i.split('_')[0] for i in inside)
   def annual(case,w):
    v={p:[sum(weight*loss[i][p][j] for i,weight in w.items())/1e6 for j in range(16)] for p in ['wind','A','B','C']}
    wind=sum(v['wind']);a,b,c=[sum(v[p]) for p in 'ABC']
    assert a+1e-6>=b>=c-1e-6 and c>=-1e-6
    top={}
    for p,s in zip('ABC',(a,b,c)):
     tot=[x+z for x,z in zip(v['wind'],v[p])]
     ix=sorted(range(16),key=lambda j:-tot[j])
     top[p]=ds[ix[0]]
     assert math.isclose(sum(tot),wind+s,rel_tol=1.e-10)
     for rank,j in enumerate(ix,1):vals['district'].append(dict(sample=k,start=start,case=case,profile=p,district=ds[j],wind=v['wind'][j],water=v[p][j],total=tot[j],rank=rank))
    vals['city'].append(dict(sample=k,start=start,case=case,weight=sum(w.values()),wind=wind,water=a,total=wind+a,share=wind/(wind+a),B=b,C=c,cut_total=(a-c)/(wind+a),cut_water=(a-c)/a,**{'first_'+p:top[p] for p in 'ABC'}))
   wide=k.startswith('buffer')
   if not wide:assert len(inside)>0
   if not gateonly:annual('F3' if wide else 'F0',{i:1/(n*years) for i in keys})
   if n>1:
    annual('F3_gate' if wide else 'F1',{i:1/(n*years) for i in inside})
    if wide:
     fam=Counter()
     for i in inside:
      if geo[i][1]>=3:fam[i.split('_')[0]]+=sum(loss[i]['wind'])
     biggest=fam.most_common(1)[0][0]
     annual('omit_'+biggest,{i:1/(n*years) for i in inside if i.split('_')[0]!=biggest})
     if gateonly:continue
    if not wide:
     assert set(family)==set(selected)
     annual('F2',{i:1/(selected[i.split('_')[0]]*years) for i in inside})
     annual('F4',{i:len(family)/(len(inside)*years) for i in inside})
   wind={i:sum(loss[i]['wind']) for i in keys}
   total={i:wind[i]+sum(loss[i]['A']) for i in keys}
   order=sorted(keys,key=lambda i:-wind[i]);ww=sum(wind.values());tt=sum(total.values())
   near=sum(wind[i] for i in keys if geo[i][3]<=100)
   for label in ('1','5','10','1%','5%','10%'):
    h=math.ceil(len(keys)*int(label[:-1])/100) if '%' in label else int(label)
    top=order[:h];bottom=order[h:]
    w=sum(wind[i] for i in bottom);z=sum(total[i] for i in bottom)
    vals['leverage'].append(dict(sample=k,start=start,removed=label,count=h,wind_fraction=1-w/ww,
     families=len(set(i.split('_')[0] for i in top)),near100_fraction=near/ww,remaining_share=w/z,remaining_total=z/(n*years*1e6),
     max_distance=max(geo[i][3] for i in top),min_peak=min(geo[i][5] for i in top),positive=sum(wind[i]>0 for i in top)))
 test('cma',paths['cma'],None,1)
 for cat in m['catalogues']:
  k=cat['name'];geo=paths[k]
  idx={str(j):dict(nodef='A',coastal_crest_only='B',full_defence='C')[e[-1]] for j,e in enumerate(cat['configurations']) if e[-2]=='primary' and e[3] in ('hist_replay','present_2023_baseline')}
  loss=defaultdict(dict)
  for x in read(base/cat['district_path']):
   i=x['event_key']
   if x['configuration'] not in idx or i not in geo:continue
   p=idx[x['configuration']]
   loss[i][p]=tuple(float(x[d+'_base_surge'])+float(x[d+'_interaction']) for d in ds)
   if p=='A':loss[i]['wind']=tuple(float(x[d+'_wind']) for d in ds)
  assert len(loss)==len(geo)
  test(k,geo,loss,cat['members_per_family'])
  if k.startswith('n10_s'):
   seed=k[5:]
   for d in (4,5,6,8):
    add={i:s for i,s in paths['outer'+seed].items() if s[1]<d}
    test('buffer'+str(d)+('' if seed=='54' else '_'+seed),geo|add,dict(loss)|{i:ol[seed,i] for i,s in add.items() if seed=='54' or s[2]},11,seed!='54')
 for start in [1945,1980,1995]:
  for key in ('n10_s54','buffer4','buffer5','buffer6','buffer8'):
   for j,metric in enumerate(['passage','crossing']):
    delta=[a-b for a,b in zip(freq[key,start][j],freq['hourly',start][j])]
    rng=random.Random(137+start)
    draws=[sum(rng.choices(delta,k=len(delta)))/len(delta) for _ in range(2000)]
    vals['paired'].append(dict(sample=key,start=start,metric=metric,delta=statistics.mean(delta),low=q(draws,.025),high=q(draws,.975)))
 dest=Path(dest);dest.mkdir(exist_ok=True,parents=True)
 for k,rows in vals.items():
  with (dest/('selection_'+k+'.csv')).open('w',encoding='utf8',newline='') as fp:
   w=csv.DictWriter(fp,fieldnames=rows[0],lineterminator='\n');w.writeheader()
   for row in rows:w.writerow({key:format(v,'.12g') if isinstance(v,float) else v for key,v in row.items()})
if __name__=='__main__':write(here.parent/'recomputed')
