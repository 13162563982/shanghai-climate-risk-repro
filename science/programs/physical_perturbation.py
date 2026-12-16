"""Rebuild alternative ten-member perturbation catalogues and their city and district losses."""
import argparse
import json
import os
from pathlib import Path
import pickle
import tempfile

import numpy as np
import pandas as pd
from pyproj import Geod

from physical import BASELINE, CATALOGUE_START_YEARS, COMPONENTS, DISTRICT_NAMES, PROFILES, REVISION
from physical_defence import input_arguments, physical_engine


DEFAULT_SEEDS = (54, 1501, 2843, 4181, 7907)
PERTURBED_COUNTS = (2, 4, 6, 8, 10)
GEOD = Geod(ellps="WGS84")


def track_metadata(tracks, center_lat, center_lon, wind_to_ms):
    rows = []
    for track in tracks.data:
        lat, lon = track.lat.values, track.lon.values
        degrees = np.hypot(lat-center_lat, lon-center_lon)
        inside = degrees < 3.
        xy = np.full_like(lon, center_lon)
        yy = np.full_like(lat, center_lat)
        near = GEOD.inv(xy, yy, lon, lat)[2].min()/1000
        peak = np.nanmax(track.max_sustained_wind.values[inside]) if inside.any() else np.nan
        if np.isfinite(peak):
            peak = wind_to_ms(peak,track.attrs["max_sustained_wind_unit"])
        rows.append({"event_key":track.sid,"within_3deg":bool(inside.any()),
                     "closest_km":near,"within_3deg_peak_ms":peak})
    return pd.DataFrame(rows).set_index("event_key",verify_integrity=True)


def updated_water(engine, tracks, sla, constants, scenario):
    from compute import cf
    snap=cf.compute_surge_for_tracks(tracks,*constants,label=scenario).set_index("event_id",verify_integrity=True)
    if len(snap)!=len(engine.cats["synth"].keys) or not set(snap.index)==set(engine.cats["synth"].keys):
        raise ValueError("Synthetic event keys changed")
    heights=engine.water_group("synth",scenario)
    heights=heights.join(snap[["S_IB_m","S_wind_m","event_time","skip_reason"]].rename(columns={"S_IB_m":"regenerated_IB"}),validate="one_to_one")
    heights["S_IB_m"]=heights.pop("regenerated_IB")
    heights["S_wind_raw_m"]=heights.pop("S_wind_m")
    t=heights.event_time.dt
    heights["SLA_used_m"]=[sla.get((y,m),0.) for y,m in zip(t.year,t.month)]
    heights["TWL_m"]=heights.S_IB_m+heights.S_wind_raw_m*heights.tc_intensity_factor**2+heights.SLA_used_m+heights.SLR_m+heights.astronomical_tide_m
    engine.cats["synth"].years=t.year.to_numpy()
    engine.cats["synth"].months=t.month.to_numpy()
    return heights


