"""Historical index, time-window Shapley decomposition, independently recorded impacts."""
from itertools import permutations

import numpy as np
import pandas as pd
from scipy import stats

from inputs import DEST, ROOT, S3, DATES, csv, bind


def ewma(x,a,last=0.):
    result=np.empty_like(x,dtype='float64')
    for t in range(x.shape[-1]):
        last=a*last+(1-a)*x[...,t]
        result[...,t]=last
    return result


def history(base,options):
    w=options.get('w',[.25]*4)
    cols=[f+'_norm' for f in ['sla_m','wind_mps','precip_mm','tmax_C']]
    H=np.sum(base[cols].to_numpy()*np.asarray(w),axis=1)
    E=base[options.get('E','E')].to_numpy()
    V=base.V.to_numpy()
    y=base['loss_'+options.get('profile','C')].to_numpy()
    avg=y.mean()
    raw=ewma(np.log1p(y/avg),options.get('alpha',.85)) if avg>0 else np.zeros_like(y)
    mx=raw.max()
    S=raw/mx if mx else np.zeros_like(raw)
    D=1+options.get('kappa',.5)*(np.clip(S,0,1) if options.get('cap',True) else S)
    h=pd.DataFrame(dict(H=H,E=E,V=V,D=D,loss=y,S=S,ewma_raw=raw),index=base.index)
    h['cri_raw']=H*E*V*D
    h['rolling']=h.cri_raw.rolling(12,min_periods=6).mean()
    pos=11 if options.get('dec_base',False) else 5
    h['cri_index']=100*h['rolling']/h['rolling'].iloc[pos]
    h['reference_monthly_loss']=avg
    h['reference_ewma_max']=mx
    return h


def decomposition(h):
    a=h[['H','E','V','D']].to_numpy()
    perms=list(permutations(range(4)))
    rows=[]
    for anchor,method in [(5,'june_all_pairs'),(11,'dec_calendar_matched')]:
        start=a[:anchor+1]
        scale=np.prod(start,axis=1).mean()
        for i in range(anchor,len(a)):
            end=a[max(i-11,0):i+1]
            if anchor==11:
                date=DATES[max(i-11,0):i+1]
                before=start[date.month-1]
                after=end
            else:
                before=np.repeat(start,len(end),axis=0)
                after=np.tile(end,(len(start),1))
            values={}
            for bits in range(16):
                pick=np.array([(bits>>j)&1 for j in range(4)]).astype(bool)
                values[bits]=100*np.prod(np.where(pick,after,before),axis=1).mean()/scale
            phi=np.zeros(4)
            for seq in perms:
                old=0
                for k in seq:
                    new=old|(1<<k); phi[k]+=values[new]-values[old]; old=new
            phi/=24
            change=values[15]-values[0]
            assert abs(phi.sum()-change)<1e-8
            np.testing.assert_allclose(values[15],100*h['rolling'].iloc[i]/scale,rtol=1e-12)
            rows.append(dict(date=DATES[i].strftime('%Y-%m-%d'),method=method,base=100,
                             index=values[15],net_change=change,**dict(zip('HEVD',phi)),
                             closure_points=phi.sum()-change))
    df=pd.DataFrame(rows);df.to_csv(DEST/'growth_decomposition.csv',index=False)
    return df


def external(h,clean):
    src=S3/'annual/bulletin_years.csv'
    b=csv(src);bind(src,'official_surge_observations','1995/2023','2019 CNY','Shanghai multisector')
    obs=b.set_index('year')
    stats_in=pd.DataFrame(dict(CRI_mean=h.cri_index.groupby(h.index.year).mean(),
            CRI_max=h.cri_index.groupby(h.index.year).max(),CRI_no_feedback_mean=clean.cri_index.groupby(h.index.year).mean(),
            CRI_no_feedback_max=clean.cri_index.groupby(h.index.year).max(),
            H_mean=h.H.groupby(h.index.year).mean(),H_max=h.H.groupby(h.index.year).max()))
    metrics=list(stats_in)
    pts=stats_in.join(obs[['surge_observation_cny2019','official_surge_diagnostic_eligible','official_status','d21_status']])
    pts=pts.loc[1995:2023]
    pts.index.name='year'
    pts.to_csv(DEST/'external_annual_pairs.csv')
    valid=pts[pts.official_surge_diagnostic_eligible.eq(True)]
    assert len(valid)==18 and valid.surge_observation_cny2019.notna().all()
    result=[]
    for col in metrics:
        x=valid[col];y=valid.surge_observation_cny2019
        identified=x.nunique()>1 and y.nunique()>1
        rho=stats.spearmanr(x,y).statistic if identified else np.nan
        result.append(dict(comparator='eligible annual multisector marine impact',index_stat=col,
                           n=len(x),spearman=rho,reason='' if identified else 'no variation',
                           interpret='association across available years; geographical and asset scopes differ'))
    pd.DataFrame(result).to_csv(DEST/'external_diagnostics.csv',index=False)
    path=S3/'calibration/all_keyed_observations.csv'; bind(path,'independent_impacts','S3','varies','scope coded by source')
    d=csv(path);d=d[d.profile.eq('full_defence')].copy()
    pre=S3/'annual/named_event_checks.csv'; bind(pre,'named_events','S3','2019 CNY','4 prespecified SIDs')
    named=csv(pre).query("profile=='full_defence'").copy()
    rows=[]
    for r in d.itertuples(index=False):
        if pd.isna(r.year) or pd.isna(r.month) or not 1993<=r.year<=2023:
            dt=pd.NaT
        else: dt=pd.Timestamp(int(r.year),int(r.month),1)
        val=h.loc[dt,'cri_index'] if dt in h.index else np.nan
        peers=h.loc[h.index.month==dt.month,'cri_index'].dropna() if pd.notna(dt) else []
        pct=stats.percentileofscore(peers,val,kind='mean') if len(peers) and np.isfinite(val) else np.nan
        rows.append(dict(sid=r.event_key,event=r.storm,year=r.year,month=r.month,prespecified=r.event_key in named.event_key.values,
                         metric=r.metric,value=r.value,unit=r.unit,scope=r.asset_scope,place=r.region,
                         time_window=r.time_window,peril=r.hazard_scope,observation_use=r.use,source_id=r.source_id,
                         locator=r.source_locator,source_path=r.source_path,source_sha256=r.source_sha256,
                         reporting_independence=r.independence,source_type=r.source_class,
                         cri_event_month=val,percentile_same_calendar_month=pct,reference_months=len(peers),
                         included_as_separate_numeric_replicate=False))
    output=pd.DataFrame(rows); assert set(named.event_key).issubset(output.sid)
    output.to_csv(DEST/'external_event_evidence.csv',index=False)
    return pts


def variants():
    options={'primary':{},'A':{'profile':'A'},'B':{'profile':'B'},'C05_adjusted':{'profile':'C05'},
             'wind_sea':{'w':[.35,.35,.20,.10]},'no_heat':{'w':[1/3]*3+[0]},
             'yearbook':{'E':'E_yearbook'},'legacy_floor':{'E':'E_floor'},'no_cap':{'cap':False},
             'december_base':{'dec_base':True},'end_2020':{'cut2020':True}}
    for k in [0,.25,.75,1.]: options['kappa_'+str(k)]={'kappa':k}
    for k in [.70,.80,.90,.95]: options['alpha_'+str(k)]={'alpha':k}
    return options

