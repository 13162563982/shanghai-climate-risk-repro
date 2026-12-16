"""Origin-specific log-price and price-only HSI forecasts. Keep row-level prices private."""
import argparse
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.stats import norm

from model_io import HERE, OUT, PRICE, digest, load_housing, point_metrics, store_csv, write_json

house = load_housing()
HORIZONS = (1,3,6,12)


@lru_cache(maxsize=256)
def last_hp_weights(n):
    impulse = np.zeros(n)
    impulse[-1] = 1
    return house.hp(impulse)


def housing_index(hist,paths,point):
    """Observe HSI on actual or simulated prices with the same origin-frozen means."""
    price=hist.price.to_numpy()
    usable=hist.dropna(subset=["gap","vol"])
    scales=usable[["gap","vol"]].mean()
    historical=.5*(hist.gap/scales.gap + hist.vol/scales.vol)
    hsi_base=historical.rolling(12,min_periods=6).mean().dropna().iloc[0]
    n,k=paths.shape
    coefficients=np.zeros((len(price)+k,k))
    for t in range(k):
        i=len(price)+t+1
        coefficients[:i,t]=last_hp_weights(i)
    trends=price@coefficients[:len(price)]+paths@coefficients[len(price):]
    gaps=np.abs(paths/trends-1)
    prices_with_lags=np.column_stack((np.broadcast_to(price[-12:],(n,12)),paths))
    vol=sliding_window_view(np.diff(np.log(prices_with_lags),axis=1),12,axis=1).std(axis=2,ddof=1)
    raw=.5*(gaps/scales.gap+vol/scales.vol)
    joined=np.column_stack((np.broadcast_to(historical.iloc[-11:].to_numpy(),(n,11)),raw))
    observed=100*sliding_window_view(joined,12,axis=1).mean(axis=2)/hsi_base
    if not np.isfinite(observed).all():
        raise ValueError(f"Nonfinite HSI at {point}")
    return observed


