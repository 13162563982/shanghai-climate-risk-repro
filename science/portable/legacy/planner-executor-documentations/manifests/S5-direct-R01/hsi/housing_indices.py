"""Historical indexes, alternate channels, price-path derivation and pandemic comparisons."""
import os
import json
import numpy as np
import pandas as pd
from housing_model import (ROOT, STAGE, HSI, OUT, FIG, ORIGINS, NAMES, read_prices, features, hp,
                           draw_prices, fit, sessions)

SCENARIOS=["baseline","ssp245","ssp585"]

def save(frame,name):
    frame.to_csv(HSI/name,index=False,encoding="utf-8",float_format="%.14g")

def averages(a):
    return a.rolling(12,min_periods=6).mean()

def price_only():
    """Standalone history and forecast; inputs are price and fitted housing model only."""
    selection=json.loads((HSI/"model_selection.json").read_text(encoding="utf-8"))
    p=fitted(pd.read_csv(HSI/"jump_parameters.csv"),"2023-12-01",False,selection["selected"])
    f=features(read_prices().loc[:"2023"])
    ok=f.gap.notna() & f.vol.notna()
    scale={"gap":f.loc[ok,"gap"].mean(),"vol":f.loc[ok,"vol"].mean()}
    raw=.5*(f.gap/scale["gap"])+.5*(f.vol/scale["vol"])
    sm=averages(raw);scale["base_pure"]=sm.dropna().iloc[0]
    idx=pd.DataFrame({"raw_pure":raw,"pure":100*sm/scale["base_pure"]})
    f.attrs["forecast_growth"]=f.trend_change.dropna().iloc[-60:].mean()
    g,v=make_future(f,idx,scale,p,324)
    return idx.pure,future_index("pure",idx,g,v,None,scale)

def build_index(f,cv,calib=None):
    ref=f if calib is None else calib
    ok=ref.gap.notna()&ref.vol.notna()
    mu=ref.loc[ok,["gap","vol"]].mean()
    if min(mu)<=0 or not np.isfinite(mu).all(): raise ValueError("housing normalization")
    climate_ref=cv.reindex(f.index)
    cmean=climate_ref.reindex(ref.index)[ok].mean()
    out=pd.DataFrame(index=f.index)
    out["gap_norm"]=f.gap/mu.gap;out["vol_norm"]=f.vol/mu.vol;out["climate_norm"]=climate_ref/cmean
    # Independent implementation of complete channel removal for identity test.
    out["raw_pure"]=.5*out.gap_norm+.5*out.vol_norm
    out["raw_removed"]=out[["gap_norm","vol_norm"]].sum(axis=1,min_count=2)/2.
    out["raw_dynamic"]=(out.gap_norm+out.vol_norm+out.climate_norm)/3
    out["raw_fixed"]=out.raw_dynamic
    # A masked calibration split may have disconnected runs. Reset windows across
    # a missing-price episode, preserving all dates and at least six valid inputs.
    for key in ("pure","removed","dynamic","fixed"):
        raw=out["raw_"+key]
        step=raw.notna().ne(raw.notna().shift(fill_value=False)).cumsum()
        roll=raw.groupby(step).transform(averages)
        first=roll.first_valid_index()
        if first is None:raise ValueError(key+" has no usable scale")
        out[key]=100*roll/roll.loc[first]
    return out,dict(gap=float(mu.gap),vol=float(mu.vol),climate=float(cmean),
                    base_pure=float(averages(out.raw_pure).dropna().iloc[0]),
                    base_dynamic=float(averages(out.raw_dynamic).dropna().iloc[0]))

