"""Generate the single, event-keyed S4 water table and check its contract offline."""
from pathlib import Path
import argparse
import hashlib
import os
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
S4 = HERE.parent
ROOT = S4.parents[2]
sys.path.insert(0,str(S4/"audit"))
from upstream import read, sha, entry, write

A08 = S4.parent/"S1-T01-T03-A08/subtasks/T03"
CATALOG = S4.parent/"S3-direct-R01/catalog/catalog_events.csv"
REGISTRY = S4/"forcing/scenario_registry.csv"
OUT = HERE/"ssp_event_twl.csv"
KEY = ["catalog","event_key","scenario_id","SLA_policy"]
POL = {"outside_zero","month_climatology_sensitivity"}
N = {"hist":107,"synth":1177}
DEN = {"hist":81,"synth":891}
LEVELS = ["S_IB_m","S_wind_raw_m","SLA_used_m","SLR_m","astronomical_tide_m"]
FACTORS = ["tc_intensity_factor","surge_wind_factor","frequency_factor","slr_m","astronomical_tide_m"]


def csv(p):
    return pd.read_csv(p, float_precision="round_trip")


def require(ok, text):
    if not ok:
        raise ValueError(text)


def close(a,b,tol, label):
    np.testing.assert_allclose(a,b,rtol=0,atol=tol,err_msg=label)


def load_inputs():
    cat = csv(CATALOG)
    require(not cat.duplicated(["catalog","event_key"]).any(), "duplicate catalog key")
    inputs = []
    for c,n in N.items():
        q = csv(A08/f"normalized_event_twl_{c}.csv")
        require(len(q)==2*n and q.catalog.eq(c).all() and q.scenario_id.eq("baseline_physical").all(), c)
        require(not q.duplicated(KEY).any() and set(q.SLA_policy)==POL, "invalid A08 rows")
        group = cat[cat.catalog==c]
        for _,w in q.groupby("SLA_policy"):
            require(set(w.event_key)==set(group.event_key),"A08 versus S3 event set")
        q = q.merge(group[["catalog","event_key","parent_event_key","member_id","weight_per_year","s1_planar_nearest_utc"]],
                    on=["catalog","event_key"],validate="many_to_one")
        t = pd.to_datetime(q.event_time_track,utc=True)
        require(t.equals(pd.to_datetime(q.s1_planar_nearest_utc,utc=True,format="mixed")),"catalog nearest time differs")
        q["event_year"],q["event_month"] = t.dt.year,t.dt.month
        close(q.frequency, q.weight_per_year, 1e-15, "S1 vs S3 weight")
        close(q.frequency,1/DEN[c],1e-15,"original frequency")
        close(q.TWL_m,q[LEVELS].sum(axis=1),1e-12,"baseline TWL")
        require(q.surge_wind_scale.eq(1).all() and q.SLR_m.eq(0).all() and q.astronomical_tide_m.eq(0).all(), "non-unit baseline")
        require(q.source_hash.str.fullmatch(r"[\da-fA-F]{64}").all(), "A08 lineage")
        inputs.append(q.rename(columns={"source_hash":"upstream_row_sha256","vertical_datum":"upstream_datum_label",
                                      "frequency":"base_frequency","TWL_m":"baseline_TWL_m"}))
    return pd.concat(inputs,ignore_index=True)


