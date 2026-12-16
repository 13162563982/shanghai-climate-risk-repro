"""Run T01/T02 offline. Set S5_OUT to replay outputs in a fresh directory."""
import json

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from history import decomposition, external, history, variants
from inputs import (CODE, OUT, DEST, S4, DATES, IDS, READS, prepare_inputs, adjusted_catalog,
                    csv, bind, digest)
from projection import Catalog, simulate

def save_figures(h,contributions,pts):
    fp=OUT/'figures';fp.mkdir(exist_ok=True)
    fig,axs=plt.subplots(2,1,figsize=(9,6),layout='constrained',sharex=True)
    axs[0].plot(h.index,h.cri_index,color='#214f76',label='CRI (June 1993 = 100)')
    axs[0].set_ylabel('Index points');axs[0].legend(loc='upper left',frameon=False)
    sub=contributions.query("method=='june_all_pairs'")
    for n,col in zip('HEVD',['#41758b','#63904a','#d39542','#a54c60']):
        axs[1].plot(pd.to_datetime(sub.date),sub[n],label=n,color=col)
    axs[1].legend(ncol=4,loc='upper left',frameon=False);axs[1].axhline(0,lw=.5,color='grey')
    axs[1].set_ylabel('Contribution since June 1993\n(index points)')
    fig.savefig(fp/'cri_growth.png',dpi=180);plt.close(fig)
    sub=pts[pts.official_surge_diagnostic_eligible.eq(True)]
    fig,ax=plt.subplots(figsize=(6,4),layout='constrained')
    ax.scatter(sub.CRI_mean,sub.surge_observation_cny2019/1e8,color='#215d75')
    for year,row in sub.iterrows():
        if row.surge_observation_cny2019>2e8:
            ax.annotate(str(year),(row.CRI_mean,row.surge_observation_cny2019/1e8))
    ax.set(xlabel='Mean annual CRI (points)',ylabel='Official multisector surge losses\n(100 million 2019 CNY)')
    fig.savefig(fp/'cri_external_annual.png',dpi=180);plt.close(fig)


