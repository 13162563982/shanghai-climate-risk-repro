"""Compute the R03 joint-index endpoints from actual per-event R03 outputs."""
import argparse
import hashlib
import json
import platform
import time
from pathlib import Path

import numpy as np
import pandas as pd
import scipy
from scipy.stats import spearmanr

from model_io import HERE, LAND, MONTHLY, NBS, OUT, PRICE, ROOT, SCENARIOS, STAGE, digest, load_housing, store_csv, write_json
import index_kernels as k

VARIANTS=("pure","fixed","dynamic")
MAIN=HERE.parent/"physical/results/cases"


def change_seed(seed):
    k.BASE_SEED=seed
    k.price_drivers.cache_clear()
    k.Catalog.draws.cache_clear()


def protocol():
    rows=json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]
    queue=[("central",{},"central")]
    renamed={"HP_LAMBDA":"lambda","VOLATILITY_WINDOW":"window","CRI_EWMA_ALPHA":"alpha",
             "CRI_DAMAGE_KAPPA":"kappa","CFCI_TARGET_RHO":"rho","FRI_WEIGHT_GAP":"weights"}
    for row in rows:
        name=row["id"]
        for i,v in enumerate(row.get("values",row.get("values_tuples"))):
            key=f"{name}__{i}"
            if name=="CFI_WEIGHT_SLA":opt={"w":[v,*([(1-v)/3]*3)]}
            elif name in renamed:opt={renamed[name]:v}
            else:
                queue.append((key,{},key));continue
            queue.append((key,opt,"central"))
    return queue


def history(base,events,opt):
    group=events.query("profile=='full_defence' and catalog=='hist' and scenario_id=='hist_replay'")
    annual=group.groupby(["year","month"]).total.sum()
    x=base.copy()
    x["loss_C"]=annual.reindex(pd.MultiIndex.from_arrays((x.index.year,x.index.month)),fill_value=0).to_numpy()
    return k.history(x,opt)


def scenario_eal(events,view):
    d=events[events.catalog.eq("synth")].copy()
    if view=="asof":d=d[d.parent_event_key.str[:4].astype(int)<=2023]
    years=79 if view=="asof" else 81
    d["eal"]=d.total/(11*years)
    return d.groupby(["scenario_id","profile"]).eal.sum()


def alt_land(base,kind):
    annual=base.groupby(base.index.year).first()
    x=annual.loc[2020,"isr"]
    if kind=="land_cover_observed":
        esri=pd.read_csv(LAND,index_col="year").built_share_of_valid_domain
        post=x*(esri.loc[2021:2023]/esri.loc[2020])
    else:
        slope=(x-annual.loc[2015,"isr"])/5
        post=pd.Series([x+(y-2020)*slope for y in (2021,2022,2023)],index=[2021,2022,2023])
    annual.loc[post.index,"isr"]=post
    span=(x-annual.at[1993,"isr"])/(annual.at[2020,"V"]-annual.at[1993,"V"])
    origin=x-(annual.at[2020,"V"]-.5)*span
    scaled=.5+.5*(annual.isr-origin)/(annual.isr.max()-origin)
    base=base.copy();base["V"]=scaled.reindex(base.index.year).to_numpy()
    return base


def read_nbs():
    q=pd.read_csv(NBS,parse_dates=["month"]).set_index("month").matched_mom
    return pd.Series(100*np.exp(np.r_[0,np.cumsum(np.log(q.to_numpy()[1:]/100))]),index=q.index,name="price")


