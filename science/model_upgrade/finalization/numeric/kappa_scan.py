"""Isolated Shanghai-curve kappa scans using frozen R05 event and hazard inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "portable/legacy/终审_R03/release/environment"))
import sitecustomize  # packaged SSL compatibility for this Windows runtime
sys.path.insert(0, str(ROOT / "programs"))

from upgrade_losses import Replay, cache_input, replay_constants
from upgrade_vulnerability import LEGACY_KAPPA, _evaluate, WIND_HALF
from physical import DISTRICT_NAMES

RUN = ROOT / "model_upgrade/run"
UPSTREAM = ROOT / "work/closure-cold-author/upstream"
OUT = ROOT / "model_upgrade/finalization/numeric"
WINDOWS = (1945, 1980, 1995)
COEFFICIENTS = (0., .25, .5, .75, 1.)
CATALOGUES = ("native", "hourly", "n10_s54")
CLASSES = ("low_rise", "mid_rise", "high_rise", "non_residential")
PROFILE_NAMES = {"A": "nodef", "B": "coastal_crest_only", "C": "full_defence"}


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def class_scan() -> list[dict]:
    rows = [dict(config="all_zero", varied_class="all", coefficient=0.,
                 kappa_low=0., kappa_mid=0., kappa_high=0., kappa_nonres=0.),
            dict(config="baseline", varied_class="none", coefficient=np.nan,
                 kappa_low=LEGACY_KAPPA[0], kappa_mid=LEGACY_KAPPA[1],
                 kappa_high=LEGACY_KAPPA[2], kappa_nonres=LEGACY_KAPPA[3])]
    for v in COEFFICIENTS[1:]:
        rows.append(dict(config=f"all_{v:g}", varied_class="all", coefficient=v,
                         kappa_low=v,kappa_mid=v,kappa_high=v,kappa_nonres=v))
    for i, name in enumerate(CLASSES):
        for value in COEFFICIENTS:
            k = LEGACY_KAPPA.copy()
            k[i] = value
            rows.append(dict(config=f"{name}_{value:g}", varied_class=name,
                             coefficient=value, kappa_low=k[0], kappa_mid=k[1],
                             kappa_high=k[2], kappa_nonres=k[3]))
    return rows


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--select", nargs="*", choices=CATALOGUES, default=CATALOGUES)
    args = parser.parse_args()
    start_time = time.time()
    loss_dir = OUT / "source_event_tables"
    loss_dir.mkdir(exist_ok=True)
    events_out = OUT / "kappa_events.parquet"
    records: list[dict] = []
    event_inputs = []

    # Replay loads the frozen four-use assets and route arrays, but all new files
    # are directed to this isolated finalization folder.
    replay = Replay(argparse.Namespace(work=RUN, upstream=UPSTREAM))
    replay.out = loss_dir
    assets = replay.assets
    table = assets.wind_tables.get(25.7)
    if table is None:
        excess = np.maximum(0., np.arange(181, dtype=float) - 25.7)
        cube = (excess[None, :] / (WIND_HALF[:, None] - 25.7)) ** 3
        table = cube / (1. + cube)
        assets.wind_tables[25.7] = table

    per_config = class_scan()
    district_order = list(replay.dataset.districts)
    assert set(district_order) == set(DISTRICT_NAMES)
    print("district order",district_order,flush=True)
    for catalogue in args.select:
        tracks, wind_grid, wind_idx = cache_input(RUN / "winds", catalogue)
        snap = replay.cf.compute_surge_for_tracks(
            tracks, *replay_constants(replay.engine.cfg), label=catalogue)
        ids = snap.event_id.astype(str).to_numpy()
        parent = np.array([x.split("_gen", 1)[0] for x in ids], dtype=object)
        years = np.array([int(x[:4]) for x in parent], dtype=int)
        count = int(catalogue.split("_", 1)[0][1:]) if catalogue.startswith("n") and catalogue != "native" else 0
        scenario = "hist_replay" if catalogue == "native" else "present_2023_baseline"
        base = pd.read_parquet(RUN / "loss" / f"event_{catalogue}.parquet")
        base = base.loc[(base.method == "primary") & (base.scenario_id == scenario)].set_index(["profile", "event_key"])
        event_inputs.append(dict(catalogue=catalogue, events=len(ids), families=len(set(parent)),
                                 years_min=int(years.min()), years_max=int(years.max()),
                                 input_sha256=sha(RUN / "loss" / f"event_{catalogue}.parquet"),
                                 wind_cache_sha256=sha(RUN / "winds" / catalogue / "wind.hdf5")))
        print(f"Starting {catalogue}: {len(ids)} events", flush=True)

        for i, (event_id, year) in enumerate(zip(ids, years)):
            wind = wind_grid[i, wind_idx]
            stage = (float(snap.S_IB_m.iloc[i]) + float(snap.S_wind_m.iloc[i]) +
                     float(replay.sla.get((int(snap.event_year.iloc[i]), int(snap.event_month.iloc[i])), 0.)))
            # R05 primary event forcing uses factor=1 and no scenario sea-level offset.
            for profile in ("A", "B", "C"):
                base_row = base.loc[(PROFILE_NAMES[profile], event_id)]
                np.testing.assert_allclose(stage,base_row.TWL_m,rtol=1e-12,atol=1e-10)
                depth = replay.depths(np.full(len(replay.sites), stage), stage, "connected", profile)
                assert (depth[assets.use<4]>0).sum()==base_row.wet_buildings
                active = (depth >= .10) & (wind > 25.7) & (assets.domains[4][0] > 0)
                if np.any(active):
                    idx = np.flatnonzero(active)
                    # Reusing the exact R05 damage kernel only for wet buildings with
                    # simultaneous positive structural wind MDR makes the scan small.
                    result_rows = []
                    for cfg in per_config:
                        kappa = np.array([cfg["kappa_low"], cfg["kappa_mid"],
                                          cfg["kappa_high"], cfg["kappa_nonres"]], dtype=float)
                        res = _evaluate(
                            wind[idx], depth[idx], assets.district[idx], assets.use[idx],
                            assets.domains[4][0][idx], assets.floor_cost[idx], assets.floors[idx],
                            assets.new_class[idx], assets.old_class[idx], assets.p_old[idx],
                            assets.ss_class[idx], assets.theta[idx], assets.zero_delta[idx],
                            kappa, True, 0, 1., 25.7, table, False, .10)
                        result_rows.append(res[:, :, 3].sum(axis=1))
                else:
                    result_rows = [np.zeros(16, dtype=float) for _ in per_config]
                zero_index = next(j for j, c in enumerate(per_config) if c["config"] == "all_zero")
                zero_district = result_rows[zero_index]
                baseline_interaction = base_row.interaction
                delta0_city = float(zero_district.sum())
                if abs(delta0_city - float(baseline_interaction)) > max(1., abs(float(baseline_interaction)) * 1e-7):
                    raise AssertionError(
                        f"Zero-kappa overlap differs from stored primary interaction for {catalogue}/{event_id}/{profile}: "
                        f"{delta0_city} versus {baseline_interaction}")
                for cfg, coupled in zip(per_config, result_rows):
                    # Preserve the existing overlap term exactly and add only the
                    # independently scanned wind-depth coupling increment.
                    interaction_delta = coupled - zero_district

                    records.append(dict(
                        catalogue=catalogue, event_key=event_id,
                        parent_event_key=str(parent[i]), parent_year=int(year),
                        scenario=scenario, profile=profile, config=cfg["config"],
                        varied_class=cfg["varied_class"], coefficient=cfg["coefficient"],
                        kappa_low=cfg["kappa_low"], kappa_mid=cfg["kappa_mid"],
                        kappa_high=cfg["kappa_high"], kappa_nonres=cfg["kappa_nonres"],
                        wind=float(base_row.wind), base_surge=float(base_row.base_surge),
                        base_interaction=float(baseline_interaction),
                        interaction_delta_city=float(interaction_delta.sum()),
                        total=float(base_row.wind + base_row.base_surge + baseline_interaction + interaction_delta.sum()),
                        interaction_delta_by_district=json.dumps(interaction_delta.tolist()),
                        wet_wind_buildings=int(active.sum())))
            if (i + 1) % 100 == 0:
                print(f"{catalogue}: {i + 1}/{len(ids)} events", flush=True)

    frame = pd.DataFrame(records)
    frame.to_parquet(events_out, index=False, compression="zstd")
    summary = []
    district_rows = []
    # District base components come from the frozen primary outputs. The only
    # changed term is the incremental κ effect computed above.
    district_base = {}
    for cat in args.select:
        f = pd.read_parquet(RUN / "loss" / f"district_{cat}.parquet")
        scenario = "hist_replay" if cat == "native" else "present_2023_baseline"
        f = f.loc[(f.method == "primary") & (f.scenario_id == scenario)]
        district_base[cat] = f
    for (cat, profile, config), g in frame.groupby(["catalogue", "profile", "config"], sort=False):
        for start in WINDOWS:
            z = g.loc[(g.parent_year >= start) & (g.parent_year <= 2023)]
            member_count = int(cat.split("_", 1)[0][1:]) if cat.startswith("n") and cat != "native" else 0
            denominator = (2024 - start) * (member_count + 1)
            base_events = pd.read_parquet(RUN / "loss" / f"event_{cat}.parquet")
            scenario = "hist_replay" if cat == "native" else "present_2023_baseline"
            base_events = base_events.loc[(base_events.method == "primary") &
                                          (base_events.scenario_id == scenario) &
                                          (base_events.profile == PROFILE_NAMES[profile]) &
                                          base_events.parent_event_key.str[:4].astype(int).ge(start) &
                                          base_events.parent_year.le(2023)]
            # The event-level scan rows contain repeated profiles and configs.
            base_total = float(base_events.total.sum())
            base_wind = float(base_events.wind.sum())
            base_base = float(base_events.base_surge.sum())
            base_inter = float(base_events.interaction.sum())
            delta_city = float(z.interaction_delta_city.sum())
            total = (base_total + delta_city) / denominator
            wind = base_wind / denominator
            surge = (base_base + base_inter + delta_city) / denominator
            eal = total
            summary.append(dict(catalogue=cat, profile=profile, config=config, start_year=start,
                                end_year=2023, total_eal_cny_per_year=eal,
                                wind_eal_cny_per_year=wind,
                                surge_eal_cny_per_year=surge,
                                wind_share=wind / eal if eal else np.nan,
                                baseline_total_eal_cny_per_year=base_total/denominator,
                                baseline_surge_eal_cny_per_year=(base_base+base_inter)/denominator,
                                kappa_change_cny_per_year=delta_city/denominator,
                                events=len(z), families=int(z.parent_event_key.nunique())))
            # Calculate 16 district ranks from the immutable district base and
            # the scanned per-district interaction increments.
            base_d = district_base[cat]
            base_d = base_d.loc[(base_d.profile == PROFILE_NAMES[profile]) &
                                base_d.parent_year.ge(start) & base_d.parent_year.le(2023)]
            base_d = base_d.groupby("district")[["wind", "base_surge", "interaction", "total", "exposure"]].agg(
                {"wind": "sum", "base_surge": "sum", "interaction": "sum", "total": "sum", "exposure": "first"})
            changed = np.zeros(16)
            for values in z.interaction_delta_by_district:
                changed += np.asarray(json.loads(values), dtype=float)
            base_d = base_d.reindex(district_order)
            for idx, district_name in enumerate(district_order):
                row = base_d.loc[district_name]
                newtotal = float(row.total + changed[idx])
                district_rows.append(dict(catalogue=cat, profile=profile, config=config,
                                          start_year=start, district=DISTRICT_NAMES[district_name],
                                          exposure=float(row.exposure), total_eal_cny_per_year=newtotal/denominator,
                                          loss_per_thousand=newtotal/float(row.exposure)/denominator*1000.))

    city = pd.DataFrame(summary)
    ranks = pd.DataFrame(district_rows)
    ranks["absolute_rank"] = ranks.groupby(["catalogue", "profile", "config", "start_year"])[
        "total_eal_cny_per_year"].rank(ascending=False, method="min").astype(int)
    ranks["relative_rank"] = ranks.groupby(["catalogue", "profile", "config", "start_year"])[
        "loss_per_thousand"].rank(ascending=False, method="min").astype(int)
    city.to_csv(OUT / "kappa_city.csv", index=False, float_format="%.12g")
    ranks.to_csv(OUT / "kappa_district_ranks.csv", index=False, float_format="%.12g")
    diffs = city.merge(ranks.groupby(['catalogue','profile','config','start_year'],as_index=False).total_eal_cny_per_year.sum(),
                     on=['catalogue','profile','config','start_year'],suffixes=('','_sum'))
    np.testing.assert_allclose(diffs.total_eal_cny_per_year,diffs.total_eal_cny_per_year_sum,rtol=1e-10,atol=.01)
    inputs = [Path(__file__), UPSTREAM/"results/cold/assets/assets.parquet", UPSTREAM/"results/cold/water/sla_monthly.csv", ROOT / "programs/upgrade_losses.py", ROOT / "programs/upgrade_vulnerability.py",
              ROOT / "programs/upgrade_water_forcing.py", ROOT / "programs/upgrade_inundation.py",
              RUN / "flood/asset_routes.npz", RUN / "flood/sites.csv",
              *[RUN / "loss" / f"event_{c}.parquet" for c in args.select],
              *[RUN / "loss" / f"district_{c}.parquet" for c in args.select],
              *[RUN / "winds" / c / "wind.hdf5" for c in args.select],
              *[RUN / "winds" / c / "tracks.pkl" for c in args.select]]
    receipt = dict(
        scope="Four-use Shanghai Tu depth-damage curve, frozen primary wind and connected inundation, no ISR runoff adjustment; κ both common across classes and one-at-a-time by class.",
        classes=CLASSES, legacy_vector=LEGACY_KAPPA.tolist(), primary_kappa=[0.]*4, tested_coefficients=list(COEFFICIENTS),
        district_vector_order=[DISTRICT_NAMES[d] for d in district_order],
        catalogues=event_inputs, windows=[{"start": y, "end": 2023, "years": 2024-y} for y in WINDOWS],
        outputs={p.name: sha(p) for p in [events_out, OUT/"kappa_city.csv", OUT/"kappa_district_ranks.csv"]},
        inputs={str(p.relative_to(ROOT)): sha(p) for p in inputs if p.is_file()},
        elapsed_seconds=round(time.time()-start_time, 2),
        caveats=["This scans class coefficients around the existing vector, with other classes held at their original values.",
                 "No coefficient is calibrated from Shanghai repair amounts.",
                 "The current primary local curve includes overlap deductions at κ=0; the scan adds only the change from κ=0."])
    (OUT / "kappa_receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(city.query('catalogue=="n10_s54" and profile=="A" and start_year==1945').to_string(index=False), flush=True)
    print(json.dumps(receipt, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
