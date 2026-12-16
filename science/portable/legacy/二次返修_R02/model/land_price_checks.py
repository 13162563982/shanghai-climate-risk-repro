"""Propagate two independent observational proxies using the frozen model equations."""
from pathlib import Path
import numpy as np
import pandas as pd
import index_sweep as ix
from physical_sweep import sha, save, utc


def main():
    started=utc()
    sources=ix.HERE.parent/"independent"
    land=sources/"land_cover/built_area_comparison.csv"
    housing=sources/"housing/housing_fullseries.csv"
    annual=pd.read_csv(ix.COLD/"cri/population_isr_annual.csv",index_col="year")
    measured=pd.read_csv(land,index_col="year").built_share_of_valid_domain
    asset=ix.PHYSICAL/"central"; out=ix.HERE/"results/proxy_tests";out.mkdir(exist_ok=True)
    original=ix.BASE.copy()
    bridge=[]
    for year in range(2021,2024):
        target=annual.at[2020,"isr"]*measured.loc[year]/measured.loc[2020]
        bridge.append(dict(year=year,GAIA_2020_original=annual.at[2020,"isr"],
            Esri_2020_share=measured.loc[2020],Esri_year_share=measured.loc[year],estimated_ISR=target))
        annual.loc[year,"isr"]=target
    # Use precisely the S5 extrapolation operator for the revised annual time series.
    oldrange=(annual.at[2020,"isr"]-annual.at[1993,"isr"])/(annual.at[2020,"V"]-annual.at[1993,"V"])
    anchor=annual.at[2020,"isr"]-(annual.at[2020,"V"]-.5)*oldrange
    v=.5+.5*(annual.isr-anchor)/(annual.isr.max()-anchor)
    ix.BASE["V"]=v.reindex(ix.BASE.index.year).to_numpy()
    sig=sha(Path(__file__))+sha(land)+sha(ix.HERE/"index_sweep.py")
    ix.analysis("land_cover_trend",{},"central",asset,out,sig)
    pd.DataFrame(bridge).to_csv(out/"land_series.csv",index=False)
    ix.BASE=original
    index=pd.read_csv(housing,parse_dates=["month"]).set_index("month")
    assert len(index)==174 and index.matched_mom.notna().all() and index.matched_mom.gt(0).all()
    primary=(100*np.exp(np.r_[0.,np.cumsum(np.log(index.matched_mom.to_numpy()[1:]/100))]))
    prices=pd.Series(primary,index=index.index,name="price")
    ix.read_prices=lambda:prices
    ix.price_drivers.cache_clear()
    ix.analysis("NBS_linked_price",{},"central",asset,out,sha(Path(__file__))+sha(housing)+sha(ix.HERE/"index_sweep.py"))
    pd.concat([pd.read_csv(p) for p in sorted(out.glob("*/endpoints.csv"))]).to_csv(out/"comparison.csv",index=False)
    save(out/"provenance.json",dict(start=started,end=utc(),price_source_sha256=sha(housing),land_source_sha256=sha(land),
        price="NBS Shanghai existing-dwelling month-on-month series, linked from January 2011=100. Priority given to verified official pages; remaining records use labeled secondary mirror. S5 diffusion model conditioned on the same price-model selection, refitted to the alternative price index. No level conversion to CNY/m2.",
        land="Alternative extends 2020 GAIA city ISR by the ratio of Esri built share in each year to the Esri 2020 share; S5 extrapolation branch normalisation. Built land is a proxy, not a calibrated impervious fraction."))


if __name__=="__main__":main()
