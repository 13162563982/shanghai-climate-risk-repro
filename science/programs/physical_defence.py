"""Run controlled defence, river geometry and water-level sensitivity experiments."""
import argparse
import json
import os
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from physical import DISTRICT_NAMES, PROFILES, REVISION


DESIGNS = {
    "reference": ("as_reported", "smoothstep", 0.0, True),
    "constant_geometry": ("fixed_open_geometry", "smoothstep", 0.0, True),
    "legacy_response": ("as_reported", "legacy_response", 0.0, True),
    "all_river_districts": ("all_river_districts", "smoothstep", 0.0, True),
    "no_river_branch": ("no_river_branch", "smoothstep", 0.0, True),
    "water_minus1m": ("as_reported", "smoothstep", -1.0, True),
    "water_minus0p5m": ("as_reported", "smoothstep", -0.5, True),
    "water_plus0p5m": ("as_reported", "smoothstep", 0.5, True),
    "water_plus1m": ("as_reported", "smoothstep", 1.0, True),
    "legacy_response_plus1m": ("as_reported", "legacy_response", 1.0, True),
    "all_river_districts_plus1m": ("all_river_districts", "smoothstep", 1.0, True),
    "no_isr_depth_amplification": ("as_reported", "smoothstep", 0.0, False),
}


def physical_engine(args):
    """Reuse the locked building, wind, and loss kernel with an explicit input tree."""
    legacy = Path(os.path.abspath(args.legacy))
    os.environ["SHANGHAI_PROJECT"] = str(legacy)
    os.environ["SHANGHAI_PROJECT_ROOT"] = str(legacy)
    sys.path.insert(0, str(legacy / "终审_R03/physical"))
    from compute import Engine, S2, S4, cases
    cold = Path(os.path.abspath(args.upstream)) / "results/cold" if args.upstream else None
    coast = args.coast or (cold/"coast/building_coast_distance_m.npy" if cold else
                          legacy/"终审_R03/coast/results/building_coast_distance_m.npy")
    parameters = args.parameters or legacy/"终审_R03/observations/results/parameter_decision.json"
    assets = cold/"assets/assets.parquet" if cold else S2/"assets/assets.parquet"
    water = cold/"water/ssp_event_twl.csv" if cold else S4/"twl/ssp_event_twl.csv"
    engine = Engine(coast.resolve(),water,assets,cold)
    case = cases(json.loads(parameters.read_text(encoding="utf-8-sig")))["central"]
    return engine, case, coast, parameters, assets, water


def input_arguments(parser):
    parser.add_argument("--legacy",type=Path,default=REVISION/"portable/legacy")
    parser.add_argument("--upstream",type=Path,help="Root containing the rebuilt results/cold directory")
    parser.add_argument("--coast",type=Path,help="Override the aligned coast-distance array")
    parser.add_argument("--parameters",type=Path,help="Override the observational eligibility decision")
    parser.add_argument("--out",type=Path,default=REVISION/"results/physical")


def apply_geometry(engine, old, geometry, distances):
    if geometry == "fixed_open_geometry":
        engine.templates["full_defence"] = old["nodef"]
    elif geometry == "all_river_districts":
        for profile, (decay, reach) in zip(PROFILES, [(900,2500),(900,2500),(1500,5000)]):
            depth = 2*np.exp(-distances/decay)
            engine.templates[profile] = np.where((distances<=reach)&(depth>=.05),depth,0.)
    elif geometry == "no_river_branch":
        for profile in PROFILES:
            engine.profiles[profile]["huangpu_overbank_enabled"] = False


