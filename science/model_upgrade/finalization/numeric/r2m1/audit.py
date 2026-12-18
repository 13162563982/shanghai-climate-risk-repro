from pathlib import Path
import json,numpy as np,pandas as pd,hashlib
J=Path(__file__).resolve().parent; R=J.parents[3]
rec=json.loads((J/'author_replay.json').read_text('utf8'))
w=pd.read_csv(J/'recomputed/transfer_windows.csv')
z=pd.read_csv(J/'recomputed/transfer_influence.csv')
s=pd.read_csv(J/'recomputed/transfer_scores.csv')
loss=R/'model_upgrade/run/loss'
diff=[]
for name,b in w.groupby('catalogue'):
 e=pd.read_parquet(loss/('event_'+name+'.parquet'))
 e=e[(e.method=='primary')&e.scenario_id.isin(['hist_replay','present_2023_baseline'])]
 if name=='native':x=e[e.profile=='nodef'].groupby('year').apply(lambda q:q.base_surge.sum()+q.interaction.sum())/1e6
 for t in b[b.rule=='raw'].itertuples():
  sub=e[e.parent_year.between(t.start,t.end)]
  eq=sub.groupby(['profile','parent_event_key']).total.mean().groupby(level=0).sum()/1e6/(1+t.end-t.start)
  for k,v in zip(['nodef','coastal_crest_only','full_defence'],[t.A,t.B,t.C]):diff.append(abs(v-eq[k]))
assert max(diff)<1.e-7 and len(diff)==153
obs=pd.read_csv(R/'model_upgrade/run/indices/annual_bulletin.csv').set_index('year').surge_observation_cny2019.dropna()/1e6
x=x.reindex(obs.index,fill_value=0)
for t in z[(z.profile=='A')&z.change.str.isnumeric()].itertuples():
 o=obs.drop(int(t.change));u=x.loc[o.index];v=u.loc[:2014];y=o.loc[:2014]
 fit={'fixed':1.,'mean':y.mean()/v.mean(),'ls':np.linalg.lstsq(v.values[:,None],y.values,rcond=None)[0][0]}[t.method]
 e=u*fit-o
 e={'early':e.loc[:2014],'late':e.loc[2015:],'all':e}[t.period]
 np.testing.assert_allclose([fit,(e.pow(2).mean())**.5,e.mean()],[t.gain,t.rmse,t.bias],rtol=1e-9,atol=1e-7)
late=z[(z.profile=='A')&(z.period=='late')].pivot(index='change',columns='method',values='rmse')
assert (late['fixed']<late[['mean','ls']].min(axis=1)).all()
for p in ['aggregate','repeat']:
 d=pd.read_csv(J/p/'private.csv')
 a=d[d.name.isin(['Lekima','Yagi','In-fa'])]
 assert a.groupby('name').floor_value.sum().std()<.001
 assert abs(a.floor_value.sum()/3*.03-22439.2425)<.001
rec.update(verified_profile_totals=len(diff),max_error_million=max(diff),leave_one_and_coding_checks=len(late),unchanged_primary=True)
(J/'author_replay.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2),encoding='utf8')
print(max(diff),len(late))
