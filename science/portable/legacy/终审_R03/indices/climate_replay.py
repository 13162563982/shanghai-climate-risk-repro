"""End-of-year 12-month pseudo-out-of-sample CRI and hazard component forecasts."""
import argparse
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import poisson
from numpy.lib.stride_tricks import sliding_window_view

from model_io import EVENT_DEFAULT, HERE, ISR, MONTHLY, OUT, STAGE, digest, point_metrics, store_csv, write_json

os.environ.setdefault("S5_OUT",str(HERE/"internal"/"imports"))
sys.path.insert(0,str(STAGE/"cri"))
import projection as climate_model
from history import ewma

WEATHER = ("sla_m","wind_mps","precip_mm","tmax_C")


def components(base,snapshots,origin):
    """Training-range transforms; ISR is interpolated only between already-observed snapshots."""
    train=base.loc[:origin]
    next_months=base.loc[origin+pd.offsets.MonthBegin():origin+pd.DateOffset(months=12)]
    seq=pd.concat((train,next_months))
    scales={}
    c=pd.DataFrame(index=seq.index)
    for col in WEATHER:
        x=seq[col].copy()
        if col=="tmax_C":x=(x-28.).clip(lower=0)
        lo,hi=x.loc[:origin].quantile([.01,.99])
        c[col]=((x-lo)/(hi-lo)).clip(0,1)
        scales[col]=[float(lo),float(hi)]
    c["H"]=c[list(WEATHER)].mean(axis=1)
    annual=train.estimated_primary.groupby(train.index.year).first()
    e0,e1=annual.min(),annual.max()
    scales["population"]=[float(e0),float(e1)]
    # S5's observed E/V normalization is affine. New measurements can exceed
    # the training maximum; clipping them would reward a permanently saturated forecast.
    c["E"]=.5+.5*(seq.estimated_primary-e0)/(e1-e0)
    snap=snapshots[snapshots.index<=origin.year]
    v0,v1=snap.min(),snap.max()
    scales["impervious"]=[float(v0),float(v1)]
    vint=snap.reindex(range(snap.index.min(),origin.year+1)).interpolate(limit_area="inside").ffill()
    for year in next_months.index.year.unique():
        # Future observed state uses a same-year actual snapshot if one exists.
        # It is not an interpolant involving an observation beyond that calendar year.
        vint.loc[year]=snapshots.get(year,vint.loc[year-1])
    c["V"]=.5+.5*(vint.reindex(seq.index.year).to_numpy()-v0)/(v1-v0)
    c["loss"]=seq.loss_C
    c["raw_ewma"]=0.
    mean=train.loss_C.mean()
    if mean>0:
        c["raw_ewma"]=ewma(np.log1p(seq.loss_C.to_numpy()/mean),.85)
    maximum=c.loc[:origin,"raw_ewma"].max()
    scales["loss"]=[float(mean),float(maximum)]
    c["D"]=1+.5*(c.raw_ewma/maximum).clip(0,1) if maximum>0 else 1.
    c["raw"]=c.H*c.E*c.V*c.D
    sm=c.raw.rolling(12,min_periods=6).mean()
    c["CRI"]=100*sm/sm.dropna().iloc[0]
    scales["index_base"]=float(sm.dropna().iloc[0])
    return c,scales


def simulate_losses(events,origin):
    part=events.query("catalog=='synth' and profile=='full_defence' and scenario_id=='present_2023_baseline' and year<=@origin.year")
    count_years=origin.year-1945+1
    freq=1/(11*count_years)
    if part.groupby("parent_event_key").size().ne(11).any():
        raise ValueError("Cutoff split a parent family")
    rng=np.random.default_rng(np.random.SeedSequence([42,733,origin.year]))
    curves=np.zeros((1000,12))
    for month,q in part.groupby("month"):
        arrivals=rng.poisson(len(q)*freq,size=1000)
        paths=np.repeat(np.arange(1000),arrivals)
        draws=rng.choice(q.total.to_numpy(),size=len(paths))
        np.add.at(curves[:,month-1],paths,draws)
    return curves,len(part),count_years


