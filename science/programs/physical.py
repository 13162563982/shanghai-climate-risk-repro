"""Recompute R05 catalogue attribution from keyed event and district losses."""
import argparse
import hashlib
import json
import os
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
import numpy as np
import pandas as pd
from scipy.stats import rankdata

REVISION = Path(__file__).resolve().parents[1]
BASELINE = "present_2023_baseline"
CATALOGUE_START_YEARS = (1945, 1980, 1995)
PROFILES = {"nodef": "A", "coastal_crest_only": "B", "full_defence": "C"}
COMPONENTS = ["wind", "base_surge", "interaction", "total"]
DISTRICT_NAMES = dict(zip(
    "宝山区 长宁区 崇明区 奉贤区 虹口区 黄浦区 嘉定区 静安区 金山区 闵行区 浦东新区 普陀区 青浦区 松江区 徐汇区 杨浦区".split(),
    "Baoshan Changning Chongming Fengxian Hongkou Huangpu Jiading Jing'an Jinshan Minhang Pudong Putuo Qingpu Songjiang Xuhui Yangpu".split(),
))


def divide(numerator, denominator):
    n, d = np.broadcast_arrays(numerator, denominator)
    return np.divide(n, d, out=np.full(n.shape, np.nan, dtype=float), where=d != 0)


def record(path):
    with path.open("rb") as stream:
        return {"name": path.name, "sha256": hashlib.file_digest(stream, "sha256").hexdigest()}


