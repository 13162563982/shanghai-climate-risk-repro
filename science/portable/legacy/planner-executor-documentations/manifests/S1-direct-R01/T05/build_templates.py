"""Frozen S1 geometry and event response diagnostics. Run with the packaged env/run.ps1."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Geod, Transformer
from shapely.geometry import LineString, Point, mapping
from shapely.ops import transform

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
MAN = ROOT / "planner-executor-documentations/manifests"
A08 = MAN / "S1-T01-T03-A08"
GEOM = ROOT / "沿海-黄浦江-堤坝防御事实/空间防线几何"
RAW = GEOM / "原始/osm/huangpu"
ARCH = ROOT / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
SKEL = ARCH / "building_skeleton.parquet"
CONF = A08 / "candidate_code/Climate/00_config.py"
FUNC = A08 / "candidate_code/Climate/climate_functions.py"
UTM = Transformer.from_crs(4326,32651,always_xy=True)
WGS = Transformer.from_crs(32651,4326,always_xy=True)

def read(path):
    return json.loads(path.read_text("utf-8-sig"))

def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)+"\n","utf-8")

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest().upper()

def constants(path, names):
    result = {}
    for node in ast.parse(path.read_text("utf-8-sig")).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in names:
                    result[target.id]=ast.literal_eval(node.value)
    assert result.keys()==set(names)
    return result

def centreline():
    rel, = [r for r in read(RAW/"river_centreline.json")["elements"] if r["type"]=="relation" and r["id"]==19289628]
    member, = [m for m in rel["members"] if m["ref"]==47088277]
    ll = [(p["lon"],p["lat"]) for p in reversed(member["geometry"])]
    assert len(ll)==171 and ll[0][1]>ll[-1][1]
    line=LineString(ll)
    mline=transform(UTM.transform,line)
    assert mline.is_simple and 82000<mline.length<82100
    return line,mline

def smooth(w,lo,hi):
    u=np.clip((w-lo)/(hi-lo),0,1)
    return u*u*(3-2*u)

def templates(out):
    assert sha(SKEL)=="CD04AAF063ACADAD1B6193546D929D565203B5390478EFBCF4E0051F88D2BAC3"
    b=pd.read_parquet(SKEL,columns=["building_id","centroid_lon","centroid_lat","district"])
    assert len(b)==b.building_id.nunique()==585033 and b.building_id.notna().all()
    order_hash=hashlib.sha256(("\n".join(b.building_id)+"\n").encode("utf-8")).hexdigest().upper()
    pd.DataFrame({"building_index":np.arange(len(b),dtype="int32"),"building_id":b.building_id}).to_parquet(out/"building_key_map.parquet",index=False)
    x,y=UTM.transform(b.centroid_lon.values,b.centroid_lat.values)
    pts=shapely.points(x,y)
    line,mline=centreline()
    legacy=LineString(constants(FUNC,["_HUANGPU_RIVER_WAYPOINTS"])["_HUANGPU_RIVER_WAYPOINTS"])
    gpd.GeoDataFrame({"geometry":[line,legacy],"geometry_id":["osm_way_47088277","legacy_17"],"source":["OSM relation 19289628, main 171-node member","A08 candidate hardcoded 17 waypoints"]},crs=4326).to_file(out/"corridor_centrelines.geojson",driver="GeoJSON")
    config=constants(CONF,["HYBRID_HUANGPU_"+suffix for suffix in ("BANKFULL_DEPTH_M","DECAY_DISTANCE_M","MAX_REACH_M","MIN_RIVER_DEPTH_M","NODEF_DECAY_DISTANCE_M","NODEF_MAX_REACH_M","PRIORITY_DISTRICTS")])
    legacy_m=transform(UTM.transform,legacy)
    old=shapely.distance(pts,legacy_m)
    new=shapely.distance(pts,mline)
    assert np.isfinite(new).all() and np.isfinite(old).all()
    supporting=pd.DataFrame({"building_index":np.arange(len(b),dtype="int32"),"building_id":b.building_id,"district":b.district,"dist_osm_m":new,"dist_legacy_m":old})
    supporting.to_parquet(out/"building_corridor_distances.parquet",index=False)
    eligible=b.district.isin(config["HYBRID_HUANGPU_PRIORITY_DISTRICTS"]).values
    comparison=[]
    filelist={}
    for mode,labels in (("nodef",("legacy_nodef","osm_nodef")),("defended",("huangpu_template_legacy","huangpu_template_primary"))):
        prefix="HYBRID_HUANGPU_" + ("NODEF_" if mode=="nodef" else "")
        vals=[]
        for label,dist in zip(labels,[old,new]):
            t=config["HYBRID_HUANGPU_BANKFULL_DEPTH_M"]*np.exp(-dist/config[prefix+"DECAY_DISTANCE_M"])
            t[(~eligible)|(dist>config[prefix+"MAX_REACH_M"])|(t<config["HYBRID_HUANGPU_MIN_RIVER_DEPTH_M"])]=0
            np.save(out/(label+".npy"),t)
            vals.append(t)
            filelist[label]={"name":label+".npy","sha256":sha(out/(label+".npy")),"nonzero":int(np.count_nonzero(t)),"dtype":str(t.dtype),"shape":list(t.shape)}
        a,c=vals
        for d,i in [("全市",np.arange(len(b)))] + list(b.groupby("district").indices.items()):
            diff=c[i]-a[i]
            comparison.append({"district":d,"mode":mode,"n":len(i),"old_nonzero":np.count_nonzero(a[i]),"new_nonzero":np.count_nonzero(c[i]),"entered":np.count_nonzero((c[i]>0)&(a[i]==0)),"left":np.count_nonzero((c[i]==0)&(a[i]>0)),"template_changed_gt_1e-10m":np.count_nonzero(np.abs(diff)>1e-10),"mean_abs_template_delta_m":float(np.mean(np.abs(diff))),"median_distance_delta_m":float(np.median(new[i]-old[i])),"max_abs_distance_delta_m":float(np.max(np.abs(new[i]-old[i])))})
    pd.DataFrame(comparison).to_csv(out/"geometry_only_by_district.csv",index=False)
    # Same arithmetic and configuration as the released legacy function, verified on a systematic sample.
    import importlib.util
    from types import SimpleNamespace
    spec=importlib.util.spec_from_file_location("s1_t05_frozen_a08_reference",FUNC)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ix=np.arange(0,len(b),73)
    for mode, label in [("90m_nodef","legacy_nodef"),("90m_def_gap","huangpu_template_legacy")]:
        ref=mod.build_huangpu_proximity_template(b.centroid_lon.values[ix],b.centroid_lat.values[ix],SimpleNamespace(**config),b.district.values[ix],mode)
        np.testing.assert_allclose(np.load(out/(label+".npy"))[ix],ref,rtol=1e-12,atol=1e-12)
    waypt=shapely.distance(shapely.points(np.asarray(legacy_m.coords)),mline)
    geod=Geod(ellps="WGS84").geometry_length(line)
    meta={"building_count":len(b),"building_id_order_sha256":order_hash,"hash_encoding":"SHA-256 of UTF8 building_id followed by LF for every row, includes final LF","building_skeleton_sha256":sha(SKEL),"utm_crs":"EPSG:32651","osm_main_member_way":47088277,"centreline_metric_km":mline.length/1000,"geodesic_km":geod/1000,"relation_mouth_extension_excluded":"way 262965848 extends seaward beyond agreed main member; same length definition as T00","legacy_waypoint_median_distance_m":np.median(waypt),"legacy_waypoint_max_distance_m":max(waypt),"legacy_reference_comparison_sample":len(ix),"config":config,"templates":filelist}
    write_json(out/"template_contract.json",meta)
    return meta

def curves(out):
    vals=np.unique(np.r_[np.linspace(-1,7,8001),np.nextafter(2.86,-np.inf),2.86,np.nextafter(2.86,np.inf),3.11,np.nextafter(4.03,-np.inf),4.03,np.nextafter(4.03,np.inf)])
    revised=smooth(vals,2.86,4.03)
    legacy=smooth(vals,2.86,3.11)
    op=smooth(vals,0,4.03)
    assert all(np.all((0<=s)&(s<=1)) and np.all(np.diff(s)>=0) for s in [legacy,revised,op])
    np.testing.assert_allclose(smooth(np.array([2.86,3.11,4.03]),2.86,4.03),[0,0.11745971092891971,1],rtol=1e-14)
    assert max(revised[vals<=2.86])==0 and min(revised[vals>=4.03])==1
    pd.DataFrame({"TWL_m":vals,"revised_defended":revised,"legacy_defended":legacy,"open_unchanged":op,"delta_fixed_geometry":revised-legacy,"data":"constructed_test_only"}).to_csv(out/"huangpu_curve_audit.csv",index=False)
    rule=[]
    for catalog in ["hist","synth"]:
        e=pd.read_csv(A08/"subtasks/T03"/f"normalized_event_twl_{catalog}.csv")
        for policy,table in e.groupby("SLA_policy"):
            assert table.event_key.is_unique
            w=table.TWL_m.to_numpy()
            rule.append(dict(catalog=catalog,SLA_policy=policy,events=len(w),max_TWL_m=w.max(),min_TWL_m=w.min(),open_respond=int((smooth(w,0,4.03)>0).sum()),legacy_defended_respond=int((smooth(w,2.86,3.11)>0).sum()),revised_defended_respond=int((smooth(w,2.86,4.03)>0).sum()),coastal_6m_overtop=int((w>6).sum())))
    pd.DataFrame(rule).to_csv(out/"observed_catalog_curve_activations.csv",index=False)
    return rule

def main():
    from banks import reconstruct
    parser=argparse.ArgumentParser()
    parser.add_argument("--out",type=Path,default=HERE)
    args=parser.parse_args()
    out=args.out.resolve()
    out.mkdir(exist_ok=True,parents=True)
    start=pd.Timestamp.now(tz="UTC").isoformat()
    tmp=templates(out)
    rule=curves(out)
    geom=reconstruct(out)
    by=pd.read_csv(out/"geometry_only_by_district.csv").query("district=='全市'")
    notes=["# 黄浦江几何与响应复核","",
           f"建筑骨架共 {tmp['building_count']:,} 栋，同一建筑顺序绑定四份模板。主干 OSM 中线为 {tmp['centreline_metric_km']:.3f} km，椭球长度 {tmp['geodesic_km']:.3f} km。原手写点到主干中位距离 {tmp['legacy_waypoint_median_distance_m']:.1f} m，最大 {tmp['legacy_waypoint_max_distance_m']:.1f} m。",
           "",f"旧重建两岸 20 段在 UTM 下合计 {geom['old_total_bank_length_km']:.3f} km。原始水面中 {geom['relation_count']} 个多面关系按外环和内环组装，原先的独立闭环 way 对照单独保留。沿上溯方向使用 UTM 投影的米制站号与同岸法线重建横断面。仅保留相邻断面沿同一水面边界环的可追溯连接，缺水面及宽度超出原区间的断面留空。原问题六条岸线均未获得整段连续性证据，在局部定量分析中剔除。OSM 水面边界用于几何敏感性，官方设计墙顶的物理轴线仍无完整测量。",""]
    for g in geom['issue_lines']:
        notes.append(f"- 第 {g['seg']} 段{g['bank']}原边界偏差中位 {g['old_way_median_m']:.0f} m，重建有效断面 {g['valid_cross_sections']}/{g['cross_sections']}，同岸连续连接 {g['connected_section_pairs']}/{g['possible_section_pairs']}。")
    notes+=["","固定指数衰减、距离截断和六区限制，依次改变几何。"]
    for _,r in by.iterrows():
        notes.append(f"- {r['mode']} 模板原覆盖 {int(r.old_nonzero):,} 栋，修订覆盖 {int(r.new_nonzero):,} 栋，新纳入 {int(r.entered):,}，移出 {int(r.left):,}。")
    notes+=["","固定同一模板，构造水位 3.11 m 时旧有防御响应为 1，修订响应为 0.1174597109。对每栋建筑，两者对应的河道水深差等于该建筑模板深度乘以 −0.8825402891。测试范围 −1 至 7 m，包括阈值两侧浮点相邻值。实际事件在两种 SLA 策略下有防御河道均为零触发，开放河道可能触发。空间几何会改变开放河道及同一水位下模板覆盖；实际目录中的有防御曲线变化在本模型内不产生河道水深差。","",
    f"局部空间对照限制在同侧、同段、有效连续断面区间、OSM 水面以外及已冻结的六区内。符合条件的 {geom['land_buildings_paired_to_same_bank_and_supported_chainage']:,} 栋建筑在同一响应幅值下成对比较中心线与水面岸线距离。分段、区县统计见 local_bank_comparison.csv。该局部模板对照不外推为逐户实测水深或全市防御效果。潮位、河道和海岸高程为独立物理量，模板中未使用官方墙顶高程与 TWL 作差。",""]
    (out/"huangpu_geometry_comparison.md").write_text("\n".join(notes),"utf-8")
    src=[SKEL,CONF,FUNC,*sorted(RAW.glob("*.json")),GEOM/"数据/合成_黄浦江防汛墙.geojson",GEOM/"数据/合成_黄浦江锚点.csv",GEOM.parent/"黄浦江防汛墙_墙顶标高_2025年版.csv",GEOM/"脚本/合成_黄浦江防汛墙.py",MAN/"S1-T00-A01/recompute_core.json",*sorted((A08/"subtasks/T03").glob("normalized_event_twl_*.csv")),Path(__file__),HERE/"banks.py",ROOT/"env/run.ps1"]
    inputs={str(p.relative_to(ROOT)):sha(p) for p in src}
    ignore={"execution_manifest.json","run.log"}
    outputs={p.name:sha(p) for p in sorted(out.iterdir()) if p.is_file() and p.name not in ignore and p.suffix not in (".py",".log")}
    write_json(out/"execution_manifest.json",{"status":"PASS","command":"env/run.ps1 planner-executor-documentations/manifests/S1-direct-R01/T05/build_templates.py","rerun":"set --out to an empty directory; use absolute path","start_utc":start,"finish_utc":pd.Timestamp.now(tz="UTC").isoformat(),"inputs":inputs,"outputs":outputs,"templates":tmp["templates"],"real_catalog_trigger_counts":rule,"geometry_audit":geom})
    print(json.dumps({"status":"PASS","templates":list(tmp["templates"]),"building_count":tmp["building_count"],"banks":geom["issue_lines"]},ensure_ascii=False))

if __name__=="__main__":
    sys.dont_write_bytecode=True
    main()
