"""Frozen scientific kernels extracted from the Shanghai revision; see kernel_lineage.json."""
import hashlib
import math
from functools import lru_cache
import numpy as np
import pandas as pd
from numba import njit
from scipy.linalg import solveh_banded
from scipy.stats import poisson, rankdata
from numpy.lib.stride_tricks import sliding_window_view
from model_io import SCENARIOS as IDS, load_housing

A = 0.05
BASE_SEED = 42
BOOT_N = 2000
SCENARIOS = list(IDS)
VARIANTS = ("pure", "fixed", "dynamic")

def read_prices():
    return load_housing().read_prices()

def rng(stream):
    return np.random.default_rng(np.random.SeedSequence([BASE_SEED,510,stream]))


def hp(values):
    x=np.asarray(values,dtype=float)
    if len(x)<3: return x.copy()
    # Pack main and two lower diagonals of I + lambda D2'D2.
    n=len(x)
    d=np.ones(n-2)
    ab=np.zeros((3,n));ab[0]=1+129600*np.convolve(d,[1,4,1])
    ab[1,:n-1]=-259200*np.convolve(d,[1,1])
    ab[2,:n-2]=129600.
    return solveh_banded(ab,x,lower=True,check_finite=False)


@njit
def null_fit(x,y):
    xm=np.mean(x); ym=np.mean(y); dx=x-xm
    theta=min(1.5,max(0.,np.dot(dx,y-ym)/max(np.dot(dx,dx),1e-12)))
    drift=ym-theta*xm
    eps=y-drift-theta*x
    sigma=np.sqrt(max(1.e-12,np.mean(eps*eps)))
    ll=-len(y)*.5*(np.log(2*math.pi*sigma*sigma)+1.)
    return np.array([drift,theta,sigma,0.,0.,0.]),ll


def draw_prices(p,last_price,last_trend,trend_growth,nsteps,npaths=1000,rate_multiplier=1):
    # Every scenario uses matching innovation streams. Poisson inverse CDF gives
    # common uniforms across jump-rate contrasts; Gaussian aggregate is exact for n jumps.
    spawn=np.random.SeedSequence([BASE_SEED,501]).spawn(3)
    e=np.random.default_rng(spawn[0]).standard_normal((npaths,nsteps))
    u=np.random.default_rng(spawn[1]).random((npaths,nsteps))
    j=np.random.default_rng(spawn[2]).standard_normal((npaths,nsteps))
    rate=p[3]*rate_multiplier
    n=poisson.ppf(u,rate).astype(int) if rate else np.zeros_like(u,dtype=int)
    logp=np.full(npaths,np.log(last_price));lt=np.log(last_trend)
    lr=np.empty_like(e);prices=np.empty_like(e);gap=np.empty_like(e)
    for t in range(nsteps):
        lr[:,t]=p[0]+p[1]*(lt-logp)+p[2]*e[:,t]+p[4]*n[:,t]+p[5]*np.sqrt(n[:,t])*j[:,t]
        logp+=lr[:,t];lt+=trend_growth
        prices[:,t]=np.exp(logp);gap[:,t]=np.abs(np.expm1(logp-lt))
    return prices,gap,lr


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
        if view=='asof': sub=sub[sub.parent_event_key.str[:4].astype(int)<=2023]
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


def seed_for(*parts):
    name = "/".join(map(str, parts)).encode("utf-8")
    return int.from_bytes(hashlib.sha256(b"SH-NH-S5-42/" + name).digest()[:8], "little")


def corr(x, y, method, axis=-1):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if method == "spearman":
        x, y = rankdata(x, axis=axis), rankdata(y, axis=axis)
    xc, yc = x - np.mean(x, axis=axis, keepdims=True), y - np.mean(y, axis=axis, keepdims=True)
    denom = np.sqrt(np.sum(xc**2, axis=axis) * np.sum(yc**2, axis=axis))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.sum(xc * yc, axis=axis) / denom


def calendar_blocks(months, block, replicas=BOOT_N):
    """Moving-block bootstrap. Sample source blocks only if all source months are consecutive."""
    months = np.asarray(months, dtype=int)
    n = len(months)
    if n < block:
        return None
    starts = np.where(months[block-1:] - months[:n-block+1] == block-1)[0]
    if len(starts) == 0:
        return None
    rng = np.random.default_rng(seed_for("history", block, months.tobytes().hex()))
    sampled = rng.choice(starts, size=(replicas, int(np.ceil(n / block))))
    return (sampled[:, :, None] + np.arange(block)).reshape(replicas, -1)[:, :n]


def map_paths(x, y, target):
    """Linear rank whitening and recolouring; bracket score slope if re-ranking moves rho."""
    x,y=np.asarray(x),np.asarray(y)
    n=len(x)
    if n<2 or not np.isfinite(target) or not -1<=target<=1:
        raise ValueError("Invalid pairing sample or target")
    xr,yr=rankdata(x),rankdata(y)
    xscale,yscale=np.std(xr),np.std(yr)
    identity=np.arange(n)
    if xscale==0 or yscale==0:
        return identity, np.nan, "constant_path_mean", np.nan
    xx=(xr-xr.mean())/xscale
    yy=(yr-yr.mean())/yscale
    rho0=np.mean(xx*yy)
    residual=yy-rho0*xx
    if np.std(residual)<1e-10:
        # With perfectly aligned initial ranks use a reproducible independent working score.
        scores=np.random.default_rng(seed_for("ic",n)).normal(size=n)
        scores-=scores.mean()
        residual=scores-np.mean(scores*xx)*xx
    residual/=np.std(residual)
    order_y=np.argsort(yr,kind="stable")
    def fit(code):
        score = code * xx + np.sqrt(max(0,1-code**2))*residual
        order=np.argsort(score,kind="stable")
        permutation=np.empty(n,dtype=int)
        permutation[order]=order_y
        return permutation,float(np.mean(xx*(yr[permutation]-yr.mean())/yscale))
    best,rho=fit(target)
    score=target
    if abs(rho-target)>.001:
        low,high=-1.,1.
        for _ in range(32):
            mid=(low+high)/2
            p,r=fit(mid)
            if abs(r-target)<abs(rho-target):
                best,rho,score=p,r,mid
            if abs(rho-target)<=.0005: break
            if r<target: low=mid
            else: high=mid
    if not np.array_equal(np.sort(best),identity):
        raise AssertionError("Pairing changed the set of trajectories")
    return best,rho,("matched" if abs(rho-target)<=.01 else "rank_target_unattainable"),score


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