def result_rows(engine, seed, case, tracks, centroids, tmp, sla, constants, reference, workers, cached=None):
    from climada.hazard.trop_cyclone import TropCyclone
    from compute import model, cf, sha
    from pathos.pools import ProcessPool
    sc=BASELINE
    options = dict(centroids=centroids,model="H10",model_kwargs={"cyclostrophic":True},max_memory_gb=.75)
    if cached is not None:
        from climada.hazard import Hazard
        from physical_catalogue_evaluate import catalogue_for_hazard
        path = cached / "hazard.hdf5"
        hazard = Hazard.from_hdf5(str(path))
        engine.cats["synth"] = catalogue_for_hazard(hazard, np.load(cached/"centroid_index.npy"), model)
    elif workers > 1:
        pool=ProcessPool(nodes=workers)
        try:
            hazard=TropCyclone.from_tracks(tracks,pool=pool,**options)
        finally:
            pool.close()
            pool.join()
            pool.clear()
    else:
        hazard=TropCyclone.from_tracks(tracks,**options)
    if cached is None:
        hazard.pool=None
        path=tmp/"haz_TC_synth.hdf5"
        hazard.write_hdf5(str(path))
        def source(name):
            return path if name=="haz_TC_synth.hdf5" else engine.lock.source(name)
        engine.cats["synth"]=model.Catalogue("synth",engine.a,type("TrackSource",(),{
            "source":staticmethod(source),"s1file":staticmethod(engine.lock.s1file),"meta":engine.lock.meta})())
    heights=updated_water(engine,tracks,sla,constants,sc)
    ev,d,detail=engine.evaluate(case,"synth",sc,heights,details=True)
    event_df=pd.concat(ev,ignore_index=True)
    from compute import COMP
    if seed==54:
        keys=["catalog","scenario_id","profile","event_key"]
        left=event_df.set_index(keys,verify_integrity=True).sort_index()
        right=reference.set_index(keys,verify_integrity=True).sort_index()
        pd.testing.assert_index_equal(left.index,right.index)
        np.testing.assert_allclose(left[COMP],right[COMP],rtol=2e-11,atol=.005)
    by_district=pd.concat(detail,ignore_index=True)
    stats=track_metadata(tracks,constants[0],constants[1],cf.wind_to_ms).reset_index()
    outcomes=event_df.merge(stats,on="event_key",validate="many_to_one")
    rows, district_rows, families = [], [], []
    for start in (1945, 1980):
        for profile,label in PROFILES.items():
            v=outcomes[outcomes.parent_year.between(start,2023)&outcomes.profile.eq(profile)]
            d=by_district[by_district.parent_year.between(start,2023)&by_district.profile.eq(profile)]
            for catalogue,e in [("hourly",v[v.member_id.eq(0)]),("expanded",v)]:
                meta=dict(seed=int(seed),profile=label,catalogue=catalogue,start_year=start,end_year=2023)
                count=e.groupby("parent_event_key").size()
                assert count.eq(1 if catalogue=="hourly" else 11).all()
                denominator=(2024-start)*int(count.iloc[0])
                eal=float(e.total.sum()/denominator)
                weal=float(e.wind.sum()/denominator)
                loss_members=e.groupby("parent_event_key")[COMP].sum()/denominator
                for sid, vals in loss_members.iterrows():
                    families.append(dict(**meta,parent_event_key=sid,**vals.to_dict()))
                region=(d[d.event_key.isin(e.event_key)].groupby("district").agg(total=("total","sum"),exposure=("exposure","first")))
                region.total=region.total/denominator
                region["loss_per_thousand"]=region.total/region.exposure*1000
                region["rank_absolute"]=region.total.rank(ascending=False,method="min").astype(int)
                region["rank_relative"]=region.loss_per_thousand.rank(ascending=False,method="min").astype(int)
                np.testing.assert_allclose(eal,region.total.sum(),rtol=2e-12)
                for name,vv in region.iterrows():
                    district_rows.append(dict(**meta,district=DISTRICT_NAMES[name],**vv.to_dict()))
                rows.append(dict(**meta,wind=weal,surge=eal-weal,total=eal,wind_share=weal/eal,
                                 families=count.size,within_domain_rate=float(e.within_3deg.sum()/denominator),
                                 median_nearest_km=float(e.closest_km.median()),
                                 n_positive_wind=int(e.wind.gt(0).sum()),
                                 top_family_share=loss_members.total.max()/eal))
    return rows,district_rows,families,outcomes.assign(seed=seed),sha(path)


