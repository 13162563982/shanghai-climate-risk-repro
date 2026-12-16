"""Rolling evaluation of the NBS price proxy using only already-published original bulletins."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import norm

from model_io import OUT, load_housing, point_metrics, store_csv, write_json, digest


def run(out):
    house=load_housing()
    path=out/"nbs_price_release_dates.csv"
    raw=pd.read_csv(path,parse_dates=["reference_month","official_release"]).sort_values("reference_month")
    assert len(raw)==43 and raw.official_release.is_monotonic_increasing and not raw.reference_month.duplicated().any()
    if not pd.DatetimeIndex(raw.reference_month).equals(pd.date_range(raw.reference_month.min(),periods=len(raw),freq="MS")):
        raise ValueError("Original dated bulletins are not contiguous")
    q=raw.set_index("reference_month")
    prices=pd.Series(100*np.r_[1.,np.cumprod(q.mom_percent.to_numpy()[1:]/100)],index=q.index)
    points=[];cutoffs=[]
    for origin in pd.date_range("2023-12-31","2025-06-30",freq="ME"):
        available=q[q.official_release<=origin]
        x=prices.loc[available.index]
        if len(x)<24:continue
        f=house.features(x);est=f.dropna(subset=["x","r"])
        p,_=house.null_fit(est.x.to_numpy(),est.r.to_numpy())
        latest=x.index[-1]
        cutoffs.append(dict(origin=origin.date(),latest_reference=latest.date(),last_source_release=available.official_release.iloc[-1].date(),
                            count=len(x),drift=p[0],theta=p[1],sigma=p[2],latest_bulletin_sha=available.source_sha256.iloc[-1]))
        for model in ("selected_family_diffusion","random_walk","random_walk_drift"):
            mu,b,s=p[:3]
            if model!="selected_family_diffusion":
                mu=est.r.mean() if model=="random_walk_drift" else 0.
                b=0.;s=np.sqrt(np.mean((est.r-mu)**2))
            state=np.log(x.iloc[-1]); trend=np.log(f.trend.iloc[-1]);growth=f.trend_change.dropna().iloc[-60:].mean();var=0.
            for h in range(1,13):
                state=(1-b)*state+mu+b*trend
                var=(1-b)**2*var+s*s
                trend+=growth
                target=latest+pd.offsets.MonthBegin(h)
                if h not in (1,3,6,12) or target not in q.index:continue
                published=q.at[target,"official_release"]
                assert published>origin and target>latest
                lo,hi=state+norm.ppf([.1,.9])*np.sqrt(var)
                points.append(dict(origin=origin.date(),last_observed_reference=latest.date(),horizon_from_last_published_reference=h,
                        target_reference=target.date(),target_release=published.date(),model=model,training_months=len(x),
                        observed=np.log(prices.at[target]),predicted=state,lower80=lo,upper80=hi,source_sha=q.at[target,"source_sha256"]))
    rows=pd.DataFrame(points)
    cols=["horizon_from_last_published_reference","model"]
    scores=pd.DataFrame([{**dict(zip(cols,k)),**point_metrics(g)} for k,g in rows.groupby(cols)])
    store_csv(pd.DataFrame(cutoffs),out/"dated_NBS_origins.csv")
    store_csv(scores,out/"dated_NBS_housing_scores.csv")
    write_json(out/"dated_NBS_housing_receipt.json",dict(rows=len(rows),origins=rows.origin.nunique(),code=digest(__file__),official_source_inputs=digest(path),
        policy="Decision date is actual calendar month-end; only original NBS bulletins already released are used for estimation. First score at Dec 31 2023 uses 24 original verified releases from Dec 2021 to Nov 2023; December 2023 target was unavailable until Jan 17 2024.",
        definition="NBS second-hand transaction-price index, changes compounded from Dec 2021=100. Horizons measured from last released reference month. Min 24 reference months; scoring stops at last verified Jun 2025 target.",
        limitation="A separate short-sample price-proxy test. Candidates were specified in 2026; it is not evidence of a pre-registered 2023 forecast or the skill of the building loss model."))


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--out",type=Path,default=OUT);run(ap.parse_args().out)
