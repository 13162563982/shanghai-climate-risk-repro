"""Refit housing models, bootstrap uncertainty, select from pre-2024 data, then score holdout."""
import json
import os
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import gaussian_kde, norm
from numba import set_num_threads
from housing_model import (HSI, FIG, BASE_SEED, NAMES, ORIGINS, read_prices, features, sessions,
                           fit, conditional_quantiles, nll_one, draw_prices)
from housing_bootstrap import moving_block_weights, resample, lr_trials, hp_end_weights

def evaluate(out):
    data=pd.DataFrame(out)
    rows=[]
    for (period,model,mode),g in data.groupby(["period","model","mode"]):
        d=g.actual_log_price-g.pred_log_price
        rows.append(dict(period=period,model=model,mode=mode,n=len(g),
                         mean_log_score=g.log_score.mean(),rmse_log=np.sqrt((d*d).mean()),mae_log=d.abs().mean(),
                         interval80_coverage=((g.actual_log_price>=g.log_p10)&(g.actual_log_price<=g.log_p90)).mean()))
    return data,pd.DataFrame(rows)

def rolling(prices,start,end,period):
    output=[]
    f=features(prices)
    for target in pd.date_range(start,end,freq="MS"):
        before=f.loc[f.index<target].dropna(subset=["x","r"])
        x,y=before.x.to_numpy(),before.r.to_numpy()
        q0,q1,_,_,_=fit(x,y)
        row=f.loc[target];last=np.log(prices.loc[:target].iloc[-2])
        for name,p in [("diffusion",q0),("jump",q1)]:
            point=last+p[0]+p[1]*row.x+p[3]*p[4]
            low,high=last+conditional_quantiles(p,row.x)
            output.append(dict(period=period,mode="rolling_one_step",model=name,target=target,estimated_through=before.index[-1],
                               actual_log_price=np.log(row.price),pred_log_price=point,log_p10=low,log_p90=high,
                               log_score=-nll_one(p,row.x,row.r),observed_price=row.price))
    return output

def bootstrap_sample(prices,origin,excluded,idx):
    f,t,x,y=sessions(prices,origin,excluded)
    null,jump,ll0,ll1,stable=fit(x,y,starts=4)
    rng=np.random.default_rng(np.random.SeedSequence([BASE_SEED,510,idx]))
    first=np.zeros(len(t))
    prev=None
    for i,date in enumerate(t.index):
        if prev is None or date!=prev+pd.DateOffset(months=1):
            first[i]=f.price.loc[date-pd.DateOffset(months=1)]
        prev=date
    draws=rng.standard_normal((999,len(t)))
    trials=lr_trials(draws,first,null,jump,hp_end_weights(len(t)+1))
    stat=2*(ll1-ll0)
    pvalue=(1+int((trials[:,0]>=stat-1e-9).sum()))/(len(trials)+1)
    tests=dict(origin=origin,exclude_pandemic=excluded,n=len(t),ll0=ll0,ll1=ll1,lr=stat,p_boot=pvalue,
               parametric_bootstrap_n=len(trials),lr_zero_boot_fraction=float((trials[:,0]<1e-6).mean()),
               lr_solver_converged_fraction=float(trials[:,1].mean()),
               alternative_optimizer_verified=bool(stable),significant=bool(pvalue<.05))
    params=[];audit=[]
    params_est=dict(diffusion=null,jump=jump)
    for length in [12,6,24]:
        w=moving_block_weights(t.index,length,2000,rng)
        draws=resample(x,y,w,jump)
        if not np.isfinite(draws).all():raise ValueError("Non-finite bootstrap fit")
        audit.append(dict(origin=origin,exclude_pandemic=excluded,block_months=length,
                           n_pairs=len(y),replicates=len(draws),optimizer_converged_fraction=draws[:,13].mean(),
                           boundary_zero_rate_fraction=float(((draws[:,9]<=1.01e-5)&(draws[:,13]>0)).mean()),
                           unresolved_numerical_fits=int((draws[:,13]==0).sum()),
                           effective_block_shortened_for_short_segment=bool(length>18 and excluded and origin[:4]=="2025")))
        for mi,(name,estimate) in enumerate(params_est.items()):
            for j,param in enumerate(NAMES):
                is_fixed=(name=="diffusion" and j>=3)
                samp=draws[:,mi*6+j]
                # Jump size parameters are unidentified when lambda=0. Do not
                # turn the zero stored for the null model into a size estimate.
                eligible=draws[:,13].astype(bool) if name=="jump" else np.ones(len(samp),dtype=bool)
                if name=="jump" and j in (4,5):eligible &= draws[:,9]>1.01e-5
                samp=samp[eligible]
                params.append(dict(origin=origin,exclude_pandemic=excluded,model=name,parameter=param,
                                   unit=["monthly log return","per month","monthly log SD","events/month","log jump","log jump SD"][j],
                                   n=len(y),estimate=estimate[j],se_boot=samp.std(ddof=1) if not is_fixed else np.nan,
                                   p025=np.quantile(samp,.025) if not is_fixed else np.nan,
                                   p975=np.quantile(samp,.975) if not is_fixed else np.nan,
                                   block_months=length,bootstrap_n=len(draws),identified_bootstrap_n=len(samp),fixed_by_model=is_fixed,
                                   boundary_estimate=(estimate[j]==0 and not is_fixed),
                                   identification="fixed" if is_fixed else ("positive rate, converged" if name=="jump" and j in (4,5) else ("converged fits, boundary retained" if name=="jump" else "full empirical bootstrap"))))
    cuts=[]
    for mult in [1.5,2.,2.5]:
        for date,z in zip(t.index,(y-y.mean())/y.std(ddof=0)):
            cuts.append(dict(origin=origin,exclude_pandemic=excluded,threshold_sd=mult,date=date,z=z,
                             flagged=bool(abs(z)>mult),rule="absolute return minus sample mean, divided by sample population SD"))
    print("FIT",origin,excluded,tests,"block convergence",[round(a["optimizer_converged_fraction"],3) for a in audit],flush=True)
    return params,tests,audit,cuts,params_est

