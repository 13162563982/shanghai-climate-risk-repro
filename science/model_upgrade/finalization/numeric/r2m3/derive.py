"""Author inputs. Run in R05 after the monthly and scenario calculations."""
from pathlib import Path
import numpy as np,pandas as pd,hashlib,json
J=Path(__file__).resolve().parent
R=J.parents[3]; I=R/'model_upgrade/run/indices';P=R/'portable/legacy'
z=I.parent/'indices_diagnostics'
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
dest=J/'drivers';dest.mkdir(exist_ok=True)
paths=[P/'Climate/output/results/shanghai_city_monthly_climate_hazard.csv',I/'history.csv',R/'work/cold-a/historic/s5-rebuilt/cri_base_inputs.csv',R/'work/cold-a/geography/annual_inputs.csv',z/'cri_history_sensitivity.csv',R/'work/cold-a/geography/historical_surface.csv']
a,h,x,g,t,s=map(pd.read_csv,paths)
log=json.loads((I/'receipt.json').read_text('utf8'))
for i in [1,2,3,5]:assert sha(paths[i])=={**log['inputs'],**log['outputs']}[paths[i].name]
b=h[h.branch=='dynamic_ev'].reset_index(drop=True)
assert len(b)==len(a)==372 and a.date.equals(b.date) and a.date.equals(x.iloc[:,0])
out=pd.DataFrame(dict(date=a.date,H0=a.hazard_index,E0=a.e_norm,V0=a.v_norm,D0=1+.5*a.damage_signal))
for u,y in [(a,out[['H0','E0','V0','D0']]),(b,b[list('HEVD')])]:
 r=y.prod(axis=1).rolling(12,min_periods=6).mean()
 np.testing.assert_allclose(100*r/r.iloc[5],u.cri_index,equal_nan=True,atol=1e-8)
assert abs(a.cri_index.iloc[-1]-440.26186728)<1e-6
t=t[t.case=='central'].reset_index(drop=True)
assert a.date.equals(t.date)
for k in ['tc_frequency','tc_peak_wind']:out[k]=t[k]
for k,col in zip(['sea','wind','rain','heat'],['sla_m','wind_mps','precip_mm','tmax_C']):
 y=x[col] if k!='heat' else (x[col]-28).clip(lower=0)
 out[k]=.25*((y-y.quantile(.01))/(y.quantile(.99)-y.quantile(.01))).clip(0,1)
np.testing.assert_allclose(out[['sea','wind','rain','heat']].sum(axis=1),b.H,atol=1e-10)
p=g.query("scenario=='baseline' and year<=2023")
np.testing.assert_allclose(np.repeat(p[['E','V']].values,12,axis=0),b[['E','V']])
s=s.set_index('year').sort_index()
for y in [2021,2022,2023]:
 np.testing.assert_allclose(p[p.year==y].isr,s.loc[2020,'impervious_map']*s.loc[y,'esri_built_class']/s.loc[2020,'esri_built_class'])
out.to_csv(dest/'factors.csv',index=False,float_format='%.16g')
g.loc[g.year==2050,['scenario','E','V']].to_csv(dest/'ratios.csv',index=False,float_format='%.16g')
(J/'author_replay.json').write_text(json.dumps(dict(inputs={str(p.relative_to(R)):sha(p) for p in paths},outputs={p.name:sha(p) for p in dest.glob('*.csv')},monthly_indices='both matched, including six-month minimum',dates=372,protocol=sha(J/'protocol.md')),indent=2,ensure_ascii=False),encoding='utf8')
print((dest/'ratios.csv').read_text())