"""S2-T01/T02: reconstruct every S1 building, source ages, costs and typed 2019 price levels.

Run from the project root through env/run.ps1. Archived prices and other inputs are read-only.
"""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import urllib.request
import unicodedata
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import openpyxl
import pandas as pd
import pyogrio
import shapely
import xlrd
from scipy.spatial import cKDTree

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[3]
S1 = OUT.parent.parent / 'S1-direct-R01'
HOUSING = ROOT/'data/Exposure_data/房屋'
CMAB = HOUSING/'2024年上海多属性建筑矢量数据'
POI = HOUSING/'上海小区数据（链家）/上海小区POI.shp'
LISTINGS = POI.parent/'上海逐月小区二手房挂牌房价.xlsx'
DIST_PRICE = next(HOUSING.rglob('上海区县二手房价.xlsx'))
CITY_PRICE = next(HOUSING.rglob('上海全市二手房价.xlsx'))
ADMIN = next((ROOT/'data').rglob('上海_区级_GS2024-0650.shp'))
ISO = ROOT.parents[1]/'财大投稿-已废弃/public_data/上海统计年鉴2015-2025/shtjnj2020/shtjnj2020.iso'
PRICES = 'https://nhess.copernicus.org/articles/23/3247/2023/nhess-23-3247-2023-t01.xlsx'
EXCH = 'https://api.worldbank.org/v2/country/CHN/indicator/PA.NUS.FCRF?date=2019&format=json'
N = 585033