def filter_hp(x,lam):
    x=np.asarray(x,dtype=float)
    if len(x)<3:return x.copy()
    d=np.ones(len(x)-2); m=np.zeros((3,len(x)))
    m[0]=1+lam*np.convolve(d,[1,4,1])
    m[1,:-1]=-2*lam*np.convolve(d,[1,1])
    m[2,:-2]=lam
    return solveh_banded(m,x,lower=True,check_finite=False)


@lru_cache(maxsize=10)
def price_drivers(lam,window):
    price=read_prices().loc[:"2023-12"]
    trend=pd.Series([filter_hp(price.to_numpy()[:i+1],lam)[-1] for i in range(len(price))],index=price.index)
    r=np.log(price).diff()
    vol=r.rolling(window,min_periods=6).std()
    gap=(price/trend-1).abs()
    ok=vol.notna()&gap.notna()
    x=np.log(trend/price).shift(1).iloc[1:].to_numpy()
    fit,_=null_fit(x,r.iloc[1:].to_numpy())
    g=np.log(trend).diff().dropna().iloc[-60:].mean()
    paths,_,returns=draw_prices(fit,price.iloc[-1],trend.iloc[-1],g,324)
    nh=len(price); sides=np.zeros((nh+324,324))
    for j in range(324):
        last=np.zeros(nh+j+1);last[-1]=1.
        sides[:len(last),j]=filter_hp(last,lam)
    raw=np.column_stack((np.broadcast_to(price,(len(paths),nh)),paths))
    future_gap=np.abs(paths/(raw@sides)-1)
    prefix=r.iloc[-(window-1):].to_numpy()
    future_vol=sliding_window_view(np.column_stack((np.broadcast_to(prefix,(len(paths),len(prefix))),returns)),window,axis=1).std(axis=2,ddof=1)
    return gap/gap[ok].mean(),vol/vol[ok].mean(),future_gap/gap[ok].mean(),future_vol/vol[ok].mean(),fit


def climate_tail(city):
    sample=city[(city.catalog=="synth") & (city.profile=="full_defence")]
    baseline=sample[sample.scenario_id==IDS["baseline"]].set_index("event_key").sort_index()
    def es(x,freq,family):
        return tail(np.asarray(x),np.asarray(freq),np.asarray(family))[0]
    clock=baseline.year*12+baseline.month
    loss=baseline.residential_loss/baseline.residential_exposure
    raw={}
    for t in pd.date_range("2010-01-01","2023-12-01",freq="MS"):
        month=t.year*12+t.month; m=clock.between(month-59,month)
        raw[t]=es(loss[m],baseline.frequency[m],baseline.parent_event_key[m])
    raw=pd.Series(raw);past=raw.rolling(12,min_periods=6).mean()
    forecasts={}
    for key,sid in IDS.items():
        group=sample[sample.scenario_id==sid].set_index("event_key").loc[baseline.index]
        scenario_loss=group.residential_loss/group.residential_exposure
        annual=[es(loss+(scenario_loss-loss)*(i/27),baseline.frequency,baseline.parent_event_key) for i in range(1,28)]
        forecasts[key]=pd.Series(np.r_[raw.iloc[-11:],np.repeat(annual,12)]).rolling(12,min_periods=6).mean().to_numpy()[11:]
    return past,forecasts


def housing(case,climate,forecast):
    gap,vol,fg,fv,fit=price_drivers(case.get("lambda",129600),case.get("window",12))
    weights=np.array(case.get("weights",[1/3,1/3,1/3]),dtype=float)
    weights/=weights.sum()
    pure_weights=weights[:2]/weights[:2].sum()
    cl=climate.reindex(gap.index)
    clscale=cl[gap.notna()&vol.notna()].mean()
    histories={};sims={}
    for variant in VARIANTS:
        if variant=="pure":
            raw=pure_weights[0]*gap+pure_weights[1]*vol
        else:
            raw=weights[0]*gap+weights[1]*vol+weights[2]*cl/clscale
        valid=raw.notna(); segment=valid.ne(valid.shift(fill_value=False)).cumsum()
        smooth=raw.groupby(segment).transform(lambda v:v.rolling(12,min_periods=6).mean())
        base=smooth.dropna().iloc[0]
        histories[variant]=smooth*100/base
        warm=np.broadcast_to(raw.iloc[-11:].to_numpy(),(len(fg),11))
        for key in SCENARIOS:
            if variant=="pure":future=pure_weights[0]*fg+pure_weights[1]*fv
            else:
                cv=forecast[key] if variant=="dynamic" else cl.iloc[-1]
                future=weights[0]*fg+weights[1]*fv+weights[2]*cv/clscale
            sims[variant,key]=100*sliding_window_view(np.column_stack((warm,future)),12,axis=1).mean(axis=2)/base
    return histories,sims,fit
