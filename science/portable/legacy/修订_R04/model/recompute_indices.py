"""Recompute the R03 comparator and the Shanghai dynamic E/V climate and housing indices offline."""
from pathlib import Path
from itertools import permutations
import json
import os
import sys

for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
R03 = ROOT / "终审_R03"
OUT = HERE.parent / "results"
DATA = ROOT / "data/external_scenarios"
GEO = DATA / "shanghai"
os.environ["SHANGHAI_PROJECT_ROOT"] = str(ROOT)
os.environ["S5_OUT"] = str(HERE / ".cache")
sys.path.insert(0,str(R03/"indices"))
import numpy as np
import pandas as pd
import scipy
from scipy.stats import pearsonr, spearmanr
from numpy.lib.stride_tricks import sliding_window_view
from model_io import SCENARIOS, MONTHLY, PRICE, store_csv, digest, write_json
import projections as p
import index_kernels as k

OPTIONS = ("pure","fixed","dynamic")
BRANCHES = ("r03","hazard_only","fixed_ev","dynamic_ev","luh2_sensitivity")
SEEDS = (42,1501,2843,4181,7907)
DATES = pd.date_range("2024-01","2050-12",freq="MS")
EVENTS = R03/"physical/results/cases/central/events.parquet"
OBS = R03/"observations/results/annual_diagnostic.csv"


def read_inputs():
    """Fail before computing if original bytes or the accepted annual input changed."""
    manifest = DATA/"source_manifest.json"
    validation = GEO/"validation_receipt.json"
    annual_file = GEO/"annual_inputs.csv"
    if not all(f.is_file() for f in (manifest,validation,annual_file)):
        raise FileNotFoundError("Four-source geography acceptance and annual inputs are required.")
    receipt = json.loads(validation.read_text("utf8"))
    if receipt["status"]!="passed" or digest(annual_file)!=receipt["annual_sha256"] or digest(manifest)!=receipt["raw_manifest_sha256"]:
        raise ValueError("Annual input or source manifest disagrees with the geography acceptance")
    sources = json.loads(manifest.read_text("utf8"))
    if len(sources)!=4 or len({s["filename"] for s in sources})!=4:
        raise ValueError("Expected four distinct source objects")
    for s in sources:
        path=DATA/s["path"]
        if not path.is_file() or path.stat().st_size!=s["bytes"] or digest(path)!=s["sha256"]:
            raise ValueError(f"Source integrity failed: {path}")
    geo = pd.read_csv(annual_file)
    if set(geo.scenario)!=set(SCENARIOS) or len(geo)!=174:
        raise ValueError("Expected 58 annual records for each of three scenarios")
    if geo.duplicated(["scenario","year"]).any():
        raise ValueError("Duplicate geography scenario/years")
    required={"population","isr","isr_luh2"}
    if not required.issubset(geo): raise ValueError("Annual geography column contract")
    expected=set(range(1993,2051))
    for key in SCENARIOS:
        g=geo[geo.scenario==key].set_index("year")
        if set(g.index)!=expected or not (g.population>0).all() or not g.isr.between(0,1).all() or not g.isr_luh2.between(0,1).all():
            raise ValueError(f"Invalid annual inputs for {key}")
    return geo, {str(f.relative_to(ROOT)):digest(f) for f in (manifest,validation,annual_file,MONTHLY,EVENTS,OBS,PRICE)}


