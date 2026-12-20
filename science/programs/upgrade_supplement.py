"""Build the combined Supplementary Information, with an identified baseline archive."""
from argparse import ArgumentParser
from pathlib import Path
import json
import re

import fitz
import pandas as pd
import numpy as np

from physical import REVISION

ROOT=REVISION/"model_upgrade"
BASE=ROOT/"baseline/manuscript/Supplement.pdf"
COLOR=(.14,.27,.34)
LEGACY_LABEL="Prior R05 evidence and sensitivity analyses"


class Proof:
    def __init__(self):
        self.doc=fitz.open()
        self.bookmarks=[]

    def page(self,title,description,bookmark=True):
        p=self.doc.new_page(width=842,height=595)
        p.draw_rect(fitz.Rect(0,0,842,12),color=COLOR,fill=COLOR)
        p.insert_text((43,38),"ZHU AND CHEN   |   SHANGHAI TYPHOON RISK",fontsize=9,color=COLOR,fontname="hebo")
        p.insert_text((43,66),title,fontsize=17,color=COLOR,fontname="hebo")
        free=p.insert_textbox(fitz.Rect(43,80,795,129),description,fontsize=10,color=(.2,.24,.27),lineheight=1.20)
        if free<0:
            raise ValueError(f"Supplement subtitle overflow: {title}")
        p.insert_text((43,567),"R06   |   Shanghai typhoon risk",fontsize=8,color=COLOR)
        p.insert_text((775,567),str(p.number+1),fontsize=8,color=COLOR)
        if bookmark:
            self.bookmarks.append([1,title,p.number+1])
        return p

    def table(self,title,description,data,rename=None,rows=22):
        if len(data)==0:
            raise ValueError(f"Empty supplementary table: {title}")
        data=data.rename(columns=rename or {})
        data=data.replace({np.inf:np.nan,-np.inf:np.nan})
        numbers=[pd.api.types.is_numeric_dtype(data[c]) for c in data]
        def display_value(val):
            if pd.isna(val):
                return "n/a"
            if isinstance(val,(int,bool,np.integer)):
                return str(val)
            if isinstance(val,(float,np.floating)):
                return f"{val:.5g}"
            return str(val)
        labels=[[str(c)]+[display_value(v) for v in data[c]] for c in data]
        widths=np.array([max(fitz.get_text_length(t,fontsize=8.7,fontname="hebo" if i==0 else "helv")
                            for i,t in enumerate(values))+12 for values in labels])
        widths=widths+(752.-widths.sum())/len(widths) if widths.sum()<752 else widths*752./widths.sum()
        starts=np.r_[43.,43.+np.cumsum(widths)]
        def cell(page,idx,y,text,header=False):
            font="hebo" if header else "helv"
            size=min(8.7,(widths[idx]-8)/max(1.,fitz.get_text_length(text,fontname=font,fontsize=1)))
            if size<7.4:
                raise ValueError(f"Label too long in {title}: {text}")
            x=starts[idx]+4
            if numbers[idx]:
                x=starts[idx+1]-4-fitz.get_text_length(text,fontname=font,fontsize=size)
            page.insert_text((x,y),text,fontname=font,fontsize=size,color=(1,1,1) if header else (.10,.18,.22))
        for start in range(0,len(data),rows):
            page=self.page(title+(" (continued)" if start else ""),description,bookmark=(start==0))
            display=data.iloc[start:start+rows]
            left,top=43,135
            page.draw_rect(fitz.Rect(left,top,left+752,top+21),color=COLOR,fill=COLOR)
            for j,name in enumerate(display.columns):
                cell(page,j,top+14,str(name),True)
            y=top+21
            for i,row in enumerate(display.itertuples(index=False,name=None)):
                if i%2==0:
                    page.draw_rect(fitz.Rect(left,y,left+752,y+17),color=None,fill=(.93,.96,.96))
                for j,val in enumerate(row):
                    cell(page,j,y+12,display_value(val))
                y+=17


def select(city):
    return city.query("(catalogue=='expanded' or scenario in ['hist_replay','present_2023_baseline']) and ((catalogue!='expanded') or (seed==54 and perturbed_members==10))")


