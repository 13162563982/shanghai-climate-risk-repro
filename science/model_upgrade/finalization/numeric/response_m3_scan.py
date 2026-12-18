"""Isolate the corrected Huangpu response curve in the current R05 model."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "portable/legacy/终审_R03/release/environment"))
import sitecustomize  # packaged SSL compatibility for this Windows runtime
sys.path.insert(0, str(ROOT / "programs"))

from physical import DISTRICT_NAMES
from upgrade_losses import Replay, cache_input, replay_constants, mean_depth
from upgrade_vulnerability import _evaluate, WIND_HALF, ZERO_KAPPA

RUN = ROOT / "model_upgrade/run"
UPSTREAM = ROOT / "work/closure-cold-author/upstream"
OUT = ROOT / 'model_upgrade/finalization/numeric/response_m3'
CATALOGUES = tuple(f'n{n}_s{seed}' for n in (10,30,50) for seed in (54,1501,2843,4181,7907))
WINDOWS = (1945,1980,1995)
SCENARIO = dict.fromkeys(CATALOGUES,'present_2023_baseline')

def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def wrong_legacy_scale(stage: float) -> float:
    """R1-M3 legacy response with premature saturation at 3.11 m."""
    trigger, reference, full = 2.86, 3.11, 4.03
    x = min(1., max(0., (stage - trigger) / (reference - trigger)))
    response = x * x * (3. - 2. * x)
    if stage > reference:
        tail = min(1., max(0., (stage - reference) / (full - reference)))
        response = max(response, tail)
    return response


def correct_scale(stage: float) -> float:
    trigger, full = 2.86, 4.03
    x = min(1., max(0., (stage - trigger) / (full - trigger)))
    return x * x * (3. - 2. * x)


def legacy_river_depth(replay: Replay, stage: float) -> np.ndarray:
    z = replay.z
    pass_level, distance, site = replay.routes["river_crest"]
    depth = np.zeros(len(z), dtype=float)
    valid = (site >= 0) & np.isfinite(z) & np.isfinite(pass_level) & np.isfinite(distance)
    if not np.any(valid):
        return depth
    use = np.flatnonzero(valid)
    level = stage
    passed = level > pass_level[use]
    use = use[passed]
    if len(use) == 0:
        return depth
    available = np.maximum(0., level - z[use])
    available = np.minimum(available, max(0., level - 2.86))
    response = wrong_legacy_scale(level)
    candidate = np.minimum(available, 2. * np.exp(-distance[use] / 1500.) * response)
    candidate[candidate < .10] = 0.
    depth[use] = candidate
    return depth


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--select", nargs="*", choices=CATALOGUES, default=CATALOGUES)
    args = parser.parse_args()
    tic = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    replay = Replay(argparse.Namespace(work=RUN, upstream=UPSTREAM))
    assets = replay.assets
    threshold = 25.7
    excess = np.maximum(0., np.arange(181, dtype=float) - threshold)
    table = (excess[None, :] / (WIND_HALF[:, None] - threshold)) ** 3
    table /= (1. + table)
    district_order = list(replay.dataset.districts)
    assert set(district_order) == set(DISTRICT_NAMES)
    city_events, district_events, rows, rank_rows = [], [], [], []
    def loss(wind, depth, ix):
        result = _evaluate(wind[ix], depth[ix], assets.district[ix], assets.use[ix],
            assets.domains[4][0][ix], assets.floor_cost[ix], assets.floors[ix],
            assets.new_class[ix], assets.old_class[ix], assets.p_old[ix], assets.ss_class[ix],
            assets.theta[ix], assets.zero_delta[ix], ZERO_KAPPA, True, 0, 1., threshold, table, False, .10)
        return result[:, :, 2:4].sum(axis=(1, 2))

    for catalogue in args.select:
        scenario = SCENARIO[catalogue]
        tracks, winds, index = cache_input(RUN / "winds", catalogue)
        event_ids = [str(x.sid) for x in tracks.data]
        all_city = pd.read_parquet(RUN/"loss"/f"event_{catalogue}.parquet")
        all_dist = pd.read_parquet(RUN/"loss"/f"district_{catalogue}.parquet")
        for method, offset in (("primary",0.),):
            city = all_city.loc[(all_city.scenario_id==scenario)&(all_city.method==method)]
            current = city.loc[city.profile=="full_defence"].set_index("event_key").loc[event_ids]
            dist = all_dist.loc[(all_dist.scenario_id==scenario)&(all_dist.method==method)&(all_dist.profile=="full_defence")]
            expected = dist.assign(surge=dist.base_surge+dist.interaction).pivot(index='event_key',columns='district',values='surge').loc[event_ids,district_order].to_numpy()
            delta = np.zeros_like(expected)
            for i, (event_id,r) in enumerate(current.iterrows()):
                stage = float(r.TWL_m)
                if stage<=2.86:
                    old = np.zeros(16)
                    new = np.zeros(16)
                else:
                    wind = winds[i,index]
                    levels = np.full(len(replay.sites),stage)
                    correct_depth = replay.depths(levels,stage,"connected","C")
                    old_depth = np.maximum(mean_depth(levels,replay.z,*replay.routes["sea_crest"],0,6.),
                                           legacy_river_depth(replay,stage))
                    active = np.flatnonzero(((correct_depth>=.10)|(old_depth>=.10))&(assets.domains[4][0]>0))
                    old = loss(wind,old_depth,active)
                    new = loss(wind,correct_depth,active)
                np.testing.assert_allclose(new,expected[i],atol=.001,rtol=1e-10)
                np.testing.assert_allclose(new.sum(),r.base_surge+r.interaction,atol=.001,rtol=1e-10)
                delta[i]=old-new
                meta=dict(catalogue=catalogue, offset_m=offset, event_key=event_id, parent_year=r.parent_year, stage_m=stage)
                city_events.append(dict(**meta,legacy_surge=old.sum(),current_surge=new.sum(),delta_old_minus_new=delta[i].sum()))
                for j,name in enumerate(district_order):
                    district_events.append(dict(**meta, district=DISTRICT_NAMES[name],
                        legacy_surge=old[j],current_surge=new[j],delta_old_minus_new=delta[i,j]))
            print(catalogue,offset,'verified event-level losses',len(current),flush=True)
            for start in WINDOWS:
                ix = current.parent_year.between(start,2023).to_numpy()
                sub = current.loc[ix]
                open_ev = city.loc[(city.profile=="nodef")&city.parent_year.between(start,2023)]
                m=int(catalogue.split('_')[0][1:])
                assert sub.groupby('parent_event_key').size().eq(m+1).all()
                assert len(sub)==(m+1)*{1945:102,1980:59,1995:35}[start]
                den=(2024-start)*(m+1)
                open_total = open_ev.total.sum()/den
                open_surge = (open_ev.base_surge+open_ev.interaction).sum()/den
                total = sub.total.sum()/den
                surge = (sub.base_surge+sub.interaction).sum()/den
                extra = delta[ix].sum(axis=0)/den
                d = dist.loc[dist.parent_year.between(start,2023)].groupby('district').agg(
                    total=('total','sum'), exposure=('exposure','first')).loc[district_order]
                d['current_total'] = d.total/den
                d['current_surge'] = expected[ix].sum(axis=0)/den
                d['legacy_total'] = d.current_total+extra
                d['legacy_surge'] = d.current_surge+extra
                for k in ('current','legacy'):
                    d[k+'_absolute_rank'] = d[k+'_total'].rank(ascending=False,method='min').astype(int)
                    d[k+'_relative_rank'] = (d[k+'_total']/d.exposure).rank(ascending=False,method='min').astype(int)
                    d[k+'_surge_rank'] = d[k+'_surge'].rank(ascending=False,method='min').astype(int)
                np.testing.assert_allclose(d.current_total.sum(),total,atol=.01,rtol=1e-10)
                np.testing.assert_allclose(d.current_surge.sum(),surge,atol=.01,rtol=1e-10)
                key = dict(catalogue=catalogue,offset_m=offset,start_year=start,end_year=2023)
                rows.append(dict(**key, profile="C", families=sub.parent_event_key.nunique(), members=len(sub),
                    max_stage_m=sub.TWL_m.max(),above_trigger=int((sub.TWL_m>2.86).sum()),
                    affected_events=int((delta[ix].sum(axis=1)>.001).sum()),current_total=total,legacy_total=total+extra.sum(),
                    current_surge=surge,legacy_surge=surge+extra.sum(),old_minus_new=extra.sum(),
                    open_total=open_total,open_surge=open_surge,
                    current_avoided_total_fraction=1-total/open_total,
                    legacy_avoided_total_fraction=1-(total+extra.sum())/open_total,
                    current_avoided_surge_fraction=1-surge/open_surge,
                    legacy_avoided_surge_fraction=1-(surge+extra.sum())/open_surge,
                    changed_absolute_ranks=int((d.current_absolute_rank!=d.legacy_absolute_rank).sum()),
                    changed_relative_ranks=int((d.current_relative_rank!=d.legacy_relative_rank).sum()),
                    changed_surge_ranks=int((d.current_surge_rank!=d.legacy_surge_rank).sum())))
                for name, r in d.drop(columns='total').iterrows():
                    rank_rows.append(dict(**key,district=DISTRICT_NAMES[name],**r.to_dict()))
    outputs=[]
    for kind,contents in [('events',city_events),('district_events',district_events)]:
        out=OUT/f'river_curve_{kind}.parquet'
        pd.DataFrame(contents).to_parquet(out,index=False,compression='zstd')
        outputs.append(out)
    curve=[dict(stage_m=x, current=correct_scale(x),legacy=wrong_legacy_scale(x)) for x in (2.86,3.,3.11,3.25,3.57,4.03)]
    for kind,contents in [('city',rows),('district_ranks',rank_rows),('function_values',curve)]:
        out=OUT/f'river_curve_{kind}.csv'
        pd.DataFrame(contents).to_csv(out,index=False,float_format='%.12g')
        outputs.append(out)
    inputs = [Path(__file__),ROOT / "programs/upgrade_losses.py",ROOT / "programs/upgrade_vulnerability.py",
              UPSTREAM/"results/cold/assets/assets.parquet", RUN/"flood/asset_routes.npz",RUN/"flood/sites.csv"]
    for cat in args.select:
        inputs += [RUN/'loss'/f'{prefix}_{cat}.parquet' for prefix in ('event','district')]
        inputs += [RUN/'winds'/cat/f for f in ('tracks.pkl','wind.hdf5','asset_wind_index.npy')]
    receipt=dict(scope='Change only the C river transfer function on the same four-use portfolio and connected routes. The regional event stage is held fixed within each pair, at the primary stage only, over 15 size/seed pairs. All amounts are 2019 CNY.',
        current='smoothstep((TWL-2.86)/(4.03-2.86))',
        legacy='smoothstep((TWL-2.86)/(3.11-2.86)) with the published maximum against the linear tail',
        delta='legacy minus current',elapsed_seconds=round(time.time()-tic,2),
        inputs={p.relative_to(ROOT).as_posix():sha(p) for p in inputs},outputs={p.name:sha(p) for p in outputs},
        limitations='Neither branch is an observational test of defence operations or historical urban flooding.')
    (OUT/'river_curve_receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(pd.DataFrame(curve).to_string(index=False))
    print(pd.DataFrame(rows).to_string(index=False))

if __name__=='__main__':
    OUT.mkdir(exist_ok=True)
    main()
