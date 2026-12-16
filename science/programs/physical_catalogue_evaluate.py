"""Apply the frozen R05 loss kernels to arbitrary synthetic catalogue sizes."""
import json
import os
from pathlib import Path
import pickle

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from physical import (BASELINE, CATALOGUE_START_YEARS, COMPONENTS, DISTRICT_NAMES, PROFILES,
                      add_summary, divide, shared_resamples)
from physical_catalogue_experiment import checkpoint_valid, digest, write_checkpoint
from physical_defence import physical_engine
from physical_perturbation import track_metadata


def catalogue_for_hazard(hazard, centroid_index, model):
    catalogue = model.Catalogue.__new__(model.Catalogue)
    tags = pd.Index(hazard.event_name, name="event_key")
    if not tags.is_unique:
        raise ValueError("Expanded catalogue contains duplicate tracks")
    catalogue.keys = tags.sort_values()
    catalogue.cent_idx = centroid_index
    catalogue.cent_count = hazard.intensity.shape[1]
    catalogue.vel = hazard.intensity[tags.get_indexer(catalogue.keys)].toarray()
    catalogue.velocity_nodes, catalogue.velocity_idx = np.unique(catalogue.vel, return_inverse=True)
    catalogue.velocity_idx = catalogue.velocity_idx.reshape(catalogue.vel.shape)
    catalogue.n = catalogue.keys.size
    catalogue.cache = {}
    return catalogue


def assemble_inputs(engine, tracks, seed, count, sla, constants):
    from compute import cf

    water = cf.compute_surge_for_tracks(tracks, *constants, label=f"{count} members, seed {seed}")
    water = water.set_index("event_id", verify_integrity=True).loc[engine.cats["synth"].keys].copy()
    water.index.name = "event_key"
    times = water.event_time.dt
    water["SLA_used_m"] = [sla.get((year, month), 0.) for year, month in zip(times.year, times.month)]
    water["TWL_m"] = water.S_IB_m + water.S_wind_m + water.SLA_used_m
    water["tc_intensity_factor"] = 1.
    water["frequency"] = 1 / (81 * (count + 1))
    # Engine.evaluate's district accounting has a frozen 11-member denominator.
    # Compensate on its diagnostic frequency factor; output tables below sum
    # independently from unweighted event losses for each date window.
    water["frequency_factor"] = 11 / (count + 1)
    meta = water.reset_index()[["event_key"]].copy()
    parsed = meta.event_key.str.split("_gen", n=1, expand=True)
    meta["parent_event_key"] = parsed[0]
    meta["member_id"] = parsed[1].fillna("0").astype(int)
    meta["catalog"] = "synth"
    meta = meta.set_index(["catalog", "event_key"], verify_integrity=True)
    for _, group in meta.groupby("parent_event_key"):
        np.testing.assert_equal(np.sort(group.member_id), np.arange(count + 1))
    engine.meta = meta
    engine.cats["synth"].years = times.year.to_numpy()
    engine.cats["synth"].months = times.month.to_numpy()
    return water


def historical_portfolio_windows(events, district, count, seed, draws):
    city_rows, districts, bootstrap, leave_one, annual_family = [], [], [], [], []
    for start in CATALOGUE_START_YEARS:
        years = 2024 - start
        for profile, name in PROFILES.items():
            t = events.loc[events.parent_year.between(start,2023)&events.profile.eq(profile)]
            d = district.loc[district.parent_year.between(start,2023)&district.profile.eq(profile)]
            family = t.groupby("parent_event_key")[COMPONENTS].sum() / (years * (count + 1))
            totals = family.sum()
            denominator = years * (count + 1)
            info = dict(seed=seed, perturbed_members=count, start_year=start, end_year=2023, profile=name,
                        families=len(family), years=years, zero_event_years=years-t.parent_year.nunique())
            city_rows.append(dict(**info, **totals.to_dict(), wind_share=totals.wind/totals.total,
                                  top_family_share=family.total.max()/totals.total))
            rates = t.groupby("parent_event_key").size()
            assert rates.eq(count + 1).all()
            per_district = d.groupby(["parent_event_key","district"]).total.sum().unstack()
            per_district = per_district.loc[family.index] / denominator
            values = d.groupby("district").exposure.first().loc[per_district.columns]
            absolute = per_district.sum()
            relative = absolute / values * 1000
            np.testing.assert_allclose(absolute.sum(),totals.total,rtol=2e-12,atol=.001)
            for uid, a, r, ac, re in zip(absolute.index, absolute, relative, absolute.rank(ascending=False,method="min"),
                                      relative.rank(ascending=False,method="min")):
                districts.append(dict(**info,district=DISTRICT_NAMES[uid],total=a,exposure=values[uid],
                                      loss_per_thousand=r,absolute_rank=int(ac),relative_rank=int(re)))
            for uid, f in family.iterrows():
                remaining = totals - f
                annual_family.append(dict(**info,parent_event_key=uid,**f.to_dict()))
                leave_one.append(dict(**info, omitted_family=uid,family_share=f.total/totals.total,
                                      remaining_total=remaining.total,remaining_wind_share=remaining.wind/remaining.total))
            for scheme, weights in shared_resamples(family.index,start,years,draws).items():
                metadata = info | {"scheme":scheme}
                w = weights @ family.wind
                t = weights @ family.total
                add_summary(bootstrap, metadata, "total_eal", t)
                add_summary(bootstrap, metadata, "wind_share", divide(w,t))
                district_draws = weights[t>0] @ per_district.to_numpy()
                for metric, losses in [("absolute_rank", district_draws),
                                       ("relative_rank",district_draws/values.to_numpy())]:
                    ranks = rankdata(-losses,axis=1,method="min")
                    for column, uid in enumerate(values.index):
                        add_summary(bootstrap,metadata,metric,ranks[:,column],district=DISTRICT_NAMES[uid],rank=True)
    return {name:pd.DataFrame(rows) for name, rows in (
        ("city", city_rows), ("district", districts), ("bootstrap",bootstrap),
        ("leave_one",leave_one), ("families",annual_family))}


