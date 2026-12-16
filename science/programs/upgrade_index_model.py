"""Recompute the dynamic exposure CRI and housing index with a common tail-loss origin."""
from __future__ import annotations
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "portable/legacy"
for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
sys.dont_write_bytecode = True


def configure(args):
    global np, pd, spearmanr, sliding_window_view, p, k, replay, r04, io
    global DATES, SEEDS, BRANCHES, OPTIONS, SCENARIOS
    os.environ["SHANGHAI_PROJECT_ROOT"] = str(args.legacy.resolve())
    os.environ["S5_OUT"] = str(ROOT / "work/index_imports")
    if args.monthly:
        os.environ["SHANGHAI_CRI_MONTHLY"] = str(args.monthly.resolve())
    sys.path.insert(0, str(args.legacy / "终审_R03/indices"))
    import numpy as np
    import pandas as pd
    from scipy.stats import spearmanr
    from numpy.lib.stride_tricks import sliding_window_view
    import model_io as io
    import projections as p
    import index_kernels as k
    import importlib.util
    # The R04 module provides the published geographic counterfactuals and Shapley method.
    spec = importlib.util.spec_from_file_location("r04_index_reference", args.legacy / "修订_R04/model/recompute_indices.py")
    r04 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(r04)
    os.environ["SHANGHAI_PROJECT_ROOT"] = str(args.legacy.resolve())
    os.environ["S5_OUT"] = str(ROOT / "work/index_imports")
    import climate_replay as replay
    DATES, SEEDS, BRANCHES, OPTIONS, SCENARIOS = r04.DATES, r04.SEEDS, r04.BRANCHES, r04.OPTIONS, r04.SCENARIOS


def climate_tail(events, first_origin="2019-01-01"):
    crop = events.query("parent_year <= 2023 and catalog == 'synth' and profile == 'full_defence'")
    reference = crop[crop.scenario_id == SCENARIOS["baseline"]].set_index("event_key").sort_index()
    if reference.index.has_duplicates:
        raise ValueError("Duplicate synthetic events in the tail-loss reference")
    hist, _ = k.climate_tail(events[events.parent_year <= 2023])
    if not np.isfinite(hist.iloc[-1]) or hist.iloc[-1] <= 0:
        raise ValueError("A positive December 2023 tail-loss anchor is required")
    clock = reference.year * 12 + reference.month
    month = pd.Timestamp(first_origin)
    mask = clock.between(month.year * 12 + month.month, 2023 * 12 + 12)
    future = {}
    diagnostics = []
    for support, index in [("last_60_months", reference.index[mask]), ("full_catalogue", reference.index)]:
        selected = reference.loc[index]
        if not selected.residential_exposure.gt(0).all():
            raise ValueError("Missing residential exposure in the tail-loss support")
        values = (selected.residential_loss / selected.residential_exposure).to_numpy()
        frequencies = selected.frequency.to_numpy()
        families = selected.parent_event_key.to_numpy()
        anchor = k.tail(values, frequencies, families)
        for scenario, scenario_id in SCENARIOS.items():
            aligned = crop[crop.scenario_id == scenario_id].set_index("event_key").loc[index]
            for column in ("residential_exposure", "frequency", "parent_event_key"):
                np.testing.assert_array_equal(aligned[column], selected[column])
            final_values = (aligned.residential_loss / aligned.residential_exposure).to_numpy()
            final = k.tail(final_values, frequencies, families)
            short = support == "last_60_months"
            if short:
                # The first forecast month uses the origin forcing. Only scenario-relative
                # increments enter the level. A neutral scenario therefore equals the fixed tail.
                fractions = np.linspace(0.0, 1.0, len(DATES))
                increments = np.array([k.tail(values + t * (final_values - values), frequencies, families)[0]
                                       - anchor[0] for t in fractions])
                smoothed = sliding_window_view(np.r_[np.zeros(11), increments], 12).mean(axis=1)
                future[scenario] = hist.iloc[-1] + smoothed
                np.testing.assert_allclose(future[scenario][0], hist.iloc[-1], rtol=0, atol=1e-15)
            diagnostics.append(dict(support=support, scenario=scenario, members=len(selected),
                                    parents=anchor[1], historical_december_tail=hist.iloc[-1],
                                    support_reference_tail=anchor[0], support_2050_tail=final[0],
                                    support_reference_positive_tail_families=anchor[3],
                                    support_reference_top_family_fraction=anchor[4],
                                    support_2050_positive_tail_families=final[3],
                                    support_2050_top_family_fraction=final[4],
                                    final_anchored_smoothed_tail=future[scenario][-1] if short else np.nan))
    np.testing.assert_array_equal(future["baseline"], np.full(len(DATES), hist.iloc[-1]))
    return hist, future, pd.DataFrame(diagnostics)


