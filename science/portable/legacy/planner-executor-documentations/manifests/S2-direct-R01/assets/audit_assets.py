"""Geometric, source, area and completeness audits independent of the loss engine."""
from pathlib import Path
import json
import hashlib
import numpy as np
import pandas as pd
import shapely
import geopandas as gpd
import pyogrio
from build_assets import (OUT,ROOT,CMAB,ADMIN,POI,LISTINGS,DIST_PRICE,CITY_PRICE,S1,ISO,
                         sha,csv,dump,load_locked)

BUILT=next((ROOT/'data/Exposure_data/房屋').rglob('2020_上海_shp.shp'))

def check_geometry(a):
    frames=[];detail=[]
    for f in sorted(CMAB.glob('*.shp')):
        g=pyogrio.read_dataframe(f,columns=['merged_id'])
        c=shapely.centroid(g.to_crs(4326).geometry.array)
        lon=pd.Series(shapely.get_x(c));lat=pd.Series(shapely.get_y(c))
        ids=(lon.round(8).astype(str)+'_'+lat.round(8).astype(str)+'_'+f.stem).map(lambda x:hashlib.md5(x.encode()).hexdigest()[:16])
        gm=g.to_crs(32651)
        gm['building_id']=ids.to_numpy();gm['file']=f.stem
        detail.append(dict(source=f.stem,rows=len(g),invalid=int((~shapely.is_valid(gm.geometry.array)).sum()),
            small_lt1sqm=int((gm.geometry.area<1.).sum()),raw_footprint_m2=gm.geometry.area.sum()))
        frames.append(gm[['building_id','file','geometry']])
    geometry=pd.concat(frames,ignore_index=True).set_index('building_id').loc[a.building_id].reset_index()
    assert len(geometry)==len(a)
    geom=np.asarray(geometry.geometry.array)
    area=shapely.area(geom);bounds=shapely.bounds(geom)
    np.testing.assert_allclose(area,a.footprint.to_numpy(),rtol=1e-12,atol=1e-7)
    valid=shapely.is_valid(geom)
    if (~valid).any(): geom[~valid]=shapely.make_valid(geom[~valid])
    tree=shapely.STRtree(geom);near=[];total_candidate=0;total_positive=0;max_iou=0.
    for first in range(0,len(a),8192):
        left,right=tree.query(geom[first:first+8192],predicate='intersects')
        left+=first
        keep=left<right;left,right=left[keep],right[keep]
        if not len(left):continue
        # Use vectorized bounding intersection as an upper bound on true polygon intersection area.
        lb,rb=bounds[left],bounds[right]
        bound=np.maximum(0,np.minimum(lb[:,2],rb[:,2])-np.maximum(lb[:,0],rb[:,0]))*np.maximum(0,np.minimum(lb[:,3],rb[:,3])-np.maximum(lb[:,1],rb[:,1]))
        poss=bound>0;left,right,bound=left[poss],right[poss],bound[poss]
        total_candidate+=len(left)
        if not len(left):continue
        inter=shapely.area(shapely.intersection(geom[left],geom[right]))
        total_positive+=int((inter>1e-7).sum());union=area[left]+area[right]-inter
        iou=np.divide(inter,union,out=np.zeros_like(inter),where=union>0)
        max_iou=max(max_iou,iou.max(initial=0))
        for i,j,v in zip(left[iou>=.8],right[iou>=.8],iou[iou>=.8]):
            near.append((a.building_id.iloc[i],a.building_id.iloc[j],a.source_file.iloc[i],a.source_file.iloc[j],v))
    overlap=pd.DataFrame(near,columns=['building_id_1','building_id_2','source1','source2','iou'])
    csv('footprint_iou_ge_080.csv',overlap)
    # Very small footprint and invalid polygons are identified for disclosure, never silently removed.
    rare=(area<1)|(~valid)
    anomalies=a.loc[rare,['building_id','district','source_file','footprint','use','value_rebuild_2019']].copy()
    anomalies['invalid_raw']=~valid[rare]
    csv('footprint_sliver_invalid.csv',anomalies)
    csv('footprint_by_source.csv',pd.DataFrame(detail))
    admin=pyogrio.read_dataframe(ADMIN,columns=['县']).dissolve(by='县',as_index=False).to_crs(4326)
    pts=gpd.GeoDataFrame(a[['building_id','district']].copy(),geometry=gpd.points_from_xy(a.centroid_lon,a.centroid_lat),crs=4326)
    sj=pts.sjoin(admin,how='left',predicate='within')
    assert len(sj)==len(a)
    sj=sj.sort_index()
    missing=sj['县'].isna()
    if missing.any():
        nearest=pts.loc[missing].to_crs(3857).sjoin_nearest(admin.to_crs(3857),how='left',distance_col='m')
        assert not nearest.index.duplicated().any() and nearest.m.le(5000).all()
        sj.loc[missing,'县']=nearest['县'].to_numpy()
    assert sj['县'].eq(sj.district).all()
    # Same geographical urban mask: area of the external 2020 built-up product and
    # inventory quantity within it. Building roof footprints and built-up surfaces have different meanings.
    built=pyogrio.read_dataframe(BUILT).to_crs(32651)
    region=shapely.make_valid(shapely.union_all(built.geometry.array))
    admin_metric=admin.to_crs(32651).set_index('县')
    mask_area={d:shapely.area(shapely.intersection(shapely.make_valid(g),region)) for d,g in admin_metric.geometry.items()}
    pointsg=pts.to_crs(32651)
    shapely.prepare(region);inside=shapely.intersects(region,pointsg.geometry.array)
    a['inside_urban2020']=inside;a['district_nearest_fallback']=missing.to_numpy()
    cv=[]
    for d,g in a.groupby('district'):
        ix=g.index.to_numpy(); ins=inside[ix]
        cv.append(dict(district=d,inventory_buildings=len(g),within_2020_builtup=int(ins.sum()),
            share_inventory_centroids_inside=float(ins.mean()),district_2020_builtup_m2=mask_area[d],
            all_inventory_footprints_m2=g.footprint.sum(),within_mask_centroid_footprints_m2=g.footprint[ins].sum(),
            within_mask_centroid_floor_area_eff_m2=g.floor_area_m2[ins].sum(),outside_mask_inventory_count=int((~ins).sum()),
            nearest_district_assignments=int(missing[ix].sum()),tiny_lt1m2=int((g.footprint<1).sum())))
    csv('builtup_coverage_by_district.csv',pd.DataFrame(cv))
    # Published Tu study describes 15 districts excluding islands, 2017 (Section 4.1).
    # Limit to the mainland part of the 15 districts to remove islands from other districts.
    mainland_polys=shapely.union_all([shapely.make_valid(v) for d,v in admin_metric.geometry.items() if d!='崇明区'])
    parts=[p for p in shapely.get_parts(mainland_polys) if p.geom_type=='Polygon']
    mainland=max(parts,key=lambda x:x.area)
    shapely.prepare(mainland)
    mask=a.district.ne('崇明区').to_numpy() & shapely.intersects(mainland,pointsg.geometry.array)
    ctrl=[]
    for use,km2 in [('Residence',2323.),('Business',157.),('Office',430.),('Industry',824.)]:
        sel=mask & a.use.eq(use).to_numpy()
        effective=a.floor_area_m2[sel].sum()/1e6; uncapped=(a.footprint[sel]*a.floors[sel]).sum()/1e6
        ctrl.append(dict(use=use,inventory_buildings=int(sel.sum()),inventory_capped_floor_km2=effective,
            inventory_uncapped_floor_km2=uncapped,external_2017_floor_km2=km2,capped_inventory_to_study_value=effective/km2,
            uncapped_inventory_to_study_value=uncapped/km2,study='Tu 2023 section 4.1; 2017 floor area from independent building dataset',
            scope='15 districts, main connected land polygon of official boundary; dates, land-use classifier and floor-area methodology differ; not a census coverage rate'))
    csv('independent_floor_area_comparison.csv',pd.DataFrame(ctrl))
    # Audit pairwise and domain completeness; part-of-domain flags are not assumed misses.
    dump(OUT/'geometry_checks.json',dict(total=len(a),unique_s1_building_id=a.building_id.nunique(),
        source_feature_id_repeated_rows=int(a.source_feature.duplicated(keep=False).sum()),source_feature_id_unique=a.source_feature.nunique(),
        invalid_original_polygons=int((~valid).sum()),footprint_lt1m2=int((area<1).sum()),
        bbox_positive_intersecting_candidate_pairs=total_candidate,intersect_area_gt_1e_7_m2_pairs=total_positive,
        iou_ge_080=len(overlap),iou_ge_095=int(overlap.iou.ge(.95).sum()),max_iou=float(max_iou),
        exact_coordinate_area_duplicate_rows=int(a.duplicated(['centroid_lon','centroid_lat','footprint'],keep=False).sum()),
        shared_district_key_n=len(sj),fallback_district=int(missing.sum()),source_urban_2020=str(BUILT.relative_to(ROOT)),
        independent_floor_area_source='https://doi.org/10.5194/nhess-23-3247-2023',
        inside_urban2020=int(inside.sum()),mainland_mask_count=int(mask.sum()),mainland_boundary_parts=len(parts)))
    a[['building_id','district_nearest_fallback','inside_urban2020']].to_parquet(OUT/'asset_spatial_checks.parquet',index=False)


