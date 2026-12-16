"""Carry every original Table 9 setting forward to three revised housing/index definitions."""
import argparse
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.linalg import solveh_banded
from scipy.stats import spearmanr
from numpy.lib.stride_tricks import sliding_window_view

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
MF=ROOT/"planner-executor-documentations/manifests"
STAGE=MF/"S5-direct-R01"
COLD=HERE/"results/cold/S5/generated"
PHYSICAL=HERE/"results/physical"
os.environ["S5_OUT"]=str(COLD)
sys.path.insert(0,str(STAGE/"cri"))
from history import history as climate_history
from projection import Catalog, simulate
from inputs import IDS
del sys.modules["history"]
sys.path.insert(0,str(STAGE/"cchi"))
from build import map_paths
from history import calendar_blocks, corr
sys.path.insert(0,str(STAGE/"hsi"))
from housing_model import read_prices, draw_prices, null_fit
from build_cvar import tail
from physical_sweep import parameters, sha, utc, save

SCENARIOS=list(IDS)
VARIANTS=("pure","fixed","dynamic")
BASE=pd.read_csv(COLD/"cri/monthly_components.csv",parse_dates=["date"],float_precision="round_trip").set_index("date")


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


def climate(case,events):
    base=BASE.copy()
    data=events[events.profile.eq("full_defence")].copy()
    hist=data[data.catalog=="hist"].groupby(["year","month"]).total.sum()
    keys=pd.MultiIndex.from_arrays((base.index.year,base.index.month))
    base["loss_C"]=hist.reindex(keys,fill_value=0.).to_numpy()
    opt={k:case[k] for k in ("alpha","kappa","w") if k in case}
    h=climate_history(base,opt)
    projection=data[data.catalog=="synth"].rename(columns={"total":"total_cny"}).assign(configuration="C")
    cat=Catalog(projection,"full","C")
    paths={}
    for key,drift in zip(SCENARIOS,(1.,1.25,2.)):
        paths[key],_=simulate(h,opt,cat,key,drift,1.,0.)
    return h.cri_index,paths


def analysis(key,case,physical,base_dir,folder,signature):
    directory=folder/key;directory.mkdir(parents=True,exist_ok=True)
    paths=["endpoints.csv","district.csv"]
    completed=directory/"receipt.json"
    physical_signature=sha(base_dir/"receipt.json")
    if completed.exists():
        previous=json.loads(completed.read_text(encoding="utf8"))
        if (previous["signature"]==signature and previous["physical_receipt"]==physical_signature and
            all(sha(directory/p)==previous["outputs"][p] for p in paths)):
            return
    start=utc()
    city=pd.read_parquet(base_dir/"events.parquet")
    district=pd.read_csv(base_dir/"district.csv")
    base=district[district.scenario_id==IDS["baseline"]]
    total=base.groupby("profile").total.sum()
    wind=base.groupby("profile").wind.sum()
    A=total.nodef
    index,path=climate(case,city)
    past,future=climate_tail(city)
    histories,h_paths,fit=housing(case,past,future)
    target_sample=pd.DataFrame({"CRI":index,**histories}).dropna()
    rows=[]
    for variant in VARIANTS:
        x=target_sample.CRI.to_numpy();y=target_sample[variant].to_numpy()
        empirical=spearmanr(x,y).statistic
        target=case.get("rho",empirical)
        month_codes=target_sample.index.to_period("M").asi8
        take=calendar_blocks(month_codes,12)
        ci=np.quantile(corr(x[take],y[take],"spearman"),[.025,.975])
        previous=np.sqrt(index.dropna().iloc[-1]*histories[variant].dropna().iloc[-1])
        for sc in SCENARIOS:
            c=path[sc][:500];h=h_paths[variant,sc][:500]
            pair,reached,status,_=map_paths(c.mean(axis=1),h.mean(axis=1),target)
            assert status=="matched"
            joined=np.sqrt(c[:,-1]*h[pair,-1])
            result=np.quantile(joined,[.1,.5,.9])
            rows.append(dict(parameter=key,scenario=sc,variant=variant,n=500,history_months=len(x),
                EAL_A_CNY2019=A,EAL_B_CNY2019=total.coastal_crest_only,EAL_C_CNY2019=total.full_defence,
                A_wind_share=wind.nodef/A,AC_reduction_share=1-total.full_defence/A,
                legacy_adjusted_EAL_A=base[base.profile=="nodef"].legacy_annual_adjusted_total.sum(),
                CRI_2023=index.dropna().iloc[-1],HSI_2023=histories[variant].dropna().iloc[-1],CCHI_2023=previous,
                CRI_2050=np.median(c[:,-1]),HSI_2050=np.median(h[:,-1]),CCHI_2050=result[1],CCHI_p10=result[0],CCHI_p90=result[2],
                change_from_2023_pct=(result[1]/previous-1)*100,
                empirical_rho=empirical,rho_ci025=ci[0],rho_ci975=ci[1],target_rho=target,achieved_rho=reached))
    frame=pd.DataFrame(rows)
    base2050=frame[frame.scenario=="baseline"].set_index("variant").CCHI_2050
    frame["change_from_2050_baseline_pct"]=(frame.CCHI_2050/frame.variant.map(base2050)-1)*100
    frame.to_csv(directory/"endpoints.csv",index=False)
    district.to_csv(directory/"district.csv",index=False)
    save(completed,dict(key=key,start=start,end=utc(),exit_code=0,effective_options=case,
            physical_case=physical,physical_receipt=physical_signature,signature=signature,
            conditional_diffusion_parameters=fit.tolist(),outputs={p:sha(directory/p) for p in paths}))
    print(key,len(frame),flush=True)


def run(args):
    settings=json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]
    folder=args.out.resolve();folder.mkdir(parents=True,exist_ok=True)
    bounds=[Path(__file__),HERE/"physical_sweep.py",ROOT/"config/sensitivity_sweep.json",COLD/"cri/monthly_components.csv",
            STAGE/"cri/history.py",STAGE/"cri/inputs.py",STAGE/"cri/projection.py",STAGE/"cchi/build.py",
            STAGE/"cchi/history.py",STAGE/"hsi/housing_model.py",STAGE/"hsi/build_cvar.py"]
    from housing_model import PRICE
    bounds.append(PRICE)
    deps={p.relative_to(ROOT).as_posix():sha(p) for p in bounds}
    signature=hashlib.sha256(json.dumps(deps,sort_keys=True).encode()).hexdigest()
    save(folder/"inputs.json",deps)
    physical_names=set(parameters())
    queue=[("central",{},"central")]
    for row in settings:
        name=row["id"]
        levels=row.get("values",row.get("values_tuples"))
        for i,v in enumerate(levels):
            key=f"{name}__{i}"
            if key in physical_names:
                queue.append((key,{},key));continue
            if name=="CFI_WEIGHT_SLA":
                opt={"w":[v,*([(1-v)/3]*3)]}
            else:
                opt={{"HP_LAMBDA":"lambda","VOLATILITY_WINDOW":"window","CRI_EWMA_ALPHA":"alpha",
                      "CRI_DAMAGE_KAPPA":"kappa","CFCI_TARGET_RHO":"rho","FRI_WEIGHT_GAP":"weights"}[name]:v}
            queue.append((key,opt,"central"))
    for key,case,phys in queue:
        if args.only and key not in args.only:continue
        source=args.physical.resolve()/phys
        analysis(key,case,phys,source,folder,signature)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--only",nargs="+")
    ap.add_argument("--physical",type=Path,default=PHYSICAL)
    ap.add_argument("--out",type=Path,default=HERE/"results/index")
    run(ap.parse_args())
