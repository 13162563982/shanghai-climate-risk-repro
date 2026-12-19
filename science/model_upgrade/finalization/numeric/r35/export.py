from pathlib import Path
import numpy as np,pandas as pd,shutil,json,hashlib
J=Path(__file__).absolute().parent;R=J.parents[3];D=J/'portfolio';D.mkdir(exist_ok=True)
A=R/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/assets'
d=pd.read_csv(J/'basis.csv');reg=pd.read_csv(J/'region.csv')
names=dict(zip(reg.district,d.district[:16],strict=True))
assert names['浦东新区']=='Pudong' and names['静安区']=="Jing'an"
q=pd.read_csv(A/'legacy_price_tier_coverage.csv')
q['tier']=np.where(q.use=='Residence',np.where(q.price_source_level==1,'community','district'),'fixed')
t=q.groupby(['district','tier'])[['buildings','gross_area_m2','market_if_res_legacy_CNY']].sum().reset_index()
t.columns=['district','tier','n','area','value'];t['basis']='V18'
m=pd.read_csv(A/'market2019_annualized_level_shares.csv').iloc[:,:5]
m.columns=['district','tier','n','area','value'];m['basis']='2019'
a=pd.concat([t,m]);a.district=a.district.map(names)
assert not a.district.isna().any()
a.to_csv(D/'tiers.csv',index=False)
reg.district=reg.district.map(names)
reg.to_csv(D/'region.csv',index=False)
v=pd.read_csv(J/'overlay.csv');v.key=v.key.replace(names);v.to_csv(D/'overlay.csv',index=False)
for n in ['basis.csv','loss.csv.gz']:
 df=pd.read_csv(J/n)
 if not (J/('first_'+n)).exists():
  shutil.copy2(J/n,D/n);continue
 prev=pd.read_csv(J/('first_'+n))
 pd.testing.assert_frame_equal(df[~df.design.isin(['tags3','tags7'])].reset_index(drop=True),prev,check_exact=True)
 shutil.copy2(J/n,D/n)
print(len(df),len(d))

