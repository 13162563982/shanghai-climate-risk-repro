"""Simulate CRI terms with common weather, demographic noise and keyed seasonal events."""
from functools import lru_cache

import numpy as np
import pandas as pd
from scipy.stats import poisson

from history import ewma
from inputs import IDS


def rng(stream):
    return np.random.default_rng(np.random.SeedSequence([42,510,stream]))


def diffuse(h,months,drift_mult):
    dates=h.index
    recent=h.loc[h.index.year>=dates[-1].year-9]
    last5=h.loc[h.index.year>=dates[-1].year-4]
    seasonal=last5.H.groupby(last5.index.month).mean()
    mu=seasonal.mean()
    seasonal=(seasonal-mu).to_numpy()
    d=recent.H.to_numpy()-seasonal[recent.index.month-1]
    slope,inter=np.polyfit(d[:-1],np.diff(d),1)
    theta=float(np.clip(-slope,.001,1.99))
    sigma=np.std(np.diff(d)-inter-slope*d[:-1],ddof=1)
    avg=recent.H.groupby(recent.index.year).mean()
    drift=float(np.polyfit(avg.index,avg,1)[0])/12
    slow=h.H.rolling(36,min_periods=12).mean().dropna().diff().std()
    noise_fast=rng(1).normal(size=(1000,months))
    noise_slow=rng(2).normal(size=(1000,months))
    H=np.empty_like(noise_fast)
    ds=h.H.iloc[-1]-seasonal[dates[-1].month-1]
    z=0.
    for t in range(months):
        z=.974*z+slow*noise_slow[:,t]
        target=mu+drift*drift_mult*(t+1)+z
        ds=ds+theta*(target-ds)+sigma*noise_fast[:,t]
        H[:,t]=np.clip(ds+seasonal[t%12],0,1)
    pars={'H_monthly_theta':theta,'H_ols_unbounded_theta':-slope,'H_recent5_mean':mu,'H_fast_sigma':sigma,
          'H_historical_drift_per_year':12*drift,'H_slow_theta':.026,'H_slow_sigma':slow,'H_clip_fraction':np.mean((H==0)|(H==1)),
          'H_fit_start_year':recent.index[0].year,'H_season_start_year':last5.index[0].year,'H_last':h.H.iloc[-1],
          'H_seasonal_Jan_to_Dec':','.join(f'{n:.12g}' for n in seasonal)}
    out=[H]
    for name,stream in [('E',3),('V',4)]:
        # Population changes measured since 2000. ISR rates use only genuine five-year snapshots;
        # divide log changes by 5 for drift and sqrt(5) for annualised diffusion.
        annual=h[name].groupby(h.index.year).last()
        if name=='E':
            fit=annual[annual.index>=2000];step=1
        else:
            fit=annual[(annual.index%5==0)&(annual.index<=2020)]; step=5
        changes=np.diff(np.log(fit.to_numpy()))
        rate=changes.mean()/step
        scale=changes.std(ddof=1)/np.sqrt(step)
        years=months//12
        draws=rng(stream).normal(size=(1000,years))
        series=np.empty_like(draws)
        state=annual.iloc[-1]
        for y in range(years):
            room=state*(1-state)
            state=np.clip(state+room*(rate+scale*draws[:,y]),.5,1.)
            series[:,y]=state
        pars.update({name+'_growth_per_year':rate,name+'_sigma_per_year':scale,name+'_fit_start_year':fit.index[0],
                     name+'_fit_end_year':fit.index[-1],name+'_last':annual.iloc[-1],name+'_fit_spacing_years':step,
                     name+'_floor':.5,name+'_ceiling':1.,name+'_ceiling_fraction':(series==1).mean()})
        out.append(np.repeat(series,12,axis=1))
    return out,pars