def supplement(work,edition):
    p=Proof()
    p.page("Supplementary Information","How storm catalogues shape typhoon risk estimates for buildings and housing in Shanghai")
    titles=["Wind forcing validation","Yagi wind and damage diagnostics and reported outer wind radii","Water-level definitions and station comparison",
            "Matched inundation process tests","Portfolio losses and model contrasts","Catalogue uncertainty",
            "District screening results","Housing and climate index recalculation","Source and parameter provenance",
            "Historical damage comparison","Limits of the model upgrade","Data sources and access","Coupling, river response and joint forcing","Tail windows and price model","Age and valuation","District-by-use asset coverage","Price-source coverage"]
    for i,title in enumerate(titles,1):
        p.doc[0].insert_text((52,127+i*18),f"Upgrade Table U{i}. {title}",fontsize=10,color=COLOR,fontname='hebo')
    t=p.doc[0].insert_textbox(fitz.Rect(52,455,795,541),
        "The archive following Table U17 preserves earlier source evidence and historical sensitivity analyses. Pages state when their calculations use the previous loss model. Tables U1 to U17 supply the current primary results and model diagnostics.",fontsize=11,color=COLOR)
    w=pd.read_csv(ROOT/"wind/wind_scores.csv").query("factor==1")
    labels={"USA_H10_pressure_vmax":"H10, pressure","USA_H10_reported_vmax":"H10, reported","USA_H08":"H08","CMA_H10_pressure_vmax":"CMA H10, pressure","USA_H10_450km":"H10, 450 km radius"}
    w["candidate"]=w.candidate.map(labels).fillna(w.candidate)
    p.table("Upgrade Table U1. Wind forcing validation",
      "Each stage uses common station observations. Replacement requires lower peak MAE and in-range RMSE in both development and geographic tests and no increase in missed strong winds. No geographic holdout observation reached 25.7 m/s. H10 remains the reference. Errors are in m/s.",
      w[["stage","candidate","storms","pairs","peak_mae_ms","rmse_in_range_ms","exceedances_25.7","misses_25.7"]],
      {"stage":"Holdout group","candidate":"Model","storms":"Storms","pairs":"Pairs","peak_mae_ms":"Peak MAE",
       "rmse_in_range_ms":"In-range RMSE","exceedances_25.7":"Observed exceedances","misses_25.7":"Misses"})
    y=pd.read_csv(ROOT/"wind/yagi_city_wind.csv")

    y=y[y.area.isin(["All grid cells","虹口区","松江区"])].copy()
    y["model"]=y.model.map({"r05_historical_stored":"Previous stored field",
          "USA_H10_pressure_vmax_native_uncensored":"H10 pressure, native",
          "USA_H10_pressure_vmax_hourly_uncensored":"H10 pressure, hourly",
          "USA_H10_reported_vmax_native_uncensored":"H10 reported, native",
          "CMA_H10_pressure_vmax_native_uncensored":"CMA H10 pressure, native"})
    if y.model.isna().any():
        raise ValueError("Unidentified wind reconstruction")
    y["area"]=y.area.replace({"虹口区":"Hongkou, homes","松江区":"Songjiang, homes"})
    y=y.rename(columns={"model":"Wind reconstruction","area":"Spatial support","n":"Count","peak_ms":"Peak wind (m/s)","positives":"Nonzero","at_least_17p5":"At or above 17.5","above_25p7":"Above 25.7"})
    p.table("Upgrade Table U2. Yagi wind and damage diagnostics",
      "The two documented property incidents are a wind-lifted rooftop panel and roof tiles struck by a fallen branch. District counts represent residential building locations. Wind speeds are in m/s. Storing weak winds recovers a nonzero field, but the modelled peak remains below the 25.7 m/s structural damage onset.",y)
    r34=pd.read_csv(ROOT/"r34/r34_summary.csv").query("support in ['all','yagi','other_storms','within_reported_quadrant','outside_reported_quadrant']").copy()
    r34["support"]=r34.support.map({"all":"All reports","yagi":"Yagi","other_storms":"Other events","within_reported_quadrant":"Inside R34","outside_reported_quadrant":"Outside R34"})
    p.table("Upgrade Table U2. Reported outer wind radii",
       "Exact UTC pairs with unfilled US-agency quadrant radii. A reported maximum radius at 34 knots defines an envelope. Point winds may differ within it. The airport and regional reports retain their original averaging periods and exclude gusts. These tests use a lower threshold than the structural wind model.",
       r34[["support","station_times","storms","isd_exceedances","h10_exceedances","joint_exceedances","isd_exceedances_h10_missed","h10_exceedances_without_isd_hit"]],
       {"support":"Sample","station_times":"Station times","storms":"Storms","isd_exceedances":"Observed","h10_exceedances":"Model","joint_exceedances":"Both","isd_exceedances_h10_missed":"Missed","h10_exceedances_without_isd_hit":"Model only"})
    w=pd.read_csv(ROOT/"water/site_residual_scores.csv")
    w["event"]=w.sid.map({"2021197N17135":"In-fa","2022247N26147":"Muifa"})
    w["comparison"]=w.comparison.map({"regional_meteorological_m":"Regional meteorological","regional_plus_monthly_sla_m":"Regional plus SLA",
        "ib_m":"Site pressure only","scalar_stage_m":"Site scalar","meteorological_m":"Site directional",
        "site_meteorological_plus_sla_m":"Site directional plus SLA","site_scalar_plus_sla_m":"Site scalar plus SLA"}).fillna(w.comparison)
    p.table("Upgrade Table U3. Water-level definitions and station comparison",
      "Published de-tided station series. Matched time points are irregular observations, generally several hours apart, not elapsed hours. Winnie and Wipha workbook levels lack documented de-tiding. A direct residual error for those levels is undefined.",
      w[["event","comparison","paired_hours","bias_m","rmse_m","model_peak_m","observed_peak_m","peak_time_difference_h"]],
      {"event":"Event","comparison":"Model quantity","paired_hours":"Matched time points","bias_m":"Bias (m)","rmse_m":"RMSE (m)","model_peak_m":"Model peak (m)","observed_peak_m":"Observed peak (m)","peak_time_difference_h":"Time error (h)"})
    hydraulic=json.loads((ROOT/"water/anuga_receipt.json").read_text(encoding="utf-8-sig"))
    records=pd.DataFrame(hydraulic["pudong_river_only"])
    p.table("Upgrade Table U4. Matched inundation process tests",
      "Pudong river-only crop with common 18 h boundary time series and 4.5 m imposed peak. Wet-cell threshold is 0.10 m. We sample triangle depths every 1,800 s and retain the largest triangle peak per cell. The boundary is constructed.",
      records[["cell_m","n_land_cells","static_wet_cells_0p10m","routed_wet_cells_0p10m","relative_peak_storage_mass_error"]],
      {"cell_m":"Grid (m)","n_land_cells":"Land grid cells","static_wet_cells_0p10m":"Static wet cells",
       "routed_wet_cells_0p10m":"ANUGA wet cells","relative_peak_storage_mass_error":"Volume residual"})
    jn=pd.read_csv(REVISION/"physics/author/numeric/jinshan/matched_jinshan.csv")
    p.table("Upgrade Table U4. Jinshan coastal transect",
       "A 3.15 km square of mapped terrain around 121.369 E, 30.730 N. The coastal inlet follows connected shoreline cells. A synthetic 18-hour stage peaks at 4.5 m. We take the time maximum of cell means, area-weighted over triangles every 300 s. This differs from Pudong. Changing resolution also changes bed and inlet masks.",
       jn[["grid_m","cfl","n_land","n_source_cells","proxy_wet_km2","wet_km2","proxy_jaccard","proxy_depth_mae_m"]],
       {"grid_m":"Grid (m)","cfl":"Courant limit","n_land":"Land cells","n_source_cells":"Inlet cells","proxy_wet_km2":"Proxy (km²)","wet_km2":"ANUGA (km²)","proxy_jaccard":"Wet Jaccard","proxy_depth_mae_m":"Depth MAE (m)"})
    twin=pd.read_csv(ROOT/"water/anuga_coast_river_joint.csv")
    cols=[x for x in twin.columns if x in ["profile","dx_m","connected_static_wet_km2","finite_volume_wet_km2","mass_balance_peak_storage_relative_error"]]
    if len(cols)<4:
        cols=list(twin.columns[:7])
    p.table("Upgrade Table U4. Separate and combined inlets",
      "A constructed two-inlet topography isolates differences between the numerical methods. Each pair has the same inflow locations, complete stage series, and wet threshold.",
      twin[cols], {"profile":"Water source","dx_m":"Grid (m)","connected_static_wet_km2":"Static wet km²","finite_volume_wet_km2":"Routed wet km²","mass_balance_peak_storage_relative_error":"Relative volume residual"})
    city=pd.read_csv(work/"tables/city.csv")
    reference=select(city).query("method=='primary' and start_year==1945").copy()
    reference["scenario"]=reference["scenario"].replace({"hist_replay":"Reference","present_2023_baseline":"Reference",
                                    "ssp245_ar6_primary":"SSP2-4.5","ssp585_ar6_primary":"SSP5-8.5"})
    for col in ["wind","base_surge","interaction","total","surge"]:
        reference[col]/=1e6
    reference["wind_share"]*=100
    p.table("Upgrade Table U5. Wind and attributed surge losses",
      "Annual amounts use million 2019 CNY and 1945 to 2023 family weights. The signed adjustment equals attributed surge minus base surge. A is open, B adds coastal protection and C adds river protection. The expanded reference uses seed 54 and ten perturbations per parent.",
      reference[["catalogue","scenario","profile","wind","base_surge","interaction","surge","total","wind_share"]].sort_values(["catalogue","scenario","profile"]),
      {"catalogue":"Catalogue","scenario":"Forcing","profile":"Profile","wind":"Wind","base_surge":"Base surge",
        "interaction":"Adjustment","surge":"Attributed surge","total":"Total","wind_share":"Wind (%)"})
    avoided=select(pd.read_csv(work/"tables/defence.csv")).query("method=='primary' and start_year==1945").copy()
    avoided["scenario"]=avoided["scenario"].replace({"hist_replay":"Reference","present_2023_baseline":"Reference",
                                    "ssp245_ar6_primary":"SSP2-4.5","ssp585_ar6_primary":"SSP5-8.5"})
    for col in ["total","surge","avoided_eal_cny_per_year"]:
        avoided[col]/=1e6
    for col in ["avoided_total_fraction","avoided_surge_fraction"]:
        avoided[col]*=100
    p.table("Upgrade Table U5. Avoided and residual losses",
      "Annual losses are in million 2019 CNY. Each change is measured against profile A under the same catalogue and forcing. The total reduction uses the open total as denominator. The surge reduction uses the open surge contribution and is undefined when this is zero.",
      avoided[["catalogue","scenario","profile","total","surge","avoided_eal_cny_per_year","avoided_total_fraction","avoided_surge_fraction"]].sort_values(["catalogue","scenario","profile"]),
      {"catalogue":"Catalogue","scenario":"Forcing","profile":"Profile","total":"Residual total","surge":"Residual surge",
       "avoided_eal_cny_per_year":"Avoided total","avoided_total_fraction":"Total cut (%)","avoided_surge_fraction":"Surge cut (%)"})
    j=select(city).query("start_year==1980 and scenario in ['hist_replay','present_2023_baseline']")
    j=j[(j.profile=='A')|j.method.eq("primary")].copy()
    j["total"]/=1e6
    j["surge"]/=1e6
    j["wind_share"]*=100.
    j["method"]=j.method.str.replace("_"," ").str.replace("0p5m","0.5 m").str.replace("1m","1 m")
    p.table("Upgrade Table U5. Portfolio losses and model contrasts",
      "Four primary building uses and supplementary full-portfolio proxies. Annual amounts in million 2019 CNY. Window 1980 to 2023. The wind onset is 25.7 m/s in the reference, 23 m/s in the lower case and 28.5 m/s in the higher case. Scaled (0.176) and unscaled legacy curves here include runoff and coupling. The following factorial tables isolate the curves with both off.",
      j[["catalogue","profile","method","total","surge","wind_share"]].sort_values(["catalogue","method","profile"]),
      {"catalogue":"Catalogue","profile":"Profile","method":"Loss setup","total":"Annual total","surge":"Attributed surge","wind_share":"Wind (%)"},rows=19)
    fc=pd.read_csv(work/"factorial/paired.csv")
    for start,g in fc.groupby("start_year"):
        g=g.copy()
        for col in ("native","hourly","expanded"):
            g[col]*=100
        g["curve"]=g.curve.replace({"legacy_scaled":"Legacy 0.176","legacy_unscaled":"Legacy 1","Tu":"Shanghai"})
        g["crosses_half"]=g.crosses_half.map({True:"Yes",False:"No"})
        p.table(f"Upgrade Table U5. Matched factorial contrasts, {start} to 2023",
               "Four common uses, profile A, ten perturbations per family and seed 54. All cells exclude the extra effective-depth multipliers. The change is perturbed minus native in percentage points. A crossing means that the native share is below 50% and the perturbed share is above 50%.",
               g[["propagation","onset","curve","native","hourly","expanded","change_pp","crosses_half"]],
               {"propagation":"Routing","onset":"Onset (m/s)","curve":"Curve","native":"Native (%)","hourly":"Hourly (%)","expanded":"Perturbed (%)","change_pp":"Change (pp)","crosses_half":"Crossing"})
    ranges=pd.read_csv(work/"tables/seed_ranges.csv").query("scenario=='present_2023_baseline'")
    for c in ["point_min","point_max"]:
        ranges[c]*=100.
    p.table("Upgrade Table U6. Catalogue uncertainty",
      "Wind shares under open conditions and the upgraded four-use portfolio. The next page summarises single-family omissions and five-year block intervals. Event-level inputs are available for reanalysis.",
      ranges[["start_year","members","seeds","point_min","point_max","above_half"]],
      {"start_year":"Window starts","members":"Perturbations","seeds":"Seeds","point_min":"Minimum wind (%)","point_max":"Maximum wind (%)","above_half":"Above 50% (n)"})
    historical="profile=='A' and scenario in ['hist_replay','present_2023_baseline']"
    boots=select(pd.read_csv(work/"tables/bootstrap.csv")).query(historical)
    boots=boots.query("scheme=='five_year_blocks' and metric=='wind_share'").copy()
    leave=select(pd.read_csv(work/"tables/family_leave_one.csv")).query(historical)
    ranked=leave.sort_values("fraction_total_removed",ascending=False).drop_duplicates(["catalogue","start_year"])
    bounds=leave.groupby(["catalogue","start_year"]).remaining_wind_share.agg(["min","max"]).reset_index()
    tested=boots.merge(ranked,on=["catalogue","start_year"],validate="one_to_one").merge(bounds,on=["catalogue","start_year"])
    for col in ["p025","p50","p975","remaining_wind_share","min","max"]:
        tested[col]*=100
    p.table("Upgrade Table U6. Family omission and five-year block resampling",
      "All wind shares are percentages of open-profile loss. Resampling uses five-year calendar blocks. The family reported for each row has the largest contribution to total loss. The final two columns span all single-family omissions. The expanded configuration uses ten perturbations and seed 54.",
      tested[["catalogue","start_year","p025","p50","p975","omitted_family","remaining_wind_share","min","max"]].sort_values(["start_year","catalogue"]),
      {"catalogue":"Catalogue","start_year":"From","p025":"2.5th","p50":"Median","p975":"97.5th","omitted_family":"Largest family",
       "remaining_wind_share":"After omission","min":"LOO min","max":"LOO max"})
    dr=pd.read_csv(work/"tables/district.csv").query("method=='primary' and catalogue=='expanded' and seed==54 and perturbed_members==10 and scenario=='present_2023_baseline' and start_year==1945").copy()
    dr["total"]/=1e6
    p.table("Upgrade Table U7. District screening results",
      "1945 to 2023 with seed 54 and ten perturbations per family. Absolute amounts in million 2019 CNY per year. Relative rates use district reconstruction cost.",
      dr[["profile","district","total","loss_per_thousand","absolute_rank","relative_rank"]].sort_values(["profile","absolute_rank"]),
      {"profile":"Profile","district":"District","total":"Annual loss","loss_per_thousand":"Per 1,000 CNY","absolute_rank":"Absolute rank","relative_rank":"Relative rank"},rows=16)
    rank=select(pd.read_csv(work/"tables/rank_intervals.csv")).query(
        "profile=='C' and scenario=='present_2023_baseline' and catalogue=='expanded' and start_year==1945").copy()
    rank["fraction_first"]*=100
    p.table("Upgrade Table U7. District rank uncertainty",
        "Full-protection scenario C for the 1945 to 2023 perturbed reference. Absolute ranks use district loss and relative ranks use loss per unit of reconstruction value. The share ranked first is a resampling frequency.",
        rank[["district","metric","p025","p50","p975","fraction_first"]].sort_values(["metric","p50"]),
        {"district":"District","metric":"Loss measure","p025":"2.5th rank","p50":"Median rank","p975":"97.5th rank","fraction_first":"Ranked first (%)"},rows=16)
    ep=pd.read_csv(work/"indices/endpoints.csv").query("n_paths==500 and seed==42").copy()
    ep=ep[(ep.branch=="dynamic_ev")|ep.variant.eq("pure")]
    ep["branch"]=ep.branch.str.replace("_"," ")
    ep["scenario"]=ep.scenario.replace({"baseline":"Reference","ssp245":"SSP2-4.5","ssp585":"SSP5-8.5"})
    p.table("Upgrade Table U8. Housing and climate index recalculation",
      "Paired model paths and diagnostics are archived by branch. This display reports selected December 2050 median results with common matched price assumptions.",
      ep[["branch","variant","scenario","CRI_p50","HSI_p50","CCHI_p50","CCHI_from_2023_pct","CCHI_from_sameyear_pct"]],
      {"branch":"Conditional branch","variant":"Housing","scenario":"Scenario","CRI_p50":"CRI","HSI_p50":"HSI","CCHI_p50":"CCHI","CCHI_from_2023_pct":"vs 2023 (%)","CCHI_from_sameyear_pct":"vs reference (%)"},rows=15)
    score=pd.read_csv(work/"indices/cri_retrospective_scores.csv").iloc[0]
    assoc=pd.read_csv(work/"indices/historical_association.csv").query("segment=='all' and block_months==12 and variant in ['pure','fixed']")
    p.table("Upgrade Table U8. Climate and housing associations",
        f"Paired 12-month moving blocks for historical rank correlations. Across {score.origins:.0f} origins and {score.months:.0f} months, "
        f"rolling climate-index RMSE is {score.rmse:.2f} versus {score.persistence_rmse:.2f} under seasonal persistence. The 80% interval covers "
        f"{100*score.coverage_80:.1f}% of observations. Fixed and dynamic tails are identical in the historical series. Their projections differ under forcing. Pure uses prices only.",
        assoc[["source","variant","transform","n","rho","ci025","ci975"]],
        {"source":"Price source","variant":"Housing","transform":"Transform","n":"Months","rho":"Spearman","ci025":"2.5th","ci975":"97.5th"})
    level_blocks=pd.read_csv(work/"indices/historical_association.csv").query(
        "source=='listing' and segment=='all' and variant=='pure' and transform=='level' and block_months in [6,12,24]").copy()
    p.table("Upgrade Table U8. Block-length sensitivity of the price-only correlation",
        "Spearman correlation of the price-only and CRI monthly levels. The common sample has 145 months. "
        "Limits are the 2.5th and 97.5th percentiles of 2,000 paired moving-block resamples at the stated block length.",
        level_blocks[["block_months","n","rho","ci025","ci975"]],
        {"block_months":"Block months","n":"Months","rho":"Spearman","ci025":"2.5th","ci975":"97.5th"})
    serial=pd.read_csv(work/"indices/historical_housing.csv")
    serial_rows=[]
    from scipy.stats import chi2
    for column,label in (("CRI","CRI"),("pure","Price only"),("dynamic","Dynamic tail")):
        values=serial[column].to_numpy(dtype=float)
        values=values-values.mean()
        n=len(values)
        denominator=float(values@values)
        acf=[float(values[lag:]@values[:-lag]/denominator) for lag in range(1,13)]
        for lag in (1,6,12):
            q=n*(n+2)*sum(acf[k-1]**2/(n-k) for k in range(1,lag+1))
            serial_rows.append([label,lag,n,acf[lag-1],q,float(chi2.sf(q,lag))])
    p.table("Upgrade Table U8. Current serial-dependence diagnostics",
        "Autocorrelation at the listed lag and Ljung-Box cumulative Q through that lag on the common December 2011 to December 2023 sample. "
        "All three series use 145 months. These diagnostics describe serial persistence and do not establish a causal relationship.",
        pd.DataFrame(serial_rows,columns=["series","lag","months","acf","Q","p"]),
        {"series":"Series","lag":"Lag","months":"Months","acf":"ACF","Q":"Ljung-Box Q","p":"p"})
    pairs=pd.read_csv(work/"indices/dependence_controls.csv").query("variant=='pure'").copy()
    pairs["pairing"]=pairs.pairing.str.replace("_"," ")
    pairs["joint_above_marginal_p90"]=(pairs.joint_above_marginal_p90*500).round().astype(int)
    p.table("Upgrade Table U8. Whole-trajectory reordering",
        "The paired statistic uses ranks of mean path values. The rightmost count reports joint endpoint exceedances of both marginal 90th percentiles among 500 paths. Independent random pairing imposes no rank target. The CCHI columns give 2050 percentiles.",
        pairs[["scenario","pairing","target","achieved","CCHI_p10","CCHI_p50","CCHI_p90","joint_above_marginal_p90"]],
        {"scenario":"Forcing","pairing":"Pairing","target":"Target","achieved":"Achieved","CCHI_p10":"10th","CCHI_p50":"Median","CCHI_p90":"90th","joint_above_marginal_p90":"Joint exceedances"})
    sensitivity=pd.read_csv(work/"indices_diagnostics/cri_projection_sensitivity.csv").query("scenario=='ssp585'").copy()
    sensitivity["case"]=sensitivity["case"].str.replace("_"," ")
    p.table("Upgrade Table U8. Climate-index construction and endpoint sensitivity",
        "Supplementary 1,000-path experiment, seed 42, SSP5-8.5. The 2050 contrast compares the median joint index with the reference for each index definition. Pairing matches each case's historical monthly rank statistic.",
        sensitivity[["case","origin_CRI","rho_target","rho_achieved","CRI_p50","HSI_p50","CCHI_p50","CCHI_2050_rel_reference_pct"]],
        {"case":"Definition","origin_CRI":"2023 CRI","rho_target":"Target","rho_achieved":"Achieved","CRI_p50":"2050 CRI","HSI_p50":"2050 HSI","CCHI_p50":"2050 CCHI","CCHI_2050_rel_reference_pct":"vs reference (%)"})
    external=pd.read_csv(work/"indices_diagnostics/external_annual_robustness.csv")
    external=external.query("case in ['central','no_heat','TC_frequency_wind'] and index_series=='weather_index' and subset in ['reported_amounts','positive_only']").copy()
    external["source"]=np.where(external.source.str.startswith("marine"),"Bulletins","CFDID")
    external["case"]=external["case"].str.replace("_"," ")
    external["subset"]=external["subset"].str.replace("_"," ")
    p.table("Upgrade Table U8. Annual external indicators",
        "Spearman associations between the annual climate index and reported direct loss. The marine series concerns Shanghai surge. CFDID concerns a broader group of disaster impacts. The detrended column uses log-transformed losses. The omission column excludes the largest reported year.",
        external[["case","source","subset","observed_years","spearman","detrended_logloss_spearman","excluding_largest_spearman"]],
        {"case":"Hazard","source":"Source","subset":"Sample","observed_years":"Years",
         "spearman":"Spearman","detrended_logloss_spearman":"Detrended","excluding_largest_spearman":"After omission"})
    tails=pd.read_csv(work/"indices_diagnostics/tail_window_comparisons.csv").query("scenario in ['baseline','ssp585']").copy()
    tails["support"]=tails.support.str.replace("_"," ")
    p.table("Upgrade Table U8. Physical tail-loss continuity",
        "The reported diagnostics use a fixed exposure basis and common event support within each reference and forcing pair. The historical anchor and starting ratio should agree. The omitted parent is indicated where the sensitivity removes a storm family. The annualised simulation paths are separate from these tail ratios.",
        tails[["window","support","excluded","scenario","members","families","historical_anchor","future_start","future_2050"]],
        {"window":"Months","support":"Support","excluded":"Omission","scenario":"Forcing","members":"Members",
         "families":"Families","historical_anchor":"Anchor","future_start":"Start","future_2050":"2050"})
    u9=p.page("Upgrade Table U9. Source and parameter provenance",
      "The author archive holds the original files. See U12 for access information. The reviewer archive contains derived quantities, hashes and source locators.")
    u9.insert_textbox(fitz.Rect(43,142,786,467),
        "Exposure. The source map covers 585,033 buildings in 16 districts. The main four-use portfolio covers 555,111 buildings and 14.296 trillion 2019 CNY of reconstruction value.\n\nWood, steel and reinforced-concrete structure labels in CMAB provide building classification information. They provide no local estimate of flood repair ratios.\n\nLegacy scale. In the earlier model, applying a wind adjustment of 0.35 and allocating residual water damages between rain (65%) and surge (35%) produced an assumed surge-to-raw-wind ratio. Transferring that ratio to a 26.1 billion CNY wind estimate gave a 15.516 billion CNY surge target. Dividing by 88.2 billion CNY gave 0.17592 (rounded to 0.176). Both reference losses are historical modelling figures.\n\nLocal relationship. The primary calculation uses Tu et al. (2023), doi:10.5194/nhess-23-3247-2023, and Ke (2014), Table 4.7. Only the value of physically flooded floors enters each damage ratio. Public service and other-use assignments enter the supplemental portfolio.\n\nInundation. ESA WorldCover 2021 v200 supplies the permanent-water mask. FABDEM V1-2 supplies terrain on the regional calculation grid. The sources are open coastal and river boundaries and two stylised crest scenarios.",fontsize=11,lineheight=1.23)
    old_status=pd.read_csv(REVISION/"results/closure/damage/annual_observation_status.csv")
    native=pd.read_parquet(work/"loss/event_native.parquet").query("method=='primary' and scenario_id=='hist_replay'").copy()
    native["surge"]=native.base_surge+native.interaction
    amounts=native.pivot_table(index="year",columns="profile",values="surge",aggfunc="sum").reindex(range(1995,2024),fill_value=0.)
    amounts=amounts[["nodef","coastal_crest_only","full_defence"]]/1e6
    amounts["reported"]=old_status.set_index("year")["reported_surge_2019_CNY"]/1e6
    amounts["open difference"]=amounts["nodef"]-amounts["reported"]
    later=amounts.loc[2015:2023].dropna(subset=["reported"])
    errors=later["open difference"].to_numpy()
    rmse=np.sqrt(np.mean(errors**2))
    r_squared=1-np.sum(errors**2)/np.sum((later["reported"]-later["reported"].mean())**2)
    p.table("Upgrade Table U10. Historical damage comparison",
      "Calendar-year native-track structural surge in million 2019 CNY. Reports span sectors. Missing amounts are n/a and zeros comprise five inferred and one explicit zero. "
      f"For {len(later)} eligible years from 2015 to 2023, the A-minus-report values give RMSE {rmse:.2f}, "
      f"mean difference {errors.mean():+.2f}, and R-squared {r_squared:.2f}.",
      amounts.reset_index().rename(columns={"year":"Year","nodef":"A (open)","coastal_crest_only":"B (coastal)",
          "full_defence":"C (coast and river)","reported":"Reported surge","open difference":"A minus reported"}))
    register=pd.read_csv(REVISION/"results/closure/damage/holdout_events.csv")
    cases=register.loc[register.profile.eq("A")].merge(
        native.loc[native.profile.eq("nodef"),["event_key","wind","surge","total","wet_buildings"]],
        left_on="ibtracs_sid",right_on="event_key",validate="one_to_one")
    if len(cases)!=4:
        raise ValueError("Four prespecified historical events are required in Table U10")
    cases["event"]=cases["event"].map({"YAGI":"Yagi","LEKIMA":"Lekima","IN-FA":"In-fa","MUIFA":"Muifa"})
    value_columns=["wind","surge","total","event_amount_CNY2019"]
    cases[value_columns]/=1e6
    p.table("Upgrade Table U10. Four named events",
      "Native tracks and open-profile building losses. Monetary columns use million 2019 CNY. Wet building centres "
      "have a modelled depth of at least 0.10 m. The bulletin records storm-surge losses across asset sectors.",
      cases[["year","event","wind","surge","total","event_amount_CNY2019","wet_buildings"]],
      {"year":"Year","event":"Storm","wind":"Building wind","surge":"Building surge","total":"Building total",
       "event_amount_CNY2019":"Bulletin surge","wet_buildings":"Wet building centres"})
    recorded=pd.read_csv(REVISION/"results/closure/damage/dwelling_events.csv").query("year==2005")
    observed=recorded.merge(native.query("profile=='nodef' and year==2005"),
        left_on="ibtracs_sid",right_on="event_key",validate="one_to_one")
    observed["marine_bulletin_nominal_CNY"]/=1e6
    observed["surge"]/=1e6
    p.table("Upgrade Table U10. Relative event severity in 2005",
       "The bulletin counts damaged rooms and direct damage across sectors. The model counts wet building centroids under A. Cases are ordered by reported loss. The reporting and modelled monetary columns have different coverage and price years.",
       observed[["storm","ibtracs_sid","marine_bulletin_damaged_rooms","marine_bulletin_nominal_CNY","wet_buildings","surge"]],
       {"storm":"Storm","ibtracs_sid":"Track ID","marine_bulletin_damaged_rooms":"Rooms damaged",
        "marine_bulletin_nominal_CNY":"Million CNY (nominal)","wet_buildings":"Wet buildings","surge":"Million CNY (2019)"})
    errors_by_profile=[]
    for earliest,latest in [(1995,2014),(2015,2023)]:
        subset=amounts.loc[earliest:latest].dropna(subset=["reported"])
        for label,profile in zip(("A","B","C"),("nodef","coastal_crest_only","full_defence")):
            delta=subset[profile]-subset.reported
            ssq=float((delta**2).sum())
            sst=float(((subset.reported-subset.reported.mean())**2).sum())
            errors_by_profile.append([f"{earliest} to {latest}",label,len(subset),int((subset.reported==0).sum()),
                float(delta.mean()),float(np.sqrt(ssq/len(subset))),1-ssq/sst if sst>0 else np.nan,
                int(delta.abs().idxmax()),100*float((delta**2).max())/ssq if ssq>0 else np.nan])
    p.table("Upgrade Table U10. Fixed-parameter chronological checks",
        "Mean difference (model minus report) and RMSE use million 2019 CNY. R-squared uses the observed period mean. Peak year is the year of maximum squared difference, followed by its share of the squared error. No directly comparable per-peril repair record qualified for monetary fitting or validation.",
        pd.DataFrame(errors_by_profile,columns=["Period","Profile","Years","Report zeros","Mean diff.","RMSE","R-squared","Peak year","Peak share (%)"]))
    limit=p.page("Upgrade Table U11. Limits of the model upgrade",
      "Technical comparisons document sensitivity to conditions shared across the models.")
    limit.insert_textbox(fitz.Rect(43,139,783,474),
        "The mix of asset sectors in reported monetary totals prevents common-portfolio calibration. Cases capture damage occurrence and mechanisms at documented locations. No independent peril-by-peril structural expenditure series was identified.\n\nThe modelled wind field and station instrumentation resolve different averaging periods and locations. Weak winds are stored and sample matching is tighter, with the main structural onset retained where holdout data lack exceedances.\n\nOffshore observations, including those in Dong et al. (2022), require explicit reporting datum and tidal treatment. Published local de-tided traces support tests at In-fa and Muifa. A GTSM download request required authentication and the experiment does not use the remote boundary.\n\nHistoric two-dimensional inundation validation requires reach-specific forcing in the terrain datum, contemporaneous protection configuration and independent confirmation of inundated and dry locations. Common-boundary stress tests show differences caused by the propagation method.",fontsize=11,lineheight=1.22)


    p.doc.save(edition/'U1_11.pdf',garbage=4,deflate=True)
