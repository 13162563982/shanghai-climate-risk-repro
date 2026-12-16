"""Recheck the original AAL experiment, prospective damage scope, tidal coverage and old source digests."""
from pathlib import Path
import re
import json
import requests
from bs4 import BeautifulSoup
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from common import RAW, ROOT, STAGES, OUT, fetch, table, write_json, digest


def network_rows():
    base="https://uhslc.soest.hawaii.edu/erddap/"
    # Geographical support is the Shanghai city bounding box; extend once to inspect adjacent coasts.
    erddap=[
        ("gesla_main",base+"tabledap/global_hourly_gesla.csv0?station_name,latitude,longitude&latitude>=30.6&latitude<=31.8&longitude>=120.8&longitude<=122.1&distinct()"),
        ("rqds_main",base+"tabledap/global_hourly_rqds.csv0?station_name,latitude,longitude&latitude>=30.6&latitude<=31.8&longitude>=120.8&longitude<=122.1&distinct()"),
        ("gesla_wide",base+"tabledap/global_hourly_gesla.csv0?station_name,latitude,longitude&latitude>=29&latitude<=33&longitude>=120&longitude<=123&distinct()"),
        ("rqds_wide",base+"tabledap/global_hourly_rqds.csv0?station_name,latitude,longitude&latitude>=29&latitude<=33&longitude>=120&longitude<=123&distinct()"),
        ("lusi_lekima",base+'tabledap/global_hourly_rqds.csv0?station_name,time,sea_level&station_name="Lusi"&time>=2019-08-09&time<=2019-08-12'),
        ("lusi_infa",base+'tabledap/global_hourly_rqds.csv0?station_name,time,sea_level&station_name="Lusi"&time>=2021-07-24&time<=2021-07-28'),
        ("lusi_muifa",base+'tabledap/global_hourly_rqds.csv0?station_name,time,sea_level&station_name="Lusi"&time>=2022-09-12&time<=2022-09-17')]
    rows=[]
    folder=RAW/"tidal_search";folder.mkdir(exist_ok=True)
    for label,u in erddap:
        r=requests.get(u,timeout=40)
        p=folder/(label+".txt");p.write_bytes(r.content)
        status="no matching rows" if r.status_code==404 and "nRows = 0" in r.text else ("read" if r.ok else "request failed")
        rows.append(dict(query=label,source_url=r.url,http=r.status_code,status=status,
                         excerpt=" ".join(r.text.strip().split())[:500],sha256=digest(p),local_file=p.relative_to(ROOT).as_posix()))
    table("tide_station_coverage.csv",rows)