def compare_reference(events, prior):
    keys = ["catalog","scenario_id","profile","event_key"]
    ref = pd.read_parquet(prior).query("catalog=='synth' and scenario_id==@BASELINE")
    ref = ref.set_index(keys,verify_integrity=True).sort_index()
    target = events.set_index(keys,verify_integrity=True).sort_index()
    pd.testing.assert_index_equal(target.index,ref.index)
    np.testing.assert_allclose(target[COMPONENTS],ref[COMPONENTS],rtol=2e-11,atol=.005)
    return float(np.max(np.abs(target[COMPONENTS].to_numpy()-ref[COMPONENTS].to_numpy())))


def paired_member_count_effects(family_outcomes, output, draws):
    rows=[]
    keys = ["seed","start_year","end_year","profile"]
    for (seed,start,end,profile), group in family_outcomes.groupby(keys):
        by_count = {int(count):sample.set_index("parent_event_key",verify_integrity=True).sort_index()
                    for count,sample in group.groupby("perturbed_members")}
        for previous,current in ((10,30),(30,50),(10,50)):
            if previous not in by_count or current not in by_count:
                continue
            before, after = by_count[previous],by_count[current]
            pd.testing.assert_index_equal(before.index,after.index)
            delta = after.total-before.total
            wind_before,wind_after = before.wind/before.total.sum(),after.wind/after.total.sum()
            for scheme,weights in shared_resamples(before.index,start,end-start+1,draws).items():
                meta=dict(seed=seed,start_year=start,end_year=end,profile=profile,first_perturbed_members=previous,
                          second_perturbed_members=current,scheme=scheme)
                if scheme in ("parent_families","calendar_years"):
                    add_summary(rows,meta | {"point_difference":delta.sum()},"total_eal_difference",weights @ delta)
                    add_summary(rows,meta | {"point_difference":wind_after.sum()-wind_before.sum()},
                                "wind_share_difference",divide(weights @ after.wind,weights @ after.total)
                                - divide(weights @ before.wind,weights @ before.total))
    pd.DataFrame(rows).to_csv(output/"expanded_catalogue_paired_member_count_effects.csv",index=False)