def run(events_file,out):
    base=pd.read_csv(MONTHLY,index_col=0,parse_dates=[0])
    isr=pd.read_csv(ISR).query("status=='raster'").groupby("year").isr.mean()
    events=pd.read_parquet(events_file)
    hist=events[(events.catalog=="hist")&(events.profile=="full_defence")]
    hist=hist[hist.scenario_id.isin(("hist_replay","present_2023_baseline"))]
    if hist.event_key.duplicated().any():raise ValueError("Duplicate historical storms")
    series=hist.groupby(["year","month"]).total.sum()
    base["loss_C"]=series.reindex(pd.MultiIndex.from_arrays([base.index.year,base.index.month]),fill_value=0.).to_numpy()
    records=[]; audit=[]
    for year in range(2010,2023):
        origin=pd.Timestamp(year=year,month=12,day=1)
        c,scales=components(base,isr,origin)
        train=c.loc[:origin]
        valid=c.loc[origin+pd.offsets.MonthBegin():]
        assert len(valid)==12
        simulated,par=climate_model.diffuse(train,12,1.)
        H,E,V=simulated
        sampled,n,years=simulate_losses(events,origin)
        mean,mx=scales["loss"]
        if mean>0 and mx>0:
            z=ewma(np.log1p(sampled/mean),.85,float(train.raw_ewma.iloc[-1]))
            D=1+.5*np.clip(z/mx,0,1)
        else:D=np.ones_like(H)
        raw=H*E*V*D
        pre=np.broadcast_to(train.raw.iloc[-11:],(len(H),11))
        cri=100*sliding_window_view(np.column_stack((pre,raw)),12,axis=1).mean(axis=2)/scales["index_base"]
        forecast={"H":H,"E":E,"V":V,"D":D,"CRI":cri}
        naive_H=train.H.iloc[-12:].to_numpy()
        naive=pd.DataFrame(dict(H=naive_H,E=train.E.iloc[-1],V=train.V.iloc[-1],D=train.D.iloc[-1]),index=valid.index)
        naive_raw=naive.prod(axis=1)
        naive["CRI"]=100*sliding_window_view(np.r_[train.raw.iloc[-11:],naive_raw],12).mean(axis=1)/scales["index_base"]
        for name,draws in forecast.items():
            lo,md,hi=np.quantile(draws,[.1,.5,.9],axis=0)
            for i,date in enumerate(valid.index):
                records.append(dict(origin=origin.date(),target=date.date(),horizon=i+1,outcome=name,observed=valid.loc[date,name],
                        predicted=md[i],lower80=lo[i],upper80=hi[i],baseline_predicted=naive.loc[date,name]))
        audit.append(dict(origin=origin.date(),storms_train=len(hist[hist.year<=year]),parents=len(set(events.loc[(events.year<=year)&(events.catalog=="synth"),"parent_event_key"])),
                      members=n,years=years,annual_frequency=n/(years*11),train_months=len(train),
                      initial_E=train.E.iloc[-1],initial_V=train.V.iloc[-1],V_ceiling_fraction=par["V_ceiling_fraction"],
                      E_ceiling_fraction=par["E_ceiling_fraction"],loss_mean=mean,ewma_max=mx,
                      index_base=scales["index_base"],normalization_latest=origin.date(),max_ISR_observed_year=max(isr[isr.index<=year].index),
                      **{f"{name}_p{q}":v for name in WEATHER for q,v in zip([1,99],scales[name])}))
    details=pd.DataFrame(records); summary=[]
    for name,group in details.groupby("outcome"):
        metric=point_metrics(group)
        err=group.baseline_predicted-group.observed
        summary.append(dict(outcome=name,origins=group.origin.nunique(),**metric,baseline_rmse=np.sqrt(np.mean(err**2)),baseline_mae=np.mean(np.abs(err)),
                    baseline="prior year same month H; last E, V, D; CRI recalculated"))
    store_csv(details,out/"cri_hindcast_folds.csv");store_csv(pd.DataFrame(summary),out/"cri_hindcast_scores.csv")
    store_csv(pd.DataFrame(audit),out/"cri_hindcast_origins.csv")
    write_json(out/"cri_hindcast_receipt.json",dict(code_sha256=digest(__file__),inputs={"physical_events":digest(events_file),"weather_population":digest(MONTHLY),"isr_snapshots":digest(ISR)},
               years=[2010,2022],n_origins=len(audit),training_origin_last_december=True,
               scope="Calendar-censored retrospectively reconstructed inputs. Publication vintages of weather, tracks, demographics, inventory and prices prevent real-time scoring. H is an observable compound hazard proxy; CRI is a reconstructed model index.",
               scoring="Frozen P1/P99, E/V annual extrema, EWMA denominator and index base; post-origin ISR observations are used on their own reference year only. Course through the same index operator for forecasts, observations and benchmark.",
               historical_population="All folds end after 2000. The 1993-1999 backcast uses retrospective yearbook estimates anchored to LandScan 2000."))
    print(pd.DataFrame(summary).to_string(index=False),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--events",type=Path,required=True);p.add_argument("--out",type=Path,default=OUT)
    a=p.parse_args();run(a.events,a.out)
