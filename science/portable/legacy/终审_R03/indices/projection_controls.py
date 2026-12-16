"""Remove 2020–23 calibration returns, quantify serial dependence and preserve sample support."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from numpy.lib.stride_tricks import sliding_window_view

import index_kernels as k
from model_io import HERE, MONTHLY, OUT, load_housing, store_csv, write_json, digest
from projections import MAIN, run_case


def evaluate(physical,out):
    base=pd.read_csv(MONTHLY,index_col=0,parse_dates=[0],float_precision="round_trip")
    source=physical/"central/events.parquet";events=pd.read_parquet(source)
    fmod=load_housing();price=fmod.read_prices().loc[:"2023-12"]
    full=fmod.features(price)
    fitframe=fmod.features(price,exclude=True).dropna(subset=["x","r"])
    assert fitframe.index.max()==pd.Timestamp("2019-12-01")
    params,_=fmod.null_fit(fitframe.x.to_numpy(),fitframe.r.to_numpy())
    growth=fitframe.trend_change.dropna().iloc[-60:].mean()
    old=k.price_drivers
    gap,vol,_,_,_=old(129600,12)
    def new_paths(lam,window):
        if lam!=129600 or window!=12:raise ValueError("Only tested central housing feature specification")
        paths,_,returns=k.draw_prices(params,price.iloc[-1],full.trend.iloc[-1],growth,324)
        n=len(price);sides=np.zeros((n+324,324))
        for j in range(324):
            impulse=np.zeros(n+j+1);impulse[-1]=1
            sides[:len(impulse),j]=k.filter_hp(impulse,lam)
        raw=np.column_stack((np.broadcast_to(price,(len(paths),n)),paths))
        fg=abs(paths/(raw@sides)-1)
        fv=sliding_window_view(np.column_stack((np.broadcast_to(np.log(price).diff().iloc[-11:],(len(paths),11)),returns)),12,axis=1).std(axis=2,ddof=1)
        # Both index normalisers and the smoothing window start from the observed
        # common state. The intervention here changes fitted future price dynamics only.
        valid=full.dropna(subset=["gap","vol"])
        return gap,vol,fg/valid.gap.mean(),fv/valid.vol.mean(),params
    k.price_drivers=new_paths
    try:
        data=[run_case(events,base,"exclude_covid_params_common_scale",{},view,[500])[0] for view in ("asof","full")]
    finally:k.price_drivers=old
    store_csv(pd.concat(data),out/"pandemic_parameter_control.csv")
    history=pd.read_csv(out/"cases/42_asof/central/historical_indices.csv",index_col=0,parse_dates=[0])
    evidence=[]
    for variant in ("pure","fixed","dynamic"):
        for period,grp in [("all",history),("exclude_2020_23",history[history.index.year<2020])]:
            n=len(grp)
            for name,values in [("levels",grp[["CRI",variant]]),("log_change",np.log(grp[["CRI",variant]]).diff().dropna())]:
                x=values.CRI.to_numpy();y=values[variant].to_numpy()
                for lag in (6,12,24):
                    ix=k.calendar_blocks(values.index.to_period("M").asi8,lag)
                    ci=np.nanquantile(k.corr(x[ix],y[ix],"spearman"),[.025,.975])
                    evidence.append(dict(variant=variant,period=period,measure=name,block_months=lag,n=len(values),
                        spearman=spearmanr(x,y).statistic,ci025=ci[0],ci975=ci[1],
                        CRI_lag1_autocorrelation=pd.Series(x).autocorr(1),HSI_lag1_autocorrelation=pd.Series(y).autocorr(1)))
    store_csv(pd.DataFrame(evidence),out/"dependence_window_controls.csv")
    write_json(out/"pandemic_parameter_receipt.json",dict(code_sha256=digest(__file__),physical_sha256=digest(source),end_of_train="2019-12-01",
        training_monthly_returns=len(fitframe),refit_diffusion_drift=float(params[0]),refit_theta=float(params[1]),refit_sigma=float(params[2]),
        common_state="historical HSI definitions and scale and Dec 2023 observed initial price and HP state fixed",
        difference="refits return drift, theta, innovation scale and 60-month slope on pre-2020 data",
        predecessor="S5 pandemic_comparison.csv separately includes recalibration of the index scales using the restricted sample."))


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--physical",type=Path,default=MAIN);p.add_argument("--out",type=Path,default=OUT)
    a=p.parse_args();evaluate(a.physical,a.out)