def expand(base, reg):
    require(not reg.duplicated(["catalog","scenario_id","SLA_policy"]).any(),"duplicate scenario")
    require(all(set(p.SLA_policy)==POL for _,p in reg.groupby("scenario_id")), "unpaired SLA policies")
    parts = []
    for row in reg.itertuples(index=False):
        q = base[(base.catalog==row.catalog)&(base.SLA_policy==row.SLA_policy)].copy()
        require(len(q)==N[row.catalog] and np.isfinite([getattr(row,k) for k in FACTORS]).all(),"bad forcing")
        require(row.tc_intensity_factor>0 and row.frequency_factor>0 and row.slr_m>=0,"invalid forcing signs")
        require(row.astronomical_tide_m==0,"unregistered tide")
        close(row.tc_intensity_factor**2, row.surge_wind_factor, 1e-13, "wind square")
        q["scenario_id"] = row.scenario_id
        q["target_year"] = row.target_year
        for k in ("tc_intensity_factor","surge_wind_factor","frequency_factor","astronomical_tide_m"):
            q[k] = getattr(row,k)
        q["SLR_m"] = row.slr_m
        q["surge_wind_scale"] = row.surge_wind_factor
        q["S_wind_scaled_m"] = q.S_wind_raw_m*row.surge_wind_factor
        q["TWL_m"] = q.S_IB_m + q.S_wind_scaled_m + q.SLA_used_m + q.SLR_m + q.astronomical_tide_m
        q["frequency"] = q.base_frequency * row.frequency_factor
        q["vertical_datum"] = "S1_T04_idealized_model_MSL_absolute_zero_unresolved"
        q["forcing_source_hash"] = row.source_hash
        # Each row binds the originating A08 row, forcing record and numerical inputs.
        definition = "|".join([row.catalog, row.scenario_id, row.SLA_policy, str(row.source_hash)]
                              +[float(getattr(row,k)).hex() for k in FACTORS])
        q["source_hash"] = [hashlib.sha256((old+"|"+definition).encode("utf8")).hexdigest().upper()
                            for old in q.upstream_row_sha256]
        parts.append(q.drop(columns=["weight_per_year","s1_planar_nearest_utc"]))
    return pd.concat(parts,ignore_index=True).sort_values(KEY,ignore_index=True)


