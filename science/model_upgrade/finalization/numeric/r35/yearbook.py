from pathlib import Path
import pandas as pd,numpy as np
from io import StringIO
J=Path(__file__).absolute().parent;D=J/'portfolio'
def table(k):return pd.read_html(StringIO((J/'sources'/('C100'+k+'.htm')).read_text('utf8')))[0]
q=table('6E').iloc[:17,[0,11,12,8]].replace(r'\s','',regex=True).astype(float)*10000
q.columns=['only0','only1','only2','only3']
q.index=table('6D')[0]
assert list(q.iloc[0]/10000)==[75641,10922,9493,31295]
assert ((q.iloc[1:].sum()-q.iloc[0]).abs()<=40000).all()
A=J.parents[3]/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/assets'
d=pd.read_csv(J/'byuse.csv')
names=dict(zip(pd.read_csv(J/'region.csv').district,d.district[:16],strict=True))
q=q.iloc[1:].rename(index=names)
assert set(q.index)==set(d.district)
a=pd.read_parquet(A/'assets.parquet')
high=a[a.floors>=8].groupby('district').floor_area_m2.agg(['size','sum']).rename(index=names)
print(high.sum())
for k in q.columns:
 m=d.design==k;d.loc[m,'reported']=d.loc[m,'district'].map(q[k])
d=d.loc[d.design.str.startswith('only')].copy()
d['ratio']=d.reported/d.area
print(d.loc[d.ratio.idxmax()]);print(d.groupby('design')[['area','reported']].sum())
d.to_csv(D/'strata.csv',index=False)
s=pd.read_csv(J/'splits.csv.gz');s=s[s.design.str.startswith('only')]
s.to_csv(D/'strata.csv.gz',index=False,compression={'method':'gzip','mtime':0})

