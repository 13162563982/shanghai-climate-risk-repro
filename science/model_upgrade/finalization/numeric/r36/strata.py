from pathlib import Path
import pandas as pd
J=Path(__file__).absolute().parent
s=pd.read_csv(J/'materials.csv').query('era>=1980')
l=pd.read_csv(J/'material_use.csv').groupby('structure')[['size','sum']].sum()
rows=[]
for name,r in l.iterrows():
 v=s.loc[s.material==name].groupby('cat')[['wind','water']].sum()
 rows.append(['all','all',name,int(r['size']),r['sum'],*(v.loc['native']/44),*(v.loc['n10_s54']/484)])
for field in ('use','era','district'):
 df=pd.read_csv(J/f'material_{field}.csv')
 for g,x in df.groupby(field):
  for key,part in x.groupby(x.structure=='Reinforced concrete'):
   rows.append([field,g,'Reinforced concrete' if key else 'Other labels',part['size'].sum(),part['sum'].sum(),None,None,None,None])
pd.DataFrame(rows,columns=['category','key','material','count','capital','native_w','native_h','perturbed_w','perturbed_h']).to_csv(J/'damage/strata.csv',index=False)