def shapley(h):
    # Use every month pairing as in the R03 index. Their means yield the actual
    # June six-month and December twelve-month endpoints with all factors switched.
    cols=["H","E","V","D"]
    ar=h[cols].to_numpy()
    start=ar[:6]
    scale=np.prod(start,axis=1).mean()
    rows=[]
    orders=list(permutations(range(4)))
    for i in range(5,len(ar)):
        end=ar[max(0,i-11):i+1]
        before=np.repeat(start,len(end),axis=0)
        after=np.tile(end,(len(start),1))
        values=[100*np.prod(np.where([(mask>>j)&1 for j in range(4)],after,before),axis=1).mean()/scale for mask in range(16)]
        phi=np.zeros(4)
        for order in orders:
            mask=0
            for j in order:
                new=mask | (1<<j)
                phi[j]+=(values[new]-values[mask])/24.
                mask=new
        np.testing.assert_allclose(phi.sum()+100,h.cri_index.iloc[i],atol=1e-9)
        rows.append(dict(date=h.index[i],CRI=values[-1],**dict(zip(cols,phi)),only_EV=values[6],only_HD=values[9],only_H=values[1]))
    return pd.DataFrame(rows)


def history_outputs(old,h):
    both={"r03":old,"dynamic_ev":h}
    diagnostic = pd.read_csv(OBS).query("profile=='full_defence'").set_index("year")
    assert diagnostic.index.is_unique and len(diagnostic)==29
    yr=diagnostic[["surge_observation_cny2019","official_status","official_surge_diagnostic_eligible"]].copy()
    frames=[]; totals=[]; attributions=[]; metrics=[]
    for branch,hist in both.items():
        sh=shapley(hist)
        sh.insert(0,"branch",branch);attributions.append(sh)
        last=sh.iloc[-1]
        for component in "HEVD":
            totals.append(dict(branch=branch,component=component,points=last[component],percent=100*last[component]/(last.CRI-100)))
        row=hist.copy().reset_index(names="date")
        row.insert(0,"branch",branch);frames.append(row)
        nofeed=hist.cri_raw/hist.D
        nf=100*nofeed.rolling(12,min_periods=6).mean()/nofeed.iloc[:6].mean()
        series=dict(CRI=hist.cri_index,CRI_no_feedback=nf,H=hist.H)
        for name,s in series.items():
            a=s.groupby(s.index.year).mean()
            yr[f"{branch}_{name}_mean"]=a
            sel=yr.loc[yr.official_surge_diagnostic_eligible].copy()
            x=sel[f"{branch}_{name}_mean"]; y=sel.surge_observation_cny2019
            assert len(x)==18 and y.eq(0).sum()==6 and y.notna().all()
            metrics.append(dict(branch=branch,statistic=name+"_mean",n=len(x),positive=int((y>0).sum()),explicit_or_documented_zero=int((y==0).sum()),pearson=pearsonr(x,y).statistic,spearman=spearmanr(x,y).statistic))
    assert abs(metrics[0]["spearman"]+.5938997208949546)<1e-11
    observed=yr[yr.official_surge_diagnostic_eligible].copy()
    sensitivity=[]
    for branch in both:
        for label,part in [("documented_amount",observed),("strictly_positive",observed[observed.surge_observation_cny2019>0]),
                           ("1995_2014",observed.loc[:2014]),("2015_2023",observed.loc[2015:])]:
            x=part[f"{branch}_CRI_mean"];y=part.surge_observation_cny2019
            z=np.log1p(y)
            time=part.index.to_numpy()-part.index.min()
            xres=x-np.polyval(np.polyfit(time,x,1),time)
            zres=z-np.polyval(np.polyfit(time,z,1),time)
            sensitivity.append(dict(branch=branch,sample=label,n=len(part),pearson_raw=pearsonr(x,y).statistic,
                spearman_raw=spearmanr(x,y).statistic,pearson_log1p=pearsonr(x,z).statistic,
                pearson_linear_detrend_log1p=pearsonr(xres,zres).statistic))
    return {"history.csv":pd.concat(frames),"history_attribution.csv":pd.DataFrame(totals),"history_shapley_monthly.csv":pd.concat(attributions),"annual_bulletin.csv":yr.reset_index(),"bulletin_correlations.csv":pd.DataFrame(metrics),"bulletin_sensitivity.csv":pd.DataFrame(sensitivity)}


