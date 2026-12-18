"""Private v6 reconstruction from the surviving event hazard and exposure objects."""
from pathlib import Path
import numpy as np,pandas as pd,sys,datetime
from climada.hazard import TropCyclone
from climada.entity import Exposures
from climada.entity.impact_funcs.trop_cyclone import ImpfTropCyclone
J=Path(__file__).resolve().parent
P=J/'private'
h=TropCyclone.from_hdf5(P/'haz_TC_hist.hdf5')
x=Exposures.from_hdf5(P/'exposures_main.hdf5')
x.assign_centroids(h)
df=x.gdf
yrs=np.array([datetime.date.fromordinal(int(i)).year for i in h.date])
print(df.shape,df.value.sum(),h.intensity.shape,df.columns,flush=True)
assert len(df)==585033 and h.intensity.shape==(107,14616)
assert df.centr_TC.min()>=0 and df.impf_TC.between(1,6).all()
wind=h.intensity.toarray()
result=[]
for v in [104.255,104.26,104.265,112.8]:
 total=np.zeros(len(yrs))
 for i,a in enumerate((.8,.9,.95,1,1.05,1.10),1):
  d=df.loc[df.impf_TC==i]
  vals=np.bincount(d.centr_TC.astype(int),weights=d.value,minlength=wind.shape[1])
  f=ImpfTropCyclone.from_emanuel_usa(impf_id=i,intensity=np.arange(181.),v_thresh=25.7,v_half=v*a,scale=1)
  total+=f.calc_mdr(wind.ravel()).reshape(wind.shape)@vals
 print(v,total[(yrs>=1995)&(yrs<=2023)].sum()/29,total@h.frequency,flush=True)
 for year in range(1995,2024):
  mask=yrs==year
  result.append([v,year,mask.sum(),total[mask].sum(),wind[mask].max(initial=0)])
pd.DataFrame(result,columns=['base','year','events','model_cny','max_speed']).to_csv(J/('again.csv' if '--repeat' in sys.argv else 'trial.csv'),index=False)