def make_future(f,idx,scales,p,nsteps):
    price,_,lr=draw_prices(p,f.price.iloc[-1],f.trend.iloc[-1],f.attrs["forecast_growth"],nsteps,
                             rate_multiplier=f.attrs.get("rate_multiplier",1.0))
    # Apply the identical one-sided HP observation operator to every simulated
    # price history. The deterministic trend in the price generator is a distinct
    # conditional-mean assumption and is never substituted into the index.
    nh=len(f.price); whole=np.column_stack([np.broadcast_to(f.price.to_numpy(),(len(price),nh)),price]);
    end=np.zeros((nh+nsteps,nsteps))
    for j in range(nsteps):
        n=nh+j+1;rhs=np.zeros(n);rhs[-1]=1.;end[:n,j]=hp(rhs)
    trend=whole@end
    if np.any(trend<=0):raise ValueError("nonpositive simulated one-sided HP trend")
    gap=np.abs(price/trend-1)
    hist=f.r.iloc[-11:].to_numpy()
    values=np.column_stack([np.broadcast_to(hist,(len(lr),len(hist))),lr])
    from numpy.lib.stride_tricks import sliding_window_view
    vol=sliding_window_view(values,12,axis=1).std(axis=2,ddof=1)
    return gap/scales["gap"],vol/scales["vol"]

def future_index(key,idx,gap,vol,climate,scale):
    if key in ("pure","removed"):
        if key=="removed":
            raw=(gap+vol)/2.
        else:
            raw=.5*gap+.5*vol
        base=scale["base_pure"]
    else:
        raw=(gap+vol+np.asarray(climate)[None,:]/scale["climate"])/3
        base=scale["base_dynamic"]
    # Direct (ordered) per-window means avoid subtractive rolling-sum drift.
    tail=idx["raw_"+key].iloc[-11:].to_numpy()
    history=np.broadcast_to(tail,(len(gap),len(tail)))
    combined=np.column_stack((history,raw))
    from numpy.lib.stride_tricks import sliding_window_view
    return 100*sliding_window_view(combined,12,axis=1).mean(axis=2)/base

def fitted(pars,origin,exc,model):
    v=pars[(pars.origin==origin)&(pars.exclude_pandemic==exc)&(pars.model==model)&(pars.block_months==12)].set_index("parameter")
    return v.estimate.reindex(NAMES).to_numpy()

def exports_index_history(prices,cv):
    rows=[]
    for origin,exclude in ORIGINS:
        if exclude:continue
        for bilateral in (False,True):
            f=features(prices.loc[:origin],bilateral=bilateral)
            idx,scales=build_index(f,cv.physical)
            frame=f.join(idx)
            frame["physical"]=cv.physical
            frame["origin"]=origin;frame["trend_type"]="retrospective_two_sided" if bilateral else "recursive_one_sided"
            frame["exclude_pandemic"]=False
            frame.index.name="date"
            rows.append(frame.reset_index())
            if not bilateral and origin[:4]=="2023":save(frame.reset_index(),"monthly_components.csv")
    save(pd.concat(rows),"housing_history_versions.csv")

