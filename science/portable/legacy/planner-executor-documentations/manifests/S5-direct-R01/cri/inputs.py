"""Build the monthly physical and exposure inputs from original S1--S4 bindings."""
import hashlib
import json
import os
from pathlib import Path
from functools import lru_cache

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from rasterio.features import rasterize
from bs4 import BeautifulSoup

CODE = Path(__file__).resolve().parent
STAGE = CODE.parent
ROOT = STAGE.parents[2]
OUT = Path(os.environ.get('S5_OUT', STAGE)).resolve()
DEST = OUT/'cri'
DEST.mkdir(parents=True, exist_ok=True)
S1,S2,S3,S4=[STAGE.parent/(f'S{i}-direct-R01') for i in range(1,5)]
A08=STAGE.parent/'S1-T01-T03-A08/subtasks/T03'
DATES=pd.date_range('1993-01-01','2023-12-01',freq='MS')
IDS={'baseline':'present_2023_baseline','ssp245':'ssp245_ar6_primary','ssp585':'ssp585_ar6_primary'}
READS=[]


def csv(path):
    return pd.read_csv(path,float_precision='round_trip',encoding='utf-8-sig')


def digest(f):
    with Path(f).open('rb') as handle:
        return hashlib.file_digest(handle,'sha256').hexdigest().upper()


def bind(path, kind, date='', unit='', scope='', valid=None):
    path=Path(path)
    READS.append(dict(path=path.relative_to(ROOT).as_posix(), sha256=digest(path), bytes=path.stat().st_size,
                      component=kind,date=date,unit=unit,scope=scope,valid_pixels=valid))


def disc_population():
    tables=[]
    for prefix in ['disc','web']:
        folder=CODE/'sources'
        hdr=folder/f'{prefix}_C0201A.htm'
        dta=folder/f'{prefix}_C0201B.htm'
        assert '常住人口' in BeautifulSoup(hdr.read_bytes(),'html.parser').get_text()
        pop={}
        for tr in BeautifulSoup(dta.read_bytes(),'html.parser').find_all('tr'):
            td=tr.find_all('td')
            if len(td)>=2 and td[0].get_text(strip=True).isdigit():
                pop[int(td[0].get_text(strip=True))]=float(''.join(td[1].get_text().split()))*10000
        tables.append(pd.Series(pop))
        bind(hdr,'source_population','2024 edition','万人','Shanghai')
        bind(dta,'source_population','2024 edition','万人','Shanghai')
    pd.testing.assert_series_equal(*tables)
    out=tables[0].sort_index()
    np.testing.assert_allclose(out.loc[[1993,1999,2000,2023]],np.array([1381,1567,1608.60,2487.45])*10000)
    return out


