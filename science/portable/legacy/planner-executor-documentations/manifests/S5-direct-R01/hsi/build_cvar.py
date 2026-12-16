"""Conditional event expected shortfall on S4 losses; source dates are season labels."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'audit'))
from common import ROOT, S, MF, OUT
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

SCEN={'baseline':'present_2023_baseline','ssp245':'ssp245_ar6_primary','ssp585':'ssp585_ar6_primary'}
ID=['catalog','scenario_id','configuration','event_key','parent_event_key','year','month']
A=0.05
def panels():
    source=MF/'S4-direct-R01/loss'
    table=pq.read_table(source/'event_district_use.parquet',columns=ID+['use','exposure_cny','wind_cny','total_cny','frequency'],
        filters=[('use','=','Residence'),('SLA_policy','=','outside_zero'),('scenario_id','in',['hist_replay',*SCEN.values()])]).to_pandas()
    house=table.groupby(ID,as_index=False).agg(exposure_cny=('exposure_cny','sum'),wind_cny=('wind_cny','sum'),total_cny=('total_cny','sum'),frequency=('frequency','first'))
    city=pd.read_csv(source/'event_loss_components.csv',float_precision='round_trip').query('SLA_policy=="outside_zero" and scenario_id in @keep',local_dict={'keep':['hist_replay',*SCEN.values()]})
    exp=pd.read_csv(source/'eal_summary.csv').query('SLA_policy=="outside_zero"')
    city=city.merge(exp[['catalog','scenario_id','configuration','exposure_cny']],on=['catalog','scenario_id','configuration'],validate='many_to_one')[house.columns]
    result=pd.concat([house.assign(asset='Residence'),city.assign(asset='all')],ignore_index=True)
    assert not result.duplicated(ID+['asset']).any() and result.exposure_cny.gt(0).all()
    result['period']=result.year*12+result.month
    for c in ['total','wind']:result[c]=result[c+'_cny']/result.exposure_cny
    return result
def tail(x,weights,families):
    if len(x)==0: return (np.nan,0,0,0,np.nan,'',0.)
    order=np.argsort(-x,kind='stable')
    x=x[order];w=weights[order]/np.sum(weights);f=families[order]
    prev=np.r_[0,np.cumsum(w[:-1])]
    included=np.minimum(w,np.maximum(0,A-prev))
    # When losses tie at the quantile (including all zero), split boundary mass pro rata.
    value=x[np.searchsorted(np.cumsum(w),A)]
    tied=x==value
    included[tied]=w[tied]*max(0.,A-w[x>value].sum())/w[tied].sum()
    positive=included>1e-14
    assert abs(included.sum()-A)<1e-10
    mass={}
    for family,c in zip(f[positive],(included*x)[positive]):mass[family]=mass.get(family,0.)+c
    s=sum(mass.values())
    return (np.dot(x,included)/A,int(np.unique(f).size),sum(positive),len(mass),max(mass.values())/s if s>0 else np.nan,'|'.join(sorted(mass)),included.sum())
def make():
    out=OUT/'hsi';out.mkdir(parents=True,exist_ok=True)
    data=panels()
    dates=pd.date_range('2010-01-01','2025-06-01',freq='MS') # preceding months warm up 2011-01 at full length
    history=[]
    for (cat,profile,asset),g in data[data.scenario_id.isin(['hist_replay',SCEN['baseline']])].groupby(['catalog','configuration','asset']):
        per=g.period.to_numpy(); freq=g.frequency.to_numpy(); fam=g.parent_event_key.to_numpy()
        for d in dates:
            i=d.year*12+d.month
            for window,(lo,hi) in [('trailing',(i-59,i)),('centered',(i-29,i+30))]:
                mask=(per>=lo)&(per<=hi)
                for chan in ('total','wind'):
                    x=g[chan].to_numpy()[mask]
                    a,nf,nt,nft,mx,tf,sw=tail(x,freq[mask],fam[mask])
                    history.append((d,cat,profile,asset,chan,window,lo,hi,int(mask.sum()),nf,int(sum(x>0)),nt,nft,mx,tf,sw,a))
    hist=pd.DataFrame(history,columns='date catalog configuration asset channel window start_period end_period n_events n_families n_positive n_tail_members n_tail_families max_family_share_in_es tail_family_ids tail_mass es'.split())
    keys=['catalog','configuration','asset','channel','window']
    hist['es_trailing12']=hist.groupby(keys,sort=False).es.transform(lambda x:x.rolling(12,min_periods=6).mean())
    hist.to_csv(out/'cvar_window_audit.csv',index=False)
    hist=hist.set_index('date')
    primary=pd.DataFrame(index=dates)
    for name,cat in [('physical','synth'),('realized','hist')]:
        primary[name]=hist.query('catalog==@cat and configuration=="C" and asset=="Residence" and channel=="total" and window=="trailing"').es_trailing12
    old=pd.read_csv(ROOT/'Finance/output/results/shanghai_climate_cvar_monthly.csv',parse_dates=['date']).set_index('date')
    primary['legacy']=old.cvar_12m.reindex(dates)
    primary.index.name='date';primary.to_csv(out/'cvar_primary.csv')
    futures=[]; months=pd.date_range('2024-01','2050-12',freq='MS')
    for (config,asset),g in data[data.catalog=='synth'].groupby(['configuration','asset']):
        g0=g[g.scenario_id==SCEN['baseline']].set_index('event_key').sort_index()
        warm=hist.query('catalog=="synth" and configuration==@config and asset==@asset and window=="trailing"')
        for scenario,sid in SCEN.items():
            g1=g[g.scenario_id==sid].set_index('event_key').loc[g0.index];assert np.array_equal(g0.month,g1.month)
            for vintage,mask,denom in [('full',np.ones(len(g0),bool),891),('asof',g0.year.le(2023),869)]:
                b=g0[mask]; t=g1[mask];w=np.repeat(1/denom,len(b))
                assert len(b)==(1177 if vintage=='full' else 1122)
                for channel in ('total','wind'):
                    pre=warm[warm.channel==channel].loc[:'2023-12','es'].tail(11).to_numpy()
                    vals=[]
                    for y in range(2024,2051):
                        k=(y-2023)/27
                        x=(b[channel]+k*(t[channel]-b[channel])).to_numpy()
                        es,nf,nt,nft,mx,tf,sw=tail(x,w,b.parent_event_key.to_numpy())
                        vals.extend([es]*12)
                    sm=pd.Series(np.r_[pre,vals]).rolling(12,min_periods=6).mean().to_numpy()[len(pre):]
                    # Conditional event distribution is sampled across all seasons, not 12 annual EAL installments.
                    futures.extend(zip(months,[scenario]*324,[vintage]*324,[config]*324,[asset]*324,[channel]*324,vals,sm))
    detail=pd.DataFrame(futures,columns='date scenario vintage configuration asset channel es es_trailing12'.split())
    detail.to_csv(out/'cvar_future_components.csv',index=False)
    prim=detail.query('configuration=="C" and asset=="Residence" and channel=="total"').pivot(index=['date','scenario'],columns='vintage',values='es_trailing12').rename(columns={'full':'physical','asof':'physical_asof'})
    prim.to_csv(out/'cvar_future.csv')
    contrasts=hist.reset_index().query('date>="2011-01" and date<="2023-12"').groupby(keys,as_index=False).agg(months=('es','count'),min_events=('n_events','min'),max_events=('n_events','max'),min_families=('n_families','min'),max_families=('n_families','max'),mean_es=('es','mean'),last_es=('es_trailing12','last'))
    contrasts.to_csv(out/'cvar_history_contrasts.csv',index=False)
    print('S5 CVaR',len(history),'historical window rows;',len(detail),'projected scenario-month rows')
if __name__=='__main__':make()
