"""Paired monthly association statistics on contiguous calendar blocks."""
from __future__ import annotations

import hashlib
import numpy as np
import pandas as pd
from scipy.stats import rankdata
from statsmodels.stats.diagnostic import acorr_ljungbox


VARIANTS = ("pure", "dynamic", "fixed", "removed")
BOOT_N = 2000
BLOCKS = (6, 12, 24)


def seed_for(*parts):
    name = "/".join(map(str, parts)).encode("utf-8")
    return int.from_bytes(hashlib.sha256(b"SH-NH-S5-42/" + name).digest()[:8], "little")


def corr(x, y, method, axis=-1):
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if method == "spearman":
        x, y = rankdata(x, axis=axis), rankdata(y, axis=axis)
    xc, yc = x - np.mean(x, axis=axis, keepdims=True), y - np.mean(y, axis=axis, keepdims=True)
    denom = np.sqrt(np.sum(xc**2, axis=axis) * np.sum(yc**2, axis=axis))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.sum(xc * yc, axis=axis) / denom


def calendar_blocks(months, block, replicas=BOOT_N):
    """Moving-block bootstrap. Sample source blocks only if all source months are consecutive."""
    months = np.asarray(months, dtype=int)
    n = len(months)
    if n < block:
        return None
    starts = np.where(months[block-1:] - months[:n-block+1] == block-1)[0]
    if len(starts) == 0:
        return None
    rng = np.random.default_rng(seed_for("history", block, months.tobytes().hex()))
    sampled = rng.choice(starts, size=(replicas, int(np.ceil(n / block))))
    return (sampled[:, :, None] + np.arange(block)).reshape(replicas, -1)[:, :n]


def transform_panel(frame, transformation):
    if transformation == "level":
        return frame
    if transformation == "delta_log":
        good = frame.index.to_series().diff().dt.days.between(28,31).to_numpy()
        if (frame <= 0).any().any():
            raise ValueError("Non-positive index in monthly log change")
        out = np.log(frame).diff()
        return out.loc[good].dropna()
    if transformation == "detrended":
        # Controls a linear calendar trend, including actual elapsed time over gaps.
        months = frame.index.to_period("M").asi8
        design = np.column_stack([np.ones(len(months)), months - np.mean(months)])
        betas = np.linalg.lstsq(design, frame.to_numpy(), rcond=None)[0]
        return pd.DataFrame(frame.to_numpy()-design@betas, index=frame.index, columns=frame.columns)
    raise ValueError(transformation)