def correlation_controls(history, indices, source):
    values = pd.DataFrame({"CRI": history.cri_index, **indices}).dropna()
    output = []
    for segment, data in {
        "all": values,
        "pre_2020": values.loc[:"2019-12"],
        "pandemic_window": values.loc["2020-01":],
        **{f"omit_{year}": values[values.index.year != year] for year in sorted(set(values.index.year))},
    }.items():
        adjacent = data.index.to_period("M").asi8
        log_diff = np.log(data).diff().iloc[1:].loc[np.diff(adjacent) == 1]
        detrended = data.apply(lambda col: col - np.polyval(np.polyfit(adjacent, col, 1), adjacent))
        for transform, frame in [("level", data), ("monthly_log_change", log_diff), ("detrended", detrended)]:
            blocks = (6, 12, 24) if segment == "all" else (12,)
            for length in blocks:
                draws = k.calendar_blocks(frame.index.to_period("M").asi8, length)
                for option in OPTIONS:
                    result = k.corr(frame.CRI.to_numpy()[draws], frame[option].to_numpy()[draws], "spearman")
                    output.append(dict(source=source, segment=segment, variant=option, transform=transform,
                                       block_months=length, n=len(frame), rho=spearmanr(frame.CRI, frame[option]).statistic,
                                       ci025=np.nanquantile(result, .025), ci975=np.nanquantile(result, .975)))
    return pd.DataFrame(output)