def run(out,private):
    prices=house.read_prices()
    # Causal full-sample calculation is checked against separate prefix-only reconstruction.
    full=house.features(prices)
    models=("selected_diffusion","last_price","historical_drift")
    records=[]
    for origin in prices.loc["2016-12":"2025-05"].index:
        start = prices.index.get_loc(origin)+1
        periods=min(12,len(prices)-start)
        hist=house.features(prices.iloc[:start])
        np.testing.assert_allclose(hist.trend,full.trend.iloc[:start],rtol=0,atol=0)
        valid=hist.dropna(subset=["x","r"])
        fitted,_=house.null_fit(valid.x.to_numpy(),valid.r.to_numpy())
        growth=hist.trend_change.dropna().iloc[-60:].mean()
        level=hist.price.iloc[-1]
        base=np.log(level)
        origin_feature=np.log(hist.trend.iloc[-1]/level)
        obs_price=prices.iloc[start:start+periods]
        obs_hsi=housing_index(hist,obs_price.to_numpy()[None,:],origin)[0]
        n_paths=2048
        basis_eps=np.random.default_rng(np.random.SeedSequence([42,730,start])).normal(size=(n_paths,periods))
        refitted_resid=valid.r.to_numpy()-fitted[0]-fitted[1]*valid.x.to_numpy()
        np.testing.assert_allclose(fitted[2],np.sqrt(np.mean(refitted_resid**2)),rtol=1e-8)
        for name in models:
            mu,theta,sigma=fitted[:3]
            if name!="selected_diffusion":
                mu=0. if name=="last_price" else valid.r.mean()
                theta=0.
                sigma=np.sqrt(np.mean((valid.r-mu)**2))
            # Closed form for log-price conditional on the deterministic projected trend.
            # HSI is nonlinear and is evaluated separately on complete simulated paths.
            expectation=base
            var=0.
            log_state=np.full(n_paths,base)
            trend=np.log(hist.trend.iloc[-1])
            sim=np.empty_like(basis_eps)
            points=[]
            for n in range(periods):
                expectation=(1-theta)*expectation+mu+theta*trend
                var=(1-theta)**2*var+sigma**2
                log_state=(1-theta)*log_state+mu+theta*trend+sigma*basis_eps[:,n]
                sim[:,n]=np.exp(log_state)
                points.append((expectation,*(expectation+norm.ppf([.1,.9])*np.sqrt(var))))
                trend+=growth
            np.testing.assert_allclose(points[0][0],base+mu+theta*origin_feature,atol=1e-13)
            index=housing_index(hist,sim,origin)
            for step in HORIZONS:
                if step>periods:continue
                target=obs_price.index[step-1]
                # Split by BOTH target and origin. Cross-boundary retrospective folds
                # are excluded so that the advertised holdout begins at the frozen origin.
                period="development" if target<=pd.Timestamp("2023-12-01") else "holdout"
                if period=="holdout" and origin<pd.Timestamp("2023-12-01"):continue
                px,plo,phi=points[step-1]
                ilo,imid,ihi=np.quantile(index[:,step-1],[.1,.5,.9])
                for measure,pred,lo,hi,actual in [
                    ("log_price",px,plo,phi,np.log(obs_price.iloc[step-1])),
                    ("pure_HSI",imid,ilo,ihi,obs_hsi[step-1])
                ]:
                    records.append(dict(origin=origin.date(),target=target.date(),period=period,horizon=step,
                                    outcome=measure,model=name,observed=actual,predicted=pred,
                                    lower80=lo,upper80=hi,training_months=start))
    rows=pd.DataFrame(records)
    keys=["period","horizon","outcome","model"]
    summary=pd.DataFrame([{**dict(zip(keys,k)),**point_metrics(g)} for k,g in rows.groupby(keys)])
    own=summary.query("period=='holdout' and horizon==1 and outcome=='log_price'").set_index("model")
    assert own.loc["selected_diffusion","n"]==18 and own.loc["selected_diffusion","covered80"]==13
    np.testing.assert_allclose(own.loc["selected_diffusion","rmse"],.03142333837,rtol=1e-8)
    np.testing.assert_allclose(own.loc["last_price","rmse"],.0291886897,rtol=1e-8)
    # The 18 fixed-origin forecasts use the actual fitted model simulator's 1000 324-month draws.
    hist=house.features(prices.loc[:"2023-12"])
    x=hist.dropna(subset=["x","r"])
    fit,_=house.null_fit(x.x.to_numpy(),x.r.to_numpy())
    actual=prices.loc["2024-01":"2025-06"]
    fixed=[]
    for model in models:
        p=fit.copy()
        if model!="selected_diffusion":
            p[0]=0 if model=="last_price" else x.r.mean()
            p[1]=0.
            p[2]=np.sqrt(np.mean((x.r-p[0])**2))
        sample,_,_=house.draw_prices(p,hist.price.iloc[-1],hist.trend.iloc[-1],hist.trend_change.dropna().iloc[-60:].mean(),324)
        logs=np.log(sample[:,:18]); n=len(actual)
        point=logs.mean(axis=0) if model=="selected_diffusion" else np.log(hist.price.iloc[-1])+p[0]*np.arange(1,n+1)
        lo,hi=np.quantile(logs,[.1,.9],axis=0)
        f=pd.DataFrame(dict(predicted=point,lower80=lo,upper80=hi,observed=np.log(actual)))
        fixed.append(dict(model=model,origin="2023-12-01",target_first="2024-01-01",target_last="2025-06-01",outcome="log_price",**point_metrics(f)))
    assert fixed[0]["covered80"]==4
    store_csv(pd.DataFrame(fixed),out/"housing_fixed_18.csv")
    store_csv(summary,out/"housing_rolling_scores.csv")
    store_csv(rows,private/"housing_rolling_predictions.csv")
    write_json(out/"housing_score_receipt.json",dict(source_sha256=digest(PRICE),source_type="retrospective author listing-price snapshot; original vintages unavailable",
        code_sha256=digest(__file__),n_predictions=len(rows),periods={"development":"2017-01 to 2023-12 targets","holdout":"targets 2024-01 to 2025-06, origin no earlier than 2023-12"},
        modes="expanding origin; origin step monthly, target-specific n; recent-price and fitted drift comparators share the same targets, data cut and price units",
        HSI="origin mean gap/vol and first valid smoothed base; trailing windows throughout; simulated path median/80% bands. Actual HSI recalculated in each frozen scale.",
        origin_normalization="causal HP, 12 monthly returns; identical training history for all three methods",
        fixed="diffusion original 1000 projected paths, log mean; naive exact conditional log mean, intervals simulated with the same original paths",
        holdout_status="New multi-horizon comparisons are retrospective and do not reselect the model.",
        disclosure="Prediction and observation rows can reconstruct the licensed price series and belong in the private workspace only."))
    print(summary.query("period=='holdout' and outcome=='log_price'").to_string(index=False),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=OUT);p.add_argument("--private",type=Path,default=HERE/"internal")
    a=p.parse_args();run(a.out,a.private)