def main():
    set_num_threads(min(12,int(os.environ.get("NUMBA_NUM_THREADS","12"))))
    prices=read_prices()
    # This split is immutable. The 18 held-out prices are accessed for scoring
    # only after writing the primary selection object to disk.
    prior=prices.loc[:"2023"]
    dev=rolling(prior,"2017-01-01","2023-12-01","pre2024_validation")
    _,validation=evaluate(dev)
    score=validation.set_index("model").mean_log_score
    stat_rows=[];param_rows=[];audits=[];flag_rows=[]; estimates={}
    for idx,(origin,exclude) in enumerate(ORIGINS):
        if idx==2:
            main_test=stat_rows[0]
            won=main_test["p_boot"]<.05 and score["jump"]>score["diffusion"] and main_test["alternative_optimizer_verified"]
            selection=dict(origin="2023-12-01",training_last_month=str(prior.index[-1].date()),holdout_first="2024-01-01",
                           holdout_last="2025-06-01",development_one_step_months=84,decision_rule="parametric-null p<0.05, alternative converged, better development mean log score",
                           selected="jump" if won else "diffusion",development_mean_log_score=score.to_dict(),primary_lrt=main_test,
                           covariance="paired moving blocks; main 12 months, sensitivity 6 and 24 months; 2000 fits each",
                           currency="monthly city-level second-hand price, CNY per m²")
            (HSI/"model_selection.json").write_text(json.dumps(selection,ensure_ascii=False,indent=2),encoding="utf-8")
        p,test,a,cuts,est=bootstrap_sample(prior if idx<2 else prices,origin,exclude,idx)
        param_rows+=p;stat_rows.append(test);audits+=a;flag_rows+=cuts;estimates[origin,exclude]=est
    for name,rows in [("jump_parameters",param_rows),("likelihood_ratio",stat_rows),("bootstrap_audit",audits),("jump_thresholds",flag_rows)]:
        pd.DataFrame(rows).to_csv(HSI/(name+".csv"),index=False)
    out=dev+rolling(prices,"2024-01-01","2025-06-01","holdout")
    f=features(prior)
    for name,p in estimates["2023-12-01",False].items():
        # Use the first 18 months of the same 1000 x 324 paths sent downstream.
        sims,_,_=draw_prices(p,prior.iloc[-1],f.trend.iloc[-1],f.trend_change.dropna().iloc[-60:].mean(),324)
        logp=np.log(sims[:,:18])
        for i,(date,actual) in enumerate(prices.loc["2024":].items()):
            actual_log=np.log(actual)
            # Exact Gaussian marginal for diffusion conditional on deterministic
            # forward trend. Jump unconditional density uses fixed-bandwidth-rule KDE
            # of 1000 forecast draws (one-step jump score uses exact Poisson mixture).
            if name=="diffusion":
                phi=1-p[1]; last_p=np.log(prior.iloc[-1]);last_t=np.log(f.trend.iloc[-1]);g=f.trend_change.dropna().iloc[-60:].mean()
                for k in range(i+1): last_p=last_p+p[0]+p[1]*(last_t+k*g-last_p)
                sd=p[2]*np.sqrt(np.sum(phi**(2*np.arange(i+1))))
                predictive_log_score=float(norm.logpdf(actual_log,loc=last_p,scale=sd))
            else: predictive_log_score=float(gaussian_kde(logp[:,i],bw_method="scott").logpdf([actual_log])[0])
            out.append(dict(period="holdout",mode="fixed_origin_multi_step",model=name,target=date,estimated_through=prior.index[-1],
                            actual_log_price=np.log(actual),pred_log_price=logp[:,i].mean(),log_p10=np.quantile(logp[:,i],.1),
                            log_p90=np.quantile(logp[:,i],.9),log_score=predictive_log_score,observed_price=actual))
    detail,summary=evaluate(out)
    detail.to_csv(HSI/"out_of_sample.csv",index=False);summary.to_csv(HSI/"forecast_scores.csv",index=False)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    test=detail[(detail.period=="holdout")&(detail["mode"]=="fixed_origin_multi_step")&(detail.model==selection["selected"])]
    fig,ax=plt.subplots(figsize=(7,3.6))
    ax.fill_between(test.target,np.exp(test.log_p10),np.exp(test.log_p90),color="#b7d6e8",label="80% predictive interval")
    ax.plot(test.target,np.exp(test.pred_log_price),color="#256486",label="Fixed origin, December 2023")
    ax.plot(test.target,test.observed_price,color="#a3342b",marker=".",label="Observed")
    ax.set_ylabel("Shanghai second-hand price (CNY/m²)");ax.legend(fontsize=8);fig.tight_layout()
    fig.savefig(FIG/"hsi_holdout.png",dpi=150);plt.close(fig)

if __name__=="__main__":
    main()

