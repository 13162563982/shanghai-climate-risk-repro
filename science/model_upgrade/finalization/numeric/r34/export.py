from pathlib import Path
import pandas as pd,numpy as np,gzip,hashlib,json
J=Path(__file__).absolute().parent
R=J.parents[3];O=J/'generated';S=J/'selection';S.mkdir(exist_ok=True)
t=pd.read_parquet(R/'results/physical/regional_catalogue_tracks.parquet')
t['radius']=0
t.loc[t.catalogue=='expanded','catalogue']='n'+t.perturbed_members.astype(str)+'_s'+t.seed.astype(str)
seeds=[54,1501,2843,4181,7907]
sources=[O if i==54 else J/f'draw{i}' for i in seeds]
z=pd.concat([t,pd.read_csv(O/'cma.csv')]+[pd.read_csv(p/'outer.csv').assign(catalogue=f'outer{i}') for i,p in zip(seeds,sources)])
z=z[z.parent_year.between(1945,2023)].copy()
z['source']=np.floor(z.radius.fillna(0)).astype(int)
z=z[['catalogue','event_key','source','within_3deg','nearest_distance_km','nearest_land_entry_km','within_3deg_peak_ms','local_nearest_month']]
z.columns=['sample','event','ring','inside','distance','entry','peak','month']
assert not z.duplicated(['sample','event']).any()
print(z.groupby('sample').inside.agg(['sum','size']))
b=z.to_csv(index=False,lineterminator='\n',float_format='%.12g').encode()
(S/'paths.csv.gz').write_bytes(gzip.compress(b,mtime=0))
frames=[]
for i,p in zip(seeds,sources):
 df=pd.read_csv(p/'loss.csv',float_precision='round_trip').assign(draw=i)
 g=z[z['sample']==f'outer{i}']
 assert len(g)==4103 and len(df)==4*(4103 if i==54 else g.inside.sum()) and not df.isna().any().any()
 frames.append(df)
b=pd.concat(frames).to_csv(index=False,lineterminator='\n').encode()
(S/'outer_loss.csv.gz').write_bytes(gzip.compress(b,mtime=0))
