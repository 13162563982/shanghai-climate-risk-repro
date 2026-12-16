"""R05 supplementary index experiments from frozen inputs."""
from __future__ import annotations

import argparse
from pathlib import Path

import indices as shared

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.stats import kendalltau, spearmanr

ROOT = Path(__file__).resolve().parents[1]
SEEDS = (42, 1501, 2843, 4181, 7907)
MUIFA = "2022247N26147"
DEFAULT = dict(hazard="broad", weights=(.25,)*4, smoothing=12, alpha=.85, feedback=.5,
               base_month=6, clip=True)


def save(df, path):
    df.to_csv(path, index=False, float_format="%.11g", encoding="utf-8-sig")


def case_settings(legacy):
    import json

    items = [("central", {})]
    items += [("no_heat", dict(hazard="no_heat", weights=(1/3,1/3,1/3,0))),
              ("marine_wind_emphasis", dict(weights=(.35,.35,.20,.10))),
              ("TC_frequency_wind", dict(hazard="tc_frequency_wind", base_month=60)),
              ("TC_frequency", dict(hazard="tc_frequency", base_month=60)),
              ("TC_peak_wind", dict(hazard="tc_peak_wind", base_month=60)),
              ("base_dec1993", dict(base_month=12)),
              ("base_1993_1997", dict(base_month=60)),
              ("no_feedback_cap", dict(clip=False))]
    items.extend((f"smooth_{value}", dict(smoothing=value)) for value in (6,18,24))
    grid_path = legacy / "config/sensitivity_sweep.json"
    sweeps = {p["id"]:p for p in json.loads(grid_path.read_text(encoding="utf-8-sig"))["sweeps"]}
    for name, key in (("CRI_EWMA_ALPHA","alpha"),("CRI_DAMAGE_KAPPA","feedback"),("CFI_WEIGHT_SLA","weights")):
        for value in sweeps[name]["values"]:
            option = (value,*[(1-value)/3]*3) if key=="weights" else value
            items.append((f"{key}_{value:g}", {key:option}))
    return {name: {**DEFAULT, **options} for name, options in items}


def monthly_tc(legacy, idx):
    tracks = pd.read_csv(legacy / "planner-executor-documentations/manifests/S3-direct-R01/catalog/catalog_events.csv")
    tracks = tracks[tracks.catalog.eq("hist")].copy()
    tracks["date"] = pd.to_datetime(tracks.nearest_utc,utc=True).dt.tz_convert(None).dt.to_period("M").dt.to_timestamp()
    tracks["intensity"] = tracks.in_domain_peak_ms
    group = tracks[tracks.date.isin(idx)].groupby("date")
    number = group.size().reindex(idx,fill_value=0)
    peaks = group.intensity.max()
    if peaks.isna().any():
        raise ValueError("An observed catalogue month has no in-domain intensity. Check the missingness flag.")
    peak = peaks.reindex(idx,fill_value=0)
    def scale(x):
        maximum = x.quantile(.99)
        return (x/maximum).clip(0,1)
    return pd.DataFrame(dict(tc_parent_count=number,tc_peak_ms=peak,tc_frequency=scale(number),
                             tc_peak_wind=scale(peak),tc_frequency_wind=.5*(scale(number)+scale(peak))))