class Catalog:
    def __init__(self,events,view,profile,adj=None):
        sub=events[(events.configuration==('C' if profile=='C05' else profile))&events.scenario_id.isin(IDS.values())].copy()
        if view=='asof': sub=sub[sub.year<=2023]
        freq=1/(891 if view=='full' else 869)
        pivot=sub.pivot(index='event_key',columns='scenario_id',values='total_cny').sort_index()
        assert pivot.notna().all().all()
        core=sub[sub.scenario_id==IDS['baseline']].set_index('event_key').loc[pivot.index]
        assert len(core)==(1177 if view=='full' else 1122)
        assert core.parent_event_key.nunique()==len(core)//11
        for key in ['month','year','parent_event_key','frequency']:
            assert sub.groupby('event_key')[key].nunique().eq(1).all()
        np.testing.assert_allclose(core.frequency.to_numpy(),1/891,rtol=1e-12)
        self.count=len(core);self.freq=freq;self.month=core.month.to_numpy()
        self.values=adj.loc[pivot.index] if profile=='C05' else pivot
        self.eal={n:self.values[k].sum()*freq for n,k in IDS.items()}
        self.source=core

    @lru_cache(maxsize=12)
    def draws(self,months,rate):
        # Quantile-coupled Poisson counts; event IDs sampled uniformly among that month's members.
        # Stable row-major namespace per month; scenarios reuse identical event IDs under unit rate.
        count_u=rng(11).uniform(size=(1000,months))
        result=[]
        for m in range(1,13):
            eligible=np.where(self.month==m)[0]
            if not len(eligible): continue
            arrival=poisson.ppf(count_u[:,m-1::12],len(eligible)*self.freq*rate).astype(int)
            flat=np.repeat(np.arange(arrival.size),arrival.ravel())
            paths,year=np.unravel_index(flat,arrival.shape)
            ids=rng(20+m).choice(eligible,len(flat),replace=True)
            result.append((paths,year*12+m-1,ids))
        return result

    def sample(self,scenario,months,rate,shift):
        sev0=self.values[IDS['baseline']].to_numpy(); sev1=self.values[IDS[scenario]].to_numpy()
        loss=np.zeros((1000,months))
        for path,t,idx in self.draws(months,rate):
            frac=(t//12+1)/(months//12)
            severity=(1-frac)*sev0[idx]+frac*sev1[idx]
            np.add.at(loss,(path,t),severity*np.exp(shift))
        return loss


def simulate(h,opt,cat,scenario,drift,rate,shift):
    n=(2050-h.index[-1].year)*12
    (H,E,V),pars=diffuse(h,n,drift)
    loss=cat.sample(scenario,n,rate,shift)
    ref=h.reference_monthly_loss.iloc[0]
    mx=h.reference_ewma_max.iloc[0]
    decay=opt.get('alpha',.85)
    S=ewma(np.log1p(loss/ref),decay,h.ewma_raw.iloc[-1])/mx if (mx>0 and ref>0) else np.zeros_like(loss)
    boost=(np.clip(S,0,1) if opt.get('cap',True) else S)
    raw=H*E*V*(1+opt.get('kappa',.5)*boost)
    prefix=np.broadcast_to(h.cri_raw.to_numpy()[-11:],(1000,11))
    smoothed=np.lib.stride_tricks.sliding_window_view(np.concatenate((prefix,raw),axis=1),12,axis=1).mean(axis=-1)
    base=float(h['rolling'].iloc[11 if opt.get('dec_base',False) else 5])
    paths=100*smoothed/base
    pars.update(dict(n_paths=1000,months=n,seed_root=42,module_stream=510,drift_factor=drift,loss_rate_factor=rate,
            loss_log_shift=shift,events=cat.count,frequency_each=cat.freq,monthly_loss_reference=ref,
            ewma_reference_max=mx,ewma_initial=h.ewma_raw.iloc[-1],initial_cri=h.cri_index.iloc[-1],
            feedback_kappa=opt.get('kappa',.5),ewma_decay=decay,feedback_clip=opt.get('cap',True),
            feedback_above_cap_fraction=(S>1).mean(),index_base_raw=base,
            frequency_sum=cat.freq*cat.count,eal_2050_analytic=cat.eal[scenario]*rate*np.exp(shift),
            eal_2050_MC=loss[:,-12:].sum(axis=1).mean(),eal_2050_MC_SE=loss[:,-12:].sum(axis=1).std(ddof=1)/np.sqrt(1000)))
    return paths,pars