def association(h,histories):
    common=pd.DataFrame({"CRI":h.cri_index,**histories}).dropna()
    expected=pd.date_range("2011-12","2023-12",freq="MS")
    assert common.index.equals(expected)
    t=np.arange(len(common))
    detrended=common-np.array([np.polyval(np.polyfit(t,common[column],1),t) for column in common]).T
    stats=[]
    for kind,frame in [("level",common),("monthly_log_change",np.log(common).diff().dropna()),("detrended",detrended)]:
        blocks=k.calendar_blocks(frame.index.to_period("M").asi8,12)
        for v in OPTIONS:
            rho=spearmanr(frame.CRI,frame[v]).statistic
            lo,hi=np.quantile(k.corr(frame.CRI.to_numpy()[blocks],frame[v].to_numpy()[blocks],"spearman"),[.025,.975])
            stats.append(dict(variant=v,transform=kind,n=len(frame),rho=rho,ci025=lo,ci975=hi))
    return common,pd.DataFrame(stats)


def scenario_paths(h,old,annual,cat,scenario,drift,branches=BRANCHES):
    """Carry the exact R03 hazards and common, seed-specific event innovations across branches."""
    (hazard,old_e,old_v),_=k.diffuse(old,len(DATES),drift)
    losses=cat.sample(scenario,len(DATES),1.,0.)
    mx=old.reference_ewma_max.iloc[-1]
    ewma=k.ewma(np.log1p(losses/old.reference_monthly_loss.iloc[-1]),.85,old.ewma_raw.iloc[-1])
    damage=1+.5*np.clip(ewma/mx,0,1)
    a=annual.set_index("year").sort_index()
    nodraw_e=a.loc[DATES.year,"population"].to_numpy()/a.population.loc[1993]
    main_v=a.loc[DATES.year,"isr"].to_numpy()/a.isr.loc[1993]
    alt_v=a.loc[DATES.year,"isr_luh2"].to_numpy()/a.isr.loc[1993]
    scenarios=[
        ("r03",old,old_e,old_v,damage),("hazard_only",h,h.E.iloc[-1],h.V.iloc[-1],h.D.iloc[-1]),
        ("fixed_ev",h,h.E.iloc[-1],h.V.iloc[-1],damage),("dynamic_ev",h,nodraw_e,main_v,damage),
        ("luh2_sensitivity",h,nodraw_e,alt_v,damage)]
    for name,history,e,v,d in scenarios:
        if name not in branches:continue
        raw=hazard*e*v*d
        warm=np.broadcast_to(history.cri_raw.to_numpy()[-11:],(len(hazard),11))
        c=100*sliding_window_view(np.column_stack((warm,raw)),12,axis=1).mean(axis=2)/history["rolling"].iloc[5]
        yield name,c


def records(c,housing,history_cri,history_hsi,rho,tag,dump_monthly):
    n=tag["n_paths"];C=c[:n];H=housing[:n]
    perm,achieved,status,_=k.map_paths(C.mean(axis=1),H.mean(axis=1),rho)
    if status!="matched":raise ValueError(str(tag)+status)
    J=np.sqrt(C*H[perm])
    initial=np.sqrt(history_cri*history_hsi)
    row={**tag,"CRI_2023":history_cri,"HSI_2023":history_hsi,"CCHI_2023":initial,"target_rho":rho,"achieved_rho":achieved}
    monthly=[]
    for name,arr in (("CRI",C),("HSI",H),("CCHI",J)):
        val=np.quantile(arr[:,-1],[.1,.5,.9])
        for suffix,number in zip(("p10","p50","p90"),val):row[name+"_"+suffix]=number
        if dump_monthly:
            qs=np.quantile(arr,[.1,.5,.9],axis=0)
            monthly.append(pd.DataFrame(dict(**tag,date=DATES,index=name,p10=qs[0],p50=qs[1],p90=qs[2])))
    return row,monthly