def channel_contrasts(f,prices,cv,main_idx,gaps,vols,params):
    # Use identical price innovations across all scientific and legacy-channel tests.
    es=pd.read_csv(HSI/"cvar_window_audit.csv",parse_dates=["date"])
    switches=pd.read_csv(HSI/"legacy_cvar_switches.csv",parse_dates=["date"]).set_index("date")
    future_all=pd.read_csv(HSI/"cvar_future_components.csv",parse_dates=["date"])
    candidates=[]
    for key,grp in es.groupby(["catalog","configuration","asset","channel","window"]):
        candidates.append((key,grp.set_index("date").es_trailing12))
    for key in ["centered_priced","centered_unpriced","trailing_priced","trailing_unpriced"]:
        candidates.append((("legacy_10807","all_legacy","all","wind",key),switches[key]))
    rows=[]
    keyvec=[]
    for key,series in candidates:
        ci,scale=build_index(f,series)
        hist=ci.dynamic.dropna()
        for d in ["2023-02-01","2023-12-01"]:
            rows.append(dict(zip(["catalog","configuration","asset","loss_channel","window"],key),period="historical",date=d,
                             variant="physical",scenario="",hsi_index=float(ci.dynamic.loc[d]),pure_index=float(main_idx.pure.loc[d]),
                             climate_value=float(series.loc[d]),basis="recursive HP; identical housing components"))
        # Project dynamic contrasts where future distributions have an S4 counterpart.
        if key[0]=="synth" and key[4]=="trailing":
            group=future_all[(future_all.vintage=="full")&(future_all.configuration==key[1])&(future_all.asset==key[2])&(future_all.channel==key[3])]
            idx=ci;g=gaps[0]*params["gap"]/scale["gap"];v=vols[0]*params["vol"]/scale["vol"]
            for scenario,fg in group.sort_values("date").groupby("scenario"):
                paths=future_index("dynamic",idx,g,v,fg.es_trailing12,scale)
                rows.append(dict(zip(["catalog","configuration","asset","loss_channel","window"],key),period="2050",date="2050-12-01",
                                 variant="physical",scenario=scenario,hsi_index=float(np.median(paths[:500,-1])),
                                 pure_index=float(np.median(future_index("pure",idx,g[:500],v[:500],None,scale)[:,-1])),
                                 climate_value=fg.es_trailing12.iloc[-1],basis="full catalog, 500 paths"))
        if key[0]=="legacy_10807":
            # Isolate the historical price-scaling/centering switches, then compare actual
            # submitted CRI-median linkage with a fixed climate channel on the very same prices.
            oldproj=pd.read_csv(ROOT/"Climate/output/results/shanghai_city_cri_projection.csv",parse_dates=["date"])
            oldhist=pd.read_csv(ROOT/"Climate/output/results/shanghai_city_monthly_climate_hazard.csv")
            end_cri=oldhist.cri_index.iloc[-1]
            for scenario,label in zip(SCENARIOS,["Historical Baseline","SSP2-4.5","SSP5-8.5"]):
                cp=oldproj[oldproj.scenario==label].sort_values("date")
                if len(cp)!=324:raise ValueError(label)
                last=series.loc["2023-12-01"]
                for variant,cl in [("legacy_cri_median_link",last*cp.cri_index_p50.to_numpy()/end_cri),
                                   ("legacy_channel_fixed",np.repeat(last,324))]:
                    path=future_index("dynamic",ci,gaps[0],vols[0],cl,scale)
                    rows.append(dict(zip(["catalog","configuration","asset","loss_channel","window"],key),period="2050",date="2050-12-01",
                                     variant=variant,scenario=scenario,hsi_index=float(np.median(path[:500,-1])),
                                     pure_index=float(np.median(future_index("pure",ci,gaps[0][:500],vols[0][:500],None,scale)[:,-1])),
                                     climate_value=float(cl[-1]),basis="submitted CRI projection; separate legacy coupling test"))
    save(pd.DataFrame(rows),"channel_contrasts.csv")

