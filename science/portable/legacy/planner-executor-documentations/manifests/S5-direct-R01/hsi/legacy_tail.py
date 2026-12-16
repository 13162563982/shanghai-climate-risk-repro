"""Replay F01a from its 10,807 archived wind fields; aggregate identical curve/grid exposures."""
import sys, pickle
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'audit'))
from common import ROOT, OUT
from datetime import date
import numpy as np
import pandas as pd
from scipy.sparse import csr_matrix
import geopandas as gpd
from climada.hazard import Hazard
from climada.entity import Exposures
def main():
    out=OUT/'hsi';out.mkdir(exist_ok=True,parents=True)
    base=ROOT/'Climate/output/intermediate'
    haz=Hazard.from_hdf5(str(ROOT/'Finance/output/intermediate/haz_TC_cvar_N100.hdf5'))
    b=pd.read_parquet(base/'building_skeleton.parquet',columns=['value','centroid_lon','centroid_lat','impf_TC'])
    x=Exposures(gpd.GeoDataFrame({'value':b.value,'impf_TC':b.impf_TC.astype(int)},geometry=gpd.points_from_xy(b.centroid_lon,b.centroid_lat),crs='EPSG:4326'))
    x.assign_centroids(haz)
    cent=x.gdf['centr_TC'].to_numpy(); assert cent.min()>=0
    with (base/'impf_set_TC.pkl').open('rb') as f: curves={c.id:c for c in pickle.load(f).get_func(haz_type='TC')}
    loss=np.zeros(haz.size)
    for cid,rows in b.groupby('impf_TC'):
        weights=np.bincount(cent[rows.index],weights=rows.value,minlength=haz.intensity.shape[1])
        support=np.flatnonzero(weights); intensity=haz.intensity[:,support].tocsr()
        for start in range(0,haz.size,128):
            sl=slice(start,min(haz.size,start+128)); winds=intensity[sl].copy()
            winds.data=curves[cid].calc_mdr(winds.data)
            loss[sl]+=winds@weights[support]
    ratio=loss/b.value.sum()
    d=pd.to_datetime([date.fromordinal(int(n)) for n in haz.date])
    pd.DataFrame(dict(event=haz.event_name,date=d,wind_cny=loss,loss_ratio=ratio)).to_csv(out/'legacy_10807_events.csv',index=False)
    assert len(loss)==10807
    prices=pd.read_csv(ROOT/'Finance/output/results/shanghai_finance_risk_index.csv',parse_dates=['date'])
    annual=prices.groupby(prices.date.dt.year).price.mean()
    old=pd.read_csv(ROOT/'Finance/output/results/shanghai_climate_cvar_monthly.csv',parse_dates=['date'])
    months=pd.date_range('1993-01','2023-12',freq='MS')
    panel=pd.DataFrame(index=months)
    # Match old rounded-up tail member count, then vary price scaling and both centered windows one at a time.
    for win in ['centered','trailing']:
        for use_price in [True,False]:
            col=win+('_priced' if use_price else '_unpriced')
            es=[]
            for m in months:
                if win=='centered': mask=abs(d.year-m.year)<=2
                else: mask=(d.to_period('M')<=m.to_period('M'))&(d.to_period('M')>m.to_period('M')-60)
                v=np.sort(ratio[mask]); n=int(np.ceil(.05*len(v)))
                scale=annual.get(m.year,annual.iloc[-1])/annual.iloc[-1] if use_price else 1.
                es.append(v[-n:].mean()*scale if n else 0.)
            raw=pd.Series(es,index=months)
            panel[col+'_raw']=raw
            panel[col]=raw.rolling(12,min_periods=6,center=(win=='centered')).mean().bfill().ffill()
    panel['archived']=old.cvar_12m.to_numpy();panel['delta']=panel.centered_priced-panel.archived
    np.testing.assert_allclose(panel.centered_priced,panel.archived,rtol=2e-7,atol=5e-12)
    panel.to_csv(out/'legacy_cvar_switches.csv',index_label='date')
    print('old 10807 fields maximum CVaR difference',panel.delta.abs().max())
if __name__=='__main__':main()