def evaluate(args):
    from climada.hazard import Hazard

    engine, case, coast, parameters, assets, water = physical_engine(args)
    from compute import cf, model

    legacy = Path(os.path.abspath(args.legacy))
    cold = Path(os.path.abspath(args.upstream))/"results/cold" if args.upstream else None
    source = (args.physical_source or legacy/"终审_R03/physical/results")/"cases/central/events.parquet"
    sla_file = (cold/"water/sla_monthly.csv" if cold else
                legacy/"planner-executor-documentations/manifests/S1-T01-T03-A08/subtasks/T03/sla_monthly.csv")
    sla = pd.read_csv(sla_file).set_index(["year","month"]).SLA_mean_m.to_dict()
    constants = [getattr(engine.cfg,key) for key in ("SHANGHAI_CENTER_LAT","SHANGHAI_CENTER_LON","RMAX_DEFAULT_KM",
                 "HOLLAND_B_DEFAULT","RHO_WATER","G","CD_MAX","FETCH_RMAX_FACTOR","RHO_AIR","L_SHELF_M","H_SHELF_M")]
    signature = {label:digest(path) for label,path in {
        "assets":assets,"coast":coast,"parameters":parameters,"sla":sla_file,"water":water,
        "source":source,"evaluate":Path(__file__),
    }.items()} | {"draws":args.draws}
    args.out.mkdir(parents=True,exist_ok=True)
    accumulator = {}
    for count in args.counts:
        for seed in args.seeds:
            folder = args.checkpoints / f"members_{count:02d}" / f"seed_{seed}"
            wind_record = folder / "wind_receipt.json"
            if not wind_record.is_file():
                if args.available_only:
                    continue
                raise FileNotFoundError(f"Wind set with {count} members, seed {seed} is pending: {folder}")
            wind_inputs = json.loads(wind_record.read_text(encoding="utf-8"))["inputs"]
            if not checkpoint_valid(folder,"wind_receipt",wind_inputs):
                raise ValueError(f"Wind checkpoint failed its file-hash checks: {folder}")
            check = signature | {"wind_receipt":digest(wind_record)}
            if not checkpoint_valid(folder,"loss_receipt",check):
                hazard = Hazard.from_hdf5(str(folder/"hazard.hdf5"))
                centroid_index = np.load(folder/"centroid_index.npy")
                engine.cats["synth"] = catalogue_for_hazard(hazard,centroid_index,model)
                with (folder/"tracks.pkl").open("rb") as stream:
                    tracks = pickle.load(stream)
                heights = assemble_inputs(engine,tracks,seed,count,sla,constants)
                ev, _, detail = engine.evaluate(case,"synth",BASELINE,heights,details=True)
                events = pd.concat(ev,ignore_index=True).assign(seed=seed,perturbed_members=count)
                reference_error = compare_reference(events,source) if (count,seed)==(10,54) else None
                track_stats = track_metadata(tracks,*constants[:2],cf.wind_to_ms).reset_index()
                events = events.merge(track_stats,on="event_key",validate="many_to_one")
                district = pd.concat(detail,ignore_index=True)
                result = historical_portfolio_windows(events,district,count,seed,args.draws)
                for name, table in result.items():
                    table.to_csv(folder/f"{name}.csv",index=False)
                cols = ["seed","perturbed_members","event_key","parent_event_key","parent_year","member_id",
                        "profile","TWL_m","wet_buildings","max_depth_m","within_3deg","closest_km","within_3deg_peak_ms",
                        *COMPONENTS]
                events[cols].to_parquet(folder/"event_losses.parquet",index=False)
                (folder/"reference_check.json").write_text(json.dumps({
                    "largest_absolute_2019_cny_error_for_seed54_10":reference_error
                },indent=2),encoding="utf-8")
                write_checkpoint(folder,"loss_receipt",check,
                                 [*(f"{key}.csv" for key in result),"reference_check.json","event_losses.parquet"])
                engine.banks.clear()
                print(f"Completed losses for {count} members and seed {seed}",flush=True)
            accumulator[(count,seed)] = folder
    if not accumulator:
        return
    for name in ("city","district","bootstrap","leave_one","families"):
        table = pd.concat((pd.read_csv(folder/f"{name}.csv") for folder in accumulator.values()),ignore_index=True)
        table.to_csv(args.out/f"expanded_catalogue_{name}.csv",index=False)
        if name == "families":
            paired_member_count_effects(table,args.out,args.draws)
        if name == "city":
            fields = ["total", "wind_share", "top_family_share"]
            seed_ranges = table.groupby(["perturbed_members","start_year","end_year","profile"])[fields].agg(
                ["min","median","max"]
            )
            seed_ranges.columns=["_".join(pair) for pair in seed_ranges.columns]
            number = table.groupby(["perturbed_members","start_year","end_year","profile"]).seed.nunique()
            seed_ranges.assign(seeds=number).reset_index().to_csv(args.out/"expanded_catalogue_seed_ranges.csv",index=False)
    table = pd.concat((pd.read_parquet(folder/"event_losses.parquet") for folder in accumulator.values()),ignore_index=True)
    table.to_parquet(args.out/"expanded_catalogue_event_losses.parquet",index=False)
    receipts = [dict(count=c,seed=s,wind=digest(folder/"wind_receipt.json"),loss=digest(folder/"loss_receipt.json"),
                     **json.loads((folder/"reference_check.json").read_text(encoding="utf-8")))
                for (c,s),folder in accumulator.items()]
    (args.out/"expanded_catalogue_receipt.json").write_text(json.dumps({
        "combinations_completed":len(accumulator),"combinations_requested":len(args.counts)*len(args.seeds),
        "combinations":receipts,"inputs":signature,
    },indent=2,ensure_ascii=False),encoding="utf-8")