def run_case(events,base,name,opt,view,ns,record=False):
    opt=dict(opt)
    dates=pd.date_range("2024-01","2050-12",freq="MS")
    h=history(base,events,opt)
    eal=scenario_eal(events,view)
    projected=events.query("profile=='full_defence' and catalog=='synth'").rename(columns={"total":"total_cny"}).assign(configuration="C")
    # The archived kernels check the original 1/891 input weight on the untruncated
    # physical catalogue before resetting the as-of weights to 1/(79*11).
    cat=k.Catalog(projected,view,"C")
    crop=events if view=="full" else events[events.parent_event_key.str[:4].astype(int)<=2023]
    past,future=k.climate_tail(crop)
    if opt.get("tail_origin_support"):
        recent=crop[crop.parent_event_key.str[:4].astype(int)>=2019]
        _,future=k.climate_tail(recent)
    climates={};parameter_rows=[]
    for key,drift in zip(SCENARIOS,opt.get("drifts",(1.,1.25,2.))):
        source="baseline" if opt.get("constant_severity") else key
        climates[key],pars=k.simulate(h,opt,cat,source,drift,1.,0.)
        pars["seed_root"]=k.BASE_SEED
        parameter_rows.append(dict(case=name,view=view,scenario=key,**pars))
    histories,sims,_=k.housing(opt,past,future)
    common=pd.DataFrame({"CRI":h.cri_index,**histories}).dropna()
    anchor=h.cri_index.iloc[-1]
    if len(common)<24:raise ValueError("Insufficient common monthly observations")
    hist_rows=common.reset_index(names="date") if record else None
    outputs=[];monthly=[]; history_assn=[]
    for v in VARIANTS:
        rho=float(spearmanr(common.CRI,common[v]).statistic)
        target=opt.get("rho",rho)
        idx=k.calendar_blocks(common.index.to_period("M").asi8,12)
        intervals=np.quantile(k.corr(common.CRI.to_numpy()[idx],common[v].to_numpy()[idx],"spearman"),[.025,.975])
        if record:
            for kind,z in [("level",common[["CRI",v]]),("monthly_log_change",np.log(common[["CRI",v]]).diff().dropna())]:
                draws=k.calendar_blocks(z.index.to_period("M").asi8,12)
                values=k.corr(z.CRI.to_numpy()[draws],z[v].to_numpy()[draws],"spearman")
                history_assn.append(dict(case=name,view=view,variant=v,transform=kind,months=len(z),rho=spearmanr(z.CRI,z[v]).statistic,
                                    ci025=np.nanquantile(values,.025),ci975=np.nanquantile(values,.975)))
        initial=np.sqrt(anchor*histories[v].dropna().iloc[-1])
        for sc,sid in SCENARIOS.items():
            for n in ns:
                C=climates[sc][:n];H=sims[v,sc][:n]
                perm,achieved,status,_=k.map_paths(C.mean(axis=1),H.mean(axis=1),target)
                if status!="matched":raise ValueError(status)
                J=np.sqrt(C*H[perm])
                np.testing.assert_allclose(np.log(J[:,-1]/initial),.5*(np.log(C[:,-1]/anchor)+np.log(H[perm,-1]/histories[v].dropna().iloc[-1])),atol=1e-12)
                row=dict(case=name,view=view,seed=k.BASE_SEED,n_paths=n,scenario=sc,variant=v,parents=cat.count//11,members=cat.count,
                         annual_parent_rate=cat.freq*cat.count,CRI_2023=anchor,HSI_2023=histories[v].dropna().iloc[-1],CCHI_2023=initial,
                         target_rho=target,observed_rho=rho,achieved_rho=achieved,ci025=intervals[0],ci975=intervals[1],common_months=len(common))
                for outkey,x in [("CRI",C),("HSI",H),("CCHI",J)]:
                    qs=np.quantile(x[:,-1],[.1,.5,.9])
                    for q,value in zip(("p10","p50","p90"),qs):row[outkey+"_"+q]=value
                    if record and n==500:
                        qs=np.quantile(x,[.1,.5,.9],axis=0).T
                        monthly.append(pd.DataFrame(dict(date=dates,case=name,view=view,scenario=sc,variant=v,index=outkey,p10=qs[:,0],p50=qs[:,1],p90=qs[:,2])))
                for pro,cfg in [("A","nodef"),("B","coastal_crest_only"),("C","full_defence")]:
                    row["present_EAL_"+pro]=eal.loc[(SCENARIOS["baseline"],cfg)]
                    row["scenario_EAL_"+pro]=eal.loc[(sid,cfg)]
                row["change_from_2023_pct"]=100*(row["CCHI_p50"]/initial-1)
                outputs.append(row)
    df=pd.DataFrame(outputs)
    for (_,n),g in df.groupby(["variant","n_paths"]):
        pb=g.loc[g.scenario=="baseline","CCHI_p50"].item()
        df.loc[g.index,"change_from_sameyear_pct"]=100*(g.CCHI_p50/pb-1)
    return df,pd.concat(monthly,ignore_index=True) if monthly else None,hist_rows,parameter_rows,history_assn