def historical(base, tc, opt):
    monthly, alpha, feedback = opt["smoothing"],opt["alpha"],opt["feedback"]
    norm = ["sla_m_norm","wind_mps_norm","precip_mm_norm","tmax_C_norm"]
    H = tc[opt["hazard"]].to_numpy() if opt["hazard"].startswith("tc_") else base[norm].to_numpy() @ opt["weights"]
    E,V,loss=(base[x].to_numpy() for x in ("E","V","loss"))
    loss_mean=loss.mean()
    raw = shared.k.ewma(np.log1p(loss/loss_mean),alpha)
    S = raw/raw.max()
    D = 1+feedback*(np.clip(S,0,1) if opt["clip"] else S)
    combined = pd.Series(H*E*V*D,index=base.index)
    periods=min(6,monthly)
    origin = combined.iloc[:opt["base_month"]].mean()
    if origin <= 0:
        raise ValueError("The fixed reference months contain no hazard and the index cannot be normalized.")
    return pd.DataFrame(dict(H=H,E=E,V=V,D=D,loss=loss,history_raw=combined,
                             weather_index=100*combined.rolling(monthly,min_periods=periods).mean()/origin,
                             no_feedback_index=100*pd.Series(H*E*V,index=base.index).rolling(monthly,min_periods=periods).mean()/
                                 np.mean((H*E*V)[:opt["base_month"]]),
                             reference_value=origin,damage_last=raw[-1],damage_max=raw.max(),damage_mean_loss=loss_mean),index=base.index)


def climate_paths(h, cat, geo, option, scenario, drift):
    H = shared.k.diffuse(h,len(shared.DATES),drift)[0][0]
    losses = cat.sample(scenario,len(shared.DATES),1.,0.)
    D = shared.k.ewma(np.log1p(losses/h.damage_mean_loss.iloc[-1]),option["alpha"],h.damage_last.iloc[-1])
    D = D/h.damage_max.iloc[-1]
    if option["clip"]:
        D = np.clip(D,0,1)
    D = 1 + option["feedback"]*D
    E,V = (geo.loc[shared.DATES.year,col].to_numpy()/geo.loc[1993,col] for col in ("population","isr"))
    window=option["smoothing"]
    pre=np.broadcast_to(h.history_raw.to_numpy()[-(window-1):], (len(H),window-1))
    return 100*sliding_window_view(np.column_stack([pre,H*E*V*D]),window,axis=1).mean(axis=2)/h.reference_value.iloc[-1]


def annual_evidence(legacy, path, cfdid):
    bulletin = pd.read_csv(path)
    if "profile" in bulletin:
        bulletin = bulletin[bulletin.profile.eq("nodef")]
    out = [dict(source="marine_bulletin_shanghai_surge_only",
                values=bulletin.set_index("year").surge_observation_cny2019)]
    t = pd.read_csv(cfdid).query("`Disaster category`=='typhoon'")
    q = t.groupby("Start year")["Direct economic losses (2023 constant prices, million CNY)"].agg(
        count="count", rows="size", total="sum")
    observed = q.loc[q["count"].eq(q.rows),"total"]
    out.append(dict(source="CFDID_Full_multisector_loss_in_2023_CNY_recorded_events_years_complete_amounts",
                    values=observed))
    return out


def evidence_tests(case, hist, archives):
    annual = hist.groupby(hist.index.year)[["weather_index","no_feedback_index","H"]].mean()
    rows = []
    for archive in archives:
        for col in annual:
            data = annual[col].to_frame("signal").join(archive["values"].rename("observed"),how="inner").dropna()
            for name, group in (("reported_amounts",data),("positive_only",data[data.observed>0]),
                                ("through_2014",data.loc[:2014]),("2015_onward",data.loc[2015:])):
                if len(group)<5 or group.observed.nunique()<2 or group.signal.nunique()<2:
                    continue
                obslog=np.log1p(group.observed)
                year=group.index.to_numpy()
                difference=group.diff().iloc[1:].loc[np.diff(year)==1]
                adjusted=np.column_stack([v-np.polyval(np.polyfit(year,v,1),year) for v in (group.signal,obslog)])
                leave=[spearmanr(g.signal,g.observed).statistic for i in group.index for g in [group.drop(i)]
                       if g.observed.nunique()>1 and g.signal.nunique()>1]
                first = (spearmanr(difference.signal,difference.observed).statistic if
                         len(difference)>=4 and difference.observed.nunique()>1 and difference.signal.nunique()>1 else np.nan)
                rows.append(dict(case=case,source=archive["source"],index_series=col,subset=name,
                                 observed_years=len(group),spearman=spearmanr(group.signal,group.observed).statistic,
                                 kendall=kendalltau(group.signal,group.observed).statistic,
                                 detrended_logloss_spearman=spearmanr(*adjusted.T).statistic,
                                 adjacent_annual_changes_n=len(difference),adjacent_changes_spearman=first,
                                 leave_one_min=min(leave,default=np.nan),leave_one_max=max(leave,default=np.nan),
                                 excluded_largest_damage_year=int(group.observed.idxmax()),
                                 excluding_largest_spearman=spearmanr(*group.drop(group.observed.idxmax()).to_numpy().T).statistic
                                 if group.drop(group.observed.idxmax()).observed.nunique()>1 else np.nan))
    return rows


