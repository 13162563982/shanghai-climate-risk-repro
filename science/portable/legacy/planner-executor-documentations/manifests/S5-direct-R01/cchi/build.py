"""Iman–Conover pairing of complete trajectories and the Shanghai joint index."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import warnings

import numpy as np
import pandas as pd
from scipy.stats import rankdata, spearmanr
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from history import VARIANTS, corr, read_history, run_history, seed_for
from median_link import run as compare_cri_link

SOURCE = Path(__file__).resolve().parents[1]
ROOT = SOURCE.parents[2]
DATES = pd.date_range("2024-01-01","2050-12-01",freq="MS")
SCENARIOS = ("baseline","ssp245","ssp585")
CATALOGUES = ("full","asof")
QUANTILES = (0.1,0.5,0.9)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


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


def source_paths(base,cat):
    suffix="" if cat=="full" else "_asof"
    paths=[base/f"{src}/paths{suffix}.npz" for src in ("cri","hsi")]
    with np.load(paths[0],allow_pickle=False) as source:
        c={s:source[s] for s in SCENARIOS}
    with np.load(paths[1],allow_pickle=False) as source:
        h={(s,v):source[f"{s}_{v}"] for s in SCENARIOS for v in VARIANTS}
    for a in [*c.values(),*h.values()]:
        if a.shape!=(1000,len(DATES)) or not np.isfinite(a).all() or (a<=0).any():
            raise ValueError(f"Invalid path tensor: {a.shape}")
    for s in SCENARIOS:
        np.testing.assert_array_equal(h[s,"pure"],h["baseline","pure"])
        np.testing.assert_allclose(h[s,"pure"],h[s,"removed"],rtol=1e-12,atol=1e-9)
    return c,h


def quantile_summary(panel):
    return np.quantile(panel,QUANTILES,axis=0).T


def path_bootstrap_se(vals,scenario,method):
    rng=np.random.default_rng(seed_for("endpoint_mc",len(vals),scenario,method))
    draws=rng.integers(0,len(vals),size=(2000,len(vals)))
    return np.quantile(vals[draws],QUANTILES,axis=1).std(axis=1,ddof=1)


def run_projection(base,dest,deps,hist):
    target_table=deps.query("sample=='full' and transformation=='level' and method=='spearman' and block_months==12").set_index("variant")
    projected=[]; diagnosis=[]; permutations=[]; contrasts=[]; mc=[]; step_rows=[]
    paths_out={}; mc_half={}
    for cat in CATALOGUES:
        C,H=source_paths(base,cat)
        for scenario in SCENARIOS:
            for n in (500,1000):
                c=C[scenario][:n]
                rr=c.mean(axis=1)
                anchor_c=hist.cri_index.iloc[-1]
                for variant in VARIANTS:
                    h=H[scenario,variant][:n]
                    hh=h.mean(axis=1)
                    anchor_h=hist[variant].iloc[-1]
                    anchor_joint=np.sqrt(anchor_c*anchor_h)
                    main_target=float(target_table.loc[variant,"estimate"])
                    specifications=[("own",main_target)]
                    if variant!="pure":
                        specifications.append(("common_pure",float(target_table.loc["pure","estimate"])))
                    if variant=="pure" and n==500:
                        for label,key in [("zero",0.),("ci_low",target_table.loc[variant,"ci025"]),
                                          ("ci_high",target_table.loc[variant,"ci975"]),("legacy_0358",.358)]:
                            if np.isfinite(key): specifications.append((label,float(key)))
                    for policy,target in specifications:
                        ref=H[scenario,"pure"][:n].mean(axis=1) if policy=="common_pure" else hh
                        pairing,ref_rho,status,score=map_paths(rr,ref,target)
                        achieved=float(corr(rr,hh[pairing],"spearman"))
                        # A common pairing tests channel composition while holding indices fixed.
                        if status!="matched" and len(np.unique(rr))==len(rr) and len(np.unique(ref))==len(ref):
                            raise AssertionError(f"Unmatched feasible target {cat}/{scenario}/{variant}/{policy}")
                        if policy!="common_pure" and np.isfinite(ref_rho):
                            np.testing.assert_allclose(achieved,ref_rho,rtol=0,atol=2e-12)
                        hpaired=h[pairing]
                        joint=np.sqrt(c*hpaired)
                        growth=.5*(np.log(c/anchor_c)+np.log(hpaired/anchor_h))
                        max_log_err=np.max(np.abs(np.log(joint/anchor_joint)-growth))
                        if max_log_err>1e-12: raise AssertionError("Path growth identity")
                        # Sorting path indices establishes marginal preservation at every time step.
                        np.testing.assert_array_equal(hpaired[np.argsort(pairing)],h)
                        step=corr(c,hpaired,"spearman",axis=0)
                        finite_step=step[np.isfinite(step)]
                        row=dict(catalogue=cat,scenario=scenario,variant=variant,n=n,pairing=policy)
                        for dt,r in zip(DATES,step):
                            step_rows.append(dict(**row,date=dt.strftime("%Y-%m-%d"),step_spearman=r))
                        diagnosis.append(dict(**row,observation_level_target=target,
                                    achieved_before=corr(rr,hh,"spearman"),achieved_after=achieved,
                                    target_difference=achieved-target,reference_achieved=ref_rho,
                                    target_applies_to="pure" if policy=="common_pure" else variant,
                                    score_parameter=score,status=status,
                                    undefined_step_count=len(DATES)-len(finite_step),
                                    step_mean=finite_step.mean() if len(finite_step) else np.nan,
                                    step_min=finite_step.min() if len(finite_step) else np.nan,
                                    step_max=finite_step.max() if len(finite_step) else np.nan,
                                    max_log_growth_identity_error=max_log_err))
                        perm=pd.DataFrame(dict(cri_path_id=np.arange(n),hsi_path_id=pairing,
                            cri_mean=rr,hsi_mean_before=hh,hsi_mean_after=hh[pairing]))
                        for k,val in row.items(): perm[k]=val
                        permutations.append(perm)
                        q=quantile_summary(joint)
                        proj=pd.DataFrame(q,columns=["p10","p50","p90"])
                        proj["date"]=DATES.strftime("%Y-%m-%d")
                        for k,val in row.items(): proj[k]=val
                        projected.append(proj)
                        if n==500 and (variant=="pure" and policy=="own" or policy=="common_pure"):
                            paths_out[f"{cat}_{scenario}_{variant}"]=joint
                        for index,z,anchor in [("CRI",c,anchor_c),("HSI",hpaired,anchor_h),("CCHI",joint,anchor_joint)]:
                            for p,val in zip(QUANTILES,np.quantile(z[:,-1],QUANTILES)):
                                contrasts.append(dict(**row,index=index,quantile=p,origin_2023_12=anchor,
                                        endpoint_2050_12=val,change_2023_points=val-anchor,
                                        change_2023_percent=100*(val/anchor-1)))
                        if variant=="pure" and policy=="own":
                            for index,z in [("CRI",c),("HSI",hpaired),("CCHI",joint)]:
                                endpoint=z[:,-1]
                                ses=path_bootstrap_se(endpoint,scenario,index)
                                for p,val,se in zip(QUANTILES,np.quantile(endpoint,QUANTILES),ses):
                                    mc.append(dict(**row,index=index,quantile=p,estimate=val,
                                        conditional_path_bootstrap_se=se,bootstrap_n=2000))
                                if n==1000:
                                    # Re-pair the disjoint second half independently for a sampling check.
                                    p2,_,_,_=map_paths(rr[500:],hh[500:],target)
                                    second={"CRI":c[500:,-1],"HSI":h[500:,-1],
                                       "CCHI":np.sqrt(c[500:,-1]*h[500:,-1][p2])}[index]
                                    for pp,vv in zip(QUANTILES,np.quantile(second,QUANTILES)):
                                        mc_half[(cat,scenario,index,pp)]=vv
    contrasts=pd.DataFrame(contrasts)
    join=["catalogue","variant","n","pairing","index","quantile"]
    d=contrasts.pivot(index=join,columns="scenario",values="endpoint_2050_12").rename(columns=lambda k:k+"_2050")
    contrasts=contrasts.merge(d.reset_index(),on=join,validate="many_to_one")
    contrasts["change_sameyear_points"]=contrasts.endpoint_2050_12-contrasts.baseline_2050
    contrasts["change_sameyear_percent"]=100*(contrasts.endpoint_2050_12/contrasts.baseline_2050-1)
    contrasts["ssp585_minus_ssp245_points"]=contrasts.ssp585_2050-contrasts.ssp245_2050
    contrasts["ssp585_vs_ssp245_percent"]=100*(contrasts.ssp585_2050/contrasts.ssp245_2050-1)
    mc=pd.DataFrame(mc)
    cols=["catalogue","scenario","index","quantile"]
    mcpivot=mc.pivot(index=cols,columns="n",values="estimate").rename(columns={500:"n500",1000:"n1000"})
    mc=mc.merge(mcpivot.reset_index(),on=cols,validate="many_to_one")
    mc["first500_minus_1000"]=mc.n500-mc.n1000
    mc["disjoint_second500"]= [mc_half[tuple(row)] for row in mc[cols].itertuples(index=False,name=None)]
    mc["half_difference"]=mc.n500-mc.disjoint_second500
    mc=mc.merge(contrasts.query("variant=='pure' and pairing=='own'")[cols+["n","change_sameyear_points"]],on=cols+["n"],validate="one_to_one")
    cuts=pd.DataFrame(diagnosis); projections=pd.concat(projected,ignore_index=True)
    for name,frame in [("2050_contrasts",contrasts),("mc_precision",mc),("achieved_dependence",cuts),
                       ("monthly_projection",projections),("stepwise_dependence",pd.DataFrame(step_rows))]:
        frame.to_csv(dest/f"{name}.csv",index=False,float_format="%.15g")
    pd.concat(permutations,ignore_index=True).to_parquet(dest/"path_pairing.parquet",index=False,compression="zstd")
    np.savez_compressed(dest/"cchi_paths_primary.npz", dates=DATES.strftime("%Y-%m-%d").to_numpy(dtype="U10"),**paths_out)
    # A within-scenario paired difference holds component path IDs fixed. The two-factor
    # Shapley calculation acts on scenario quantile summaries and needs no cross-SSP coupling.
    factorial=[]
    for cat in CATALOGUES:
        for s in SCENARIOS:
            for v in VARIANTS:
                a=paths_out[f"{cat}_baseline_pure"][:,-1]
                b=paths_out[f"{cat}_{s}_pure"][:,-1]
                c=paths_out[f"{cat}_baseline_{v}"][:,-1]
                d=paths_out[f"{cat}_{s}_{v}"][:,-1]
                cells=np.quantile(np.column_stack([a,b,c,d]),QUANTILES,axis=0)
                within_path_delta=np.quantile(d-b,QUANTILES)
                for i,(a0,b0,c0,d0) in enumerate(cells):
                    scenario_effect=((b0-a0)+(d0-c0))/2
                    index_effect=((c0-a0)+(d0-b0))/2
                    err=scenario_effect+index_effect-(d0-a0)
                    if abs(err)>1e-10: raise AssertionError("Quantile factorial closure")
                    factorial.append(dict(catalogue=cat,scenario=s,variant=v,n=500,quantile=QUANTILES[i],
                           baseline_pure=a0,ssp_pure=b0,baseline_variant=c0,ssp_variant=d0,
                           fixed_variant_scenario_points=d0-c0,fixed_scenario_channel_points=d0-b0,
                           paired_path_channel_delta_quantile=within_path_delta[i],
                           scenario_x_channel_interaction_points=d0-b0-c0+a0,
                           scenario_contribution_points=scenario_effect,index_definition_contribution_points=index_effect,
                           total_difference_from_2050_baseline_pure=d0-a0,closure=err))
    pd.DataFrame(factorial).to_csv(dest/"scenario_channel_effects.csv",index=False,float_format="%.15g")
    return contrasts,mc


def figures(out,deps,contrasts):
    figdir=out/"figures"; figdir.mkdir(parents=True,exist_ok=True)
    fig,ax=plt.subplots(figsize=(7.5,4.1))
    rows=deps.query("sample=='full' and block_months==12 and method=='spearman' and variant in ['pure','dynamic']")
    for off,(v,color,legend) in enumerate([("pure","#2c6684","Housing only"),("dynamic","#be7041","Housing + physical CVaR")]):
        rr=rows[rows.variant==v].set_index("transformation").loc[["level","delta_log","detrended"]]
        y=np.arange(3)+.15*(off-.5)
        ax.hlines(y,rr.ci025,rr.ci975,color=color,lw=2)
        ax.scatter(rr.estimate,y,color=color,label=legend,zorder=3)
    ax.axvline(0,color=".4",lw=.8); ax.set_yticks(range(3),["Index levels","Monthly log changes","Detrended levels"])
    ax.invert_yaxis();ax.set_xlabel("Historical Spearman correlation (95% moving-block interval)")
    ax.legend(frameon=False,loc="lower center",bbox_to_anchor=(.5,1.01),ncol=2);ax.spines[["top","right"]].set_visible(False)
    fig.tight_layout();fig.savefig(figdir/"cchi_historical_dependence.png",dpi=160);plt.close(fig)
    fig,axes=plt.subplots(1,2,figsize=(9.5,4.1),sharey=True)
    rr=contrasts.query("n==500 and catalogue=='full' and pairing=='own' and variant=='pure' and quantile==0.5")
    labels=["CRI","Housing-only HSI","CCHI"]
    for ax,col,title in zip(axes,["change_2023_percent","change_sameyear_percent"],["vs. December 2023","vs. 2050 baseline"]):
        for i,(s,color,name) in enumerate([("ssp245","#2c6684","SSP2-4.5"),("ssp585","#ba633f","SSP5-8.5")]):
            values=rr[rr.scenario==s].set_index("index").loc[["CRI","HSI","CCHI"],col]
            ax.bar(np.arange(3)+.17*(2*i-1),values,.32,color=color,label=name)
        ax.axhline(0,lw=.8,color=".3");ax.set_xticks(range(3),labels,rotation=15,ha="right")
        ax.set_title(title);ax.spines[["top","right"]].set_visible(False)
    axes[0].set_ylabel("Change in December 2050 median (%)");axes[0].legend(frameon=False)
    fig.tight_layout();fig.savefig(figdir/"cchi_2050_denominators.png",dpi=160);plt.close(fig)


def self_test():
    rng=np.random.default_rng(54321)
    x,y=rng.normal(size=(2,500))
    for target in (-.99,-.65,-.1,0,.36,.8,.99):
        p,r,s,_=map_paths(x,y,target)
        assert abs(spearmanr(x,y[p]).statistic-target)<=.01 and s=="matched"
    p,r,s,_=map_paths(x,x,.323)
    assert abs(spearmanr(x,x[p]).statistic-.323)<=.01
    assert map_paths(x,np.ones_like(x),0)[2]=="constant_path_mean"
    print("PASS: fixed-marginal IC ranks, ties, constant and collinear paths.")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--self-test",action="store_true")
    args=parser.parse_args()
    if args.self_test: self_test();return
    base=Path(os.environ.get("S5_OUT",SOURCE)).resolve()
    dest=base/"cchi";dest.mkdir(parents=True,exist_ok=True)
    hist=read_history(base)
    deps=run_history(hist,dest)
    contrasts,mc=run_projection(base,dest,deps,hist)
    compare_cri_link(base)
    figures(base,deps,contrasts)
    inputs=[f"{m}/{f}" for m in ("hsi","cri") for f in ("monthly_components.csv","paths.npz","paths_asof.npz")]
    metadata=dict(origin="2023-12",projection_months=324,primary_n=500,precision_n=1000,
         historical_overlap=int(hist.loc[:,["cri_index",*VARIANTS]].dropna().shape[0]),
         seed=42,source_sha256={f:sha(base/f) for f in inputs},
         joint_index="sqrt(CRI*HSI), quantiles after whole-path pairing",
         dependence_target="Monthly historical level Spearman; imposed on simulated means, not validated future temporal dependence.",
         block_uncertainty="2,000 paired empirical moving-block resamples of contiguous months; percentile intervals; eligible block starts within each contiguous segment.",
         mc_uncertainty="Endpoint percentile bootstrap is conditional on fitted model and achieved pairing. Second disjoint half is independently re-paired.",
         variant_rule="own uses each variant's historical target. common_pure preserves corresponding pure HSI path mapping.",
         date_alignment="Each model's 324 columns follow monthly 2024-01 to 2050-12; historical December 2023 level is separately supplied.",
         limits="Dependence in path means is a scenario assumption. Probability intervals do not cover model-form or source uncertainty.")
    (dest/"calculation_record.json").write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print("CCHI complete:",metadata["historical_overlap"],"common months,",len(contrasts),"index endpoint rows")


if __name__=="__main__":
    main()