def main():
    prices=read_prices()
    cv=pd.read_csv(HSI/"cvar_primary.csv",parse_dates=["date"]).set_index("date")
    future=pd.read_csv(HSI/"cvar_future.csv",parse_dates=["date"])
    pars=pd.read_csv(HSI/"jump_parameters.csv")
    selection=json.loads((HSI/"model_selection.json").read_text(encoding="utf-8"))
    model=selection["selected"]
    exports_index_history(prices,cv)
    prelude=[];summ=[];diagnostics=[];pand=[];pand_hist=[];jump_cases=[]
    fref=features(prices.loc[:"2023"])
    idx0,scales0=build_index(fref,cv.physical)
    for origin,excluded in ORIGINS:
        # Parameters, means and trend drift use only included segments. Last observed
        # price/trend and 11-month warmup use the common origin to isolate parameter changes.
        hist=prices.loc[:origin]
        f=features(hist);train=features(hist,excluded)
        idx,scale=build_index(f,cv.physical,train)
        fit_idx,_=build_index(train,cv.physical,train)
        series=train.trend_change.dropna().iloc[-60:]
        growth=series.mean()
        f.attrs["forecast_growth"]=growth
        p=fitted(pars,origin,excluded,model)
        end=pd.Timestamp(origin);dates=pd.date_range(end+pd.offsets.MonthBegin(), "2050-12-01",freq="MS")
        ng,nv=make_future(f,idx,scale,p,len(dates))
        pure=future_index("pure",idx,ng,nv,None,scale)
        for var in ["pure","dynamic"]:
            for period,s in [("estimation_segments",fit_idx[var]),("common_origin_state",idx[var])]:
                for date,v in s.items():
                    pand_hist.append(dict(origin=origin,exclude_pandemic=excluded,view=period,date=date,variant=var,index=v))
        for scenario in SCENARIOS:
            group=future[future.scenario==scenario].sort_values("date").set_index("date").reindex(dates)
            cl=group.physical.to_numpy()
            assert np.isfinite(cl).all()
            fix=np.repeat(cv.physical.loc[end],len(dates))
            for var,values in [("pure",pure),("dynamic",future_index("dynamic",idx,ng,nv,cl,scale)),
                               ("fixed",future_index("fixed",idx,ng,nv,fix,scale))]:
                hvar="dynamic" if var=="fixed" else var
                for view,local in [("estimation_segments",fit_idx[hvar]),("common_origin_state",idx[hvar])]:
                    s=local.dropna()
                    v=values[:500,-1]
                    pand.append(dict(origin=origin,exclude_pandemic=excluded,view=view,scenario=scenario,variant=var,
                                     historical_peak_date=s.idxmax(),historical_peak=s.max(),feb2023=local.get(pd.Timestamp("2023-02-01")),
                                     historical_end_date=s.index[-1],historical_end=s.iloc[-1],forecast_p10=np.quantile(v,.1),
                                     forecast_p50=np.median(v),forecast_p90=np.quantile(v,.9),trend_growth_monthly=growth,
                                     price_start=hist.iloc[-1],projection_start_date=dates[0],n_estimation_prices=train.price.count(),
                                     n_consecutive_returns=train.r.count()))
        if origin!="2023-12-01" or excluded:continue
        for vintage,col in [("full","physical"),("asof","physical_asof")]:
            arrays={}
            for scenario in SCENARIOS:
                cl=future[future.scenario==scenario].sort_values("date")[col].to_numpy()
                for key in ["pure","dynamic","fixed","removed"]:
                    climate=cl if key=="dynamic" else np.repeat(cv.physical.loc[end],len(cl))
                    arr=future_index(key,idx,ng,nv,climate,scale)
                    if key=="removed":np.testing.assert_array_equal(arr,pure)
                    if not np.isfinite(arr).all() or arr.min()<=0:raise ValueError("Invalid future index "+key)
                    arrays[scenario+"_"+key]=arr
                    for n in [500,1000]:
                        pc=np.quantile(arr[:n],[.1,.5,.9],axis=0)
                        for t,date in enumerate(dates):
                            summ.append(dict(vintage=vintage,scenario=scenario,variant=key,n_paths=n,date=date,
                                             p10=pc[0,t],p50=pc[1,t],p90=pc[2,t]))
            np.savez_compressed(HSI/("paths.npz" if vintage=="full" else "paths_asof.npz"),**arrays)
        channel_contrasts(f,prices,cv,idx,[ng],[nv],scale)
        for name in set([model,"jump"]):
            q=fitted(pars,origin,excluded,name)
            for scenario,m in [("baseline",1.),("ssp245",1.10),("ssp585",1.20)]:
                for mult in sorted(set([1.,m])):
                    f.attrs["rate_multiplier"]=mult
                    g,v=make_future(f,idx,scale,q,len(dates))
                    paths=future_index("pure",idx,g,v,None,scale)
                    qq=np.quantile(paths[:500,-1],[.1,.5,.9])
                    jump_cases.append(dict(model=name,scenario=scenario,multiplier=mult,lambda_used=q[3]*mult,
                                           p10=qq[0],p50=qq[1],p90=qq[2]))
        # Exact, additive index-point decomposition of the February 2023 smoothed level.
        for view,qframe in [("recursive_asof2023",f),("two_sided_asof2023",features(hist,bilateral=True))]:
            ii,ss=build_index(qframe,cv.physical)
            for date in pd.date_range("2022-03-01","2023-02-01",freq="MS"):
                row=ii.loc[date]
                prelude.append(dict(view=view,date=date,observed_log_return=qframe.r.loc[date],realized_vol=qframe.vol.loc[date],
                                    gap=qframe.gap.loc[date],cvar=cv.physical.loc[date],
                                    pure_gap_points=row.gap_norm/24/ss["base_pure"]*100,
                                    pure_vol_points=row.vol_norm/24/ss["base_pure"]*100,
                                    dynamic_gap_points=row.gap_norm/36/ss["base_dynamic"]*100,
                                    dynamic_vol_points=row.vol_norm/36/ss["base_dynamic"]*100,
                                    dynamic_cvar_points=row.climate_norm/36/ss["base_dynamic"]*100))
            group=pd.DataFrame(prelude);group=group[group.view==view]
            np.testing.assert_allclose(group[["pure_gap_points","pure_vol_points"]].sum().sum(),ii.pure.loc["2023-02-01"])
            np.testing.assert_allclose(group[["dynamic_gap_points","dynamic_vol_points","dynamic_cvar_points"]].sum().sum(),ii.dynamic.loc["2023-02-01"])
    save(pd.DataFrame(pand),"pandemic_comparison.csv");save(pd.DataFrame(pand_hist),"pandemic_monthly.csv")
    save(pd.DataFrame(prelude),"feb2023_components.csv");save(pd.DataFrame(summ),"projection_summary.csv")
    save(pd.DataFrame(jump_cases).sort_values(["model","scenario","multiplier"]),"housing_jump_sensitivity.csv")
    plot(idx0,cv,pand)
    print("HSI projections, historical components and 18-month validation ready",flush=True)