def housing_controls(h,old,geo,cat,past,future):
    """Refresh the manuscript's independent-price and common-hazard-drift comparisons."""
    p.change_seed(42)
    base_reader=k.read_prices
    rows=[];associations=[]
    for control in ["neutral_hazard_drift","NBS_linked_price"]:
        try:
            if control=="NBS_linked_price":k.read_prices=p.read_nbs
            k.price_drivers.cache_clear()
            histories,sims,_=k.housing({},past,future)
            _,assoc=association(h,histories)
            assoc.insert(0,"branch",control)
            associations.append(assoc)
            target=assoc[assoc["transform"]=="level"].set_index("variant").rho.to_dict()
            for sc,default in zip(SCENARIOS,(1.,1.25,2.)):
                drift=1. if control=="neutral_hazard_drift" else default
                _,c=next(scenario_paths(h,old,geo[geo.scenario==sc],cat,sc,drift,branches=("dynamic_ev",)))
                for v in OPTIONS:
                    tag=dict(seed=42,n_paths=500,branch=control,scenario=sc,variant=v)
                    row,_=records(c,sims[v,sc],h.cri_index.iloc[-1],histories[v].dropna().iloc[-1],target[v],tag,False)
                    rows.append(row)
        finally:
            k.read_prices=base_reader
            k.price_drivers.cache_clear()
    return rows,pd.concat(associations)


