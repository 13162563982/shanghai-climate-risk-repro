from pathlib import Path
import numpy as np,pandas as pd,geopandas as gp,shapely as s,zipfile,hashlib
J=Path(__file__).absolute().parent
R=J.parents[3];D=J/'sources';L=R/'portable/legacy';A=L/'planner-executor-documentations/manifests/S2-direct-R01/assets'
z=zipfile.ZipFile(D/'geofabrik.zip')
assert hashlib.sha256((D/'geofabrik.zip').read_bytes()).hexdigest()=='8067c717ccdb1e0c2052dae3287159af4bf32c75aa214462d39029215f86ac01'
for n in z.namelist():
 if ('buildings' in n or 'landuse' in n) and Path(n).name==n:z.extract(n,D)
a=pd.read_parquet(A/'assets.parquet')
ad=gp.read_file(next((L/'data').rglob('*0650.shp'))).to_crs(32651)
admin=s.union_all(s.make_valid(ad.geometry.array))
b=gp.read_file(next(D.glob('*buildings*.shp'))).to_crs(32651)
b=b[s.within(s.centroid(b.geometry.array),admin)].reset_index(drop=True)
land=gp.read_file(next(D.glob('*landuse*.shp'))).to_crs(32651)
frames=[]
for f in sorted(next((L/'data').rglob('processed_shanghai_20201231_all.shp')).parent.glob('*.shp')):
 g=gp.read_file(f,columns=['merged_id'])
 c=s.centroid(g.to_crs(4326).geometry.array)
 k=pd.Series(s.get_x(c)).round(8).astype(str)+'_'+pd.Series(s.get_y(c)).round(8).astype(str)+'_'+f.stem
 gm=g.to_crs(32651)
 gm['id']=k.map(lambda x:hashlib.md5(x.encode()).hexdigest()[:16])
 frames.append(gm[['id','geometry']])
geom=np.asarray(pd.concat(frames).set_index('id').loc[a.building_id].geometry.array)
assert np.allclose(s.area(geom),a.footprint)
bb=s.make_valid(b.geometry.array);pt=s.centroid(geom)
inside=s.within(pt,admin);m=np.where(inside)[0]
left,right=s.STRtree(geom[m]).query(bb,predicate='intersects');right=m[right]
areas=s.area(geom);ba=s.area(bb)
inter=s.area(s.intersection(bb[left],geom[right]))
iou=inter/(areas[right]+ba[left]-inter)
mat=pd.DataFrame(dict(i=left,j=right,x=iou)).sort_values(['x','i','j'],ascending=[False,True,True])
pair=mat[~mat.i.duplicated()&~mat.j.duplicated()]
codes=['Residence','Office','Business','Industry']
mapping={t:0 for t in 'apartments residential house terrace semidetached_house detached'.split()}
mapping.update(office=1,retail=2,industrial=3)
tags=b['type'].map(mapping).fillna(-1).astype(int).values
use=a.use.map(dict(zip(codes,range(4)))).fillna(4).astype(int).values
out=[];target=np.full(len(a),-1)
def add(group,key,n,den):out.append([group,key,int(n),int(den)])
alternate={}
for t in [.3,.5,.7]:
 z=pair[pair.x>=t]
 add('osm',t,len(z),len(b));add('inventory',t,len(z),len(m))
 target=np.full(len(a),-1)
 target[z.j]=tags[z.i]
 alternate['tags'+str(int(t*10))]=target
 for v in range(4):add('paired'+str(int(10*t)),v,sum((target==v)&(use==v)),sum(target==v))
target=alternate['tags5']
for u in range(4):
 for v in range(5):add('tag'+str(u),v,sum((target==u)&(use==v)),sum(target==u))
flags={}
for k in ('industrial','residential'):
 mask=np.unique(s.STRtree(s.make_valid(land.loc[land.fclass==k].geometry.array)).query(pt,predicate='within')[0])
 flags[k]=np.isin(np.arange(len(a)),mask)
 for u in range(5):add(k,u,sum(use[mask]==u),len(mask))
for d in sorted(a.district.unique()):
 loc=(a.district==d).values&inside
 add('district',d,loc[pair.loc[pair.x>=.5,'j']].sum(),loc.sum())
pd.DataFrame(out,columns=['group','key','n','den']).to_csv(J/'overlay.csv',index=False)
np.savez_compressed(J/'flags.npz',target=target,inside=inside,**alternate,**flags)
print(pd.read_csv(J/'overlay.csv').to_string(index=False))