def main():
    S3=STAGES/"S3-direct-R01"; old=ROOT/"历史灾害损失数据校准"
    ledger=pd.read_csv(old/"来源台账.csv")
    hashes=[]
    for r in ledger.itertuples(index=False):
        p=old/r.path
        check=digest(p).lower()==r.sha256.lower()
        assert check,r.id
        hashes.append(dict(id=r.id,path=p.relative_to(ROOT).as_posix(),publisher=r.publisher,url=r.url,sha256=digest(p),verified=check))
    table("historical_source_recheck.csv",hashes)
    history=pd.read_csv(S3/"annual/annual_observed_model.csv")
    x=history[history.profile=="full_defence"].copy()
    assert len(x)==29 and x.strict_wind_eligible.sum()==x.strict_surge_eligible.sum()==0
    obs=x.set_index("year").surge_observation_cny2019.sort_index()
    z=history.pivot(index="year",columns="profile",values="surge_cny").sort_index()
    out=z.copy();out.insert(0,"official_multisector_surge_cny2019",obs)
    out["observation_status"]=x.set_index("year").official_status
    table("annual_bulletin_and_structural_surge_cny2019.csv",out.reset_index())
    fig,ax=plt.subplots(figsize=(8.2,3.9))
    ax.scatter(obs.index,obs/1e8,color="black",marker="o",s=19,label="Reported multisector surge loss",zorder=4)
    for col,alias in [("nodef","A open"),("coastal_crest_only","B coastal crest"),("full_defence","C complete")]:
        ax.plot(z.index,z[col]/1e8,label=alias)
    ax.axvline(2014.5,ls=":",color="0.5");ax.set(xlabel="Calendar year",ylabel="100 million CNY (2019 prices)",title="Shanghai annual losses with different asset scopes")
    ax.legend(fontsize=8);fig.tight_layout();fig.savefig(OUT/"annual_bulletin_diagnostic.png",dpi=180);plt.close(fig)
    legacy=json.loads((S3/"calibration/legacy_recheck.json").read_text(encoding="utf8"))
    for item in legacy["hashes_verified"]:
        assert digest(ROOT/item["path"]).upper()==item["sha256"].upper(),item
    logpath=ROOT/next(item["path"] for item in legacy["hashes_verified"] if "20260323" in item["path"])
    text=logpath.read_text(encoding="utf-8-sig")
    obsyrs=[int(y) for y in re.search(r"Years with obs > 0:\s*\[([^\]]+)",text).group(1).split(",")]
    predyrs=[int(y) for y in re.search(r"Years with pred > 0:\s*\[([^\]]+)",text).group(1).split(",")]
    amounts=pd.read_csv(ROOT/next(item["path"] for item in legacy["hashes_verified"] if item["path"].endswith("calibration_observed_losses.csv"))).set_index("year")
    missed=list(sorted(set(obsyrs)-set(predyrs)));missed_amount=float(amounts.loc[missed].loss_100m_cny.sum())
    assert len(obsyrs)==11 and len(set(obsyrs)&set(predyrs))==5 and abs(missed_amount-7.75)<1e-9
    oldrows=amounts.copy();oldrows["old_log_observed_positive"]=oldrows.index.isin(obsyrs);oldrows["old_log_predicted_positive"]=oldrows.index.isin(predyrs)
    table("v6_annual_occurrence_check.csv",oldrows.reset_index())
    evidence=pd.read_csv(old/"上海逐事件灾损证据.csv")
    source="https://www.xinhuanet.com/local/20240917/e5151ee8eeca4094a0bc53473b4cd27b/c.html"
    path=RAW/"2024_Bebinca_Xinhua_claims.html";meta=fetch(source,path)
    story=BeautifulSoup(path.read_bytes(),"html.parser").get_text(" ",strip=True)
    assert "2800元" in story and "大门玻璃破碎" in story and "窗纱受损" in story
    stan=pd.read_csv(S3/"catalog/catalog_events.csv").query("catalog=='hist' and nearest_local_year==2024 and storm_name=='BEBINCA'")
    assert len(stan)==1
    sid=stan.event_key.iat[0]
    named=pd.read_csv(STAGES/"S2-direct-R01/outputs/S3_historical_events_2019.csv").query("event_key==@sid")
    table("bebinca2024_frozen_prediction.csv",named)
    table("bebinca2024_evidence.csv",[
        dict(event=sid,storm="Bebinca",date="2024-09-16",outcome="Payment for leaking dwelling with damaged window screen and soaked floor",paid_cny=2800,denominator="One household insurance policy",local_building_id="",price_basis="Nominal insurer-paid amount; coverage and deductible unknown",scope="Component damage occurrence; mechanism includes rain. Not an amount for the entire property stock or a cause-separated structural repair cost.",url=source,sha256=meta["sha256"]),
        dict(event=sid,storm="Bebinca",date="2024-09-16",outcome="Broken gate glazing at a Shanghai steel processing firm; indemnified",paid_cny=np.nan,denominator="One commercial property",local_building_id="",price_basis="No payment amount stated",scope="Evidence of damage to building fabric involving glazing. Not attributable uniquely by mechanism from published report.",url=source,sha256=meta["sha256"])])
    mat=history[["year","official_source","official_sha256","official_locator","official_status","strict_wind_eligible","strict_surge_eligible"]].drop_duplicates("year")
    table("bulletin_observation_eligibility.csv",mat)
    alpha=(.2614/(.1539/.35))*(26.1/88.2)
    assert abs(alpha-legacy["march24_ratio"])<1e-14
    write_json(OUT/"loss_observation_decision.json",dict(v6_log_sha256=digest(logpath),original_digest_count=len(legacy["hashes_verified"]),verified_archive_items=len(hashes),verified_original_events_rows=len(evidence),original_bulletin_years=int(mat.year.nunique()),training_bulletin_obs=int(obs.loc[1995:2014].count()),holdout_bulletin_obs=int(obs.loc[2015:2023].count()),observed_positive_years=obsyrs,predicted_positive_years=predyrs,missed_years=missed,missed_amount_100m_nominal_cny=missed_amount,surge_factor_rederived=alpha,ratio_from_search=0.9999,strict_amounts={"wind_training":0,"wind_holdout":0,"surge_training":0,"surge_holdout":0},new_evidence_2024={"event":sid,"personal_paid_cny":2800,"amount_scope":"single mixed-component policy, requires wind/rain separation and policy terms","strict_targets":0,"independence":"new case observations outside v6 calibration window; S2 already included this track. The outcome was read for this retrospective analysis."},old_mean_equation="Choose v_half to make |mean_t L_model(v_half; 6 m) / mean_t L_bulletin - 1| small over 1995–2023. Old source treated absent Shanghai entries as zero. Fitted 104.26 m/s, reported means 0.9007 and 0.9008 (100m CNY/year).",scale_equation="(0.2614 / (0.1539 / 0.35)) * 26.1 / 88.2",decision="Maintain scenario-based parameter interpretation. Missing building-specific wind/surge repair amounts, real defence condition, supported calibration blocks and the averaging-window overlap preclude claiming validation by period mean or by the subsequent case."))
    network_rows()
    tide=pd.read_csv(STAGES/"S1-direct-R01/T07/surge_validation_results.csv")
    cuts=tide[tide.obs_kind=="digitised_detided_at_model_time"].copy()
    cuts["recomputed_regional_minus_station_m"]=cuts.model_nontidal_m-cuts.obs_value_m
    assert len(tide[tide.obs_kind=="detided_event_peak"])==12 and len(cuts)==2
    table("matched_hour_surge_diagnostics.csv",cuts)
    gate=next((ROOT/"沿海-黄浦江-堤坝防御事实/来源").glob("07c*"))
    doc=BeautifulSoup(gate.read_bytes(),"html.parser").get_text(" ",strip=True)
    gates=[]
    for name,inside,outside,phrase in [("中运河水闸",3.72,4.51,"外闸首北侧挡墙管涌"),("池泾水闸",3.72,4.6,"闸区北侧部分挡墙未封闭"),("张泾河水利枢纽",3.74,4.8,"紧急封堵检修孔")]:
        start=doc.index(name+"内河最高水位")
        clause=doc[start:start+145].split("。")[0]
        assert f"{inside}米" in clause and f"{outside}米" in clause and phrase in clause and "倒灌" in clause,clause
        gates.append(dict(event="2021197N17135",site=name,inner_high_water_m=inside,outer_high_water_m=outside,mechanism=phrase,datum="not specified in incident report",evidence_class="2021-07-26 reporting on gate conditions; same press source, not independent water gauges or surveyed inundation",source_location=gate.relative_to(ROOT).as_posix(),source_sha256=digest(gate),quoted_clause=clause))
    table("infa_gate_incidents.csv",gates)
    print(f"{len(hashes)} archive digests verified, {len(missed)} missed v6 positive years, {len(gates)} gate reports and two out-of-period component claims read.")

if __name__=="__main__":main()
