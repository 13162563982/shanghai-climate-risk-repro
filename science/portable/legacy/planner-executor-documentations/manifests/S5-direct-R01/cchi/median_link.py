"""Isolate the submitted CRI-median transmission on the revised housing index.

Starting from the same fixed-CVaR housing path, only the future CVaR series
changes. Historical normalisation and complete path pairing remain fixed.
"""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view


def run(base):
    dest=base/"cchi"
    hist=pd.read_csv(base/"hsi/monthly_components.csv",parse_dates=["date"]).set_index("date")
    cri_hist=pd.read_csv(base/"cri/monthly_components.csv",parse_dates=["date"]).set_index("date")
    fit=hist.dropna(subset=["gap","vol"])
    cmean=fit.physical.mean()
    base_dynamic=hist.raw_dynamic.rolling(12,min_periods=6).mean().dropna().iloc[0]
    cv0=hist.loc["2023-12-01","physical"]
    x0=cri_hist.loc["2023-12-01","cri_index"]
    futures=pd.read_csv(base/"hsi/cvar_future.csv",parse_dates=["date"])
    pairing=pd.read_parquet(dest/"path_pairing.parquet").query("variant=='dynamic' and pairing=='common_pure'")
    rows=[]
    for cat,suffix,col in [("full","","physical"),("asof","_asof","physical_asof")]:
        with (np.load(base/f"cri/paths{suffix}.npz") as cp, np.load(base/f"hsi/paths{suffix}.npz") as hp):
            for s in ("baseline","ssp245","ssp585"):
                sub=futures[futures.scenario==s].sort_values("date")
                for n in (500,1000):
                    x=cp[s][:n]
                    yfixed=hp[f"{s}_fixed"][:n]
                    true_y=hp[f"{s}_dynamic"][:n]
                    perm=pairing[(pairing.catalogue==cat)&(pairing.scenario==s)&(pairing.n==n)].sort_values("cri_path_id").hsi_path_id.to_numpy()
                    anchor_joint=np.sqrt(x0*hist.loc["2023-12-01","dynamic"])
                    cv_signal=np.median(x,axis=0)/x0*cv0
                    def shift(cl):
                        delta=(cl-cv0)/(3*cmean)
                        return 100/base_dynamic*sliding_window_view(np.r_[np.zeros(11),delta],12).mean(axis=1)
                    # This calculation independently reconstructs all 324 monthly movements
                    # in the revised dynamic-versus-fixed channel before using the CRI rule.
                    expected=yfixed+shift(sub[col].to_numpy())
                    physical_residual=np.max(np.abs(expected-true_y))
                    np.testing.assert_allclose(expected,true_y,rtol=3e-11,atol=1e-7)
                    for method,y in [("fixed",yfixed),("dynamic_physical",true_y),("legacy_cri_median_rule",yfixed+shift(cv_signal))]:
                        joint=np.sqrt(x*y[perm]); q=np.quantile(joint[:,-1],[.1,.5,.9])
                        for p,val in zip([.1,.5,.9],q):
                            rows.append(dict(catalogue=cat,scenario=s,n=n,variant=method,quantile=p,
                                  origin_cchi=anchor_joint,endpoint_cchi=val,
                                  endpoint_hsi=np.quantile(y[:,-1],p),check_max_physical_reconstruction_error=physical_residual))
    df=pd.DataFrame(rows)
    fixed=df[df.variant=="fixed"][["catalogue","scenario","n","quantile","endpoint_cchi","endpoint_hsi"]].rename(columns={"endpoint_cchi":"fixed_cchi","endpoint_hsi":"fixed_hsi"})
    df=df.merge(fixed,validate="many_to_one")
    df["cchi_delta_from_fixed_points"]=df.endpoint_cchi-df.fixed_cchi
    df["hsi_delta_from_fixed_points"]=df.endpoint_hsi-df.fixed_hsi
    baseline=df[df.scenario=="baseline"][["catalogue","variant","n","quantile","endpoint_cchi"]].rename(columns={"endpoint_cchi":"baseline_cchi"})
    df=df.merge(baseline,validate="many_to_one")
    df["change_sameyear_percent"]=(df.endpoint_cchi/df.baseline_cchi-1)*100
    df["change_2023_percent"]=(df.endpoint_cchi/df.origin_cchi-1)*100
    df.to_csv(dest/"cri_median_link_contrast.csv",index=False,float_format="%.15g")