def dump(path, val):
    path.write_text(json.dumps(val,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')


def csv(name, df):
    df.to_csv(OUT/name,index=False,encoding='utf-8-sig')


def sha(p):
    with open(p,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest().upper()


def load_locked():
    meta=json.loads((S1/'T06/defense_profile_metadata.json').read_text('utf-8-sig'))
    entry=meta['inputs']['building_skeleton.parquet']
    src=ROOT/entry['path']
    assert sha(src)==entry['sha256']
    a=pd.read_parquet(src)
    assert len(a)==N and a.building_id.is_unique
    digest=hashlib.sha256(('\n'.join(a.building_id)+'\n').encode()).hexdigest().upper()
    assert digest==meta['building_order_sha256']
    return a,src


def raw_source():
    frames=[]
    for p in sorted(CMAB.glob('*.shp')):
        g=pyogrio.read_dataframe(p,columns=['Age','Function','Structure','merged_id'])
        w=g.to_crs(4326)
        # Match the accepted C03 ID in lon/lat exactly; all spatial distances and areas below use metres.
        c=shapely.centroid(w.geometry.array)
        lon=pd.Series(shapely.get_x(c));lat=pd.Series(shapely.get_y(c))
        ids=(lon.round(8).astype(str)+'_'+lat.round(8).astype(str)+'_'+p.stem).map(lambda x:hashlib.md5(x.encode()).hexdigest()[:16])
        metric=g.to_crs(32651)
        frames.append(pd.DataFrame(dict(building_id=ids,cmab_age_label=g.Age.fillna('NaN').astype(str),
            use=g.Function,structure=g.Structure,source_feature=g.merged_id,source_file_check=p.stem,
            raw_area_check_m2=shapely.area(metric.geometry.array))))
    raw=pd.concat(frames,ignore_index=True)
    assert len(raw)==N and raw.building_id.is_unique
    return raw


def cost_table():
    sources=OUT/'sources';sources.mkdir(exist_ok=True)
    for url,name in [(PRICES,'tu_table1.xlsx'),(EXCH,'wb_2019_exchange.json')]:
        target=sources/name
        if not target.is_file():
            req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'})
            target.write_bytes(urllib.request.urlopen(req,timeout=25).read())
    member=r'program\excel\C1902.xls'
    local=sources/'Shanghai_yearbook2020_C1902.xls'
    if not local.exists():
        local.write_bytes(subprocess.check_output(['7z.exe','x','-so',str(ISO),member]))
    # Read the original BIFF worksheet independently of third-party unit-cost estimates.
    yearbook=xlrd.open_workbook(str(local)).sheet_by_index(0)
    assert yearbook.cell_value(2,4)==2019
    source_pairs={'Residence':(24,18),'Business':(27,21),'Office':(26,20),'Other':(28,22)}
    official={k:yearbook.cell_value(v,4)/yearbook.cell_value(area,4)*10000 for k,(v,area) in source_pairs.items()}
    table=openpyxl.load_workbook(sources/'tu_table1.xlsx',read_only=True,data_only=True).active
    wb=json.loads((sources/'wb_2019_exchange.json').read_text('utf8'))[1][0]
    assert wb['date']=='2019' and wb['countryiso3code']=='CHN'
    fx=float(wb['value'])
    tablerows={'Residence':(3,6),'Business':(7,7),'Office':(8,9),'Industry':(10,10)}
    expected={'Residence':'Residential','Business':'Commercial','Office':'Office','Industry':'Industrial'}
    rows=[]
    for use,(start,end) in tablerows.items():
        assert str(table.cell(start,1).value).strip()==expected[use]
        unit=float(table.cell(start,4).value)
        ends=np.array([str(table.cell(i,3).value).strip().replace('–','-').split('-') for i in range(start,end+1)],float)
        rows.append(dict(use=use,center_CNY_m2=unit*fx,low_CNY_m2=ends.min()*fx,high_CNY_m2=ends.max()*fx,
            alternate_CNY_m2=official.get(use,np.nan),source='Tu 2023 table 1 / Arcadis Shanghai, 2019',
            price_year=2019,usd_m2=unit,fx_cny_usd=fx,source_cells=f'A{start}:D{end}',
            definition={'Residence':'equal-weight mean of domestic building types', 'Office':'medium/high-rise office types','Business':'high-end retail mall proxy','Industry':'conventional single-storey industrial shell'}[use]))
    cc={r['use']:r['center_CNY_m2'] for r in rows}
    for use in ['Public service','Other']:
        rows.append(dict(use=use,center_CNY_m2=official['Other'],low_CNY_m2=cc['Industry'],high_CNY_m2=cc['Office'],
            alternate_CNY_m2=np.nan,source='Shanghai Statistical Yearbook 2020 table 19.2, other use proxy',price_year=2019,
            usd_m2=np.nan,fx_cny_usd=np.nan,source_cells='E29/E23 x 10,000',
            definition='developer completed value / completed floor area; heterogeneous other buildings proxy'))
    dst=pd.DataFrame(rows)
    csv('valuation_source_ledger.csv',dst)
    dump(sources/'sources.json',dict(tu=PRICES,fx=EXCH,iso=str(ISO),member=member,official_price_year=2019,
        yearbook_controls=official,official_units='亿 CNY / 万 m² × 10000 = CNY/m²',
        hashes={p.name:sha(p) for p in [sources/'tu_table1.xlsx',sources/'wb_2019_exchange.json',local]}))
    return dst.set_index('use')


def prices(a):
    districts=sorted(a.district.unique())
    # Reuse exactly the legacy district imputation and latest selection (2015-2023 grid); city may extend further.
    modulepath=ROOT/'Climate/district_price_data.py'
    spec=importlib.util.spec_from_file_location('district_price_data',modulepath)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    cfg=SimpleNamespace(CITY_PRICE_EXCEL=CITY_PRICE,DISTRICT_PRICE_EXCEL=DIST_PRICE,CFI_PRICE_YEAR_START=2015,
        CFI_PRICE_YEAR_END=2023,SHANGHAI_DISTRICTS=districts,ADMIN_DISTRICT_RENAME={'崇明县':'崇明区','闸北区':'静安区'})
    d=mod.load_district_price_long(cfg)
    sel=d.dropna(subset=['district_price']).sort_values('date').groupby('district').tail(1).copy()
    l2=a[a.price_source_level==2].copy()
    l2['selected']=l2.district.map(sel.set_index('district').district_price)
    assert np.allclose(l2.selected,l2.community_price)
    for name,mask in [('all_L2',np.ones(len(l2),bool)),('residential_L2',l2.use.eq('Residence'))]:
        sub=l2[mask].groupby('district')
        sel[name+'_n']=sel.district.map(sub.size()).fillna(0).astype(int)
        sel[name+'_value_CNY']=sel.district.map(sub.value.sum()).fillna(0)
    csv('legacy_L2_selected_months.csv',sel)
    d=d[d.date.dt.year==2019].merge(mod.load_city_price_long(cfg)[['date','city_price']],on='date',validate='many_to_one')
    d['month']=d.date.dt.month
    d['fallback']=np.select([d.raw_price.notna(),d.price_imputed],['district_observed','district_via_city'],default='city_direct')
    d['combined']=d.district_price.fillna(d.city_price)
    assert len(d)==16*12 and np.isfinite(d[['combined','city_price']]).all().all()
    csv('district_city_monthly_2019.csv',d)
    poi=pyogrio.read_dataframe(POI,columns=['id','name','business','xiaoquurl','cityname'])
    assert poi.crs
    admin=pyogrio.read_dataframe(ADMIN,columns=['县']).dissolve(by='县',as_index=False).to_crs(poi.crs)
    poi=poi.sjoin(admin,how='inner',predicate='within').rename(columns={'县':'district'})
    poi=poi[poi.cityname.eq('上海') & poi.name.notna()].copy()
    poi['key']=poi['name'].map(norm)
    poi['area_key']=poi['business'].map(norm)
    poi['site']=poi.xiaoquurl.fillna('').astype(str).str.extract(r'https?://([^/]+)',expand=False)
    poi=poi.sort_values('id').reset_index(drop=True)
    poi['pid']=np.arange(len(poi),dtype='int32')
    poi=poi.to_crs(32651)
    listings=pd.read_excel(LISTINGS)
    listings=listings[listings['挂牌日期'].between(2019,2020,inclusive='left') & listings['所属城市'].eq('上海')].copy()
    listings['month']=np.rint((listings['挂牌日期']-2019)*100).astype(int)
    listings['price']=pd.to_numeric(listings['挂牌平均单价'],errors='coerce')*10000
    listings['key']=listings['小区名称'].map(norm);listings['area_key']=listings['所属商圈'].map(norm)
    listings['district']=listings['所属区县'].map(lambda x:'浦东新区' if x=='浦东' else x+'区')
    assert set(listings.month)==set(range(1,13)) and set(listings.district)==set(districts)
    assert (listings.price>0).all()
    by_name={}
    for (district,key),grp in poi.groupby(['district','key']):
        by_name[district,key]=grp
    def assign(item):
        district,key,area=item
        p=by_name.get((district,key))
        if p is None or not key:return -1,'unmatched_name'
        if len(p)==1:return int(p.pid.iloc[0]),'unique_district_name'
        p=p[p.area_key==area]
        if len(p)==1:return int(p.pid.iloc[0]),'unique_district_name_business'
        return -1,'ambiguous_name'
    identities=listings[['district','key','area_key']].drop_duplicates().copy()
    identities[['pid','status']]=[assign(row) for row in identities.itertuples(index=False,name=None)]
    listings=listings.merge(identities,validate='many_to_one')
    csv('listing_join_summary.csv',listings.groupby(['district','status']).agg(listing_month_rows=('month','size'),unique_names=('key','nunique')).reset_index())
    quotes=listings[listings.pid>=0].copy()
    nr=quotes.groupby(['pid','month']).price.nunique()
    ambiguous=nr[nr>1].index
    quotes=quotes[~quotes.set_index(['pid','month']).index.isin(ambiguous)].drop_duplicates(['pid','month'])
    assert quotes.set_index(['pid','month']).index.is_unique
    monthly=quotes.pivot(index='pid',columns='month',values='price').reindex(columns=range(1,13))
    pointsg=gpd.GeoSeries(gpd.points_from_xy(a.centroid_lon,a.centroid_lat),crs=4326).to_crs(32651)
    coords=np.column_stack([pointsg.x,pointsg.y])
    # Fix a single nearest uniquely identified, quoted-2019 POI per residence. If that estate
    # lacks a month, use the district month; never switch estate across months to chase a quote.
    pid=np.full(len(a),-1,dtype='int32');distance=np.full(len(a),np.nan)
    by_month=np.full((len(a),12),np.nan);counts=np.zeros((len(a),4),dtype=np.int8)
    district_price=np.full(len(a),np.nan); city_price=np.full(len(a),np.nan)
    cover=[]; match=[]
    for dist in districts:
        ix=np.flatnonzero((a.district.eq(dist)&a.use.eq('Residence')).to_numpy())
        cand=poi[poi.district.eq(dist)&poi.pid.isin(monthly.index)].sort_values('pid')
        if len(cand):
            tree=cKDTree(np.c_[cand.geometry.x,cand.geometry.y])
            ds,nn=tree.query(coords[ix],k=2,distance_upper_bound=1000.)
            good=(ds[:,0]<1000) & ~np.isclose(ds[:,0],ds[:,1],rtol=0,atol=1e-7)
            pid[ix[good]]=cand.pid.to_numpy()[nn[good,0]]
            distance[ix[good]]=ds[good,0]
        qm=monthly.reindex(pid[ix]).to_numpy()
        ds=d[d.district==dist].set_index('month').sort_index()
        base=ds.combined.to_numpy(); city=ds.city_price.to_numpy()
        city_price[ix]=np.mean(city);district_price[ix]=np.mean(base)
        val=np.where(np.isfinite(qm),qm,base)
        by_month[ix]=val
        for m in range(12):
            level=np.where(np.isfinite(qm[:,m]),'community_observed',ds.fallback.iloc[m])
            for levelid,lv in enumerate(['community_observed','district_observed','district_via_city','city_direct']):
                flag=level==lv
                counts[ix,levelid]+=flag
                ar=a.floor_area_m2.to_numpy()[ix][flag]
                cover.append(dict(district=dist,month=m+1,level=lv,n_buildings=int(flag.sum()),floor_area_m2=ar.sum(),
                    market_exposure_CNY=float((ar*val[flag,m]).sum())))
        match.append(dict(district=dist,accepted_POI=len(cand),matched_buildings=int((pid[ix]>=0).sum()),
            residences=len(ix),r_max_m=1000,monthly_conflict_keys_excluded=len(ambiguous)))
    a['market_district2019']=district_price;a['market_city2019']=city_price
    res=a.use.eq('Residence').to_numpy()
    a['market2019']=np.where(res,by_month.sum(axis=1)/12,np.nan)
    assert np.isfinite(a.loc[res,'market2019']).all() and (counts[res].sum(axis=1)==12).all()
    a['market_POI_source_id']=pd.array(poi.set_index('pid').id.reindex(pid).to_numpy(),dtype='Int64')
    a['market_POI_distance_m']=distance
    for i,lab in enumerate(['community','district_observed','district_via_city','city_direct']):
        a['market_n_months_'+lab]=counts[:,i]
    csv('market2019_level_by_district_month.csv',pd.DataFrame(cover))
    csv('market2019_spatial_matches.csv',pd.DataFrame(match))
    prices=quotes.price.to_numpy()
    dump(OUT/'price_matching_audit.json',dict(input_2019_rows=len(listings),linked_quotes=len(quotes),
        months=list(range(1,13)),unique_quote_ID_month_conflicts=int(len(ambiguous)),
        monthly_asking_price_unit='raw ten-thousand CNY/m² × 10000; see source-validation sample in audit',
        year_mean='12 equal-weight months, filled within each month',q_price_cny_m2=list(map(float,np.percentile(prices,[0,1,50,99,100]))),
        poi_hosts=poi.site.value_counts(dropna=False).rename(index=str).to_dict(),poi_snapshot='single snapshot with no explicit collection date; monthly amounts only from dated listing rows',
        matching='fixed nearest uniquely identified quoted estate in same official district within 1000 m; tied distances and ambiguous identity fall back; monthly missing quote uses same-month district then city',
        legacy_L2_indirect_city_count=int(sel.loc[sel.price_imputed,'all_L2_n'].sum()),
        legacy_residential_L2_indirect_city_count=int(sel.loc[sel.price_imputed,'residential_L2_n'].sum())))
    return a


def norm(x):
    if pd.isna(x):return ''
    return ''.join(unicodedata.normalize('NFKC',str(x)).split()).strip()


def ages(a):
    cm=pd.to_numeric(a.cmab_age_label,errors='coerce')
    old_cm=cm.le(2001).astype(float).where(cm.notna()|a.cmab_age_label.eq('AF2018'))
    old_comm=a.age_year.le(2001).astype(float).where(a.age_year.notna())
    eligible=a.use.eq('Residence') & a.estimated_floors.between(1,30)
    both=eligible & old_cm.notna() & old_comm.notna()
    mix=a[eligible & old_comm.notna()].copy()
    mix['is_old']=old_comm.loc[mix.index]
    cell=mix.groupby(['district','floor_bin']).is_old.agg(['mean','size','sum'])
    assert len(cell)==32 and (cell['size']>0).all()
    csv('age_district_height_observed_mix.csv',cell.rename(columns={'mean':'p_old_observed','size':'n_observed','sum':'n_old'}).reset_index())
    cells=cell['mean'].reindex(pd.MultiIndex.from_frame(a[['district','floor_bin']])).to_numpy()
    a['age_source_primary']=np.select([old_cm.notna(),old_comm.notna()],['CMAB_proxy','community_proxy'],default='missing')
    a['p_old_primary']=old_cm.fillna(old_comm).where(eligible,0.)
    a['p_old_reverse']=old_comm.fillna(old_cm).where(eligible,0.)
    a['p_old_legacy']=a.building_category.isin(['A_old','B_old']).astype(float)
    a['p_old_mix']=np.where(eligible & old_comm.isna(),cells,a.p_old_legacy)
    # Conditional old-class probabilities for changed-floor sensitivity; a superhigh source
    # may enter an age-sensitive group under 3.3-m storeys. Use known source; only residuals
    # without both proxies in that new group require district × new floor-group donor weights.
    a['old_cmab']=old_cm;a['old_community']=old_comm
    assert np.isfinite(a.loc[:,['p_old_primary','p_old_reverse','p_old_legacy','p_old_mix']]).all().all()
    assert ((~eligible)&a.p_old_primary.ne(0)).sum()==0
    assert (eligible & old_comm.isna()).sum()==45296 and old_comm.isna().sum()==155127
    assert both.sum()==357835 and (both & old_cm.ne(old_comm)).sum()==122008
    assert (old_cm.isna()&old_comm.isna()).sum()==138
    return a


def main():
    a,src=load_locked()
    raw=raw_source()
    a=a.merge(raw,on='building_id',validate='one_to_one',indicator=True,sort=False)
    assert a._merge.eq('both').all() and a.source_file.eq(a.source_file_check).all()
    np.testing.assert_allclose(a.footprint_area_m2,a.raw_area_check_m2,rtol=1e-12,atol=1e-7)
    a.drop(columns=['_merge','source_file_check','raw_area_check_m2'],inplace=True)
    a['floors']=a.estimated_floors.fillna(1)
    a['footprint']=a.footprint_area_m2
    a['footprint_eff']=a.effective_footprint_m2
    a['floor_area_m2']=a.floors*a.footprint_eff
    a['class_legacy']=a.building_category
    a=ages(a)
    rates=cost_table()
    a['unit_cost']=a.use.map(rates.center_CNY_m2)
    a['value_rebuild_2019']=a.floor_area_m2*a.unit_cost
    a=prices(a)
    assert a.unit_cost.gt(0).all() and np.isfinite(a.value_rebuild_2019).all()
    cols=['building_id','district','use','floors','footprint','footprint_eff','unit_cost','market2019',
        'market_district2019','market_city2019','p_old_primary','p_old_reverse','p_old_legacy','p_old_mix','class_legacy',
        'building_category','value','estimated_floors','Height','floor_area_m2','value_rebuild_2019',
        'price_source_level','community_price','effective_price','age_year','age_source_primary','cmab_age_label',
        'old_cmab','old_community','floor_bin','structure','source_feature','source_file','centroid_lon','centroid_lat',
        'market_POI_source_id','market_POI_distance_m','market_n_months_community','market_n_months_district_observed',
        'market_n_months_district_via_city','market_n_months_city_direct']
    hashes=hashlib.sha256(('\n'.join(a.building_id)+'\n').encode()).hexdigest().upper()
    tmp=OUT/'assets.staged.parquet';a[cols].to_parquet(tmp,index=False,compression='zstd')
    os.replace(tmp,OUT/'assets.parquet')
    dump(OUT/'asset_interface.json',dict(rows=len(a),building_order_sha256=hashes,sha256=sha(OUT/'assets.parquet'),
        uses=sorted(a.use.unique()),age='stored age_year is S1 matched community proxy; old_cmab/old_community are nullable source indicators, probabilities only steer A/B',
        market='2019 all 12 months equal weights. Market/district/city prices are per m²; nonresidential rows null as market scenarios replace residence only',
        input_sha256=sha(src)))
    print(json.dumps(json.loads((OUT/'asset_interface.json').read_text('utf8')),ensure_ascii=False))


if __name__=='__main__':
    main()

