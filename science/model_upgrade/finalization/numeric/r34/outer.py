"""Paired storm histories and stage sensitivity. Requires author-side inputs."""
import os,sys,zlib,hashlib,json,gzip,csv
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np,pandas as pd
from upgrade_losses import Replay,cache_input,replay_constants,_sites,_stage_arrays,CONSTITUENTS,ZERO_KAPPA,PROFILES
from physical import DISTRICT_NAMES
assert os.environ['R05_NETWORK']=='disabled'
W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream';O=J/'generated';O.mkdir(exist_ok=True)
seed2=int(os.environ.get('EXTRA_DRAW','54'))
if seed2!=54:
 O=J/f'draw{seed2}';O.mkdir(exist_ok=True)
from climada.hazard import TCTracks
from physical_catalogue_diagnostics import RegionalCoastline,describe_tracks
import shutil,pickle
coast=RegionalCoastline(R/'environment/resources/.local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_land.shp')
raw=R/'portable/legacy/data/Hazard_data/WP台风数据/IBTrACS.WP.v04r01_old_202510.nc'
p=Path.cwd()/'snapshot.nc'
shutil.copyfile(raw,p)
print("WP archive",hashlib.sha256(raw.read_bytes()).hexdigest(),flush=True)
def near(t):return float(np.nanmin(np.hypot(t.lat.values-31.23,t.lon.values-121.47)))
for provider in (('usa','cma') if seed2==54 else ('usa',)):
 tr=TCTracks.from_ibtracs_netcdf(provider=provider,basin='WP',estimate_missing=True,correct_pres=True,file_name=str(p))
 radius={t.sid:near(t) for t in tr.data}
 core=[t for t in tr.data if near(t)<3]
 print(provider,len(tr.data),len(core),flush=True)
 if provider=='usa':
  with (W/'winds/native/tracks.pkl').open('rb') as f:ref=pickle.load(f).data
  byid={t.sid:t for t in ref}
  assert set(byid)==set(t.sid for t in core)
  for t in core:
   for key in ('lon','lat','max_sustained_wind','time'):
    np.testing.assert_array_equal(t[key].values,byid[t.sid][key].values)
  more=sorted([t for t in tr.data if 1945<=int(t.sid[:4])<=2023 and 3<=radius[t.sid]<8],key=lambda t:t.sid)
  print('outer',len(more),flush=True)
  extra=TCTracks(more)
  extra.equal_timestep()
  extra.calc_perturbed_trajectories(nb_synth_tracks=10,seed=seed2)
  with (O/'extra.pkl').open('wb') as f:pickle.dump(extra,f)
  print('generated',len(extra.data),flush=True)
  tab=describe_tracks(extra.data,coast,seed2,10,'outer')
  tab['radius']=tab.parent_event_key.map(radius)
  tab.to_csv(O/'outer.csv',index=False)
 else:
  describe_tracks(core,coast,0,0,'cma').to_csv(O/'cma.csv',index=False)
 print(provider,'complete',flush=True)
 del tr