def plot(idx,cv,pand):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig,axs=plt.subplots(2,1,figsize=(8.4,6.4))
    axs[0].plot(idx.index,idx.pure,label="Housing only",color="#087d82")
    axs[0].plot(idx.index,idx.dynamic,label="With residential loss ES",color="#aa423b")
    axs[0].axvspan(pd.Timestamp("2020-01-01"),pd.Timestamp("2023-12-01"),color="#999999",alpha=.12)
    axs[0].set_ylabel("Index (first valid month = 100)");axs[0].legend(fontsize=8)
    d=pd.read_csv(HSI/"feb2023_components.csv");d=d[d.view=="recursive_asof2023"].set_index("date")
    display=d[["dynamic_gap_points","dynamic_vol_points","dynamic_cvar_points"]].copy()
    display.columns=["Price gap","Volatility","Physical loss ES"];display.index=[s[:7] for s in display.index]
    display.plot.bar(ax=axs[1],stacked=True,color=["#259a9e","#345d85","#c66e53"],width=.85)
    axs[1].set_ylabel("Contribution to February 2023 index");axs[1].set_xlabel("");axs[1].legend(fontsize=8,ncol=3)
    fig.tight_layout();fig.savefig(FIG/"hsi_components_peak.png",dpi=150);plt.close(fig)

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--housing-only",action="store_true",help="Run housing indexes without opening any climate inputs")
    options=parser.parse_args()
    if options.housing_only:
        historical,paths=price_only()
        print("Pure HSI from housing files only:",historical.dropna().iloc[-1],np.median(paths[:500,-1]))
    else:
        main()