def run():
    geo,hashes=read_inputs()
    OUT.mkdir(exist_ok=True)
    frozen_meta=json.loads((R03/"indices/results/cases/42_asof/central/receipt.json").read_text("utf8"))
    if digest(EVENTS)!=frozen_meta["physical_input"]:
        raise ValueError("R03 fixed-portfolio event table differs from the as-of run")
    index_inputs=json.loads((R03/"indices/results/index_inputs.json").read_text("utf8"))
    for source in (MONTHLY,PRICE,R03/"indices/projections.py",R03/"indices/index_kernels.py"):
        if digest(source)!=index_inputs[source.name]:
            raise ValueError(f"R03 published index source changed: {source.name}")
    base=pd.read_csv(MONTHLY,index_col=0,parse_dates=[0],float_precision="round_trip")
    events=pd.read_parquet(EVENTS)
    old=p.history(base,events,{})
    ref=geo[geo.scenario=="baseline"].set_index("year")
    b=base.copy()
    for code,col in [("E","population"),("V","isr")]:
        b[code]=ref.loc[b.index.year,col].to_numpy()/ref.loc[1993,col]
    for key in SCENARIOS:
        alt=geo[geo.scenario==key].set_index("year")
        np.testing.assert_allclose(ref.loc[:2023,["population","isr"]],alt.loc[:2023,["population","isr"]])
        np.testing.assert_allclose([ref.loc[2023,"isr"]],[alt.loc[2023,"isr_luh2"]])
    h=p.history(b,events,{})
    files=history_outputs(old,h)
    projected=events.query("profile=='full_defence' and catalog=='synth'").rename(columns={"total":"total_cny"}).assign(configuration="C")
    cat=k.Catalog(projected,"asof","C")
    past,future=k.climate_tail(events[events.parent_event_key.str[:4].astype(int)<=2023])
    rows=[];monthly=[];targets={}
    for seed in SEEDS:
        p.change_seed(seed)
        histories,sims,_=k.housing({},past,future)
        if seed==42:
            associations=[];joint_history=[]
            for kind,hist in [("r03",old),("dynamic_ev",h)]:
                common,assn=association(hist,histories);assn.insert(0,"branch",kind)
                associations.append(assn)
                common=common.copy()
                for v in OPTIONS:common["CCHI_"+v]=np.sqrt(common.CRI*common[v])
                common.insert(0,"branch",kind);joint_history.append(common.reset_index(names="date"))
                targets[kind]=assn[assn["transform"].eq("level")].set_index("variant").rho.to_dict()
            files["historical_association.csv"]=pd.concat(associations)
            files["historical_housing.csv"]=pd.concat(joint_history)
        for sc,drift in zip(SCENARIOS,(1.,1.25,2.)):
            annual=geo[geo.scenario==sc]
            for branch,C in scenario_paths(h,old,annual,cat,sc,drift):
                anchor=old if branch=="r03" else h
                dep=targets["r03" if branch=="r03" else "dynamic_ev"]
                for v in OPTIONS:
                    for n in ((500,1000) if seed==42 else (1000,)):
                        tag=dict(seed=seed,n_paths=n,branch=branch,scenario=sc,variant=v)
                        row,frames=records(C,sims[v,sc],anchor.cri_index.iloc[-1],histories[v].dropna().iloc[-1],dep[v],tag,seed==42 and n==500)
                        rows.append(row);monthly.extend(frames)
        print(f"Finished seed {seed}",flush=True)
    controls,control_assoc=housing_controls(h,old,geo,cat,past,future)
    files["historical_association.csv"]=pd.concat([files["historical_association.csv"],control_assoc])
    ep=pd.DataFrame(rows+controls)
    for index in ("CRI","HSI","CCHI"):
        median=ep[index+"_p50"]
        kcols=["seed","n_paths","branch","variant"]
        refs=ep[ep.scenario=="baseline"].set_index(kcols)[index+"_p50"]
        aligned=refs.reindex(pd.MultiIndex.from_frame(ep[kcols])).to_numpy()
        ep[index+"_from_2023_pct"]=100*(median/ep[index+"_2023"]-1)
        ep[index+"_from_sameyear_pct"]=100*(median/aligned-1)
    files["endpoints.csv"]=ep
    files["monthly_quantiles.csv"]=pd.concat(monthly,ignore_index=True)
    actual=ep.query("seed==42 and branch=='r03'").set_index(["scenario","variant","n_paths"]).sort_index()
    frozen=pd.read_csv(R03/"indices/results/cases/42_asof/central/endpoints.csv").set_index(actual.index.names).sort_index()
    cols=[i+"_"+q for i in ("CRI","HSI","CCHI") for q in ("2023","p10","p50","p90")]+["achieved_rho","target_rho"]
    np.testing.assert_allclose(actual[cols],frozen[cols],rtol=5e-9,atol=1e-7)
    validation=(actual[cols]-frozen[cols]).abs().max().to_dict()
    joint_months=files["monthly_quantiles.csv"]
    monthly_terminal=joint_months[joint_months.date==DATES[-1]]
    for idx,g in monthly_terminal.groupby("index"):
        keys=["seed","n_paths","branch","scenario","variant"]
        check=g.merge(ep,on=keys,validate="one_to_one")
        for q in ("p10","p50","p90"):
            np.testing.assert_allclose(check[q],check[idx+"_"+q],rtol=1e-12)
    for idx in ("CRI","HSI","CCHI"):
        if not ((ep[idx+"_p10"]<=ep[idx+"_p50"]) & (ep[idx+"_p50"]<=ep[idx+"_p90"])).all():
            raise ValueError("Non-monotone quantile")
    if ep[cols[:12]].isna().any().any():raise ValueError("A reported endpoint is missing")
    for name,frame in files.items():store_csv(frame,OUT/name)
    hashes.update({str(f.relative_to(ROOT)):digest(f) for f in (Path(__file__),R03/"indices/projections.py",R03/"indices/index_kernels.py",R03/"indices/model_io.py")})
    write_json(OUT/"model_receipt.json",dict(source_hashes=hashes,outputs={n:digest(OUT/n) for n in files},r03_max_absolute_reproduction_error=validation,scenarios=list(SCENARIOS),branches=BRANCHES,seeds=SEEDS,portfolio="R03 full_defence direct building losses, 2019 CNY, fixed historical portfolio",packages={"python":sys.version,"numpy":np.__version__,"pandas":pd.__version__,"scipy":scipy.__version__}))
    print(ep.query("seed==42 and n_paths==500 and variant=='pure'")[["branch","scenario","CRI_2023","CRI_p50","CCHI_p50"]].to_string(index=False),flush=True)

if __name__=="__main__":
    run()