def verify(w, reg, base):
    require(not w.duplicated(KEY).any(),"duplicate physical event")
    require(set(w.catalog)<=set(N),"bad catalog")
    require(not w.source_hash.duplicated().any(),"duplicate source hash")
    require(np.isfinite(w[LEVELS+["frequency","TWL_m","S_wind_scaled_m"]]).all().all(),"nonfinite physical term")
    require(set(w.scenario_id)==set(reg.scenario_id),"incomplete scenarios")
    close(w.TWL_m,w.S_IB_m+w.S_wind_raw_m*w.tc_intensity_factor**2+w.SLA_used_m+w.SLR_m+w.astronomical_tide_m,1e-12,"water")
    close(w.frequency,w.base_frequency*w.frequency_factor,1e-15,"annual rates")
    keys = ["catalog","scenario_id","SLA_policy"]
    require(set(w.groupby(keys).groups)==set(reg.groupby(keys).groups),"missing scenario block")
    b = base.set_index(["catalog","SLA_policy","event_key"],verify_integrity=True).sort_index()
    for (code,sc,pol), group in w.groupby(keys):
        ref = b.loc[(code,pol),:].sort_index()
        q = group.set_index("event_key",verify_integrity=True).sort_index()
        require(q.index.equals(ref.index) and len(q)==N[code],"wrong event membership")
        dt = pd.to_datetime(q.event_time_track,utc=True)
        require(dt.equals(pd.to_datetime(ref.event_time_track,utc=True)) and
                np.array_equal(q.event_month,dt.dt.month) and np.array_equal(q.event_year,dt.dt.year),"UTC month changed")
        require(np.array_equal(q.parent_event_key,ref.parent_event_key),"family changed")
        close(q.groupby("parent_event_key").frequency.sum(),q.frequency_factor.iat[0]/81,1e-14,"family rate")
        close(q.SLA_used_m,ref.SLA_used_m,1e-12,"event SLA")
        close(q.SLA_raw_m,ref.SLA_raw_m,1e-12,"raw SLA")
        require(q.SLA_status.equals(ref.SLA_status),"SLA provenance")
        row=reg[(reg.catalog==code)&(reg.SLA_policy==pol)&(reg.scenario_id==sc)].iloc[0]
        for k in FACTORS:
            close(q["SLR_m" if k=="slr_m" else k],row[k],1e-13,k)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--check-only", action="store_true")
    check=ap.parse_args().check_only
    reg=csv(REGISTRY)
    base=load_inputs()
    w=expand(base,reg)
    verify(w,reg,base)
    if not check:
        tmp=OUT.with_suffix(".csv.tmp")
        w.to_csv(tmp,index=False,encoding="utf8")
        os.replace(tmp,OUT)
    seen=csv(OUT).sort_values(KEY,ignore_index=True)
    verify(seen,reg,base)
    pd.testing.assert_frame_equal(w,seen,check_exact=False,rtol=1e-15,atol=1e-15,check_dtype=False)
    negatives={}
    # Use one baseline block and one stressed block for rejection and shuffle tests.
    rr=reg[(reg.scenario_id=="ssp585_ar6_primary")&(reg.SLA_policy=="outside_zero")]
    rows=seen[(seen.scenario_id=="ssp585_ar6_primary")&(seen.SLA_policy=="outside_zero")].copy()
    verify(rows.sample(frac=1,random_state=41),rr,base)
    for name in ["duplicate","missing","catalog","double_SLR","wrong_rate","wrong_month"]:
        if name=="duplicate": bad=pd.concat([rows,rows.iloc[:1]],ignore_index=True)
        elif name=="missing": bad=rows.iloc[1:].copy()
        else:
            bad=rows.copy()
            ix=bad.index[0]
            if name=="catalog": bad.at[ix,"catalog"]="hist"
            elif name=="double_SLR": bad.at[ix,"TWL_m"]+=0.23
            elif name=="wrong_rate": bad.at[ix,"frequency"]*=1.08
            else: bad.at[ix,"event_month"]=int(bad.at[ix,"event_month"])%12+1
        try: verify(bad,rr,base)
        except (ValueError,AssertionError,KeyError): negatives[name]="rejected"
        else: raise ValueError("unexpected pass "+name)
    if not check:
        coverage=(w.groupby(["catalog","scenario_id","SLA_policy","SLA_status"],as_index=False)
                   .agg(events=("event_key","size"),raw_present=("SLA_raw_m","count"),frequency_per_year=("frequency","sum"),
                        min_TWL_m=("TWL_m","min"),max_TWL_m=("TWL_m","max")))
        coverage.to_csv(HERE/"sla_coverage_audit.csv",index=False)
        monthly=csv(A08/"sla_monthly.csv")
        period=monthly[monthly.year.between(1995,2014)]
        require(len(period)==240 and period.SLA_mean_m.notna().all(),"reference period coverage")
        offset=float(period.SLA_mean_m.mean())
        write(HERE/"twl_source_bindings.json",dict(table=entry(OUT),registry=entry(REGISTRY),catalog=entry(CATALOG),
                  upstream_tables=[entry(A08/f"normalized_event_twl_{code}.csv") for code in N],
                  local_SLA_monthly=entry(A08/"sla_monthly.csv"),SLA_mean_1995_2014_m=offset,
                  event_key=KEY,rows=len(w),scenarios=reg.scenario_id.nunique(),policies=sorted(POL),unordered_test_seed=41,negative_tests=negatives))
        doc=f"""# S4 事件总水位

单一主表共有 {len(w):,} 行，键为 catalog、event_key、scenario_id、SLA_policy。每个情景及 SLA 策略独立读取同一目录的全套事件。所有事件使用 S1 最近接 UTC 时间和原 SLA 状态。event_time_surge 是源系统日期标签。两者可跨月，月份使用 event_time_track。原始频率按母族守恒，frequency 为用于 EAL 的最终年率。

TWL = S_IB_m + S_wind_raw_m × tc_intensity_factor² + SLA_used_m + SLR_m + astronomical_tide_m。单位为米。气压增水、轨迹、半径、原月份和合成成员固定。SSP 因子只改变风速及其风应力增水。天文潮为 0。outside_zero 对覆盖期外异常使用 0，另按同月气候均值计算敏感性。保留源事件水位、各分量和逐行哈希。

海平面增量以 AR6 全球 1995–2014 年均面为参考。S1 上海月 SLA 源产品参考 1993–2012 年均面，1995–2014 年 240 个月本地 SLA 简单平均为 {offset:.6f} m。按确认方案对同一历史事件异常施加均一全球增量。这是给定历史目录的配对扰动，保留了各事件的背景异常，其混合时段并不代表 2023 年水位。没有将全球增量校准成当地绝对海面，也没有重复扣除或加入本地趋势。FABDEM 为 EGM2008，S1 尚缺绝对平均海面到地形的共同零点，6 m 是模型坐标中的理想防御阈值。上海局地沉降及天文潮未计入。

原表、情景注册表和目录出处见 twl_source_bindings.json。离线回读验证原始权重、各族频率、水位代数、事件集合、来源和月份，试验覆盖乱序、缺项、重复、错目录、双加海平面、错权重和错月份。
"""
        (HERE/"twl_formula_ledger.md").write_text(doc,encoding="utf8")
    print(f"PASS {len(w)} unique TWL rows, {len(reg)} scenario-policy blocks, six rejected mutations.")


if __name__=="__main__":
    main()