def plot_defence(city, output):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10,"axes.spines.top":False,
                         "axes.spines.right":False,"pdf.fonttype":42,"savefig.dpi":300})
    palette={"hist_replay":"#89949a","present_2023_baseline":"#1c5978","ssp585_ar6_primary":"#a44823"}
    labels={"hist_replay":"Native tracks","present_2023_baseline":"Expanded tracks",
            "ssp585_ar6_primary":"Expanded, SSP5-8.5"}
    selected=["water_minus1m","water_minus0p5m","reference","water_plus0p5m","water_plus1m"]
    d=city[city.design.isin(selected)]
    fig,axes=plt.subplots(1,2,figsize=(8.1,3.5),layout="constrained")
    for scenario,color in palette.items():
        subset=d[d.scenario.eq(scenario)].sort_values("imposed_level_offset_m")
        open_=subset[subset.profile.eq("A")]
        axes[0].plot(open_.imposed_level_offset_m,100*open_.wind_share,"o-",color=color,label=labels[scenario])
        axes[1].plot(subset.loc[subset.profile.eq("C"),"imposed_level_offset_m"],
                     subset.loc[subset.profile.eq("C"),"surge"]/1e6,"o-",color=color)
    axes[0].axhline(50,linestyle=":",color="#777777",linewidth=.8)
    axes[0].set_ylabel("Wind share of open-profile loss (%)")
    axes[0].legend(frameon=False,fontsize=8,loc="lower left")
    axes[1].set_ylabel("Residual surge loss in profile C\n(million 2019 CNY per year)")
    for index,ax in enumerate(axes):
        ax.set_xlabel("Imposed water-level offset (m)")
        ax.axvline(0,color="#bbbbbb",linewidth=.8,zorder=0)
        ax.set_xticks([-1,-.5,0,.5,1])
        ax.text(-.16,1.025,"ab"[index],transform=ax.transAxes,weight="bold",fontsize=12)
    fig.savefig(output/"figure_defence_stress.png")
    fig.savefig(output/"figure_defence_stress.pdf")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    input_arguments(ap)
    ap.add_argument("--designs",nargs="+",choices=DESIGNS,default=list(DESIGNS))
    ap.add_argument("--figures-only",action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    if args.figures_only:
        plot_defence(pd.read_csv(args.out/"defence_experiments_city.csv"),args.out)
        return
    engine, case, coast, parameters, assets, water = physical_engine(args)
    from compute import MAIN, S1, sha
    river_dist = S1/"T05/building_corridor_distances.parquet"
    data = pd.read_parquet(river_dist).set_index("building_id",verify_integrity=True).loc[engine.a.b.index]
    distances = data.dist_osm_m.to_numpy()
    original_profile = {p: d.copy() for p,d in engine.profiles.items()}
    original_templates = engine.templates.copy()
    original_delta = engine.a.delta.copy()
    city_rows, districts, indexed_events = [], [], []
    for design in args.designs:
        geometry, response, offset, use_isr = DESIGNS[design]
        engine.profiles = {p: d.copy() for p,d in original_profile.items()}
        engine.templates = original_templates.copy()
        engine.a.delta = original_delta if use_isr else np.zeros_like(original_delta)
        apply_geometry(engine, original_templates, geometry, distances)
        if response == "legacy_response":
            engine.profiles["full_defence"]["huangpu_curve"] = "legacy_defended"
        for scenario in MAIN:
            code = "hist" if scenario=="hist_replay" else "synth"
            heights = engine.water_group(code,scenario)
            heights["astronomical_tide_m"] = offset
            heights["TWL_m"] += offset
            events, by_district, _ = engine.evaluate(case,code,scenario,heights)
            event_df = pd.concat(events)
            d = pd.concat(by_district)
            d = d[d.view.eq("asof")].copy()
            d["profile"] = d.profile.map(PROFILES)
            d["district"] = d.district.map(DISTRICT_NAMES)
            labels = dict(design=design, geometry=geometry, river_response=response,
                          imposed_level_offset_m=offset, isr_depth_adjustment=use_isr)
            d["relative_per_thousand"] = d.total/d.exposure*1000
            districts.append(d.assign(**labels))
            ev = event_df.loc[event_df.parent_year.le(2023)].copy()
            ev["profile"] = ev.profile.map(PROFILES)
            cols = ["event_key","parent_event_key","catalog","scenario_id","profile","wet_buildings",
                    "max_depth_m","TWL_m","wind","base_surge","interaction","total"]
            indexed_events.append(ev[cols].assign(design=design))
            central_open = d.loc[d.profile.eq("A")].total.sum()
            for prof, x in d.groupby("profile"):
                event_profile = ev.loc[ev.profile.eq(prof)]
                total = float(x.total.sum())
                wind = float(x.wind.sum())
                city_rows.append(dict(**labels, catalogue=code, scenario=scenario, profile=prof,
                                      total=total, wind=wind, surge=total-wind, wind_share=wind/total,
                                      reduction_from_open=(central_open-total)/central_open,
                                      wet_events=int(event_profile.wet_buildings.gt(0).sum()),
                                      unique_wet_buildings=int(event_profile.wet_buildings.max()),
                                      max_twl_m=float(event_profile.TWL_m.max())))
            # Separate scenarios and treatment geometries have no shared banks worth retaining.
            engine.banks.clear()
        print("Defence", design, "completed",flush=True)
    city = pd.DataFrame(city_rows)
    city.to_csv(args.out/"defence_experiments_city.csv",index=False)
    pd.concat(districts).to_csv(args.out/"defence_experiments_district.csv",index=False)
    pd.concat(indexed_events).to_parquet(args.out/"defence_experiments_events.parquet",index=False)
    test = city[city.design.eq("constant_geometry")]
    ref = city[city.design.eq("reference")]
    if len(test) and len(ref):
        np.testing.assert_allclose(test.loc[test.profile.ne("C"),"total"],ref.loc[ref.profile.ne("C"),"total"],rtol=2e-12)
    isolated = city[city.design.eq("no_river_branch")]
    for scenario, g in isolated.groupby("scenario"):
        g = g.set_index("profile")
        np.testing.assert_allclose(g.at["B","total"],g.at["C","total"],rtol=2e-12)
    if set(args.designs)==set(DESIGNS):
        plot_defence(city,args.out)
    files = dict(shoreline=coast,parameters=parameters,assets=assets,water=water,river_distance=river_dist)
    signature = {key: {"file": f.name,"sha256": sha(f)} for key, f in files.items()}
    receipt = dict(inputs=signature,designs=args.designs,support="1945–2023 parents and 2019 CNY building portfolio",
                   interpretation="offsets are reference-level stress tests, without assigned tide frequencies or datum calibration")
    (args.out/"defence_receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