def shares(a):
    a['age_missing']=a.age_year.isna(); a['age_eligible']=a.use.eq('Residence')&a.estimated_floors.between(1,30)
    a['age_disagree']=a.age_eligible & a.old_cmab.notna() & a.old_community.notna() & a.old_cmab.ne(a.old_community)
    a['area_uncapped']=a.footprint*a.floors
    a['value_market_residential']=np.where(a.use.eq('Residence'),a.market2019*a.floor_area_m2,0.)
    a['floor_area_2_8']=a.footprint_eff*np.maximum(1,np.ceil(a.Height/2.8).fillna(1))
    a['floor_area_3_3']=a.footprint_eff*np.maximum(1,np.ceil(a.Height/3.3).fillna(1))
    a['n_capped']=a.footprint_eff.lt(a.footprint)
    def coverage(g):
        miss=g.age_missing
        return pd.Series(dict(n=len(g),n_zero_age_internal=int(miss.sum()),missing_count_share=miss.mean(),missing_area_m2=g.floor_area_m2[miss].sum(),
            missing_area_share=g.floor_area_m2[miss].sum()/g.floor_area_m2.sum(),missing_value_CNY=g.value_rebuild_2019[miss].sum(),
            missing_value_share=g.value_rebuild_2019[miss].sum()/g.value_rebuild_2019.sum(),
            missing_age_eligible=int((miss&g.age_eligible).sum()),both_eligible=int((g.old_cmab.notna()&g.old_community.notna()&g.age_eligible).sum()),
            age_cross_class=int(g.age_disagree.sum()),cmab_age_available=int(g.old_cmab.notna().sum()),community_age_available=int(g.old_community.notna().sum()),
            dual_gap=int((g.old_cmab.isna()&g.old_community.isna()).sum())))
    age=a.groupby('district').apply(coverage,include_groups=False).reset_index();age.loc[len(age)]=['全市',*coverage(a).to_list()]
    csv('age_coverage_by_district.csv',age)
    for group,name in [(['use'],'use_valuation_summary'),(['district','use'],'district_use_valuation'),(['district','structure'],'district_structure_coverage'),
        (['cmab_age_label','age_source_primary'],'cmab_age_sources')]:
        t=a.groupby(group,dropna=False).agg(buildings=('building_id','size'),gross_uncapped_m2=('area_uncapped','sum'),gross_effective_m2=('floor_area_m2','sum'),
            gross_floorheight_2_8_m2=('floor_area_2_8','sum'),gross_floorheight_3_3_m2=('floor_area_3_3','sum'),
            n_cap=('n_capped','sum'),n_missing_height=('Height',lambda x:x.isna().sum()),value_2019_CNY=('value_rebuild_2019','sum'),
            value_old_CNY=('value','sum'),res_market_CNY=('value_market_residential','sum')).reset_index()
        if 'district' in group:
            for c in ['buildings','gross_effective_m2','value_2019_CNY']:t[c+'_share_of_district']=t[c]/t.groupby('district')[c].transform('sum')
        csv(name+'.csv',t)
    t=a.groupby(['district','use','price_source_level']).agg(buildings=('building_id','size'),gross_area_m2=('floor_area_m2','sum'),
        market_if_res_legacy_CNY=('value','sum'),rebuild_2019_CNY=('value_rebuild_2019','sum')).reset_index()
    t['valuation_actually_applied']=np.where(t.use.eq('Residence'),'legacy housing price tier','legacy 9800 per m² overrides preliminary tier label')
    for c in ['buildings','gross_area_m2','market_if_res_legacy_CNY','rebuild_2019_CNY']:
        t[c+'_share_of_district_use']=t[c]/t.groupby(['district','use'])[c].transform('sum')
    csv('legacy_price_tier_coverage.csv',t)
    t=pd.read_csv(OUT/'market2019_level_by_district_month.csv');level=t.groupby(['district','level']).agg(
        building_months=('n_buildings','sum'),m2_months=('floor_area_m2','sum'),CNY_months=('market_exposure_CNY','sum')).reset_index()
    for c in ['building_months','m2_months','CNY_months']:
        level[c+'_share']=level[c]/level.groupby('district')[c].transform('sum')
    csv('market2019_annualized_level_shares.csv',level)
    xy=a[a.use.eq('Residence')].copy()
    for i in ['community','district_observed','district_via_city','city_direct']:
        k='market_n_months_'+i
        p=xy[xy[k]>0].groupby('district')[k].agg(['size','sum']).reset_index()
        p['level']=i;p['all_residences']=p.district.map(xy.district.value_counts());p['share_ever_using_level']=p['size']/p.all_residences
        if i=='community':out=[p]
        else:out.append(p)
    csv('residential_ever_uses_level.csv',pd.concat(out,ignore_index=True))
    struct=a.groupby('structure',dropna=False).building_id.size().to_dict()
    test=pd.DataFrame(dict(floors=[6,6,7,7,30,30,31,np.nan],age=[1990,2002,2001,2002,2001,2002,2001,2001],
        expected=['A_old','A_new','B_old','B_new','B_old','B_new','C','B_new']))
    expected=np.select([test.floors.isna(),test.floors.gt(30),test.floors.le(6)&test.age.le(2001),test.floors.le(6),test.age.le(2001)],
        ['B_new','C','A_old','A_new','B_old'],default='B_new')
    assert np.array_equal(expected,test.expected)
    test['computed']=expected;csv('classification_boundary_tests.csv',test)
    pred=np.select([a.use.ne('Residence'),a.estimated_floors.isna(),a.floors.gt(30),a.floors.le(6)&a.p_old_legacy.eq(1),a.floors.le(6),a.p_old_legacy.eq(1)],
        ['D','B_new','C','A_old','A_new','B_old'],default='B_new')
    assert np.array_equal(pred,a.class_legacy)
    assert len(a)==585033 and a.use.eq('Residence').sum()==403154 and a.n_capped.sum()==8854
    probs=a.loc[a.age_eligible&~a.age_missing,'p_old_mix']
    assert probs.equals(a.loc[probs.index,'p_old_legacy'])
    np.testing.assert_allclose(a.value,a.floors*a.footprint_eff*a.effective_price,rtol=1e-14)
    marketonly=np.where(a.use.eq('Residence'),a.market2019*a.floor_area_m2,a.value_rebuild_2019)
    dump(OUT/'asset_quality.json',dict(legacy_class_mismatch_count=int((pred!=a.class_legacy).sum()),
        age_missing_count=int(a.age_missing.sum()),eligible_missing_count=int((a.age_eligible&a.age_missing).sum()),
        source_age_disagreement_count=int(a.age_disagree.sum()),source_function_counts=a.use.value_counts().to_dict(),
        structure_counts=struct,n_districts=int(a.district.nunique()),floor_height_missing=int(a.Height.isna().sum()),
        area_cap_count=int(a.n_capped.sum()),value_2019_CNY=a.value_rebuild_2019.sum(),legacy_value_CNY=a.value.sum(),
        marketonly_value_CNY=marketonly.sum(),residential_market_value_CNY=a.value_market_residential.sum(),old_age_missing_valuation_CNY=a.value_rebuild_2019[a.age_missing].sum(),
        capped_nonres_floor_m2=a.floor_area_m2[a.use.ne('Residence')].sum(),uncapped_nonres_floor_m2=a.area_uncapped[a.use.ne('Residence')].sum()))


def main():
    a=pd.read_parquet(OUT/'assets.parquet')
    assert sha(OUT/'assets.parquet')==json.loads((OUT/'asset_interface.json').read_text('utf8'))['sha256']
    shares(a)
    check_geometry(a)
    _,sk=load_locked()
    layers=list(CMAB.glob('*.shp'))+[ADMIN,BUILT,POI]
    paths=[p for layer in layers for p in sorted(layer.parent.glob(layer.stem+'.*')) if p.suffix.lower() in {'.shp','.shx','.dbf','.prj','.cpg'}]
    paths += [sk,LISTINGS,DIST_PRICE,CITY_PRICE,ROOT/'Climate/district_price_data.py',ROOT/'Climate/00_config.py',
        ROOT/'Climate/03_exposure.py',S1/'T06/defense_profile_metadata.json',ISO]
    dump(OUT/'inputs.json',{str(p.resolve()):dict(bytes=p.stat().st_size,sha256=sha(p)) for p in paths})
    print('geometry, exposure and source audits passed')


if __name__=='__main__':
    main()