def shared_resamples(family_ids, start, years, draws):
    rng = np.random.default_rng(202312 + start)
    family_years = np.array([int(sid[:4]) for sid in family_ids])
    n = len(family_ids)
    parent_draws = rng.multinomial(n, np.full(n, 1/n), size=draws)
    year_draws = rng.multinomial(years, np.full(years, 1/years), size=draws)
    blocks = (rng.integers(0, years, size=(draws,(years+4)//5,1)) + np.arange(5)) % years
    block_draws = np.array([np.bincount(selection, minlength=years)
                            for selection in blocks.reshape(draws,-1)[:,:years]])
    return {"parent_families":parent_draws, "calendar_years":year_draws[:,family_years-start],
            "five_year_blocks":block_draws[:,family_years-start]}


def catalogue_outputs(physical, out, draws):
    central = physical / "cases/central"
    event_file, district_file = central / "events.parquet", central / "event_district.parquet"
    events = pd.read_parquet(event_file)
    dz = pd.read_parquet(district_file)
    key = ["scenario_id", "event_key", "profile", "catalog"]
    np.testing.assert_allclose(events[COMPONENTS[:3]].sum(axis=1), events.total, atol=0.001, rtol=2e-12)
    check = dz.groupby(key)[COMPONENTS].sum().join(events.set_index(key)[COMPONENTS], rsuffix="_events", validate="one_to_one")
    assert len(check) == len(events)
    np.testing.assert_allclose(check[COMPONENTS], check[[c+"_events" for c in COMPONENTS]], atol=0.01, rtol=2e-12)
    dz = dz.merge(events[key + ["member_id"]], on=key, validate="many_to_one")
    names = ["native", "hourly", "expanded", "expanded"]
    definitions = [events.scenario_id.eq("hist_replay"), events.scenario_id.eq(BASELINE) & events.member_id.eq(0),
                   events.scenario_id.eq(BASELINE), events.scenario_id.isin(["ssp245_ar6_primary", "ssp585_ar6_primary"])]
    city_rows, dist_rows, summaries, influence, contrast_rows, scale_rows = ([] for _ in range(6))
    results = {}
    for name, keep, members in zip(names, definitions, (1, 1, 11, 11)):
        for scenario, subset in events.loc[keep].groupby("scenario_id"):
            for start in CATALOGUE_START_YEARS:
                end, years = 2023, 2024-start
                block = subset[subset.parent_year.between(start, end)].copy()
                support = block.groupby(["profile", "parent_event_key"]).size().unstack(0)
                assert len(support) > 0 and support.eq(members).all().all()
                fam = support.index.to_numpy()
                fam_year = np.array([int(sid[:4]) for sid in fam])
                assert set(fam) == set(events.loc[(events.scenario_id == "hist_replay")
                                                & (events.parent_year.between(start, end)), "parent_event_key"])
                weights = shared_resamples(fam,start,years,draws)
                meta = dict(catalogue=name, scenario=scenario, start_year=start, end_year=end,
                            families=len(fam), years=years, families_per_year=len(fam)/years,
                            zero_event_years=years-len(np.unique(fam_year)), members_per_family=members)
                panel = {}
                base_mask = (dz.scenario_id == scenario) & dz.parent_year.between(start, end)
                if name == "hourly":
                    base_mask &= dz.member_id.eq(0)
                for profile, label in PROFILES.items():
                    ev = block[block.profile == profile]
                    year_weight = 1 / (members * years)
                    fm = ev.groupby("parent_event_key")[COMPONENTS].sum().loc[fam] * year_weight
                    by_d = dz.loc[base_mask & (dz.profile == profile)]
                    amounts = by_d.groupby(["parent_event_key", "district"]).total.sum().unstack().loc[fam] * year_weight
                    exposure = by_d.groupby("district").exposure.first().reindex(amounts.columns)
                    if not by_d.groupby("district").exposure.nunique().eq(1).all():
                        raise ValueError("District exposure changed within the comparison")
                    city = fm.sum()
                    tot, wind = city.total, city.wind
                    detail = dict(**meta, profile=label)
                    city_rows.append(dict(**detail, **city.to_dict(), surge=tot-wind, wind_share=wind/tot,
                                          wet_events=int(ev.wet_buildings.gt(0).sum()),
                                          max_twl_m=float(ev.TWL_m.max())))
                    totals = amounts.sum()
                    np.testing.assert_allclose(totals.sum(), tot, atol=0.001, rtol=2e-12)
                    relative = totals/exposure*1000
                    ar, rr = totals.rank(method="min", ascending=False), relative.rank(method="min", ascending=False)
                    for district in totals.index:
                        dist_rows.append(dict(**detail, district=DISTRICT_NAMES[district], total=totals[district],
                                              exposure=exposure[district], loss_per_thousand=relative[district],
                                              absolute_rank=int(ar[district]), relative_rank=int(rr[district])))
                    for index, sid in enumerate(fam):
                        remainder = city - fm.iloc[index]
                        influence.append(dict(**detail, omitted_family=sid,
                                              fraction_total_removed=fm.total.iloc[index]/tot,
                                              remaining_eal=remainder.total, remaining_wind_share=remainder.wind/remainder.total))
                    for scheme, w in weights.items():
                        lc = w @ fm.to_numpy()
                        bootmeta = dict(**detail, scheme=scheme)
                        add_summary(summaries, bootmeta, "total_eal", lc[:,3])
                        add_summary(summaries, bootmeta, "wind_share", divide(lc[:,0], lc[:,3]))
                        dl = w @ amounts.to_numpy()
                        valid = lc[:,3] > 0
                        for metric, z in [("absolute_rank", dl), ("relative_rank", dl / exposure.to_numpy())]:
                            ranks = rankdata(-z[valid], axis=1, method="min")
                            for index, district in enumerate(amounts.columns):
                                add_summary(summaries, bootmeta, metric, ranks[:,index],
                                            district=DISTRICT_NAMES[district], rank=True)
                    panel[label] = fm
                    if label == "A":
                        for scale in (0.10, 0.176, 0.30, 0.50, 1.0):
                            surge = (tot-wind) * scale / .176
                            scale_rows.append(dict(**detail, surge_scale=scale, wind=wind, surge=surge,
                                                   total=wind+surge, wind_share=wind/(wind+surge),
                                                   surge_scale_for_parity=.176*wind/(tot-wind)))
                for a, b in (("A", "B"), ("B", "C"), ("A", "C")):
                    change = panel[a].total-panel[b].total
                    open_total = panel["A"].total
                    open_surge = open_total-panel["A"].wind
                    detail = dict(**meta, profile=a+"-"+b)
                    contrast_rows.append(dict(**detail, avoided=change.sum(),
                                              fraction_open_total=change.sum()/open_total.sum(),
                                              fraction_open_surge=change.sum()/open_surge.sum()))
                    for scheme, w in weights.items():
                        bootmeta = dict(**detail, scheme=scheme)
                        add_summary(summaries, bootmeta, "fraction_open_total", divide(w @ change, w @ open_total))
                        add_summary(summaries, bootmeta, "fraction_open_surge", divide(w @ change, w @ open_surge))
                results[(name,scenario,start)] = panel

    city, district, bootstrap, contrast = [pd.DataFrame(x) for x in (city_rows, dist_rows, summaries, contrast_rows)]
    city.to_csv(out/"catalogue_city.csv", index=False)
    baseline = city[city.scenario.isin(["hist_replay",BASELINE])]
    wide = baseline.pivot(index=["start_year","end_year","profile","families","years","zero_event_years"],
                          columns="catalogue",values=["total","wind","surge","wind_share"])
    wide.columns = ["_".join((catalogue,metric)) for metric,catalogue in wide.columns]
    wide.reset_index().to_csv(out/"catalogue_city_wide.csv",index=False)
    district.to_csv(out/"catalogue_district.csv", index=False)
    bootstrap.to_csv(out/"catalogue_bootstrap.csv", index=False)
    pd.DataFrame(influence).to_csv(out/"catalogue_leave_one_out.csv", index=False)
    contrast.to_csv(out/"defence_contrasts.csv", index=False)
    pd.DataFrame(scale_rows).to_csv(out/"surge_scale.csv", index=False)
    paired_catalogue(results,draws,out)
    comparisons = []
    for (name, scenario, start), panel in results.items():
        if name != "expanded" or scenario == BASELINE:
            continue
        ref = results[(name, BASELINE, start)]
        for profile in ref:
            a,b = ref[profile].total, panel[profile].total
            assert a.index.equals(b.index)
            for sid in a.index:
                comparisons.append(dict(scenario=scenario,start_year=start,profile=profile,
                                        family=sid, reference_eal=a[sid], scenario_eal=b[sid], delta_eal=b[sid]-a[sid]))
    pd.DataFrame(comparisons).to_csv(out/"paired_scenario_family_effects.csv",index=False)
    return city, district, bootstrap, [record(event_file), record(district_file)]


def paired_catalogue(results, draws, output):
    rows = []
    for start in CATALOGUE_START_YEARS:
        combinations = [("native","hist_replay"),("hourly",BASELINE),("expanded",BASELINE)]
        for left,right in zip(combinations,combinations[1:]):
            for profile in PROFILES.values():
                a = results[(*left,start)][profile]
                b = results[(*right,start)][profile]
                assert a.index.equals(b.index)
                indicators = {"total":(a.total,b.total), "wind":(a.wind,b.wind)}
                for scheme,w in shared_resamples(a.index,start,2024-start,draws).items():
                    labels = dict(first_catalogue=left[0], second_catalogue=right[0], start_year=start,
                                  end_year=2023, profile=profile, scheme=scheme)
                    for metric,(v0,v1) in indicators.items():
                        add_summary(rows,labels,metric+"_eal_difference",w @ (v1-v0))
                    changes = divide(w @ b.wind, w @ b.total) - divide(w @ a.wind, w @ a.total)
                    add_summary(rows,labels,"wind_share_difference",changes)
    pd.DataFrame(rows).to_csv(output/"paired_catalogue_differences.csv",index=False)


def add_summary(rows, keys, metric, x, district="City", rank=False):
    valid = np.isfinite(x)
    samples = x[valid]
    limits = np.quantile(samples, [.025,.5,.975]) if valid.any() else [np.nan]*3
    rows.append(dict(**keys, metric=metric, district=district, p025=limits[0], p50=limits[1],
                     p975=limits[2], n_defined=len(samples),
                     share_top1=float(np.mean(samples <= 1)) if rank else np.nan,
                     share_top3=float(np.mean(samples <= 3)) if rank else np.nan))


def sensitivities(physical, out):
    all_cases = []
    sources = []
    for source in sorted((physical/"cases").glob("*/district.csv")):
        name = source.parent.name
        g = pd.read_csv(source)
        g = g[g.view.eq("asof")].copy()
        g["profile"] = g.profile.map(PROFILES)
        g["district"] = g.district.map(DISTRICT_NAMES)
        g["loss_per_thousand"] = g.total/g.exposure*1000
        all_cases.append(g.assign(case=name))
        sources.append(record(source) | {"name": source.parent.name+"/district.csv"})
    panel = pd.concat(all_cases, ignore_index=True)
    panel.to_csv(out/"physical_sensitivity_district.csv", index=False)
    result = panel.groupby(["case","catalog","scenario_id","profile"], as_index=False)[COMPONENTS+["exposure"]].sum()
    result["wind_share"] = result.wind/result.total
    result["surge"] = result.total-result.wind
    result.to_csv(out/"physical_sensitivity_city.csv", index=False)
    index = result.set_index(["case","catalog","scenario_id","profile"])
    effect = index.loc["central"][["wind","base_surge","interaction","total"]].copy()
    none = index.loc["k_all_0"]
    effect["interaction_with_kappa_zero"] = none.interaction
    effect["increment_from_kappa"] = effect.interaction-none.interaction
    effect["share_eal_from_kappa"] = effect.increment_from_kappa/effect.total
    np.testing.assert_allclose(effect.increment_from_kappa, effect.total - none.total, atol=.01, rtol=2e-12)
    effect.to_csv(out/"kappa_attribution.csv")
    return sources


def sensitivity_windows(physical, out):
    cols = ["event_key","parent_event_key","parent_year","member_id","scenario_id","catalog","profile",
            "exposure",*COMPONENTS]
    rows, inputs = [], []
    keys = ["scenario_id","profile"]
    for source in sorted((physical/"cases").glob("*/events.parquet")):
        inputs.append(record(source) | {"name":source.parent.name+"/events.parquet"})
        events = pd.read_parquet(source,columns=cols)
        for catalogue, subset, members in [
            ("native",events.loc[events.catalog.eq("hist")],1),
            ("hourly",events.loc[events.catalog.eq("synth") & events.member_id.eq(0)],1),
            ("expanded",events.loc[events.catalog.eq("synth")],11),
        ]:
            for start in CATALOGUE_START_YEARS:
                subset_period = subset.loc[subset.parent_year.between(start,2023)]
                if subset_period.duplicated([*keys,"event_key"]).any():
                    raise ValueError("Duplicate events in a sensitivity experiment")
                counts = subset_period.groupby([*keys,"parent_event_key"]).size()
                if not counts.eq(members).all():
                    raise ValueError(f"Member count mismatch in {source.parent.name}")
                totals = subset_period.groupby(keys)[COMPONENTS].sum() / ((2024-start)*members)
                g = totals.assign(exposure=subset_period.groupby(keys).exposure.first()).reset_index()
                g["profile"] = g.profile.map(PROFILES)
                rows.append(g.assign(case=source.parent.name,catalogue=catalogue,start_year=start,end_year=2023))
    result = pd.concat(rows,ignore_index=True)
    result["wind_share"] = divide(result.wind,result.total)
    result["surge"] = result.total-result.wind
    result.to_csv(out/"physical_sensitivity_city_windows.csv",index=False)
    central = result.loc[result.case.eq("central")].set_index(["catalogue","scenario_id","profile","start_year","end_year"])
    key_cols = ["catalogue","scenario_id","profile","start_year","end_year"]
    primary = pd.read_csv(out/"catalogue_city.csv").rename(columns={"scenario":"scenario_id"}).set_index(key_cols)
    np.testing.assert_allclose(primary.total,central.loc[primary.index,"total"],atol=.001,rtol=2e-12)
    return inputs


def exposure_coverage(assets, out):
    cols = ["building_id","district","use","floor_area_m2","value_rebuild_2019",
            "old_community","old_cmab","age_source_primary","old_community",
            "Height","floors","p_old_legacy","p_old_mix","price_source_level",
            "market_n_months_community","market_n_months_district_observed",
            "market_n_months_district_via_city","market_n_months_city_direct"]
    frame = pd.read_parquet(assets,columns=list(dict.fromkeys(cols)))
    frame["district"] = frame.district.map(DISTRICT_NAMES)
    assert frame.building_id.is_unique and len(frame)==585033 and frame.district.notna().all()
    frame["missing_community_age"] = frame.old_community.isna()
    frame["missing_selected_age"] = frame.age_source_primary.eq("missing")
    frame["cmab_preferred"] = frame.age_source_primary.eq("CMAB_proxy")
    frame["community_used"] = frame.age_source_primary.eq("community_proxy")
    frame["age_sensitivity_active"] = (frame.use.eq("Residence") & frame.floors.le(30)
                                       & frame.Height.notna() & frame.missing_community_age)
    frame["market_district_months"] = frame.market_n_months_district_observed
    frame["market_city_months"] = frame.market_n_months_district_via_city + frame.market_n_months_city_direct
    frame["missing_height"] = frame.Height.isna()
    indicators = ["missing_community_age","missing_selected_age","cmab_preferred","community_used",
                  "age_sensitivity_active","missing_height"]
    def format_summary(frame, keys):
        g=frame.groupby(keys,as_index=False).agg(buildings=("building_id","size"), floor_area_m2=("floor_area_m2","sum"),
                   reconstruction_value_cny=("value_rebuild_2019","sum"),
                   market_community_months=("market_n_months_community","sum"),
                   market_district_months=("market_district_months","sum"),
                   market_city_months=("market_city_months","sum"),
                   **{name:(name,"sum") for name in indicators})
        for name in indicators:
            g["share_"+name] = g[name]/g.buildings
        return g
    district = format_summary(frame,["district"])
    np.testing.assert_equal(district.missing_community_age.sum(),155127)
    district.to_csv(out/"asset_coverage_by_district.csv",index=False)
    format_summary(frame,["use"]).to_csv(out/"asset_coverage_by_use.csv",index=False)
    return record(assets)


def figure(city, district, bootstrap, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family":"DejaVu Sans","font.size":10,"axes.spines.top":False,"axes.spines.right":False,
                         "pdf.fonttype":42, "savefig.dpi":300})
    fig, axs = plt.subplots(1,3,figsize=(11.2,4.25),layout="constrained",gridspec_kw={"width_ratios":[1,1,1.15]})
    methods = ["native","hourly","expanded"]
    labels = ["Native\ntracks","Hourly\ntracks","Expanded\ntracks"]
    q = city.query("profile=='A' and start_year==1945 and scenario in ['hist_replay', @BASELINE]").set_index("catalogue").loc[methods]
    x = np.arange(3)
    ax=axs[0]
    ax.bar(x,q.wind/1e9,color="#1c5978",label="Wind")
    ax.bar(x,(q.total-q.wind)/1e9,bottom=q.wind/1e9,color="#e4a35e",label="Surge and interaction")
    ax.set_xticks(x,labels)
    ax.set_ylabel("Annual reconstruction loss (billion 2019 CNY)")
    ax.legend(frameon=False,loc="upper left",fontsize=8)
    ax.text(-.15,1.025,"a",transform=ax.transAxes,weight="bold",fontsize=12)
    ax=axs[1]
    b=bootstrap.query("profile=='A' and scheme=='calendar_years' and metric=='wind_share' and scenario in ['hist_replay', @BASELINE]")
    for year, color, dx in [(1945,"#1c5978",-.12),(1980,"#a44823",.12)]:
        levels=b[b.start_year.eq(year)].set_index("catalogue").loc[methods]
        points=city[(city.profile=="A") & (city.start_year==year) & city.scenario.isin(["hist_replay", BASELINE])].set_index("catalogue").loc[methods].wind_share
        ax.vlines(x+dx, levels.p025*100, levels.p975*100, color=color, linewidth=1.7)
        ax.plot(x+dx, points*100,"o",color=color,label=f"{year}–2023")
    ax.axhline(50,color="#777777",linestyle=":",linewidth=.9)
    ax.set_xticks(x,labels)
    ax.set_ylim(0,103)
    ax.set_ylabel("Wind share of total loss (%)")
    ax.legend(frameon=False,loc="lower right",fontsize=8)
    ax.text(-.15,1.025,"b",transform=ax.transAxes,weight="bold",fontsize=12)
    ax=axs[2]
    rank=bootstrap.query("profile=='C' and start_year==1945 and scheme=='calendar_years' and metric=='relative_rank' and scenario in ['hist_replay', @BASELINE]")
    selection=rank[rank.catalogue.isin(["native","expanded"])].pivot(index="district",columns="catalogue",values="share_top3")
    selection=selection[selection.max(axis=1)>=.35].sort_values("expanded")
    yd = np.arange(len(selection))
    ax.barh(yd-.18,100*selection.native,height=.32,color="#838e95",label="Native tracks")
    ax.barh(yd+.18,100*selection.expanded,height=.32,color="#1c5978",label="Expanded tracks")
    ax.set_yticks(yd,selection.index)
    ax.set_xlim(0,100)
    ax.set_xlabel("Share of draws in top three (%)")
    ax.legend(frameon=False,loc="lower right",fontsize=8)
    ax.text(-.15,1.025,"c",transform=ax.transAxes,weight="bold",fontsize=12)
    fig.savefig(out/"figure_catalogue.png")
    fig.savefig(out/"figure_catalogue.pdf")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--legacy",type=Path,default=REVISION/"portable/legacy")
    ap.add_argument("--physical-source",type=Path)
    ap.add_argument("--asset-file",type=Path,help="Use the actual asset table from the upstream run")
    ap.add_argument("--out",type=Path,default=REVISION/"results/physical")
    ap.add_argument("--draws",type=int,default=2000)
    args=ap.parse_args()
    physical = args.physical_source or args.legacy/"终审_R03/physical/results"
    args.out.mkdir(parents=True,exist_ok=True)
    city,district,boot,sources = catalogue_outputs(physical,args.out,args.draws)
    sources += sensitivities(physical,args.out)
    sources += sensitivity_windows(physical,args.out)
    assets = args.asset_file or args.legacy/"planner-executor-documentations/manifests/S2-direct-R01/assets/assets.parquet"
    sources.append(exposure_coverage(assets,args.out))
    figure(city,district,boot,args.out)
    source_name = (physical.as_posix().split("/work/",1)[-1] if "/work/" in physical.as_posix()
                   else "provided physical model case outputs" if args.physical_source else "frozen R03 model case outputs")
    result = {"script":record(Path(__file__)), "draws_per_scheme":args.draws, "physical_source":source_name,
              "catalogue_windows":[[year,2023] for year in CATALOGUE_START_YEARS],
              "inputs":sources, "frequency": "one annual occurrence weight per parent family shared by its members",
              "scope": "paired catalogue and loss-function contrasts conditional on fixed buildings and 2019 reconstruction costs"}
    (args.out/"receipt.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")


if __name__=="__main__":
    main()
