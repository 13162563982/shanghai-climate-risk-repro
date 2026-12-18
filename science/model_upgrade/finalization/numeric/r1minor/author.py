"""Reconstruct window diagnostics and age checks inside a complete R05 author workspace."""
import os,sys
from pathlib import Path
J=Path(__file__).resolve().parent
os.chdir(J.parents[3])
out=J/('replicate' if '--repeat' in sys.argv else 'aggregate')
out.mkdir(exist_ok=True)
import pandas as pd,numpy as np


import ast,openpyxl,scipy.linalg,scipy.stats,json
p=Path('portable/legacy/planner-executor-documentations/manifests/S5-direct-R01/hsi/housing_model.py')
f=ast.parse(p.read_text('utf-8-sig'))
price=next(Path('portable/legacy/data/Exposure_data').rglob('上海全市二手房价.xlsx'))
local=dict(np=np,pd=pd,solve_banded=scipy.linalg.solve_banded,solveh_banded=scipy.linalg.solveh_banded,load_workbook=openpyxl.load_workbook,PRICE=price)
sel=[a for a in f.body if getattr(a,'name','') in ('read_prices','hp','features')]
exec(compile(ast.Module(body=sel,type_ignores=[]),str(p),'exec'),local)
features=local['features'](local['read_prices']().loc[:'2023-12'])
g0,v0=features.loc[features.vol.notna(),['gap','vol']].mean()
cmd=pd.read_csv('model_upgrade/run/indices/historical_housing.csv',parse_dates=['date']).set_index('date').CRI
src=pd.read_parquet('model_upgrade/run/loss/event_n10_s54.parquet')
q=src.query("method=='primary' and scenario_id=='present_2023_baseline' and profile=='full_defence' and parent_year<=2023")
assert len(q)==1122 and q.parent_event_key.nunique()==102 and q.frequency.nunique()==1
clock=q.year*12+q.month
rat=q.residential_loss/q.residential_exposure
t=pd.date_range('2010-01-01','2023-12-01',freq='MS')
hist=pd.read_csv('model_upgrade/run/indices_diagnostics/tail_window_histories.csv')
calcs={}
for n in [60]:
 raw={}
 for name in ['trailing','centered_diagnostic']:
  rs=[]; counts=[]
  for at in t:
   i=at.year*12+at.month
   lo,hi=(i-n+1,i) if name=='trailing' else (i+1-n//2,i+n//2)
   x=np.sort(rat[clock.between(lo,hi)])[::-1]
   w=len(x)*.05; j=int(w)
   if not len(x) or hi>2023*12+12:rs.append(np.nan);counts.append(0)
   else:rs.append((x[:j].sum()+(w-j)*x[j])/w);counts.append(len(x))
  raw[name]=pd.Series(rs,index=t)
  ex=hist.query('excluded.isna() and window==@n and construction==@name',engine='python')
  np.testing.assert_allclose(ex['tail'],rs,rtol=2e-10,atol=1e-16,equal_nan=True)
 if n==60:scale=raw['trailing'].rolling(12,min_periods=6).mean().reindex(features.loc[features.vol.notna()].index).mean()
 sm={k:v.rolling(12,min_periods=6).mean() for k,v in raw.items()}
 calcs[n]={}
 for k,v in sm.items():
  value=(features.gap/g0+features.vol/v0+v/scale)/3
  value=value.rolling(12,min_periods=6).mean().where(value.notna())
  z=pd.concat([value,cmd],axis=1).dropna()
  assoc=lambda f:(len(f),len(np.log(f).diff().dropna()),*[scipy.stats.spearmanr(*a.to_numpy().T).statistic for a in [f,np.log(f).diff().dropna()]])
  calcs[n][k]=z

  print(n,k,assoc(z.loc[:'2021-06']),assoc(z.loc[:'2021-12']))
s=pd.concat([calcs[60]['trailing'].iloc[:,0].rename('trailing'),calcs[60]['centered_diagnostic'].iloc[:,0].rename('centred'),cmd.rename('climate')],axis=1).dropna()
assert len(s)==121 and s.index[0]==pd.Timestamp('2011-12-01') and s.index[-1]==pd.Timestamp('2021-12-01')
for k,v in sm.items():
    score=.4*features.gap/g0+.3*features.vol/v0+.3*v/scale
    s[('centred' if k.startswith('center') else k)+'_alt']=score.rolling(12,min_periods=6).mean().where(score.notna()).reindex(s.index)
assert not s.isna().any().any()
ranks=s.rank().add_suffix('_level').join(np.log(s).diff().rank().add_suffix('_change'))
ranks.to_csv(out/'ranks.csv',index_label='month',float_format='%.2f',lineterminator='\n')
ref=pd.read_csv('model_upgrade/run/indices_diagnostics/tail_history_associations.csv')
for label,z in calcs[60].items():
 exp=ref.query("tail_control=='60m' and tail_window_type==@label and date_scope=='matched_centered_window'").iloc[0]
 np.testing.assert_allclose(assoc(z.loc[:'2021-12'])[2:],[exp.rank_levels,exp.rank_adjacent_changes],atol=1e-10,rtol=0)
# Validate class masks against the selected CMAB proxy and the original community classifications.
x=pd.read_parquet('work/closure-cold-author/upstream/results/cold/assets/assets.parquet',columns="district use floors Height p_old_primary p_old_mix p_old_legacy old_cmab old_community cmab_age_label age_year age_source_primary building_category floor_bin value_rebuild_2019".split())
eligible=x.use.eq('Residence')&x.Height.notna()&x.floors.between(1,30)
low=x.floors.le(6)
y=pd.to_numeric(x.cmab_age_label,errors='coerce')
assert len(x)==585033 and eligible.sum()==403131
assert (x.loc[eligible,'p_old_primary']==y.loc[eligible].le(2001)).all()
assert x.loc[eligible&y.isna(),'cmab_age_label'].eq('AF2018').all()
assert x.loc[eligible&x.age_year.isna(),'building_category'].isin(['A_old','B_old']).all()
counts=[]
for name,years in [('CMAB',y),('community',x.age_year)]:
 for a,b,start,end,code in [(1,6,1990,2001,'A_old'),(7,30,2001,2001,'B_old'),(1,6,2002,2002,'A_new'),(7,30,2002,2002,'B_new')]:
  m=eligible&years.between(start,end)&x.floors.between(a,b)
  good=x.p_old_primary.eq(float(code.endswith('old'))) if name=='CMAB' else x.building_category.eq(code)
  assert good[m].all()
  counts.append([name,a,b,start,end,code,int(m.sum()),int((m&good).sum())])
pd.DataFrame(counts,columns='source low high first last class n agree'.split()).to_csv(out/'counts.csv',index=False,lineterminator='\n')
print(counts)
