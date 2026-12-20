"""Author-side generation of U70-U71 loss aggregates from a populated scientific project.

Requires the CLIMADA 6.1.0 scientific environment, the frozen tracks and H10
wind checkpoints, the licensed building and damage inputs and completed A
runs for the three reference catalogues. Do not redistribute private caches.
Only use trusted, locally generated track objects.
"""
from pathlib import Path
from argparse import ArgumentParser
import pandas as pd,numpy as np,h5py,pickle,hashlib,sys
arg=ArgumentParser(description=__doc__)
arg.add_argument('--project',type=Path,required=True,help='Populated R06 author root')
arg.add_argument('--out',type=Path,required=True,help='Empty working directory')
arg.add_argument('--old-route',type=Path,help='Optional prior single-label asset_routes.npz')
arg.add_argument('--cached-fields',type=Path,help='Optional verified H08 grid cache and wind_receipt.json')
args=arg.parse_args()
R=args.project.absolute()
D=args.out.absolute()
if D.exists() and any(D.iterdir()):raise ValueError('Use an empty output directory')
D.mkdir(parents=True,exist_ok=True)
W=R/'model_upgrade/run';M=R/'model_upgrade'
sys.path.insert(0,str(R/'programs'))
if args.old_route:
 FLOOD=args.old_route
else:
 import upgrade_inundation as ui
 prior=ui.flood_path
 try:
  ui.flood_path=ui.flood_path_legacy
  ui.build(R/'work/closure-cold-author/upstream',D/'old_routes',150)
 finally:ui.flood_path=prior
 FLOOD=D/'old_routes/asset_routes.npz'