def holdout(base, events, historic_geo):
    """Retrospective folds using only mapped surface information dated through each origin."""
    rows = []
    annual = historic_geo.set_index("year")
    for year in range(2010, 2023):
        origin = pd.Timestamp(year, 12, 1)
        # Fit scales and damage-feedback denominator only in the training fold.
        # Origin-available impervious epochs determine training values. Target land is the
        # retrospective updated series and therefore defines an index-reconstruction target.
        anchors = annual.loc[(annual.index <= min(year, 2020)) & (annual.index % 5 == 0), "isr"]
        # 1990 ISR comes from the prepared mapped surface list rather than extrapolation.
        if 1990 not in anchors:
            anchors = pd.concat([pd.Series({1990: historic_geo.attrs["isr1990"]}), anchors])
        land_train = anchors.reindex(range(1990, year + 1)).interpolate().ffill()
        # The first CRS normalization is to reconstructed 1993 land, then remains fixed.
        land_train = land_train / land_train.loc[1993]
        fold = base.copy()
        fold.loc[:origin, "V"] = land_train.loc[fold.loc[:origin].index.year].to_numpy()
        train = fold.loc[:origin].copy()
        hazards = ["sla_m", "wind_mps", "precip_mm", "tmax_C"]
        raw = base[hazards].copy()
        raw["tmax_C"] = (raw["tmax_C"] - 28).clip(lower=0)
        lo, hi = raw.loc[:origin].quantile(.01), raw.loc[:origin].quantile(.99)
        hazard = ((raw - lo) / (hi - lo).replace(0, 1)).clip(0, 1).mean(axis=1)
        train["H"] = hazard.loc[:origin]
        # Recreate the index using the same causal feedback calculation in train and validation.
        hist = events.query("catalog == 'hist' and profile == 'full_defence' and scenario_id == 'hist_replay'")
        losses = hist.groupby(["year", "month"]).total.sum()
        observed_loss = losses.reindex(pd.MultiIndex.from_arrays([fold.index.year, fold.index.month]), fill_value=0.).to_numpy()
        calibration_mean = observed_loss[:len(train)].mean()
        if calibration_mean <= 0:
            raise ValueError(f"No positive retrospective damage calibration values before {origin}")
        state = k.ewma(np.log1p(observed_loss / calibration_mean), .85)
        maximum = state[:len(train)].max()
        damage = 1 + .5 * np.clip(state / maximum, 0, 1)
        train["D"] = damage[:len(train)]
        train["E"] = fold.loc[:origin, "E"]
        train["V"] = fold.loc[:origin, "V"]
        train["cri_raw"] = train.H * train.E * train.V * train.D
        denominator = train.cri_raw.iloc[:6].mean()
        simulated, _ = k.diffuse(train, 12, 1.)
        h = simulated[0]
        sampled, _, _ = replay.simulate_losses(events, origin)
        d = 1 + .5 * np.clip(k.ewma(np.log1p(sampled / calibration_mean), .85, state[len(train)-1]) /
                             maximum, 0, 1)
        e, v = train.E.iloc[-1], train.V.iloc[-1]
        future = fold.iloc[len(train):len(train)+12]
        area_observed = annual.loc[future.index.year, "isr"].to_numpy() / annual.loc[1993,"isr"]
        score_position = slice(len(train), len(train) + 12)
        actual_raw = hazard.iloc[score_position].to_numpy() * future.E * area_observed * damage[score_position]
        seasonal = train.H.iloc[-12:].to_numpy() * e * v * train.D.iloc[-1]
        warm = train.cri_raw.iloc[-11:].to_numpy()
        def score(raw):
            return 100 * sliding_window_view(np.concatenate((np.broadcast_to(warm, (*np.shape(raw)[:-1], 11)), raw), axis=-1), 12, axis=-1).mean(axis=-1) / denominator
        actual = score(actual_raw.to_numpy())
        baseline = score(seasonal)
        bands = np.quantile(score(h * e * v * d), [.1, .5, .9], axis=0)
        for idx, date in enumerate(future.index):
            rows.append(dict(origin=origin, date=date, actual=actual[idx], persistence=baseline[idx],
                             p10=bands[0,idx], p50=bands[1,idx], p90=bands[2,idx]))
    return pd.DataFrame(rows)


