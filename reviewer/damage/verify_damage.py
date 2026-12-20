"""Aggregate independent monetary components, 2019 CNY. Python 3.11+."""
from pathlib import Path
import math,csv,gzip,itertools
from collections import defaultdict
D=Path(__file__).absolute().parent
def read(n):
 with (gzip.open if n.endswith('.gz') else open)(D/n,'rt',encoding='utf-8-sig',newline='') as f:
  yield from csv.DictReader(f)
def write(path):
 path=Path(path);path.mkdir(exist_ok=True,parents=True)
 def emit(name,rows):
  with (path/('damage_'+name+'.csv')).open('w',encoding='utf8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
 cap={r['district']:r for r in read('capital.csv')}
 districts=list(cap)
 data={};fam={};ids=set()
 def amounts(r):return [float(r['wind'])]+[float(r['h'+str(i)]) for i in range(24)]
 for r in read('loss.csv.gz'):
  key=(r['cat'],r['profile'],int(r['era']),r['portfolio'],r['district'],int(r['m']))
  assert key not in data
  data[key]=amounts(r)
 assert len(data)==22176
 for r in read('families.csv.gz'):
  key=(r['cat'],r['profile'],r['parent'],int(r['m']))
  assert key not in fam
  fam[key]=amounts(r);ids.add(r['parent'])
 zero=[0.]*25;outputs=[];detail=[];uni=[];index={}
 def ranks(vals):return [1+sum(a>b for a in vals) for b in vals]
 for y in (1945,1980,1995):
  active=sorted(i for i in ids if y<=int(i[:4])<=2023)
  for profile,book in [('A','base'),('B','base'),('C','base'),('L','base'),('A','tagged'),('A','zone'),('A','stock')]:
   for cat in ('native','hourly','n10_s54'):
    den=(2024-y)*(11 if cat=='n10_s54' else 1)
    def gross(j,m):
     return [sum(data[cat,profile,e,book,j,m][k] for e in (1945,1980,1995) if e>=y)/den for k in range(25)]
    water=[gross(j,21) for j in districts]
    cap1=[float(cap[d][book]) for d in districts]
    for m in range(21):
     vector=[gross(j,m) for j in districts]
     wind=sum(v[0] for v in vector)
     drop=book=='base' and profile in ['A','L'] and cat!='hourly'
     if drop:
      def block(c,i,z):return fam.get((c,profile,i,z),zero)
      parent=max(active,key=lambda i:block('n10_s54',i,m)[0])
      lost=block(cat,parent,m);sur=block(cat,parent,21)
      assert abs(sum(block(cat,i,m)[0] for i in active)/den-wind)<0.001
     for k in range(1,25):
      base=sum(u[k] for u in water)
      surge=base-sum(v[k] for v in vector)
      assert surge>=-1e-4 and wind>0
      total=wind+surge
      amounts1=[v[0]+u[k]-v[k] for u,v in zip(water,vector)]
      pos=ranks(amounts1);rel=ranks([a/b for a,b in zip(amounts1,cap1)])
      assert abs(sum(amounts1)-total)<0.001
      if m==0 and k==1:ref=pos,rel
      change=lambda a,b:sum(s!=t for s,t in zip(a,b))
      key=dict(year=y,profile=profile,portfolio=book,cat=cat,model=['class','uniform','shrink','RMSF','p2','p4','weibull'][m%7],onset=(25.7,23.,28.5)[m//7],offset=(0,.15,.3,.5)[(k-1)//6],rate=['Tu','scaled','raw'][((k-1)%6)//2],basis=['floor','theta'][(k-1)%2])
      minus=''
      if drop:
       nw=wind-lost[0]/den;ns=surge-(sur[k]-lost[k])/den
       if nw+ns>1e-6:minus=nw/(nw+ns)
      row=dict(**key,wind=wind,base=base,water=surge,total=total,share=wind/total,top=districts[pos.index(1)],relative_top=districts[rel.index(1)],moved=change(ref[0],pos),relative_moved=change(ref[1],rel),parent=parent if drop else '',minus=minus)
      outputs.append(row)
      index[y,profile,book,cat,m,k]=row
      if m<7 and (k<=6 or k%6==1):
       for j,d in enumerate(districts):
        detail.append(dict(**key,district=d,total=amounts1[j],capital=cap1[j],rank=pos[j],relative_rank=rel[j]))
      if cat=='n10_s54':
       nat=index[y,profile,book,'native',m,k]
       hr=index[y,profile,book,'hourly',m,k]
       sh=nat['share'];new=row['share']
       uni.append(dict(**key,native=sh,hourly=hr['share'],expanded=new,diff=100*(new-sh),cross=int(sh<.5<new),minus_diff=100*(minus-nat['minus']) if drop and minus!='' and nat['minus']!='' else '',minus_cross=int(nat['minus']<.5<minus) if drop and minus!='' and nat['minus']!='' else ''))
 assert len(outputs)==31752 and len(uni)==10584
 grid=[r for r in uni if r['portfolio']=='base' and r['profile'] in ('A','L') and r['offset']==0 and r['model']=='class' and ((r['rate']=='Tu')==(r['basis']=='floor'))]
 assert len(grid)==54 and min(r['diff'] for r in grid)>0 and sum(r['cross'] for r in grid)==24
 common=defaultdict(int)
 for r in grid:common[r['year'],r['profile'],r['onset']]+=r['cross']
 assert [list(common.values()).count(n) for n in range(4)]==[5,5,5,3]
 def near(a,b):assert math.isclose(a,b,abs_tol=.000006),(a,b)
 for cat,goal in zip(('native','hourly','n10_s54'),(.6243459827,.6576024674,.941557)):near(index[1980,'A','base',cat,0,1]['share'],goal)
 emit('city',outputs);emit('pairs',uni);emit('ranks',detail)
 mat=[]
 for r in read('strata.csv'):
  if r['category']=='all':
   q={k:float(v) for k,v in r.items() if k not in ('category','key','material')}
   mat.append(dict(label=r['material'],number=q['count']/555111,**{n:q[n]/sum(float(t[n]) for t in read('strata.csv') if t['category']=='all') for n in ['capital','native_w','native_h','perturbed_w','perturbed_h']}))
 assert abs(sum(r['number'] for r in mat)-1)<1e-8
 emit('materials',mat)
if __name__=='__main__':write(D.parent/'recomputed')
