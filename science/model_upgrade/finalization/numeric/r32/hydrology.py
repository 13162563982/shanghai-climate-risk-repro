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
W=R/'model_upgrade/run';U=R/'work/closure-cold-author/upstream';O=J/'hydro'
r=Replay(SimpleNamespace(work=W,upstream=U))
assert (r.use<4).sum()==555111
cfg=replay_constants(r.engine.cfg)
ll,lo,rd,b,rho,g,cd,f,air,L,H=cfg
print(cfg,flush=True)
t=pd.read_csv(R/'results/observations/hamtide_coastal_constituents.csv').set_index(['site','constituent'])
nms=['Luchaogang_coast']*3+['Pudong_offshore']+['Yangtze_estuary_offshore']*5
amp,ph=[np.array([[t.at[(s,c),k] for c in CONSTITUENTS] for s in nms]) for k in ['amplitude_m','phase_native']]
speed=np.asarray(list(CONSTITUENTS.values()))
def astro(hours):
 return np.sum(amp*np.cos(np.deg2rad(hours[:,None,None]*speed-ph)),axis=-1)
def regional(t):
 d=np.sqrt((t.lat.values-ll)**2+(t.lon.values-lo)**2).astype(float)*111
 wu=r.cf._track_unit(t.attrs['max_sustained_wind_unit']);ru=r.cf._track_unit(t.attrs.get('radius_max_wind_unit'))
 w=np.array([r.cf.wind_to_ms(float(i),wu) for i in t.max_sustained_wind.values])
 rr=np.array([r.cf.radius_to_km(float(i),ru) if np.isfinite(i) and i>0 else rd for i in t.radius_max_wind.values])
 x=(rr/np.maximum(rr,d))**b;v=w*np.sqrt(x*np.exp(1-x))
 p=t['environmental_pressure' if 'environmental_pressure' in t else 'penv'].values.astype(float)-t.central_pressure.values.astype(float)
 met=p*100/(rho*g)+(air/rho)*np.minimum((.75+.067*v)*1e-3,cd)*v**2*np.minimum(L,f*rr*1000)/(g*H)
 return d,np.where(w>0,met,np.nan)
sites={'黄浦公园':('Huangpu Park',31.244,121.491,-1.,0.),'芦潮港':('Luchaogang',30.86,121.83,-.35,.94),'金山嘴':('Jinshanzui',30.72,121.37,.30,.95),'高桥':('Gaoqiao',31.35,121.57,-.72,-.69),'吴淞':('Wusong',31.39,121.50,-.72,-.69)}
reg=pd.read_csv(W.parent/'water/official_station_peak_register.csv').query("obs_kind=='detided_event_peak'")
def gauge(t,ts,k,d,met,sla):
 out=[]
 for z in reg.loc[reg.event_key==str(t.sid)].itertuples():
  s,y,x,e,n=sites[z.station]
  a=_stage_arrays(t,_sites([dict(name=s,lat=y,lon=x,shore_normal_east=e,shore_normal_north=n)]),1.,55.,550000.)
  obs=pd.NaT if z.year==2019 else pd.Timestamp(z.obs_time_or_window[:16])-pd.Timedelta(hours=8)
  for name,h in [('closest',np.where(np.arange(len(ts))==k,met,np.nan)),('track',met),('near',np.where(d<=300,met,np.nan)),('scalar',a['scalar_stage_m'][:,0]),('signed',a['meteorological_m'][:,0])]:
   j=np.nanargmax(h)
   out.append([z.year,s,z.obs_value_m,name,h[j],sla,(ts[j]-obs).total_seconds()/3600,d[j],str(ts[j]),str(obs)])
 return out
def save(rows,head,name):
 pd.DataFrame(rows,columns=head.split()).to_csv(O/name,index=False,lineterminator='\n',float_format='%.15g')
