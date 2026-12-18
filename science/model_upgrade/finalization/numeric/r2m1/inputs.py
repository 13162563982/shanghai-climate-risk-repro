"""Run after two independent building replays. Share only event totals."""
from pathlib import Path
import csv,hashlib,json,zipfile,io,pandas as pd,numpy as np
J=Path(__file__).resolve().parent
R=J.parents[3]
a=J/'aggregate'; dest=J/'transfer';dest.mkdir(exist_ok=True)
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for p in a.glob('*.csv'):assert sha(p)==sha(J/'repeat'/p.name)
b=pd.read_csv(R/'model_upgrade/run/indices/annual_bulletin.csv').set_index('year').surge_observation_cny2019
obs=b.loc[1995:2014].dropna()
s=pd.read_csv(a/'rates.csv')
u=s.query("catalogue=='native' and profile=='A'")
x=(u.rate*u.remaining_floor_value).groupby(u.year).sum().reindex(obs.index,fill_value=0)
alpha=obs.sum()/x.sum(); beta=x.dot(obs)/x.dot(x)
for key,v in [('raw',1),('mean',alpha),('ls',beta)]:
 s[key]=np.minimum(1,s.rate*v)*s.remaining_floor_value
m=s.groupby(['catalogue','event','year','profile'],as_index=False)[['raw','mean','ls']].sum()
assert (m.raw<=m['mean']+.001).all()
m.to_csv(dest/'bounded.csv',index=False,float_format='%.16g')
t=pd.read_csv(a/'trace.csv')
t.drop(columns=['min_depth','max_depth']).to_csv(dest/'events.csv',index=False,float_format='%.16g')
pr=pd.read_csv(a/'private.csv')
p=pr[pr.name.isin(['In-fa','Yagi','Lekima'])]
assert p.internal_index.nunique()==6 and len(p)==18 and (p.rate==.03).all() and (p.use==1).all() and p.depth.between(.1,.49999).all()
checks=pd.read_csv(a/'checks.csv')
evidence=R/'portable/legacy/planner-executor-documentations/manifests/S1-direct-R01/T07/sources'
import fitz
sources=[]
for y,pg,label in [(2018,16,'摩羯'),(2019,11,'利奇马'),(2021,12,'烟花'),(2022,14,'梅花'),(2022,25,'黄浦公园')]:
 path=evidence/f'{y}_mnr.pdf'
 with fitz.open(path) as d:txt=''.join(d[pg-1].get_text().split())
 assert label in txt and '上海' in txt
 sources.append(dict(source=path.relative_to(R).as_posix(),sha256=sha(path),page=pg,keyword=label))
reg=R/'证据/CFDID'
source=reg/'China Flood Disaster Impact Database.csv'
metadata=json.loads((reg/'zenodo_record.json').read_text('utf8'))
assert metadata['metadata']['license']['id']=='cc-by-4.0' and metadata['doi']=='10.5281/zenodo.22918521'
data=pd.read_csv(source)
pairs=data[(data.Province=='Shanghai')&data['Event ID'].isin(['2018-019','2018-031','2018-045','2018-049','2019-017','2021-010','2022-020'])].copy()
assert len(pairs)==7
pairs['name']=pairs['Typhoon information'].str.split().str[-1]
pairs[['Event ID','name','Direct economic losses (million CNY)']].to_csv(dest/'cfdid.csv',index=False,header=['record_id','name','nominal_million_CNY'])
sources.append(dict(source=source.relative_to(R).as_posix(),sha256=sha(source),doi=metadata['doi'],licence='CC BY 4.0',rows=7))
receipt=dict(gains=[alpha,beta],checks=len(checks),max_district_discrepancy_CNY=checks.max_error.max(),tested=54,common_support=6,depth_range=[p.depth.min(),p.depth.max()],two_runs={f.name:sha(f) for f in a.glob('*.csv')},sources=sources,protocol=sha(J/'protocol.md'))
(J/'author_replay.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False),encoding='utf8')
print(receipt['gains'],m.shape)