def main():
    for receipt in json.loads((CODE/'sources/readback.json').read_text(encoding='utf-8')):
        assert digest(CODE/'sources'/receipt['file']).lower()==receipt['sha256'].lower()
    availability=[]
    for year in range(2020,2024):
        name=f'GAIA_{year}_120_35.tif'
        found=[]
        for listing in sorted((CODE/'sources').glob(f'GAIA_{year}_list_*.json')):
            found.extend((r,listing.name) for r in json.loads(listing.read_bytes())['response'] if r['file']==name)
        assert len(found)==1,year
        record,file=found[0]
        availability.append(dict(year=year,tile=name,tile_bytes_listed=record['size'],tile_gid=record['gid'],
                       local_listing='sources/'+file,source='iEarth GAIA Version 2025',pixel_obtained=False,
                       limitation='provider download client requires account authentication; public file inventory retrieved',
                       fallback='2020 raster carry; truncated trend through 2020 and 2015–2020 slope tests'))
    pd.DataFrame(availability).to_csv(DEST/'isr_update_access.csv',index=False)
    base,annual,events=prepare_inputs()
    adjusted=adjusted_catalog()
    # Cross-check separate event/month × district C05 histories before propagating.
    raw=history(base,{})
    keep=raw.drop(columns=['E','V'])
    panel=base.join(keep)
    panel.index.name='date'
    panel.to_csv(DEST/'monthly_components.csv')
    cbase=panel['cri_index'].iloc[5]
    assert abs(cbase-100)<1e-9 and panel.cri_index.notna().sum()==367
    decomposition_table=decomposition(raw)
    pts=external(raw,history(base,{'kappa':0}))
    save_figures(raw,decomposition_table,pts)
    source=S4/'forcing/s5_parameter_registry.csv'
    bind(source,'S5_parameters','frozen S4','registry','scenario x parameter')
    registry=csv(source).set_index(['ssp','parameter','variant']).value
    def forc(sc,par,var):
        if sc=='baseline':return 0. if par=='cri_log_severity_shift' else 1.
        return registry.loc[('SSP2-4.5' if sc=='ssp245' else 'SSP5-8.5',par,var)]
    src=S4/'loss/eal_summary.csv'
    bind(src,'S4_EAL','2050','2019 CNY/year','synth outside_zero')
    totals=csv(src).query("catalog=='synth' and SLA_policy=='outside_zero'").set_index(['scenario_id','configuration'])
    options=variants()
    options.update({'drift_legacy':{'drift':'legacy_1.5_2.0'},'drift_constant':{'drift':'constant_1.0'},
                    'extra_rate':{'rate':'legacy_sensitive'},'extra_log_severity':{'severity':'legacy_sensitive'},
                    'no_forcing_on_physics':{'baseline_losses':True},'isr_extrapolate_2015_2020':{'extrapolate':True}})
    catalogs={}
    recs=[]; sensitiv=[];histories=[];monthly=[];checksum=[]
    (OUT/'validation').mkdir(exist_ok=True)
    for view in ['full','asof']:
        primary={}
        for key,opt in options.items():
            if view=='asof' and key!='primary':continue
            profile=opt.get('profile','C')
            catkey=view,profile
            if catkey not in catalogs: catalogs[catkey]=Catalog(events,view,profile,adjusted)
            cat=catalogs[catkey]
            work=base.copy()
            if opt.get('cut2020'):
                work=work.loc[:'2020-12-01'].copy()
                for n in ['sla_m','wind_mps','precip_mm','tmax_C']:
                    x=work[n].to_numpy()
                    if n=='tmax_C':x=np.maximum(x-28.,0.)
                    a,b=np.percentile(x,[1,99]);work[n+'_norm']=np.clip((x-a)/(b-a),0,1)
                p=work.estimated_primary
                work['E']=.5+.5*(p-p.min())/(p.max()-p.min())
            if opt.get('extrapolate'):
                est=annual.isr.copy()
                growth=(est.loc[2020]-est.loc[2015])/5
                for year in range(2021,2024):
                    est.loc[year]=np.clip(est.loc[2020]+growth*(year-2020),0,1)
                old_range=(annual.isr.loc[2020]-annual.isr.loc[1993])/(annual.V.loc[2020]-annual.V.loc[1993])
                anchor=annual.isr.loc[2020]-(annual.V.loc[2020]-.5)*old_range
                ext=.5+.5*(est-anchor)/(est.max()-anchor)
                work['V']=ext.loc[work.index.year].to_numpy()
            h=history(work,opt)
            if view=='full':
                f=h[['H','E','V','D','cri_index']].copy();f.insert(0,'variant',key)
                f.index.name='date'; histories.append(f.reset_index())
            for sc in IDS:
                drift=forc(sc,'cri_drift_factor',opt.get('drift','ar6_median'))
                rate=forc(sc,'cri_loss_poisson_factor',opt.get('rate','primary'))
                shift=forc(sc,'cri_log_severity_shift',opt.get('severity','primary'))
                physical='baseline' if opt.get('baseline_losses') else sc
                paths,par=simulate(h,opt,cat,physical,drift,rate,shift)
                label=dict(view=view,variant=key,scenario=sc,profile=profile,historical_origin=h.index[-1].strftime('%Y-%m'))
                if view=='full' and profile!='C05':
                    expected=totals.loc[(IDS[physical],profile),'total_cny']*rate*np.exp(shift)
                    np.testing.assert_allclose(expected,par['eal_2050_analytic'],rtol=1e-12)
                q1=np.percentile(paths[:500,-1],[10,50,90]); q2=np.percentile(paths[:,-1],[10,50,90])
                recs.append(dict(**label,**par))
                sensitiv.append(dict(**label,historical_end_points=h.cri_index.iloc[-1],historical_growth_pct=h.cri_index.iloc[-1]-100,
                                     p10_2050=q1[0],p50_2050=q1[1],p90_2050=q1[2],p10_1000=q2[0],p50_1000=q2[1],p90_1000=q2[2]))
                if key=='primary':
                    primary[sc]=paths
                    for n in [500,1000]:
                        q=np.percentile(paths[:n],[10,50,90],axis=0)
                        monthly.append(pd.DataFrame(dict(view=view,scenario=sc,paths=n,date=pd.date_range('2024-01-01','2050-12-01',freq='MS'),p10=q[0],p50=q[1],p90=q[2])))
                    checksum.append(dict(**label,n=cat.count,n_families=cat.source.parent_event_key.nunique(),frequency_each=cat.freq,
                                frequency_sum=cat.freq*cat.count,eal_calc=par['eal_2050_analytic'],eal_s4_full=totals.loc[(IDS[sc],profile),'total_cny'],
                                last_year=cat.source.year.max(),asof_mask=(cat.source.year<=2023).all()))
        np.savez_compressed(DEST/('paths.npz' if view=='full' else 'paths_asof.npz'),**primary)
    pd.DataFrame(checksum).to_csv(DEST/'catalog_closure.csv',index=False)
    pd.concat(histories,ignore_index=True).to_csv(DEST/'monthly_sensitivity.csv',index=False)
    pd.concat(monthly,ignore_index=True).to_csv(DEST/'projection_monthly.csv',index=False)
    pd.DataFrame(recs).to_csv(DEST/'projection_parameters.csv',index=False)
    out=pd.DataFrame(sensitiv)
    anchors=out[out.variant=='primary'].set_index(['view','scenario'])
    out['delta_p50_vs_primary']=out.p50_2050-[anchors.loc[(r.view,r.scenario),'p50_2050'] for r in out.itertuples()]
    out.to_csv(OUT/'validation/forcing_attribution.csv',index=False)
    pd.DataFrame(READS).to_csv(DEST/'input_coverage.csv',index=False)
    print('CRI:',len(base),'months;',len(out),'projection contrasts; 1000 paths;',raw.cri_index.iloc[-1])

if __name__=='__main__':
    main()