def execute(args):
    base=pd.read_csv(MONTHLY,index_col=0,parse_dates=[0],float_precision="round_trip")
    dependencies={p.name:digest(p) for p in [Path(__file__),HERE/"index_kernels.py",HERE/"model_io.py",STAGE/"hsi/housing_model.py",MONTHLY,PRICE,NBS,LAND,ROOT/"config/sensitivity_sweep.json"]}
    dependencies["software"]=[platform.python_version(),np.__version__,pd.__version__,scipy.__version__]
    entries=protocol()
    if args.mode=="contrasts":
        entries=[("NBS_linked_price",{},"central"),("land_cover_observed",{},"central"),("land_recent_trend",{},"central"),
                 ("neutral_hazard_drift",{"drifts":(1,1,1)},"central"),("fixed_loss_severity",{"constant_severity":True},"central"),
                 ("tail_origin_support",{"tail_origin_support":True},"central")]
    elif args.mode=="central":entries=entries[:1]
    elif args.mode=="structural":
        entries=[(p.parent.name,{},p.parent.name) for p in sorted(args.physical.glob("*/events.parquet")) if p.parent.name not in {n for n,_,_ in entries}]
    if args.only:entries=[e for e in entries if e[0] in args.only]
    if not entries:raise ValueError("No selected cases")
    out=args.out.resolve()
    for seed in args.seeds:
        change_seed(seed)
        for name,opt,physical in entries:
            source=args.physical/physical/"events.parquet"
            parent_receipt=source.with_name("receipt.json")
            phys=json.loads(parent_receipt.read_text(encoding="utf-8"))
            source_hash=digest(source)
            assert source_hash==phys["outputs"]["events.parquet"]
            if name=="NBS_linked_price":k.read_prices=read_nbs;k.price_drivers.cache_clear()
            for view in args.views:
                casefolder=out/"cases"/f"{seed}_{view}"/name
                checkpoint=casefolder/"receipt.json"
                ns=[500,1000] if name=="central" else [500]
                record=(name=="central" and seed==42)
                signature=hashlib.sha256(json.dumps([dependencies,source_hash,phys["input_signature"],opt,view,seed,ns],sort_keys=True).encode()).hexdigest()
                if checkpoint.exists():
                    meta=json.loads(checkpoint.read_text(encoding="utf-8"))
                    if meta["signature"]==signature and all((casefolder/p).is_file() and digest(casefolder/p)==sha for p,sha in meta["outputs"].items()):continue
                started=time.time()
                effective=alt_land(base,name) if name.startswith("land_") else base
                values=run_case(pd.read_parquet(source),effective,name,opt,view,ns,record)
                frame,monthly,hist,pars,assn=values
                files={"endpoints.csv":frame}
                if record:
                    files.update({"monthly_quantiles.csv":monthly,"historical_indices.csv":hist,"conditional_parameters.csv":pd.DataFrame(pars),
                                  "observed_association.csv":pd.DataFrame(assn)})
                for p,f in files.items():store_csv(f,casefolder/p)
                write_json(checkpoint,dict(case=name,view=view,seed=seed,signature=signature,physical_input=source_hash,
                    physical_parameter_input=phys["input_signature"],options=opt,rows=len(frame),seconds=time.time()-started,
                    outputs={p:digest(casefolder/p) for p in files}))
                print(seed,view,name,len(frame),flush=True)
            if name=="NBS_linked_price":
                k.read_prices=lambda:load_housing().read_prices()
                k.price_drivers.cache_clear()
    write_json(out/"index_inputs.json",dependencies)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--physical",type=Path,default=MAIN)
    p.add_argument("--out",type=Path,default=OUT);p.add_argument("--mode",choices=["central","sweep","contrasts","structural"],default="central")
    p.add_argument("--only",nargs="+");p.add_argument("--seeds",type=int,nargs="+",default=[42])
    p.add_argument("--views",nargs="+",choices=["asof","full"],default=["asof","full"])
    a=p.parse_args();execute(a)
