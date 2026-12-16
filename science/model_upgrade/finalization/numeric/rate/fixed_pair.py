"""Generate paired final-month projection checks without reassigning the housing trajectory."""
import pandas as pd,numpy as np
from pathlib import Path
import hashlib,json
HERE=Path(__file__).resolve().parent
OUT=HERE/'public_rate'
OUT.mkdir(exist_ok=True)
paired=HERE/'paired'
q=pd.read_csv(paired/'rate_paths.csv.gz',float_precision='round_trip')
orig=pd.read_csv(paired/'rate_sensitivity.csv',float_precision='round_trip')
h=q.loc[q.test=='primary',['scenario','path','HSI','HSI_mean']].rename(columns={'HSI':'HSI_frozen','HSI_mean':'HSI_mean_frozen'})
f=q.merge(h,on=['scenario','path'],validate='many_to_one')
f=f.rename(columns={'HSI':'HSI_rematched','HSI_frozen':'HSI'})
f['CCHI']=np.sqrt(f.CRI*f.HSI)
f['CCHI_rematched']=np.sqrt(f.CRI*f.HSI_rematched)
rows=[]
for (scenario,test),g in f.groupby(['scenario','test'],sort=False):
    row=orig.loc[(orig.scenario==scenario)&(orig.test==test)].iloc[0].to_dict()
    row['rho_reordered']=row['achieved_rho']
    row['achieved_rho']=g.CRI_mean.corr(g.HSI_mean_frozen,method='spearman')
    row['CCHI_rematched_p50']=row['CCHI_p50']
    for v in ('CRI','HSI','CCHI'):
        for s,x in zip(('p10','p50','p90'),np.quantile(g[v],[.10,.50,.90])):row[v+'_'+s]=x
        base=orig.loc[(orig.scenario==scenario)&(orig.test=='primary'),v+'_p50'].iloc[0]
        ref=orig.loc[(orig.scenario=='baseline')&(orig.test=='primary'),v+'_p50'].iloc[0]
        row[v+'_change_points']=row[v+'_p50']-base
        row[v+'_change_pct']=100*(row[v+'_p50']/base-1)
        row[v+'_same_year_pct']=100*(row[v+'_p50']/ref-1)
    rows.append(row)
res=pd.DataFrame(rows)
res.to_csv(HERE/'fixed_pair_sensitivity.csv',index=False,float_format='%.15g')
cols=['scenario','test','seed','n_paths','rate_factor','loss_log_shift','drift_factor','path','CRI','HSI','HSI_rematched']
dest=OUT/'rate_paths.csv.gz'
f[cols].to_csv(dest,index=False,float_format='%.17g',compression={'method':'gzip','mtime':0})
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
(OUT/'checksums.json').write_text(json.dumps({dest.name:sha(dest)},indent=2)+'\n',encoding='utf8')
print(res[['scenario','test','CRI_p50','HSI_p50','CCHI_p50','CCHI_change_points','CCHI_same_year_pct','achieved_rho','CCHI_rematched_p50']].to_string(index=False))
(HERE/'paired_receipt.json').write_text(json.dumps({p.relative_to(HERE).as_posix():sha(p) for p in (Path(__file__),paired/'rate_paths.csv.gz',paired/'rate_sensitivity.csv',HERE/'fixed_pair_sensitivity.csv',dest)},indent=2)+'\n',encoding='utf8')