def read_history(base):
    def load(path, cols):
        df = pd.read_csv(path, parse_dates=["date"], usecols=["date", *cols]).set_index("date")
        if not df.index.is_unique or not df.index.is_monotonic_increasing or not (df.index.day == 1).all():
            raise ValueError("Duplicate or unordered months: " + str(path))
        return df.loc[:"2023-12-01"]
    cri = load(base/"cri/monthly_components.csv", ["cri_index"])
    hsi = load(base/"hsi/monthly_components.csv", list(VARIANTS))
    joint = cri.join(hsi, how="inner").loc["2011-01-01":"2023-12-01"]
    complete = joint.dropna()
    if len(complete) < 24 or complete.index[-1] != pd.Timestamp("2023-12-01"):
        raise ValueError("Insufficient common months, or missing 2023-12 anchor")
    if not np.isfinite(complete).all().all() or (complete<=0).any().any():
        raise ValueError("Non-positive or nonfinite historical value")
    np.testing.assert_allclose(complete.pure, complete.removed, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(complete.dynamic, complete.fixed, rtol=1e-12, atol=1e-9)
    for v in VARIANTS:
        joint[f"cchi_{v}"] = np.sqrt(joint.cri_index * joint[v])
    return joint


def summarise_boot(values):
    values = np.asarray(values)
    finite = values[np.isfinite(values)]
    if len(finite) == 0:
        return np.nan, np.nan, np.nan, 0
    ci = np.quantile(finite, [.025,.975])
    return ci[0], ci[1], finite.std(ddof=1) if len(finite)>1 else np.nan, len(finite)


def run_history(joint, dest):
    """The shared complete-month sample isolates the change from adding CVaR."""
    df=joint[["cri_index",*VARIANTS]].dropna()
    joint.rename_axis("date").to_csv(dest/"historical_indices.csv", float_format="%.15g")
    samples = [("full",df), ("without_2020_2023",df.loc[df.index.year<2020])]
    for year in sorted(set(df.index.year)):
        samples.append((f"omit_{year}", df.loc[df.index.year!=year]))
    results, serial, comparisons=[],[],[]
    aliases={"pure":("pure","removed"),"dynamic":("dynamic","fixed")}
    for sample,frame in samples:
        for kind in ("level","delta_log","detrended"):
            transformed=transform_panel(frame,kind)
            months=transformed.index.to_period("M").asi8
            x=transformed.cri_index.to_numpy()
            if len(x)<2: continue
            header=dict(sample=sample,transformation=kind,n=len(x),
                        start=transformed.index[0].strftime("%Y-%m"),end=transformed.index[-1].strftime("%Y-%m"))
            estimates={(m,v):corr(x,transformed[v].to_numpy(),m)
                       for v in aliases for m in ("spearman","pearson")}
            for b in BLOCKS:
                take=calendar_blocks(months,b)
                distributions={}
                for v, variants in aliases.items():
                    yy=transformed[v].to_numpy()
                    for method in ("spearman","pearson"):
                        dist=np.array([]) if take is None else corr(x[take], yy[take], method)
                        distributions[(method,v)] = dist
                        low,high,se,nboot=summarise_boot(dist)
                        for variant in variants:
                            results.append(dict(**header,variant=variant,method=method,estimate=estimates[method,v],
                                        block_months=b,bootstrap_replicates=nboot,ci025=low,ci975=high,se=se,
                                        reason="" if nboot==BOOT_N else "insufficient contiguous blocks or constant replicate"))
                for method in ("spearman","pearson"):
                    delta=distributions[method,"dynamic"]-distributions[method,"pure"]
                    low,high,se,nboot=summarise_boot(delta)
                    comparisons.append(dict(**header,method=method,block_months=b,n_boot=nboot,
                        dynamic_minus_pure=estimates[method,"dynamic"]-estimates[method,"pure"],
                        ci025=low,ci975=high,se=se))
            if sample in ("full","without_2020_2023"):
                breaks=np.flatnonzero(np.diff(months)!=1)+1
                for indices in np.split(np.arange(len(months)),breaks):
                    if len(indices)<2: continue
                    for v in ("cri_index","pure","dynamic"):
                        series=transformed[v].to_numpy()[indices]
                        for lag in (1,6,12):
                            row=dict(sample=sample,transformation=kind,variable=v,segment_n=len(indices),
                               start=transformed.index[indices[0]].strftime("%Y-%m"),end=transformed.index[indices[-1]].strftime("%Y-%m"),lag=lag)
                            row.update(acf=np.nan,ljung_box_q=np.nan,ljung_box_p=np.nan)
                            if len(series)>lag+1 and np.std(series)>0:
                                test=acorr_ljungbox(series, lags=[lag],return_df=True).iloc[0]
                                row.update(acf=corr(series[:-lag],series[lag:],"pearson"),
                                           ljung_box_q=test.lb_stat,ljung_box_p=test.lb_pvalue)
                            serial.append(row)
    deps=pd.DataFrame(results)
    for name,rows in [("historical_dependence",deps),("historical_channel_delta",pd.DataFrame(comparisons)),
                      ("serial_diagnostics",pd.DataFrame(serial))]:
        rows.to_csv(dest/f"{name}.csv",index=False,float_format="%.15g")
    return deps

