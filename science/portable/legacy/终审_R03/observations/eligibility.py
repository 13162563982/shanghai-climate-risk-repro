"""Rebuild the case/annual observation register and freeze the parameter decision before scoring."""
import argparse
import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
ARCH=ROOT/"历史灾害损失数据校准"
S3=ROOT/"planner-executor-documentations/manifests/S3-direct-R01"
OBS=ROOT/"二次返修_R02/evidence"
PERIODS={"training":(1995,2014),"holdout":(2015,2023)}
PERILS=("wind","surge")
def digest(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def read(path):
    with path.open(encoding="utf-8-sig",newline="") as f:return list(csv.DictReader(f))
def save(path,obj):
    path.write_text(json.dumps(obj,indent=2,ensure_ascii=False,allow_nan=False),encoding="utf8")
def period(year):
    try: y=int(float(year))
    except (TypeError,ValueError):return "outside"
    return next((k for k,(a,b) in PERIODS.items() if a<=y<=b),"outside")
def qualify(row,channel):
    required={"cause":row["peril_identified"]==channel,"asset_and_geographic_support":row["matched_portfolio"]=="yes",
        "repair_cost_measure":row["measure"]=="direct_structural_repair_cost","price_basis":row["price_comparable"]=="yes",
        "defence":row["defence_matched"]=="yes","numeric_amount":pd.notna(pd.to_numeric(row["value"],errors="coerce")),
        "deduplicated_event_or_year":bool(row["independent_block"])}
    return [k for k,v in required.items() if not v]
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=HERE/"results")
    args=parser.parse_args();out=args.out.resolve();out.mkdir(exist_ok=True,parents=True)
    sources={r["id"]:r for r in read(ARCH/"来源台账.csv")}
    for r in sources.values():
        if digest(ARCH/r["path"]).lower()!=r["sha256"].lower():raise ValueError(r["id"])
    rows=[]
    def append(**r):
        loc=r["source_path"]; r["partition"]=period(r["year"])
        if digest(ROOT/loc).lower()!=r["source_sha256"].lower():raise ValueError(loc)
        for p in PERILS:
            fail=qualify(r,p);r[p+"_eligible"]=not fail;r[p+"_exclusion"]="; ".join(fail)
        rows.append(r)
    for r in read(ARCH/"上海逐事件灾损证据.csv"):
        # The published source register reviewed each record, including investigations of
        # small building components. Stop for adjudication if a future record is newly eligible.
        if r["fit_eligibility"]!="不可直接拟合建筑金额": raise ValueError("New target requires domain review: "+r["source_locator"])
        append(sid=r["event_key"],event_name=r["storm"],year=r["year"],date_or_window=r["time_window"],
          region=r["region"],hazard_scope=r["hazard_scope"],asset_scope=r["asset_scope"],measure=r["metric"],
          value=r["value"],unit=r["unit"],price_year=r["currency_or_price_year"],insurance=r["insurance_scope"],
          observation_status=r["use"],provenance_family=r["independence"],independent_block=r["event_key"] or r["year"],
          original_record=r["source_id"],locator=r["source_locator"],source_url=r["source_url"],
          source_path=(Path(ARCH.name)/r["source_path"]).as_posix(),source_sha256=r["source_sha256"],
          matched_portfolio="unestablished",peril_identified="unallocated",price_comparable="unestablished",
          defence_matched="unestablished",adjudication=r["fit_eligibility"]+"；"+r["use"])
    for r in read(S3/"annual/bulletin_years.csv"):
        field=r["surge_observation_nominal_cny"]
        append(sid="",event_name="",year=r["year"],date_or_window=r["year"],region="上海",hazard_scope=r["surge_observation_hazard_scope"],
            asset_scope=r["surge_observation_asset_scope"] or "multiple sectors",measure="multisector marine losses",value=field,
            unit="CNY",price_year=r["surge_price_year"],insurance="",observation_status=r["official_status"],provenance_family="marine bulletin; D21 transcription is a dependent source",
            independent_block=r["year"],original_record=r["official_source"],locator=r["official_locator"],source_url=next((z["url"] for z in sources.values() if z["sha256"].lower()==r["official_sha256"].lower()),""),
            source_path=r["official_source"],source_sha256=r["official_sha256"],matched_portfolio="no",peril_identified="surge",
            price_comparable="yes" if field else "unknown",defence_matched="unknown",adjudication=r["strict_exclusion_reason"])
    for r in read(OBS/"results/bebinca2024_evidence.csv"):
        append(sid=r["event"],event_name=r["storm"],year=2024,date_or_window=r["date"],region="上海",hazard_scope="mixed typhoon mechanisms",
            asset_scope=r["denominator"],measure="insurance payment or occurrence",value=r["paid_cny"],unit="CNY",price_year=r["price_basis"],
            insurance=r["denominator"],observation_status=r["outcome"],provenance_family="single Xinhua report",independent_block=r["event"],
            original_record="Xinhua 2024",locator=r["outcome"],source_url=r["url"],source_path=(OBS/"raw/2024_Bebinca_Xinhua_claims.html").relative_to(ROOT).as_posix(),
            source_sha256=r["sha256"],matched_portfolio="no",peril_identified="unallocated",price_comparable="unestablished",
            defence_matched="unknown",adjudication=r["scope"])
    registry=pd.DataFrame(rows)
    registry.to_csv(out/"observation_eligibility.csv",index=False,encoding="utf-8-sig")
    counts={p:{c:int(registry.loc[registry.partition.eq(p)&registry[c+"_eligible"],"independent_block"].nunique()) for c in PERILS} for p in PERIODS}
    if any(n for part in counts.values() for n in part.values()):raise ValueError("Additional eligible records: apply the S3 training-only identifiability tests before scoring.")
    old=json.loads((S3/"parameter_decision.json").read_text(encoding="utf8"))
    protocol=json.loads((S3/"protocol.json").read_text(encoding="utf8"))
    params={k:protocol["candidate"][k]["s2"] for k in ["wind_half_multiplier","surge_scale"]}
    if params!=old["selected_parameters"]:raise ValueError("Conditional defaults conflict")
    save(out/"parameter_decision.json",dict(version="R03",target="2019 CNY direct building reconstruction costs",periods=PERIODS,strict_blocks=counts,
        selected_parameters=params,source_register_sha256=digest(out/"observation_eligibility.csv"),verified_sources=len(sources),rows=len(rows),
        historical_contact=protocol["historical_contact"],decision="No eligible training amounts. Retain conditional settings without fitting. Formal loss-skill metrics are NA."))
    data=pd.read_csv(OBS/"results/airport_wind_same_time.csv")
    rng=np.random.default_rng(20231231);stats=[]
    for station,g in data.groupby("airport"):
        groups=[v.difference_ms.values for _,v in g.groupby("sid")]
        sums=np.array([[len(x),x.sum(),abs(x).sum(),(x*x).sum()] for x in groups])
        samples=sums[rng.integers(len(groups),size=(4000,len(groups)))].sum(axis=1)
        means=samples[:,1]/samples[:,0];errors=np.sqrt(samples[:,3]/samples[:,0])
        d=g.difference_ms
        stats.append(dict(airport=station,n=len(d),storms=len(groups),bias=d.mean(),MAE=d.abs().mean(),RMSE=np.sqrt((d*d).mean()),
            bias_low=np.quantile(means,.025),bias_high=np.quantile(means,.975),RMSE_low=np.quantile(errors,.025),RMSE_high=np.quantile(errors,.975),
            interpretation="Event-cluster resampling, conditional on the observed storms/station and matching window."))
    pd.DataFrame(stats).to_csv(out/"airport_event_cluster_errors.csv",index=False)
    tide=pd.read_csv(OBS/"results/de_tided_surge_hourly_trace.csv").dropna(subset=["regional_plus_monthly_sla_m","digitized_station_detided_m"])
    tide["residual"]=tide.regional_plus_monthly_sla_m-tide.digitized_station_detided_m
    metrics=tide.groupby(["sid","station"]).residual.agg(n="size",bias="mean",MAE=lambda x:abs(x).mean(),RMSE=lambda x:np.sqrt(np.mean(x*x)))
    metrics.reset_index().to_csv(out/"surge_event_station_errors.csv",index=False)
    print("Evidence rows",len(rows),"strict blocks",counts,"wind/time pairs",len(data),"surge/time pairs",len(tide))
if __name__=="__main__":main()

