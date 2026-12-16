"""One-factor frequency, severity and hazard-drift stress tests for the R05 joint index."""
from pathlib import Path
from types import SimpleNamespace
import hashlib, json, os, sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
sys.path.insert(0,str(ROOT/'programs'))
import upgrade_index_model as u
import numpy as np, pandas as pd
FROM=ROOT/'work/closure-cold-author'
IX=ROOT/'model_upgrade/run/indices'
monthly=FROM/'historic/s5-rebuilt/cri_base_inputs.csv'
annual=FROM/'geography/annual_inputs.csv'
events=IX/'upgraded_events.parquet'
endpoint=IX/'endpoints.csv'
def sha(p):
    with p.open('rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
class Stress:
    def __init__(self,catalog,rate,log_shift):
        self.catalog=catalog
        self.rate=rate
        self.log_shift=log_shift
    def sample(self,scenario,months,rate,shift):
        assert rate==1. and shift==0.
        return self.catalog.sample(scenario,months,self.rate,self.log_shift)

def main():
    args=SimpleNamespace(legacy=ROOT/'portable/legacy',monthly=monthly)
    u.configure(args)
    u.p.change_seed(42)
    geo=pd.read_csv(annual)
    base=pd.read_csv(monthly,index_col=0,parse_dates=[0],float_precision='round_trip')
    data=pd.read_parquet(events)
    future_geo=geo.loc[(geo.scenario=='baseline') & (geo.year<=2023)].set_index('year')
    new=base.copy()
    for key,field in [('E','population'),('V','isr')]:
        new[key]=future_geo.loc[new.index.year,field].to_numpy()/future_geo.loc[1993,field]
    old=u.p.history(base,data,{})
    hist=u.p.history(new,data,{})
    projected=data.query("profile=='full_defence' and catalog=='synth'").rename(columns={'total':'total_cny'}).assign(configuration='C')
    cat=u.k.Catalog(projected,'asof','C')
    past, future, _ = u.climate_tail(data)
    h,prices,_=u.k.housing({},past,future)
    target=hist.cri_index.corr(h['pure'],method='spearman')
    locked=pd.read_csv(endpoint).query("seed==42 and n_paths==500 and variant=='pure' and branch=='dynamic_ev'").set_index('scenario')
    rows=[]; paths=[]
    for scenario,drift,rate,shift,old_drift in [('baseline',1.,1.,0.,1.),('ssp245',1.25,1.05,.068,1.5),('ssp585',2.,1.08,.095,2.)]:
        controls=[('primary',1.,0.,drift)]
        if scenario!='baseline':controls.extend([('arrival_only',rate,0.,drift),('severity_only',1.,shift,drift),
            ('old_drift_only',1.,0.,old_drift),('unit_drift_only',1.,0.,1.)])
        for name,rate_delta,shift_delta,d in controls:
            wrapped=Stress(cat,rate_delta,shift_delta)
            _,c=next(u.r04.scenario_paths(hist,old,geo.loc[geo.scenario==scenario],wrapped,scenario,d,branches=('dynamic_ev',)))
            price=prices['pure',scenario]
            tag=dict(scenario=scenario,test=name,seed=42,n_paths=500,rate_factor=rate_delta,loss_log_shift=shift_delta,drift_factor=d)
            row,_=u.r04.records(c,price,hist.cri_index.iloc[-1],h['pure'].iloc[-1],target,tag,False)
            if name=='primary':
                for col in ('CRI','HSI','CCHI'):
                    for suffix in ('p10','p50','p90'):
                        key=col+'_'+suffix
                        np.testing.assert_allclose(row[key],locked.at[scenario,key],rtol=1e-12,atol=1e-8,err_msg=scenario+'/'+key)
            for col in ('CRI','HSI','CCHI'):
                key=col+'_p50'
                row[col+'_change_points']=row[key]-locked.at[scenario,key]
                row[col+'_change_pct']=100*(row[key]/locked.at[scenario,key]-1.)
                row[col+'_same_year_pct']=100*(row[key]/locked.at['baseline',key]-1.)
            rows.append(row)
            C=c[:500];H=price[:500]
            perm=u.k.map_paths(C.mean(axis=1),H.mean(axis=1),target)[0]
            paths.append(pd.DataFrame(dict(**tag,path=np.arange(1,501),CRI=C[:,-1],HSI=H[perm,-1],CRI_mean=C.mean(axis=1),HSI_mean=H[perm].mean(axis=1))))
    out=pd.DataFrame(rows)
    out.to_csv(HERE/'rate_sensitivity.csv',index=False,float_format='%.15g')
    pd.concat(paths).to_csv(HERE/'rate_paths.csv.gz',index=False,float_format='%.15g',compression={'method':'gzip','mtime':0})
    print(out[['scenario','test','rate_factor','loss_log_shift','drift_factor','CRI_p50','CRI_change_points','CRI_change_pct','HSI_p50','CCHI_p50','CCHI_change_points','CCHI_same_year_pct']].to_string(index=False))
    inputs=[Path(__file__),monthly,annual,events,endpoint,Path(u.k.__file__),Path(u.p.__file__),Path(u.r04.__file__),Path(u.__file__),u.io.PRICE]
    receipt=dict(primary_quantiles_checked=27,seed=42,n_paths=500,scope='One-factor conditional projection controls. Existing storm-level physical amounts are unchanged.',
        inputs={f.relative_to(ROOT).as_posix():sha(f) for f in inputs},outputs={f.name:sha(f) for f in (HERE/'rate_sensitivity.csv',HERE/'rate_paths.csv.gz')})
    (HERE/'receipt.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
if __name__=='__main__':main()
