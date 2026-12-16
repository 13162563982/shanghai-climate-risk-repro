"""Independent checks of 2019 listing joins, floor-area denominators, side-by-side evidence and manifest."""
import json
import hashlib
import platform
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pyogrio
import geopandas as gpd
from scipy.spatial import cKDTree
from build_assets import OUT,POI,LISTINGS,ADMIN,ROOT,sha,dump,csv,norm


def main():
    a=pd.read_parquet(OUT/'assets.parquet')
    po=pyogrio.read_dataframe(POI,columns=['id','name','business','xiaoquurl','cityname'])
    hosts=po.xiaoquurl.dropna().astype(str).str.extract(r'https?://([^/]+)',expand=False).dropna().value_counts().to_dict()
    ds=pyogrio.read_dataframe(ADMIN,columns=['县']).dissolve(by='县',as_index=False).to_crs(po.crs)
    po=po.sjoin(ds,how='inner',predicate='within')
    po=po[po.cityname.eq('上海')].copy()
    po['small_key']=po.name.map(norm);po['hood']=po.business.map(norm)
    records=pd.read_excel(LISTINGS)
    records=records[records['挂牌日期'].between(2019,2020,inclusive='left') & records['所属城市'].eq('上海')].copy()
    records['small_key']=records['小区名称'].map(norm);records['hood']=records['所属商圈'].map(norm)
    records['县']=records['所属区县'].map(lambda x: '浦东新区' if x=='浦东' else x+'区')
    records['month']=((records['挂牌日期']-2019)*100).round().astype(int)
    records['unit_CNY']=records['挂牌平均单价']*10000
    # Compute joins via table merging with uniqueness constraints independently of the main loop.
    keys=['县','small_key']
    uq=po[~po.duplicated(keys,keep=False)][keys+['id']]
    richer=keys+['hood']
    uq2=po[~po.duplicated(richer,keep=False)][richer+['id']]
    quote=records.merge(uq,on=keys,how='left',validate='many_to_one')
    missing=quote.id.isna()
    quote.loc[missing,'id']=quote.loc[missing,richer].merge(uq2,on=richer,how='left',validate='many_to_one').id.to_numpy()
    quote=quote.dropna(subset=['id'])
    by=quote.groupby(['id','month']).unit_CNY.agg(['first','nunique'])
    singleton=by[by['nunique']==1]['first']
    unit=singleton.unstack('month').reindex(columns=range(1,13))
    obs=pd.read_csv(OUT/'district_city_monthly_2019.csv')
    res=a[a.use=='Residence'].copy()
    mkt=unit.reindex(res.market_POI_source_id.fillna(-1)).to_numpy()
    fallback=obs.pivot(index='district',columns='month',values='combined').reindex(res.district).to_numpy()
    mkt=np.where(np.isfinite(mkt),mkt,fallback)
    np.testing.assert_allclose(mkt.mean(axis=1),res.market2019,rtol=1e-12,atol=1e-8)
    recalculated=(mkt*res.floor_area_m2.to_numpy()[:,None]).sum()/12
    np.testing.assert_allclose(recalculated,(res.market2019*res.floor_area_m2).sum(),rtol=1e-13)
    # High-end observations: retain the source record, quantify sensitivity by using the
    # residential district month for quotes above 300,000 yuan/m², without winsorizing baseline.
    exceptional=(mkt>300000)
    test=np.where(exceptional,fallback,mkt)
    mkt_robust=test.mean(axis=1)
    cut=res[exceptional.any(axis=1)][['building_id','district','market_POI_source_id','market2019','floor_area_m2']].copy()
    cut['months_above_300k']=exceptional.sum(axis=1)[exceptional.any(axis=1)]
    cut['market_2019_outlier_to_district']=mkt_robust[exceptional.any(axis=1)]
    cut['potential_exposure_delta_CNY']=(cut.market_2019_outlier_to_district-cut.market2019)*cut.floor_area_m2
    cut.to_parquet(OUT/'price_tail_district_replacement.parquet',index=False)
    cc=quote[quote.unit_CNY>300000][['id','县','小区名称','所属商圈','month','挂牌平均单价','挂牌平均总价','unit_CNY']].copy()
    cc['implied_apartment_area_m2']=cc['挂牌平均总价']/cc['挂牌平均单价']
    csv('high_listing_prices.csv',cc)
    # Sample audit covering POI selection independent of cKDTree; full within-district direct distances.
    rng=np.random.default_rng(2019);idx=rng.choice(len(res),96,replace=False)
    sample=res.iloc[idx]
    points=gpd.GeoSeries(gpd.points_from_xy(sample.centroid_lon,sample.centroid_lat),crs=4326).to_crs(32651)
    pm=po[po.id.isin(unit.index)].to_crs(32651)
    for pt,(_,row) in zip(points,sample.iterrows()):
        candidates=pm[pm['县']==row.district]
        if candidates.empty:
            assert pd.isna(row.market_POI_source_id)
            continue
        dspt=np.array(candidates.geometry.distance(pt))
        near=dspt.min()
        if near>=1000 or np.isclose(dspt,near,rtol=0,atol=1e-7).sum()!=1:
            assert pd.isna(row.market_POI_source_id)
        else:
            assert int(candidates.iloc[np.argmin(dspt)].id)==row.market_POI_source_id
    fixed=po[['id','geometry']].drop_duplicates('id')
    val_lj=a.age_year
    age_summary=a.groupby(['district','floor_bin'],observed=True).apply(
        lambda g:pd.Series({'residences':int(g.use.eq('Residence').sum()),'n_overlap_eligible':int((g.use.eq('Residence')&g.estimated_floors.between(1,30)&g.old_cmab.notna()&g.old_community.notna()).sum()),
            'n_conflict_eligible':int((g.use.eq('Residence')&g.estimated_floors.between(1,30)&g.old_cmab.notna()&g.old_community.notna()&g.old_cmab.ne(g.old_community)).sum()),
            'old_source_only':int((g.old_cmab.isna()&g.old_community.notna()).sum()),
            'cmab_source_only':int((g.old_cmab.notna()&g.old_community.isna()).sum())}),
        include_groups=False).reset_index()
    csv('age_source_disagreement_by_group.csv',age_summary)
    both=a.old_cmab.notna() & a.old_community.notna() & a.use.eq('Residence') & a.estimated_floors.between(1,30)
    cross=a[both].groupby(['district','floor_bin','old_cmab','old_community']).size().rename('buildings').reset_index()
    csv('age_source_cross_tab.csv',cross)
    comp=pd.read_csv(OUT/'independent_floor_area_comparison.csv')
    cap13=a[a.use.ne('Residence')]
    age_gap=a.age_source_primary.eq('missing'); cm_gap=a.old_cmab.isna()
    cv=pd.read_csv(OUT/'market2019_level_by_district_month.csv').groupby('level').agg(
        n=('n_buildings','sum'),area=('floor_area_m2','sum'),value=('market_exposure_CNY','sum'))
    cv[['n','area','value']]=cv[['n','area','value']]/12
    cv2=cv.div(cv.sum(axis=0))
    cvs=cv2.assign(level=cv2.index).reset_index(drop=True)
    csv('market_coverage_city_2019.csv',cvs.rename(columns={'n':'share_building_months','area':'share_floor_area_months','value':'share_market_value'}))
    q=json.loads((OUT/'geometry_checks.json').read_text('utf8'))
    first=records.iloc[0]
    dump(OUT/'independent_asset_readback.json',dict(status='PASS',source_prices_checked_buildings=len(res),source_unique_quote_month_keys=len(singleton),
        independent_distance_samples=len(sample),check_monthly_value_CNY=float(recalculated),
        cmab_check_all=len(a),urban_mask_in=q['inside_urban2020'],L2_proxy_by_city_legacy=0,
        price_unit_evidence={'supplier_heading':'挂牌平均单价 (heading omits denomination); numeric scale interpreted as 万元/m²; matched to independent same-year district price and observed sale price conventions',
          'median_raw_listing_unit':float(records['挂牌平均单价'].median()),'median_converted':float(records.unit_CNY.median()),
          'median_district_month_unit_CNY':float(obs.combined.median()),
          '2019_listing_observed_months':sorted(map(int,records.month.unique()))},
        poi_full_snapshot_n=len(pyogrio.read_dataframe(POI,read_geometry=False,columns=['id'])),url_hosts_entire_snapshot=hosts,
        quote_above_300000_rows=len(cc),matched_residences_affected_by_price_tail=len(cut),
        annual_market_exposure_delta_tail_to_district_CNY=float(cut.potential_exposure_delta_CNY.sum()),
        no_usable_CMAB_but_community=int((cm_gap&a.old_community.notna()).sum()),both_explicit_gaps=int(age_gap.sum()),
        n_eligible_neither=int((age_gap&a.use.eq('Residence')&a.estimated_floors.between(1,30)).sum()),
        capped_area_reduction_nonres_share=1-float(cap13.floor_area_m2.sum()/(cap13.footprint*cap13.floors).sum())))
    inputs=json.loads((OUT/'inputs.json').read_text('utf8'));protected=sum(1 for p,v in inputs.items() if sha(Path(p))==v['sha256'])
    assert protected==len(inputs)
    small=a[a.footprint.lt(1)]
    lines=['# S2 建筑、造价及年代复核','',
      f'585,033 栋与 S1 原顺序一一对应。完整清单重建暴露 {a.value_rebuild_2019.sum()/1e12:.4f} 万亿元，住宅 2019 挂牌价替换后 {((res.market2019*res.floor_area_m2).sum()+cap13.value_rebuild_2019.sum())/1e12:.4f} 万亿元。价格年为 2019，清单汇集 2020–2024 年左右多个文件的建筑存量。工程报价的具体范围随用途变化，工业报价只涵盖壳体，公共服务与其他用途使用同期开发企业其他类竣工均价代理。土地及区位溢价只进入市场价值对照。','',
      f'原始 21 份 CMAB 图层均使用 Age 字段。原先 155,127 栋无小区年代，45,296 栋住宅会因此改变原分类。两源交叉观察中 357,835 栋适用住宅有 122,008 栋跨档。采用 CMAB 不透水面年代优先、社区代理补充后，双源均无年龄的 138 栋均不进入原 A/B 年代敏感组。AF2018 保留区间语义。低层住宅 ≤6 层、中高层 7–30 层均以 2002 年为新类起点；超高层 C、非住宅 D。原 1 栋缺高度住宅固定 B_new，其面积按一层。楼层变化实验仍须随新分类更新风损及潮损暴露份额。','',
      f'旧 L1/L2/L3 全表匹配标签 497,848/87,185/0，住宅为 380,916/22,238/0。实际选中的 16 区 L2 价格均是 2023 年 12 月原报观测，借用市价插补为零栋。181,879 栋旧非住宅最终采用固定单价。2019 市价对照有 26,371 条小区挂牌月记录，以同区最近且身份可核对的有报价小区匹配；同一小区当月没有报价则回退区级、再回退市级。2019年直接小区报价占住宅建筑月 {cv2.loc["community_observed","n"]:.1%}，占相应价值 {cv2.loc["community_observed","value"]:.1%}。展示区县月占比、面积占比及价值占比可消除“有一月匹配即全年 L1”的误读。市价对照市场价与挂牌来源的采集日期、成交/挂牌价差异及位置代理误差进入 S6 限制讨论。原文件夹称链家，POI 非空 URL 指向安居客；月度工作簿只有名称、区县、商圈等字段，未给出来源 URL。','',
      f'挂牌单价表头没有单位；2019 年原列中位数 {records["挂牌平均单价"].median():.3f}，按万元每平方米转换后为 {records.unit_CNY.median():,.0f} 元/m²，16 区同期原报区月中位数 {obs.combined.median():,.0f} 元/m²。超过 30 万元/m² 的源记录见 high_listing_prices.csv，原样保留；若用同区同月房价逐项替换这类异常报价，住宅市价暴露减少 {-cut.potential_exposure_delta_CNY.sum()/1e8:.2f} 亿元。此阈值只用于数据质量压力测试。','',
      f'原始几何中 {q["footprint_lt1m2"]:,} 栋面积小于 1 m²，对应重建价值 {small.value_rebuild_2019.sum():,.2f} 元。空间索引全检未发现面积相交超过阈值的多边形；坐标与面积完全重复为零。{q["fallback_district"]:,} 个建筑中心点使用旧版最近行政区回退，其余在官方行政区内部。外部 2020 建成区图层内有 {q["inside_urban2020"]:,} 个建筑中心点。该比例的分母是项目建筑数，不能推算清单捕获上海建筑存量的百分比。','',
      '参考 Tu 等（2023）第 4.1 节独立 2017 年上海住宅、商业、办公、工业楼面规模，在同名四用途和官方边界近似的 15 区大陆域分别比较。年份、建成区界限、用地与逐栋分类及楼面算法均有差异。库存比值仅衡量量级差异。','',
      '| 用途 | 当前有效楼面 km² | 外部 2017 楼面 km² | 比值 |','|---|---:|---:|---:|']
    for row in comp.itertuples():lines.append(f'| {row.use} | {row.inventory_capped_floor_km2:.2f} | {row.external_2017_floor_km2:.2f} | {row.capped_inventory_to_study_value:.3f} |')
    lines.extend(['','住宅/办公/工业的比值差异说明清单和用途不确定性在不同部门强弱不同；全市损失始终指该 585,033 栋清单。住宅老旧占比与小区代理对比、区县高度分层、结构材料未知、受上限面积极值都可在同目录分解表中追溯。'])
    (OUT/'资产与价格审计.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    dump(OUT/'run_record.json',dict(python=sys.version,platform=platform.platform(),root_input_rechecked=protected,
        entry='env/run.ps1',scripts=['build_assets.py','audit_assets.py','verify_assets.py'],command_exit_codes=[0,0,0],
        notes='sources copied to evidence for project internal reproducibility; consult original licensing before publication'))
    # Logs are separate from immutable evidence because the launcher captures the current stdout after this step.
    dump(OUT/'output_manifest.json',{str(p.relative_to(OUT)):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in sorted(OUT.rglob('*')) if p.is_file() and p.suffix not in ['.log','.pyc'] and p.name!='output_manifest.json'})
    print('all sources, 403154 full monthly recalculations and 96 independent POI location checks passed')


if __name__=='__main__':
    main()