def member_count_sensitivity(output):
    columns = ["seed", "profile", "parent_event_key", "parent_year", "member_id", *COMPONENTS]
    events = pd.read_parquet(output / "perturbation_events.parquet", columns=columns)
    group_keys = ["seed", "profile", "parent_event_key"]
    if events.duplicated(group_keys + ["member_id"]).any() or not events.member_id.between(0, 10).all():
        raise ValueError("Missing or duplicated event-member key in perturbation outputs")
    if not events.groupby(group_keys).size().eq(11).all():
        raise ValueError("Expected all eleven members in every seed, profile and parent")
    intervals = [(start, 2023) for start in CATALOGUE_START_YEARS]
    rows = []
    for start_year, end_year in intervals:
        period = events.loc[events.parent_year.between(start_year, end_year)]
        n_years = end_year - start_year + 1
        for n_perturbed in PERTURBED_COUNTS:
            number_members = n_perturbed + 1
            chosen = period.loc[period.member_id.le(n_perturbed)]
            for (seed, profile), group in chosen.groupby(["seed", "profile"]):
                families = group.groupby("parent_event_key")[COMPONENTS].sum() / (n_years * number_members)
                losses = families.sum()
                rows.append({
                    "seed": seed, "profile": PROFILES[profile], "start_year": start_year,
                    "end_year": end_year, "years": n_years, "families": len(families),
                    "perturbed_members": n_perturbed, "members_per_family": number_members,
                    **losses.to_dict(), "surge": losses.total - losses.wind,
                    "wind_share": losses.wind / losses.total,
                    "top_family_share": families.total.max() / losses.total,
                })
    table = pd.DataFrame(rows)
    keys = ["seed", "profile", "start_year", "end_year"]
    reference = table.loc[table.perturbed_members.eq(10)].set_index(keys)
    targets = pd.read_csv(output / "perturbation_city.csv").query("catalogue == 'expanded'").set_index(keys)
    for component in ["wind", "surge", "total", "wind_share", "top_family_share"]:
        np.testing.assert_allclose(reference.loc[targets.index,component], targets[component], rtol=2e-12, atol=0.001)
    baseline = reference[["total", "wind_share"]].rename(columns={"total": "total_with_10_perturbations",
                                                                  "wind_share": "wind_share_with_10_perturbations"})
    table = table.join(baseline, on=keys, validate="many_to_one")
    table["total_difference_pct"] = 100 * (table.total / table.total_with_10_perturbations - 1)
    table["wind_share_difference_pp"] = 100 * (table.wind_share - table.wind_share_with_10_perturbations)
    audited_metrics = ["total", "wind_share", "top_family_share", "total_difference_pct", "wind_share_difference_pp"]
    summary = table.groupby(["profile", "start_year", "end_year", "perturbed_members"])[audited_metrics].agg(
        ["min", "median", "max"]
    )
    summary.columns = ["_".join(pair) for pair in summary.columns]
    table.to_csv(output / "perturbation_member_count_city.csv", index=False)
    summary.reset_index().to_csv(output / "perturbation_member_count_summary.csv", index=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    input_arguments(parser)
    parser.add_argument("--physical-source",type=Path,help="Core R03-format losses for the reproduction check")
    parser.add_argument("--seeds",nargs="+",type=int,default=DEFAULT_SEEDS)
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--checkpoints",type=Path, help="Reuse hash-verified ten-member H10 wind fields for this run")
    parser.add_argument("--work",type=Path,default=REVISION/"work")
    parser.add_argument("--member-counts-only", action="store_true",
                        help="Use existing results to compare smaller member counts without rebuilding H10")
    args=parser.parse_args()
    if args.member_counts_only:
        member_count_sensitivity(args.out)
        return
    if len(set(args.seeds))!=len(args.seeds):
        raise ValueError("Duplicate seeds")
    args.out.mkdir(parents=True,exist_ok=True)
    args.work.mkdir(parents=True,exist_ok=True)
    engine,case,coast,parameters,assets,water=physical_engine(args)
    from climada.hazard import Centroids, TCTracks
    from compute import sha
    from physical import record
    # The R03 producer used the library default seed (54), which overrides NumPy's caller seed.
    args.legacy=Path(os.path.abspath(args.legacy))
    paths=args.legacy/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    cold=Path(os.path.abspath(args.upstream))/"results/cold" if args.upstream else None
    trackfile=(cold/"wind" if cold else paths)/"tc_tracks_shanghai.pkl"
    sla_file=(cold/"water/sla_monthly.csv" if cold else
              args.legacy/"planner-executor-documentations/manifests/S1-T01-T03-A08/subtasks/T03/sla_monthly.csv")
    sla=pd.read_csv(sla_file).set_index(["year","month"]).SLA_mean_m.to_dict()
    with trackfile.open("rb") as handle:
        native=pickle.load(handle)
    x0,y0,x1,y1=engine.cfg.SHANGHAI_BBOX
    step=engine.cfg.MODEL_RESOLUTION_DEG
    lon,lat=np.meshgrid(np.arange(x0,x1+step/2,step),np.arange(y0,y1+step/2,step))
    centers=Centroids(lat=lat.ravel(),lon=lon.ravel())
    constants=[getattr(engine.cfg,k) for k in ("SHANGHAI_CENTER_LAT","SHANGHAI_CENTER_LON","RMAX_DEFAULT_KM",
               "HOLLAND_B_DEFAULT","RHO_WATER","G","CD_MAX","FETCH_RMAX_FACTOR","RHO_AIR","L_SHELF_M","H_SHELF_M")]
    ref=None
    if 54 in args.seeds:
        prior=(args.physical_source or args.legacy/"终审_R03/physical/results")/"cases/central/events.parquet"
        ref=pd.read_parquet(prior).query("catalog=='synth' and scenario_id==@BASELINE")
    rows,ds,fs,all_events,checks=[],[],[],[],[]
    with tempfile.TemporaryDirectory(prefix="r05-perturb-",dir=args.work) as folder:
        for seed in args.seeds:
            cached = None
            if args.checkpoints is not None:
                from physical_catalogue_experiment import checkpoint_valid, digest
                position = args.checkpoints / "members_10" / f"seed_{seed}"
                marker = position / "wind_receipt.json"
                if marker.is_file():
                    recorded = json.loads(marker.read_text("utf-8"))["inputs"]
                    if recorded["track_sha256"] != digest(trackfile) or recorded["seed"] != seed or recorded["perturbed_members"] != 10:
                        raise ValueError(f"Wind source or requested seed differs in {marker}")
                    if not checkpoint_valid(position, "wind_receipt", recorded):
                        raise ValueError(f"Invalid wind checkpoint for {seed}: {position}")
                    cached = position
            if cached is not None:
                with (cached/"tracks.pkl").open("rb") as stream:
                    copy = pickle.load(stream)
            else:
                copy=TCTracks([track.copy(deep=True) for track in native.data])
                copy.equal_timestep()
                copy.calc_perturbed_trajectories(nb_synth_tracks=10,seed=seed)
            runs,districts,families,events,hazard_sha=result_rows(engine,seed,case,copy,centers,Path(folder),sla,constants,ref,args.workers,cached)
            rows.extend(runs);ds.extend(districts);fs.extend(families);all_events.append(events)
            checks.append({"seed":seed,"hazard_sha256":hazard_sha})
            engine.banks.clear()
            print("Completed perturbation seed",seed,flush=True)
    city=pd.DataFrame(rows)
    if len(args.seeds)>1:
        invariant=city[city.catalogue.eq("hourly")].groupby(["profile","start_year"]).total
        np.testing.assert_allclose(invariant.min(),invariant.max(),rtol=1e-12,atol=.001)
    city.to_csv(args.out/"perturbation_city.csv",index=False)
    pd.DataFrame(ds).to_csv(args.out/"perturbation_district.csv",index=False)
    pd.DataFrame(fs).to_csv(args.out/"perturbation_families.csv",index=False)
    pd.concat(all_events).to_parquet(args.out/"perturbation_events.parquet",index=False)
    member_count_sensitivity(args.out)
    parents={"track_file":record(trackfile),"sla_file":record(sla_file),"assets":record(assets),
             "shoreline":record(coast),"parameters":record(parameters),"water":record(water)}
    (args.out/"perturbation_receipt.json").write_text(json.dumps(
        {"input_signatures":parents,"hazards":checks,"reference_seed":54,
         "support":"Each parent retains one annual frequency shared among its native hourly and ten perturbed paths."},
        ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