def run(args):
    configure(args)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    geo_file = args.geo or args.legacy / "data/external_scenarios/shanghai/annual_inputs.csv"
    weather_file = args.monthly or io.MONTHLY
    event_file = args.events or args.legacy / "终审_R03/physical/results/cases/central/events.parquet"
    annual_file = args.annual or args.legacy / "终审_R03/observations/results/annual_diagnostic.csv"
    r04.OBS = annual_file
    geo = pd.read_csv(geo_file)
    base = pd.read_csv(weather_file, index_col=0, parse_dates=[0], float_precision="round_trip")
    events = pd.read_parquet(event_file)
    historic_geo = geo.query("scenario == 'baseline' and year <= 2023").copy()
    common = historic_geo.set_index("year")
    new_base = base.copy()
    for component, col in [("E","population"),("V","isr")]:
        new_base[component] = common.loc[new_base.index.year,col].to_numpy() / common.loc[1993,col]
    old = p.history(base, events, {})
    history = p.history(new_base, events, {})
    files = r04.history_outputs(old, history)
    projected = events.query("profile == 'full_defence' and catalog == 'synth'").rename(columns={"total":"total_cny"}).assign(configuration="C")
    catalogue = k.Catalog(projected, "asof", "C")
    past, future, files["tail_diagnostic.csv"] = climate_tail(events)
    endpoint_rows, path_rows, monthly_rows, association_rows, duration_rows = [], [], [], [], []
    historical_housing = None
    verification_paths = []
    settings = (("listing", k.read_prices), ("NBS", p.read_nbs))
    original_reader = k.read_prices
    for source, price_reader in settings:
        k.read_prices = price_reader
        try:
            for seed in (SEEDS if source == "listing" else (42,)):
                p.change_seed(seed)
                k.price_drivers.cache_clear()
                histories, housing, _ = k.housing({}, past, future)
                np.testing.assert_array_equal(housing["fixed","baseline"], housing["dynamic","baseline"])
                assoc = None
                if seed == 42:
                    assoc = correlation_controls(history, histories, source)
                    association_rows.append(assoc)
                    if source == "listing":
                        historical_housing = pd.DataFrame({"CRI":history.cri_index,**histories}).dropna().reset_index(names="date")
                targets = {key: float(history.cri_index.corr(histories[key], method="spearman")) for key in OPTIONS}
                for scenario, drift in zip(SCENARIOS, (1., 1.25, 2.)):
                    annual = geo[geo.scenario == scenario]
                    if source == "NBS":
                        runs = [("NBS_linked_price", C) for _,C in r04.scenario_paths(history, old, annual, catalogue, scenario, drift, ("dynamic_ev",))]
                    else:
                        branches = ("hazard_only","fixed_ev","dynamic_ev","luh2_sensitivity") if seed == 42 else ("dynamic_ev",)
                        runs = list(r04.scenario_paths(history, old, annual, catalogue, scenario, drift, branches))
                        if seed == 42:
                            neutral = next(r04.scenario_paths(history, old, annual, catalogue, scenario, 1., ("dynamic_ev",)))[1]
                            runs.append(("neutral_hazard_drift", neutral))
                            land_persistence = annual.copy()
                            land_persistence.loc[land_persistence.year > 2023, "isr"] = common.loc[2023, "isr"]
                            persistent = next(r04.scenario_paths(history, old, land_persistence, catalogue, scenario, drift, ("dynamic_ev",)))[1]
                            runs.append(("persistent_surface_cover", persistent))
                    for branch, climates in runs:
                        for variant in OPTIONS:
                            for count in ((500,1000) if seed == 42 and branch == "dynamic_ev" else ((500,) if seed == 42 else (1000,))):
                                tag = dict(seed=seed,n_paths=count,branch=branch,scenario=scenario,variant=variant)
                                row, month_tables = r04.records(climates, housing[variant,scenario], history.cri_index.iloc[-1],
                                                               histories[variant].iloc[-1], targets[variant], tag,
                                                               branch == "dynamic_ev" and seed == 42 and count == 500)
                                endpoint_rows.append(row)
                                monthly_rows.extend(month_tables)
                                if args.audit_paths and seed == 42 and count == 500 and variant == "pure" and branch in ("dynamic_ev", "neutral_hazard_drift"):
                                    c_paths = climates[:count]
                                    h_paths = housing[variant,scenario][:count]
                                    assignment = k.map_paths(c_paths.mean(axis=1),h_paths.mean(axis=1),targets[variant])[0]
                                    t_count = c_paths.shape[1] if branch == "dynamic_ev" else 1
                                    c_paths,h_paths = c_paths[:,-t_count:],h_paths[assignment,-t_count:]
                                    verification_paths.append(pd.DataFrame(dict(**tag,
                                        month=np.tile(np.arange(324-t_count+1,325),count),
                                        path=np.repeat(np.arange(1,count+1),t_count),
                                        CRI=c_paths.ravel(),HSI=h_paths.ravel())))
                                if branch != "dynamic_ev" or seed != 42 or count != 500:
                                    continue
                                C = climates[:count]
                                H = housing[variant,scenario][:count]
                                pair, _, _, _ = k.map_paths(C.mean(axis=1), H.mean(axis=1), targets[variant])
                                path_rows.append(pd.DataFrame(dict(**tag, path=np.arange(count)+1,
                                    CRI_last=C[:,-1], HSI_last=H[pair,-1], CRI_mean=C.mean(axis=1), HSI_mean=H[pair].mean(axis=1))))
                                observed = assoc.query("segment == 'all' and variant == @variant and transform == 'level' and block_months == 12").iloc[0]
                                independent = k.rng(841).permutation(count)
                                for pairing, control in [("historical_path_means", targets[variant]), ("random_independent", None),
                                                         ("zero_path_rank", 0.), ("low_block_limit", observed.ci025),
                                                         ("high_block_limit", observed.ci975)]:
                                    if control is None:
                                        perm = independent
                                    else:
                                        perm, _, status, _ = k.map_paths(C.mean(axis=1),H.mean(axis=1),control)
                                        if status != "matched":
                                            raise ValueError("Pairing failed")
                                    actual = spearmanr(C.mean(axis=1), H[perm].mean(axis=1)).statistic
                                    J = np.sqrt(C[:,-1] * H[perm,-1])
                                    d10,d50,d90=np.quantile(J,[.1,.5,.9])
                                    threshold_C, threshold_H = np.quantile(C[:,-1], .9), np.quantile(H[:,-1], .9)
                                    duration_rows.append(dict(scenario=scenario, variant=variant, pairing=pairing,
                                        target=control, achieved=actual, CCHI_p10=d10,CCHI_p50=d50,CCHI_p90=d90,
                                        joint_above_marginal_p90=float(np.mean((C[:,-1]>threshold_C)&(H[perm,-1]>threshold_H)))))
        finally:
            k.read_prices = original_reader
            k.price_drivers.cache_clear()
    endpoints = pd.DataFrame(endpoint_rows)
    for series in ("CRI","HSI","CCHI"):
        median = endpoints[series+"_p50"]
        cols = ["seed","n_paths","branch","variant"]
        baseline = endpoints[endpoints.scenario=="baseline"].set_index(cols)[series+"_p50"]
        endpoints[series+"_from_2023_pct"] = 100*(median/endpoints[series+"_2023"]-1)
        endpoints[series+"_from_sameyear_pct"] = 100*(median/baseline.reindex(pd.MultiIndex.from_frame(endpoints[cols])).to_numpy()-1)
    files.update({"endpoints.csv":endpoints, "monthly_quantiles.csv":pd.concat(monthly_rows,ignore_index=True),
                  "historical_association.csv":pd.concat(association_rows,ignore_index=True),
                  "historical_housing.csv":historical_housing, "paired_endpoints.csv":pd.concat(path_rows,ignore_index=True),
                  "dependence_controls.csv":pd.DataFrame(duration_rows)})
    surface = geo_file.with_name("historical_surface.csv")
    historic_geo.attrs["isr1990"] = pd.read_csv(surface).set_index("year").loc[1990, "impervious_map"]
    folds = holdout(new_base, events, historic_geo)
    residuals = folds.p50 - folds.actual
    benchmark = folds.persistence - folds.actual
    files["cri_retrospective_folds.csv"] = folds
    files["cri_retrospective_scores.csv"] = pd.DataFrame([dict(origins=folds.origin.nunique(), months=len(folds),
         rmse=np.sqrt(np.mean(residuals**2)), mae=np.mean(np.abs(residuals)),
         persistence_rmse=np.sqrt(np.mean(benchmark**2)), persistence_mae=np.mean(np.abs(benchmark)),
         coverage_80=float(np.mean((folds.actual >= folds.p10) & (folds.actual <= folds.p90))))])
    if args.audit_paths:
        pd.concat(verification_paths,ignore_index=True).to_parquet(out/"audit_paths.parquet",index=False,compression="zstd")
    for filename, frame in files.items():
        io.store_csv(frame, out / filename)
    io.write_json(out / "receipt.json", {"inputs":{f.name:io.digest(f) for f in (geo_file,weather_file,event_file,annual_file,surface)},
       "outputs":{name:io.digest(out/name) for name in files},"baseline_fixed_dynamic_equal":True,
       "source_kind":args.source_kind, "seeds":list(SEEDS),
       "retrospective_folds":"Pseudo-out-of-sample for a retrospectively reconstructed index. Historical gridded data and portfolio were reconstructed later."})
    print(endpoints.query("seed == 42 and n_paths == 500 and branch == 'dynamic_ev'")[["scenario","variant","CRI_p50","HSI_p50","CCHI_p50","CCHI_from_sameyear_pct"]].to_string(index=False),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", type=Path, default=LEGACY)
    parser.add_argument("--out", type=Path, default=ROOT/"results/indices")
    for name in ("monthly", "events", "annual", "geo"):
        parser.add_argument("--"+name,type=Path)
    parser.add_argument("--audit-paths", action="store_true")
    parser.add_argument("--source-kind", default="sealed prior event detail, new index calculation")
    run(parser.parse_args())