def prepare_inputs():
    boundary=next((ROOT/'data').rglob('上海_区级_GS2024-0650.shp'))
    for f in sorted(boundary.parent.glob(boundary.stem+'.*')):
        bind(f,'district_boundary','2024','WGS84','16 districts')
    g=gpd.read_file(boundary).sort_values('adcode')
    names=g['县'].to_list()
    assert len(set(names))==16

    @lru_cache(maxsize=40)
    def gridmask(shape,affine):
        return rasterize([(geom,i+1) for i,geom in enumerate(g.geometry)],out_shape=shape,
                         transform=affine,fill=0,dtype='uint8',all_touched=False)
    def raster(f, kind, date, unit, district=False, population=False):
        with rasterio.open(f) as ds:
            assert ds.crs.is_geographic and abs(ds.transform.a)<0.2
            values=ds.read(1,masked=True).astype('float64').filled(np.nan)
            zones=gridmask(values.shape,ds.transform)
            valid=(zones>0)&np.isfinite(values)
            if population: valid &= values>=0
            data=values[valid]
            assert len(data)>0,f
            bind(f,kind,date,unit,'GS(2024)0650; valid polygon centre cells, native grid',len(data))
            READS[-1].update(grid_west=ds.bounds.left,grid_east=ds.bounds.right,
                             grid_south=ds.bounds.bottom,grid_north=ds.bounds.top,
                             grid_columns=ds.width,grid_rows=ds.height,resolution_x=ds.res[0],
                             resolution_y=ds.res[1],included_min=float(data.min()),included_max=float(data.max()))
            if district:
                return [values[valid & (zones==i+1)].mean() for i in range(16)]
            return data.sum() if population else data.mean()
    base=pd.DataFrame(index=DATES)
    src=A08/'sla_monthly.csv'
    sla=csv(src).set_index('date').reindex(DATES.strftime('%Y-%m'))
    assert (sla.SLA_month_status=='observed_source_month').all()
    base['sla_m']=sla.SLA_mean_m.to_numpy()
    bind(src,'SLA','1993-01/2023-12','m','A08 sealed marine grid monthly average',372)
    weather=ROOT/'data/Hazard_data'
    for stem,pattern,field,unit in [('wind','1951-*','wind_mps','m/s'),('prec','1960-*','precip_mm','mm/month'),
                                   ('tmax','1981-*最高*','tmax_C','°C')]:
        directory=next(weather.glob(pattern))
        base[field]=[raster(directory/f'{stem}_{d:%Y-%m}.tif',field,d.strftime('%Y-%m'),unit) for d in DATES]
    pop=disc_population()
    landdir=next((ROOT/'data/Exposure_data/人口').glob('*1km*'))
    lands=pd.Series({y:raster(next(landdir.glob(f'*_{y}.tif')),'LandScan',y,'people',population=True) for y in range(2000,2024)})
    annual=pd.DataFrame({'yearbook_population':pop.loc[1993:2023], 'landscan':lands})
    annual['estimated_primary']=annual.landscan.fillna(lands.loc[2000]*annual.yearbook_population/pop.loc[2000])
    annual['ls_minus_official']=annual.landscan-annual.yearbook_population
    annual['ls_over_official']=annual.landscan/annual.yearbook_population
    annual['ls_yoy']=annual.landscan.pct_change(fill_method=None)
    annual['official_yoy']=annual.yearbook_population.pct_change()
    annual['population_status']=np.where(annual.index<2000,'yearbook_backcast_anchored_2000','LandScan_annual')
    idir=next(weather.glob('1985-*'))
    isr=pd.DataFrame({y:raster(idir/f'impervious_ratio_{y}.tif','ISR',y,'fraction',district=True)
                      for y in range(1985,2021,5)},index=names).T.reindex(range(1985,2024)).interpolate(limit_area='inside').ffill()
    assert np.isfinite(isr).all().all() and np.all((isr>=0)&(isr<=1))
    annual['isr']=isr.mean(axis=1)
    annual['isr_status']=np.where(annual.index>2020,'hold_2020',np.where(annual.index%5==0,'raster','linear_interpolation'))
    isr.index.name='year'
    isr.rename_axis(columns='district').stack().rename('isr').reset_index().assign(
        status=lambda x:np.where(x.year>2020,'hold_2020',np.where(x.year%5==0,'raster','linear_interpolation'))
    ).to_csv(DEST/'isr_district.csv',index=False)
    def normal(a):
        assert a.max()>a.min()
        return .5+.5*(a-a.min())/(a.max()-a.min())
    annual['E']=normal(annual.estimated_primary)
    annual['E_yearbook']=normal(annual.yearbook_population)
    annual['E_floor']=normal(annual.landscan).fillna(.5)
    # Keep historical 1985--2020 anchor range for ISR (longer than monthly SLA).
    annual['V']=normal(isr.mean(axis=1))
    for n in annual: base[n]=annual[n].reindex(DATES.year).to_numpy()
    annual.index.name='year'
    annual.to_csv(DEST/'population_isr_annual.csv')
    for j,field in enumerate(['sla_m','wind_mps','precip_mm','tmax_C']):
        x=base[field].to_numpy()
        if j==3: x=np.maximum(x-28.,0.)
        low,high=np.percentile(x,[1,99]); assert high>low
        base[field+'_scale_lo']=low
        base[field+'_scale_hi']=high
        base[field+'_norm']=np.clip((x-low)/(high-low),0,1)
    src=S4/'loss/event_loss_components.csv'
    events=csv(src)
    bind(src,'monthly_occurrence_and_scenarios','1945/2025','2019 CNY/event','outside_zero')
    events=events[events.SLA_policy.eq('outside_zero')]
    hist=events[events.scenario_id.eq('hist_replay')].copy()
    hist['date']=pd.to_datetime(dict(year=hist.year,month=hist.month,day=1))
    for c,d in hist.groupby('configuration'):
        sub=d.groupby('date').total_cny.sum()
        base['loss_'+c]=sub.reindex(DATES,fill_value=0)
    base['n_events']=hist[hist.configuration.eq('C')].groupby('date').event_key.nunique().reindex(DATES,fill_value=0)
    assert base.n_events.sum()==38 and (base.n_events>0).sum()==32
    assert [(base['loss_'+c]>0).sum() for c in 'ABC']==[25,14,5]
    base['model_occurrence_status']=np.select([base.n_events.eq(0),base.loss_C.eq(0)],
                                 ['no_catalog_event','catalog_event_zero_loss_C'],default='positive_C')
    src=S2/'engine/monthly_primary.csv'; m=csv(src);bind(src,'adjusted_history','1945/2025','2019 CNY','C')
    m['date']=pd.to_datetime(dict(year=m.year,month=m.month,day=1))
    sm=m.groupby('date')[['total_cny','total_cny_C05_adjusted']].sum().reindex(DATES,fill_value=0)
    np.testing.assert_allclose(base.loss_C,sm.total_cny,rtol=1e-12,atol=1e-5)
    base['loss_C05']=sm.total_cny_C05_adjusted
    return base,annual,events


def adjusted_catalog():
    attrs=S1/'T06/district_assets.csv'
    alpha=ROOT/'output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/alpha_temp_series.csv'
    bind(attrs,'C05_district','fixed','SVI','16 districts')
    bind(alpha,'C05_alpha','annual','multiplier','membership from S2 input lock')
    src=S4/'loss/event_district_use.parquet'
    bind(src,'C05_conditioned_future','1945/2025','2019 CNY','district × use')
    df=pd.read_parquet(src,columns=['event_key','year','scenario_id','district','total_cny'],
               filters=[('configuration','=','C'),('SLA_policy','=','outside_zero'),('scenario_id','in',list(IDS.values()))])
    svi=csv(attrs).set_index('district').svi
    coeff=1+.15*df.district.map(svi).astype(float)
    assert not coeff.isna().any()
    mult=csv(alpha).set_index('year').alpha_temp
    df['adjusted']=df.total_cny*coeff*df.year.map(mult).fillna(1.)
    return df.groupby(['event_key','scenario_id']).adjusted.sum().unstack()