dates={};st=[];controls=[];checks=[];ds=[DISTRICT_NAMES[q] for q in r.dataset.districts]
for cat in ('native','hourly','n10_s54'):
 tr,v,ix=cache_input(r.winds,cat)
 snap=r.cf.compute_surge_for_tracks(tr,*cfg,label=cat)
 tab=pd.read_parquet(W/'loss'/('event_'+cat+'.parquet'))
 tab=tab[tab.scenario_id.eq('hist_replay' if cat=='native' else 'present_2023_baseline')].set_index(['event_key','profile','method']).sort_index()
 with (O/(cat+'.csv.gz')).open('wb') as fh,gzip.GzipFile(filename='',mode='wb',fileobj=fh,mtime=0,compresslevel=4) as gz:
  def wr(row):gz.write((','.join(map(str,row))+'\n').encode())
  wr(['event','view','profile','wet','maxstage','wind','surge',*ds])
  for i,t in enumerate(tr.data):
   sid=str(t.sid);parent=sid.split('_gen')[0];ts=pd.DatetimeIndex(t.time.values);mid=ts[len(ts)//2]
   d,h=regional(t);k=np.nanargmin(d);sla=r.sla.get((ts[k].year,ts[k].month),0.)
   assert (not np.isfinite(h[k]) and bool(snap.skip_reason.iloc[i])) or np.isclose(h[k],snap.S_e_m.iloc[i],atol=1e-8),(sid,h[k],snap.S_e_m.iloc[i])
   skipped=bool(snap.skip_reason.iloc[i])
   closest=snap.S_e_m.iloc[i]
   sc=_stage_arrays(t,_sites(r.sites),1.,55.,550000.)['scalar_stage_m']
   if cat=='native':
    st.extend(gauge(t,ts,k,d,h,sla))
    start=(pd.Timestamp(2010,mid.month,1)-pd.Timestamp(2000,1,1)).total_seconds()/3600
    delta=(ts[np.nanargmax(sc[:,2])]-mid).total_seconds()/3600
    a=astro(start+np.arange(672)+delta)[:,2]
    dates[parent]={}
    for j in range(9):
     rng=np.random.default_rng(zlib.crc32(parent.encode('ascii'),20261216+j))
     dates[parent]['p'+str(j)]=start+(int(rng.integers(1,29))-1)*24+int(rng.integers(0,24))
    for label,j in [('low',a.argmin()),('mid',abs(a).argmin()),('high',a.argmax())]:
     dates[parent][label]=start+j
     controls.append([parent,label,a[j],start+j])
   near=np.nanargmax(np.where(d<=300,h,np.nan)) if np.any((d<=300)&np.isfinite(h)) else k
   j=np.nanargmax(h)
   checks.append([cat,sid,d[k],d[j],(ts[j]-ts[k]).total_seconds()/3600,closest,h[j],h[near] if np.isfinite(h[near]) else closest,sla,skipped])
   views={'closest':np.full(9,closest),'track':np.full(9,h[j]),'near':np.full(9,h[near] if np.isfinite(h[near]) else closest),'scalar':np.nanmax(sc,axis=0)}
   dt=(ts-mid).total_seconds().to_numpy()/3600
   for label,base in dates[parent].items():views[label]=np.nanmax(sc+astro(base+dt),axis=0)
   wind=v[i,ix];prior=None
   for label,lev in views.items():
    stage=lev+sla
    assert np.isfinite(stage).all()
    for prof in 'AC':
     if prof=='C' and stage.max()<=2.86:
      wet=0;woo=prior;surge=0.;tot=prior
     else:
      dep=r.depths(stage,stage.max(),'connected',prof)
      wet=int(np.count_nonzero(dep[r.use<4]))
      val=r.assets.evaluate(wind,dep,family='tu',threshold=25.7,delta_isr=None,kappa=ZERO_KAPPA)[:,:,1:].sum(axis=1)
      woo=val[:,0];prior=woo;surge=val[:,1:3].sum();tot=val[:,3]
     if label in ('closest','p0'):
      orig=tab.loc[(sid,PROFILES[prof],'primary' if label=='closest' else 'paired_offshore_tide')]
      assert wet==orig.wet_buildings and abs(orig.TWL_m-stage.max())<1e-8 and abs(orig.total-tot.sum())<.01,(sid,label,prof,wet,orig.wet_buildings,orig.TWL_m,stage.max(),orig.total,tot.sum())
     assert abs(tot.sum()-woo.sum()-surge)<.01
     wr([sid,label,prof,wet,stage.max(),woo.sum(),surge,*tot])
   if i%50==0:print(cat,i,flush=True)
 if cat=='native':
  save(st,'year station observed model met sla time_error_h centre_distance_km model_utc observed_utc','station.csv')
  save(controls,'parent phase tide_m sampled_hour','anchors.csv')
 save(checks,'catalogue event closest_km peak_km lag_h closest track near sla skipped','levels.csv')
 print(cat,'done',flush=True)