def sha(f):
 with f.open('rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
A=R/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/assets'
import json,scipy.sparse as sp,sys
# independent computation from archived building attributes, stage, terrain path and gridded speed

FX=json.loads((A/'sources/wb_2019_exchange.json').read_text())[1][0]['value']
cost=pd.read_excel(A/'sources/tu_table1.xlsx',header=None).iloc[[2,7,6,9],3].values.astype(float)*FX
rates=pd.read_excel(M/'evidence/vulnerability/tu_depth_damage_xlsx.xlsx',header=None).iloc[2:,[1,3,2,4]].values.astype(float).T
aa=pd.read_parquet(A/'assets.parquet')
usecodes=['Residence','Office','Business','Industry']
sel=aa.use.isin(usecodes)
a=aa.loc[sel].copy()
u=pd.Categorical(a.use,categories=usecodes).codes
districts=np.sort(a.district.unique());d=pd.Categorical(a.district,districts).codes
floors=np.ceil(a.Height.fillna(1).to_numpy()/3.).astype(int)
area=np.where(u==0,a.footprint,np.minimum(a.footprint,5000))
unit=cost[u]*area
val=unit*floors
old=a.old_cmab.fillna(a.old_community).fillna(0).to_numpy().astype(int)
wc=np.select([u!=0,a.Height.isna(),floors<=6,floors<=30],[5,3,1-old,3-old],default=4)
half=112.8*np.array([.80,.90,.95,1.,1.05,1.10])
assert (a.p_old_primary.values==np.isin(wc,[0,2])).all()
assert np.allclose(val,a.value_rebuild_2019.values,rtol=1.e-12)
assert len(a)==555111 and aa.building_id.is_unique
cap=np.bincount(d,weights=val);d0=pd.DataFrame({'district':districts,'capital':cap,'n':np.bincount(d)})
aa['missing']=aa.age_year.isna()
aa['eff_floor_area']=aa.footprint_eff*aa.floors

print('Inventory',len(aa),aa.value_rebuild_2019.sum(),len(a),val.sum(),'coverage %',val.sum()/aa.value_rebuild_2019.sum()*100,'res missing year',aa.missing.sum(),'RC',a.structure.value_counts(),flush=True)
f=np.load(FLOOD); ix=pd.Index(f['building_id']).get_indexer(a.building_id);assert ix.min()>=0
s,r=[f[n+'_open_pass'][ix] for n in ('sea','river')]
sd,rd=[f[n+'_open_distance'][ix] for n in ('sea','river')]
z=f['z'][ix]
print('all areas direct, remap, none',np.sum(f['supported']&~f['remapped']),np.sum(f['remapped']),np.sum(~f['supported']))
q=np.minimum(s,r);order=np.argsort(q);qs=q[order]
wix=np.load(W/'winds/native/asset_wind_index.npy')[sel]
grp=(((wix*6+wc)*16)+d);ids,rec=np.unique(grp,return_inverse=True)
exp=np.bincount(rec,weights=val); wg=ids//96;wt=ids//16%6;wd=ids%16
def curve(speed,cls):
 x=np.maximum(speed-25.7,0.)/(half[cls]-25.7)
 return x**3/(1+x**3)
def flood(level,water):
 # return three district vectors for attributed water loss
 ind=order[:np.searchsorted(qs,level)]
 if ind.size==0:return np.zeros((3,16)),[0]*3
 local=np.maximum(level-z[ind],0)
 reach=np.clip(level*10000,500,45000)
 sea=np.where((s[ind]<level)&(sd[ind]<=reach),local*np.exp(-3*sd[ind]/reach),0)
 depth=[]
 for crest in (0,2.86):
  x=np.clip((level-crest)/(4.03-crest),0,1)
  temp=2*x**2*(3-2*x)*np.exp(-rd[ind]/1500)
  river=np.where(r[ind]<level,np.minimum(temp,local),0)
  if crest>0:river=np.minimum(river,max(0,level-crest))
  depth.append(river)
 if level>=6:raise NotImplementedError('Crest overtopping not needed for this specific check')
 out=[];counts=[]; iv=curve(water[wix[ind]],wc[ind])
 for h in (np.maximum(sea,depth[0]),*depth):
  bins=np.digitize(h,[.5,1,1.5,2,2.5]);bins[h>3]=6
  damp=(h>=.1)*(1.+((h>3)&(floors[ind]>=2)))
  loss=unit[ind]*damp*rates[u[ind],bins]*(1.-iv)
  out.append(np.bincount(d[ind],weights=loss,minlength=16));counts.append((h>=.1).sum())
 return np.array(out),counts
output=[];dist=[];ev=[]
for cat in ['native','hourly','n10_s54']:
 folder=W/'winds'/cat
 assert np.array_equal(wix,np.load(folder/'asset_wind_index.npy')[sel])
 with open(folder/'wind.hdf5','rb') as s0,h5py.File(s0) as h:
  g=h['centroids/block0_values'][:]
  idf=h['event_name'][:].astype(str)
  matrix=sp.csr_matrix(tuple(h['intensity/'+k][:] for k in ('data','indices','indptr')),shape=(len(idf),len(g))).toarray()

 x=pd.read_parquet(W/'loss'/f'event_{cat}.parquet').query("method=='primary' and profile=='nodef' and scenario_id in ['hist_replay','present_2023_baseline']").set_index('event_key').loc[idf]
 ys=x.parent_year.values;stage=x.TWL_m.values
 n=len(idf)//107;assert n in (1,11)
 if args.cached_fields:
  cached=args.cached_fields/(cat+'_h08.npz')
  receipt=json.loads((args.cached_fields/'wind_receipt.json').read_text('utf8'))[cat]
  if any(sha(p)!=receipt[k] for p,k in [(cached,'output_sha256'),(folder/'tracks.pkl','tracks_sha256'),(folder/'wind.hdf5','reference_wind_sha256')]):raise ValueError('Incompatible H08 checkpoint')
  h08=np.load(cached)
 else:
  from climada.hazard import Centroids,TropCyclone
  with (folder/'tracks.pkl').open('rb') as fh:tracks=pickle.load(fh)
  ce=Centroids(lat=g[:,2],lon=g[:,1]);ce.gdf['dist_coast']=g[:,0]
  storm=TropCyclone.from_tracks(tracks,centroids=ce,model='H08',intensity_thres=.0001,max_dist_eye_km=300,max_memory_gb=.75)
  h08={'ids':storm.event_name,'intensity':storm.intensity.toarray()}
 assert np.array_equal(idf,h08['ids'])
 for rule,path in [('current',FLOOD),('exact',W/'flood/asset_routes.npz')]:
  f=np.load(path); assert np.array_equal(f['building_id'][ix],a.building_id)
  s,r=[f[k+'_open_pass'][ix] for k in ('sea','river')]
  sd,rd=[f[k+'_open_distance'][ix] for k in ('sea','river')]
  z=f['z'][ix]
  q=np.minimum(s,r);order=np.argsort(q);qs=q[order]
  for model,field in [('H10',matrix),('H08',h08['intensity'])]:
   wind=np.zeros((len(ys),16));water=np.zeros_like(wind);wet=np.zeros(len(ys))
   for i,t in enumerate(stage):
    v=field[i]
    if v.max()>25.7:wind[i]=np.bincount(wd,weights=curve(v[wg],wt)*exp,minlength=16)
    att,counts=flood(t,v)
    wet[i]=counts[0];water[i]=att[0]
   if model=='H10':refwet=wet.copy()
   else:assert np.array_equal(wet,refwet)

   if model=='H10' and rule=='exact':
    np.testing.assert_allclose(wind.sum(1),x.wind,rtol=1.e-10,atol=.01)
    np.testing.assert_allclose(water.sum(1),x.base_surge+x.interaction,rtol=1.e-10,atol=.01)
    np.testing.assert_array_equal(wet,x.wet_buildings)
   frame=pd.DataFrame({'catalogue':cat,'routing':'local' if rule=='current' else 'shortest','wind_field':model,'event':idf,'wind_CNY':wind.sum(1),'attributed_water_CNY':water.sum(1)})
   ev.append(frame.loc[ys<=2023])
import gzip
b=pd.concat(ev).to_csv(index=False,lineterminator='\n',float_format='%.16g').encode('utf8')
(D/'losses.csv.gz').write_bytes(gzip.compress(b,mtime=0))
print('Wrote event city losses',len(pd.concat(ev)))