def empirical_tails(events, date, window, excluded=None):
    """ES over conditional event members. Preserve zero-loss members and the shared weights."""
    sample=events.query("catalog=='synth' and profile=='full_defence' and parent_year<=2023")
    if excluded:
        sample=sample[sample.parent_event_key.ne(excluded)]
    reference=sample[sample.scenario_id.eq(shared.SCENARIOS["baseline"])].set_index("event_key").sort_index()
    clock=reference.year*12+reference.month
    reference["ratio"]=reference.residential_loss/reference.residential_exposure
    families=reference.parent_event_key
    freq=reference.frequency
    def es(ratio,mask):
        return shared.k.tail(ratio[mask].to_numpy(),freq[mask].to_numpy(),families[mask].to_numpy())
    past_series = {}
    archive_rows=[]
    for construction in ("trailing","centered_diagnostic"):
        historical_dates=pd.date_range("2010-01-01",date,freq="MS")
        records=[]
        for t in historical_dates:
            index=t.year*12+t.month
            low,high=(index-window+1,index) if construction=="trailing" else (index-(window//2-1),index+window//2)
            # A complete centered window may not extend past the frozen 2023 support.
            full = (construction=="trailing" or high<=date.year*12+date.month)
            m=clock.between(low,high)
            val=es(reference.ratio,m) if full else (np.nan,)*7
            records.append(val[0])
            archive_rows.append(dict(window=window,construction=construction,date=t.date(),excluded=excluded or "",
                                     effective_members=int(m.sum()) if full else 0,tail=val[0],complete_window=full))
        past_series[construction]=pd.Series(records,index=historical_dates).rolling(12,min_periods=6).mean()
    futures, diagnostics = {}, []
    end=date.year*12+date.month
    inc_end=np.linspace(0.,1.,len(shared.DATES))
    for support,m in (("common_recent_window",clock.between(end-window+1,end)),
                      ("full_catalogue",np.ones(len(reference),dtype=bool))):
        ref=es(reference.ratio,m)
        local={}
        for scenario,kind in shared.SCENARIOS.items():
            side=sample[sample.scenario_id.eq(kind)].set_index("event_key").loc[reference.index]
            for field in ("frequency","residential_exposure","parent_event_key"):
                np.testing.assert_array_equal(side[field],reference[field])
            final=side.residential_loss/side.residential_exposure
            report=es(final,m)
            level=ref[0]
            difference = final - reference.ratio
            increments=np.array([es(reference.ratio + t*difference,m)[0]-level for t in inc_end])
            smoothed=sliding_window_view(np.r_[np.zeros(11),increments],12).mean(axis=1)
            local[scenario]=past_series["trailing"].iloc[-1]+smoothed
            diagnostics.append(dict(window=window,support=support,excluded=excluded or "",scenario=scenario,
                                    members=int(m.sum()),families=ref[1],reference_raw_ES=ref[0],forced_raw_ES=report[0],
                                    historical_anchor=past_series["trailing"].iloc[-1],future_start=local[scenario][0],
                                    future_2050=local[scenario][-1],top_contribution_reference=ref[4],
                                    top_contribution_2050=report[4]))
        np.testing.assert_array_equal(local["baseline"],np.full(len(shared.DATES),past_series["trailing"].iloc[-1]))
        futures[support]=local
    return past_series, futures, diagnostics, archive_rows


def hsi_on_fixed_scale(pre, future_prices, tail=None, warm_tail=None, scale_tail=None, alpha=(1/3,)*3):
    k=shared.k
    p=pre.price.to_numpy()
    n,horizon=future_prices.shape
    all_values=np.concatenate([np.broadcast_to(p,(n,len(p))),future_prices],axis=1)
    weights=np.zeros((all_values.shape[1],horizon))
    for t in range(horizon):
        j=len(p)+t+1
        impulse=np.zeros(j)
        impulse[-1]=1
        weights[:j,t]=k.filter_hp(impulse,129600)
    future_gap=np.abs(future_prices/(all_values@weights)-1)
    prefix=np.broadcast_to(pre.r.to_numpy()[-11:],(n,11))
    futurer=np.diff(np.log(np.column_stack((p[-1]*np.ones(n),future_prices))),axis=1)
    vol=sliding_window_view(np.column_stack((prefix,futurer)),12,axis=1).std(axis=2,ddof=1)
    g0,v0=pre.loc[pre.vol.notna(),["gap","vol"]].mean()
    historical=(pre.gap/g0*.5+pre.vol/v0*.5)
    if tail is None:
        post=(future_gap/g0*.5+vol/v0*.5)
    else:
        h=warm_tail.reindex(pre.index)
        historical=alpha[0]*pre.gap/g0+alpha[1]*pre.vol/v0+alpha[2]*h/scale_tail
        post=alpha[0]*future_gap/g0+alpha[1]*vol/v0+alpha[2]*tail/scale_tail
    norm=historical.rolling(12,min_periods=6).mean().dropna().iloc[0]
    scored=100*sliding_window_view(np.column_stack([np.broadcast_to(historical.to_numpy()[-11:],(n,11)),post]),12,axis=1).mean(axis=2)/norm
    return scored


def housing_experiments(events, climate, cr_hist, path_count, out):
    house=shared.io.load_housing()
    all_prices=house.read_prices()
    prices=all_prices.loc[:"2023-12"]
    observed=house.features(prices)
    masked=house.features(prices,exclude=True)
    g0,v0=observed.loc[observed.vol.notna(),["gap","vol"]].mean()
    scores=[]
    refraw=.5*(observed.gap/g0+observed.vol/v0)
    norm=refraw.rolling(12,min_periods=6).mean().dropna().iloc[0]
    for label,frame in (("full",house.features(all_prices)),
                        ("exclude_2020_2023",house.features(all_prices,exclude=True))):
        r=.5*(frame.gap/g0+frame.vol/v0)
        # The index remains missing when the current observation is missing.
        index=(100*r.rolling(12,min_periods=6).mean()/norm).where(r.notna())
        scores.append(pd.DataFrame(dict(sample=label,date=index.index,HSI=index)))
    np.testing.assert_array_equal(scores[0].loc[scores[0].date.lt("2020-01"),"HSI"],
                                  scores[1].loc[scores[1].date.lt("2020-01"),"HSI"])
    assert scores[1].loc[scores[1].date.between("2020-01","2023-12"), "HSI"].isna().all()
    save(pd.concat(scores), out/"historical_pandemic_hsi.csv")
    pre=observed
    end=pd.Timestamp("2023-12-01")
    fit_cases={}
    fit_rows=[]
    for label, frame in (("full",observed),("exclude_2020_2023",masked)):
        z=frame.dropna(subset=["x","r"])
        null,jump,ll0,ll1,stable=house.fit(z.x.to_numpy(),z.r.to_numpy())
        fit_cases[label]=(null,jump,frame.trend_change.dropna().iloc[-60:].mean())
        fit_rows.append(dict(sample=label,returns=len(z),diffusion_mu=null[0],diffusion_theta=null[1],
            diffusion_sigma_month=null[2],jump_rate_month=jump[3],jump_logmean=jump[4],jump_log_sd=jump[5],
            LR=2*(ll1-ll0),optimizer_interior_success=stable))
    save(pd.DataFrame(fit_rows),out/"housing_parameter_contrasts.csv")
    reps=[]
    all_tail_records=[]
    all_diagnostics=[]
    associations=[]
    dependence=[]
    tail_scenarios={}
    base_history=None
    for window,omit in ((60,None),(36,None),(120,None),(60,MUIFA)):
        past, forecast,diag,timeline=empirical_tails(events,end,window,omit)
        all_tail_records.extend(timeline)
        all_diagnostics.extend(diag)
        if window==60 and not omit:
            base_history=past["trailing"]
        key=f"{window}m"+("_omit_muifa" if omit else "")
        tail_scenarios[key]=(past,forecast)
    save(pd.DataFrame(all_tail_records),out/"tail_window_histories.csv")
    save(pd.DataFrame(all_diagnostics),out/"tail_window_comparisons.csv")
    qidx=(.10,.50,.90)
    scale=base_history.reindex(pre.loc[pre.vol.notna()].index).mean()
    assert scale>0
    baseline_housing, _, _ = shared.k.housing({}, base_history, tail_scenarios["60m"][1]["common_recent_window"])
    reference_rho = cr_hist.corr(baseline_housing["pure"], method="spearman")
    tail_rho = cr_hist.corr(baseline_housing["dynamic"], method="spearman")
    limits = shared.correlation_controls(pd.DataFrame(dict(cri_index=cr_hist)), baseline_housing, "listing")
    limits = limits.query("segment=='all' and transform=='level' and variant=='pure' and block_months==12").iloc[0]
    for mode, (hist, forecasts) in tail_scenarios.items():
        for label, tails in hist.items():
            raw=(pre.gap/g0+pre.vol/v0+tails.reindex(pre.index)/scale)/3
            smooth=raw.rolling(12,min_periods=6).mean().where(raw.notna())
            segment=pd.concat([smooth,cr_hist],axis=1).dropna()
            matched = hist["centered_diagnostic"].dropna().index
            for date_scope, compared in (("all_available", segment),
                                         ("matched_centered_window", segment.loc[segment.index.intersection(matched)])):
                months = compared.index.to_period("M").asi8
                changes = np.log(compared).diff().iloc[1:].loc[np.diff(months) == 1]
                associations.append(dict(tail_control=mode,tail_window_type=label,date_scope=date_scope,
                    months=len(compared), rank_levels=spearmanr(*compared.to_numpy().T).statistic,
                    rank_adjacent_changes=spearmanr(*changes.to_numpy().T).statistic))
    save(pd.DataFrame(associations),out/"tail_history_associations.csv")
    for seed in SEEDS:
        shared.p.change_seed(seed)
        different_prices={}
        for key,params,drift in [("diffusion_full",fit_cases["full"][0],fit_cases["full"][2]),
                    ("diffusion_pre2020",fit_cases["exclude_2020_2023"][0],fit_cases["exclude_2020_2023"][2]),
                    ("jump_full",fit_cases["full"][1],fit_cases["full"][2]),
                    ("jump_pre2020",fit_cases["exclude_2020_2023"][1],fit_cases["exclude_2020_2023"][2])]:
            for rate in ((1.,1.1,1.2) if key.startswith("jump") else (1.,)):
                p,_,_=shared.k.draw_prices(params,pre.price.iloc[-1],pre.trend.iloc[-1],drift,len(shared.DATES),
                                             npaths=path_count,rate_multiplier=rate)
                different_prices[key, rate] = p
                housing=hsi_on_fixed_scale(pre,p)
                for scenario in shared.SCENARIOS:
                    C=climate[seed][scenario]
                    joint,achieved=pair(C,housing,reference_rho)
                    reps.append(endpoint(dict(seed=seed,scenario=scenario,case=key,rate_multiplier=rate,
                        rho_target=reference_rho,rho_achieved=achieved),C,housing,joint,qidx))
                    if key == "diffusion_full":
                        dependence.extend(tail_pairing_controls(C,housing,seed,scenario,reference_rho,limits))
        p=different_prices["diffusion_full", 1.]
        for control,(hist,forecasts) in tail_scenarios.items():
            for support, paths in forecasts.items():
                for scenario,C in climate[seed].items():
                    H=hsi_on_fixed_scale(pre,p,paths[scenario],base_history,scale)
                    J,achieved=pair(C,H,tail_rho)
                    reps.append(endpoint(dict(seed=seed,scenario=scenario,case=f"tail_{control}_{support}",
                                            rate_multiplier=1.,rho_target=tail_rho,rho_achieved=achieved),C,H,J,qidx))
    frame=pd.DataFrame(reps)
    save(add_same_year_change(frame),out/"housing_and_tail_endpoints.csv")
    save(pd.DataFrame(dependence),out/"joint_tail_pairing_controls.csv")
    forced=[]
    for key in ("jump_full", "jump_pre2020"):
        subsets=frame.loc[frame.case.eq(key)].set_index(["seed","scenario","rate_multiplier"])
        for seed in SEEDS:
            base_joint=subsets.loc[(seed,"baseline",1.),"CCHI_p50"]
            for scenario, multiplier in zip(shared.SCENARIOS,(1.,1.1,1.2)):
                row=subsets.loc[(seed,scenario,multiplier)]
                neutral=subsets.loc[(seed,scenario,1.)]
                forced.append(dict(sample=key,seed=seed,scenario=scenario,rate_multiplier=multiplier,
                    hsi_after_jump_rate_p50=row.HSI_p50,hsi_rate1_p50=neutral.HSI_p50,
                    hsi_after_jump_rate_p90=row.HSI_p90,hsi_rate1_p90=neutral.HSI_p90,
                    cchi_after_jump_rate_p50=row.CCHI_p50,cchi_rate1_p50=neutral.CCHI_p50,
                    cchi_forcing_vs_reference_pct=100*(row.CCHI_p50/base_joint-1),
                    cchi_rate1_vs_reference_pct=100*(neutral.CCHI_p50/base_joint-1),
                    cchi_rate_increment_same_climate_pct=100*(row.CCHI_p50/neutral.CCHI_p50-1)))
    p, _, _ = shared.k.draw_prices(fit_cases["full"][0],pre.price.iloc[-1],pre.trend.iloc[-1],
                                      fit_cases["full"][2],len(shared.DATES),path_count,rate_multiplier=1.0)
    p1, _, _ = shared.k.draw_prices(fit_cases["full"][0],pre.price.iloc[-1],pre.trend.iloc[-1],
                                       fit_cases["full"][2],len(shared.DATES),path_count,rate_multiplier=1.2)
    np.testing.assert_array_equal(p, p1)
    save(pd.DataFrame(forced), out/"housing_jump_rate_forcing.csv")


def pair(climate,housing,target):
    order, achieved, status, score=shared.k.map_paths(climate.mean(axis=1),housing.mean(axis=1),target)
    if status!="matched":
        raise ValueError(f"Path-mean pairing did not match {target}: {status}")
    return np.sqrt(climate*housing[order]),achieved


def tail_pairing_controls(C,H,seed,scenario,rho,limits):
    c_mean,h_mean=C.mean(axis=1),H.mean(axis=1)
    n=len(C)
    q_C,q_H=np.quantile(C[:,-1],.9),np.quantile(H[:,-1],.9)
    experiments = [(name,x,0) for name,x in (("historical",rho),("zero_rank",0.),
                    ("lower_block_interval",limits.ci025),("upper_block_interval",limits.ci975))]
    experiments.extend(("independent_permutation",None,j) for j in range(10))
    rows=[]
    for name,target,rep in experiments:
        if target is None:
            perm=np.random.default_rng(np.random.SeedSequence([seed,1302,rep])).permutation(n)
            achieved=spearmanr(c_mean,h_mean[perm]).statistic
        else:
            perm,achieved,status,_=shared.k.map_paths(c_mean,h_mean,target)
            if status!="matched":
                raise ValueError(f"Path-mean target {target} failed in {scenario}")
        # All pairing experiments preserve both marginal distributions and thresholds.
        count=np.sum((C[:,-1]>q_C)&(H[perm,-1]>q_H))
        result=np.sqrt(C[:,-1]*H[perm,-1])
        p50,p90=np.quantile(result,[.5,.9])
        rows.append(dict(seed=seed,scenario=scenario,pairing=name,replicate=rep,target=target,achieved=achieved,
            n_paths=n,n_joint_above_marginal_p90=int(count),joint_fraction=count/n,CCHI_p50=p50,CCHI_p90=p90))
    return rows


def endpoint(record,C,H,J,quantiles=(.1,.5,.9)):
    return {**record,**{f"{key}_p{p}":value for key, paths in (("CRI",C),("HSI",H),("CCHI",J))
            for p,value in zip((10,50,90),np.quantile(paths[:,-1],quantiles))}}


def add_same_year_change(frame):
    groups=[x for x in ("case","seed","rate_multiplier") if x in frame]
    base=frame[frame.scenario.eq("baseline")].set_index(groups).CCHI_p50
    keys=pd.MultiIndex.from_frame(frame[groups]) if len(groups)>1 else frame[groups[0]]
    frame["CCHI_2050_rel_reference_pct"]=100*(frame.CCHI_p50/base.reindex(keys).to_numpy()-1)
    if "origin_CRI" in frame:
        origin = frame.origin_CRI.where(frame.origin_CRI.gt(0))
        frame["CRI_2050_rel_origin_pct"] = 100*(frame.CRI_p50/origin-1)
    return frame


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy",type=Path,default=shared.LEGACY)
    parser.add_argument("--out",type=Path,default=ROOT/"results/closure/indices")
    for name in ("monthly","events","annual","geo","cfdid"):
        parser.add_argument("--"+name,type=Path)
    args=parser.parse_args()
    args.legacy=args.legacy.resolve()
    args.out=args.out.resolve()
    args.out.mkdir(parents=True,exist_ok=True)
    shared.configure(args)
    inputs = dict(geo=args.geo or args.legacy/"data/external_scenarios/shanghai/annual_inputs.csv",
                  weather=args.monthly or shared.io.MONTHLY,
                  events=args.events or args.legacy/"终审_R03/physical/results/cases/central/events.parquet",
                  annual=args.annual or args.legacy/"终审_R03/observations/results/annual_diagnostic.csv",
                  cfdid=args.cfdid or ROOT/"results/observations/cfdid_shanghai_matching.csv",
                  listing_prices=shared.io.PRICE,
                  track_catalogue=args.legacy/"planner-executor-documentations/manifests/S3-direct-R01/catalog/catalog_events.csv",
                  sensitivity_contract=args.legacy/"config/sensitivity_sweep.json")
    events=pd.read_parquet(inputs["events"])
    geo=pd.read_csv(inputs["geo"])
    geography={sc:g.set_index("year").sort_index() for sc,g in geo.groupby("scenario")}
    base=pd.read_csv(inputs["weather"],index_col=0,parse_dates=[0],float_precision="round_trip")
    for name,column in (("E","population"),("V","isr")):
        g=geography["baseline"]
        base[name]=g.loc[base.index.year,column].to_numpy()/g.at[1993,column]
    frozen=shared.p.history(base,events,{})
    base["loss"]=frozen.loss
    tc=monthly_tc(args.legacy,base.index)
    projected=events.query("profile=='full_defence' and catalog=='synth'").rename(columns={"total":"total_cny"}).assign(configuration="C")
    catalogue=shared.k.Catalog(projected,"asof","C")
    shared.p.change_seed(42)
    hist_tail,fut_tail,_=shared.climate_tail(events)
    hist_hsi, path_hsi, _=shared.k.housing({},hist_tail,fut_tail)
    annual=annual_evidence(args.legacy,inputs["annual"],inputs["cfdid"])
    details=[]
    evidence=[]
    endpoints=[]
    climatic_basis={}
    default_cri = frozen.cri_index
    common_rho = hist_hsi["pure"].corr(default_cri, method="spearman")
    for name, option in case_settings(args.legacy).items():
        h=historical(base,tc,option)
        if name=="central":
            np.testing.assert_allclose(h.weather_index,frozen.cri_index,atol=1e-9,rtol=1e-10,equal_nan=True)
            central=h
        data=h[["H","E","V","D","weather_index","no_feedback_index","reference_value"]].join(tc)
        details.append(data.assign(case=name).reset_index(names="date"))
        evidence.extend(evidence_tests(name,h,annual))
        rho=hist_hsi["pure"].corr(h.weather_index,method="spearman")
        for scenario,drift in zip(shared.SCENARIOS,(1.,1.25,2.)):
            shared.p.change_seed(42)
            C=climate_paths(h,catalogue,geography[scenario],option,scenario,drift)
            H=path_hsi["pure",scenario]
            J,achieved=pair(C,H,rho)
            J_common,_=pair(C,H,common_rho)
            endpoints.append(endpoint(dict(case=name,seed=42,scenario=scenario,origin_CRI=h.weather_index.iloc[-1],
                rho_target=rho,rho_achieved=achieved,common_rho=common_rho,
                common_rho_CCHI_p50=np.median(J_common[:,-1])),C,H,J))
    for seed in SEEDS:
        shared.p.change_seed(seed)
        climatic_basis[seed]={}
        for scenario,drift in zip(shared.SCENARIOS,(1.,1.25,2.)):
            climatic_basis[seed][scenario]=climate_paths(central,catalogue,geography[scenario],DEFAULT,scenario,drift)
    save(pd.concat(details),args.out/"cri_history_sensitivity.csv")
    save(pd.DataFrame.from_dict(case_settings(args.legacy),orient="index").reset_index(names="case"),
         args.out/"cri_case_settings.csv")
    save(pd.DataFrame(evidence),args.out/"external_annual_robustness.csv")
    save(add_same_year_change(pd.DataFrame(endpoints)),args.out/"cri_projection_sensitivity.csv")
    print("Climate sensitivity and independent annual diagnostics completed",flush=True)
    housing_experiments(events,climatic_basis,central.weather_index,1000,args.out)
    shared.io.write_json(args.out/"receipt.json",dict(
        inputs={k:shared.io.digest(path) for k,path in inputs.items()},
        code_sha256=shared.io.digest(__file__),
        files={path.name:shared.io.digest(path) for path in sorted(args.out.glob("*.csv"))},
        seed=list(SEEDS),n_paths=1000,observation_frames="Separate observation sources. Annual missingness is retained.",
        model_notes={"housing_jump_case":"The selected diffusion has zero jump rate. 1.2x simulation is exactly equal.",
                     "tc_specific_forecast":"Alternative empirical hazard treated with the central diffusion as a structural diagnostic."},
        index_purpose="Retrospective and conditional exposure, hazard, and price-stress comparisons."))
    print("Housing and matched tail diagnostics completed",flush=True)


if __name__=="__main__":
    main()
