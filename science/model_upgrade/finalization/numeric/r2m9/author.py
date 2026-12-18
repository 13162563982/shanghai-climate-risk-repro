"""Compare the same site-resolved meteorological stages with and without offshore tides."""
import argparse, csv, gzip, hashlib, io, json, os, sys, time, zlib
from pathlib import Path
from types import SimpleNamespace
J=Path(__file__).absolute().parent
R=J.parents[3]
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs')]
import sitecustomize
import numpy as np
import pandas as pd
from upgrade_losses import Replay, cache_input, _sites, _stage_arrays, CONSTITUENTS, ZERO_KAPPA, PROFILES
from physical import DISTRICT_NAMES

CATS=('native','hourly','n10_s54')
VIEWS=('primary','site_no_tide','site_plus_tide')
MEAS=('wind','base_surge','interaction','total')

def peaks(tracks,sites,archive):
    arr=_sites(sites)
    t=pd.read_csv(archive).set_index(['site','constituent'])
    nms=['Luchaogang_coast']*3+['Pudong_offshore']+['Yangtze_estuary_offshore']*5
    assert len(nms)==len(sites)==9
    amp=np.asarray([[t.at[(s,c),'amplitude_m'] for c in CONSTITUENTS] for s in nms])
    p=np.asarray([[t.at[(s,c),'phase_native'] for c in CONSTITUENTS] for s in nms])
    speed=np.asarray(list(CONSTITUENTS.values()))
    no, yes, phases = [], [], {}
    for track in tracks.data:
        event=str(track.sid); parent=event.split('_gen')[0]
        rng=np.random.default_rng(zlib.crc32(parent.encode('ascii'),20261216))
        ts=pd.DatetimeIndex(track.time.values)
        mid=ts[len(ts)//2]
        sampled=pd.Timestamp(2010,mid.month,int(rng.integers(1,29)),int(rng.integers(0,24)))
        phases[event]=str(sampled)
        h=(ts-mid).total_seconds().to_numpy()/3600+(sampled-pd.Timestamp(2000,1,1)).total_seconds()/3600
        astro=np.sum(amp[None,:,:]*np.cos(np.deg2rad(h[:,None,None]*speed[None,None,:]-p[None,:,:])),axis=-1)
        met=_stage_arrays(track,arr,1.,55.,550000.)['scalar_stage_m']
        good=np.isfinite(met)
        no.append(np.max(np.where(good,met,-np.inf),axis=0))
        yes.append(np.max(np.where(good,met+astro,-np.inf),axis=0))
    no,yes=np.asarray(no),np.asarray(yes)
    assert np.isfinite(no).all() and np.isfinite(yes).all()
    return no,yes,phases

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work',type=Path,default=R/'model_upgrade/run')
    parser.add_argument('--upstream',type=Path,default=R/'work/closure-cold-author/upstream')
    parser.add_argument('--output',type=Path,default=J/'tide')
    args=parser.parse_args()
    assert os.environ.get('R05_NETWORK')=='disabled'
    t0=time.monotonic()
    w,u,out=args.work,args.upstream,args.output
    src=R/'results/observations/hamtide_coastal_constituents.csv'
    r=Replay(SimpleNamespace(work=w,upstream=u))
    dnames=[str(n) for n in r.dataset.districts]
    assert len(dnames)==len(set(dnames))==16
    en=[DISTRICT_NAMES[x] for x in dnames]
    args.output.mkdir(exist_ok=True,parents=True)
    rows=[]; erows=[]; maxerr={'district_components_cny':0.,'city_components_cny':0.,'stage_m':0.,'depth_m':0.}
    phase_all={}; weights={}
    author_inputs=[Path(__file__),R/'programs/upgrade_losses.py',R/'programs/upgrade_water_forcing.py',R/'programs/upgrade_vulnerability.py',src,
        w/'flood/asset_routes.npz',w/'flood/sites.csv',u/'results/cold/assets/assets.parquet',u/'results/cold/water/sla_monthly.csv']
    base_no=base_yes=0
    for cat in CATS:
        tr,winds,index=cache_input(w/'winds',cat)
        events=[str(t.sid) for t in tr.data]
        no,yes,phases=peaks(tr,r.sites,src)
        phase_all[cat]=phases
        ec=w/'loss'/f'event_{cat}.parquet'; dc=w/'loss'/f'district_{cat}.parquet'
        author_inputs.extend([ec,dc]+[w/'winds'/cat/p for p in ('tracks.pkl','wind.hdf5','asset_wind_index.npy','wind.json')])
        scenario='hist_replay' if cat=='native' else 'present_2023_baseline'
        def block(path,d):
            q=pd.read_parquet(path)
            ix=['event_key','profile','method']+(['district'] if d else [])
            q=q[(q.scenario_id==scenario)&q.method.isin(('primary','paired_offshore_tide'))].set_index(ix).sort_index()
            assert not q.index.has_duplicates
            return q
        city=block(ec,False); dist=block(dc,True)
        common=city.xs((PROFILES['A'],'paired_offshore_tide'),level=('profile','method')).reindex(events)
        assert common.parent_event_key.notna().all()
        sla=np.asarray([r.sla.get((row.year,row.month),0.) for row in common.itertuples()])
        no+=sla[:,None];yes+=sla[:,None]
        for p,pn in PROFILES.items():
            cp=city.xs(pn,level='profile')
            dp=dist.xs(pn,level='profile')
            k=pd.MultiIndex.from_product([events,dnames],names=['event_key','district'])
            dp0=dp.xs('primary',level='method').reindex(k)[list(MEAS)].to_numpy().reshape(len(events),16,4)
            dp1=dp.xs('paired_offshore_tide',level='method').reindex(k)[list(MEAS)].to_numpy().reshape(len(events),16,4)
            c0=cp.xs('primary',level='method').reindex(events)
            c1=cp.xs('paired_offshore_tide',level='method').reindex(events)
            assert c0.TWL_m.notna().all() and c1.TWL_m.notna().all()
            def fmt(v):return format(float(v),'.17g')
            for i,event in enumerate(events):
                ref,tide=c0.iloc[i],c1.iloc[i]
                year=int(ref.parent_year); fam=str(ref.parent_event_key); member=int(ref.member_id)
                assert fam==tide.parent_event_key and ref.frequency==tide.frequency
                weights[(cat,event)]=float(ref.frequency)
                for m,stage in [('site_no_tide',no[i]),('site_plus_tide',yes[i])]:
                    wind=winds[i,index]
                    dep=r.depths(stage,float(stage.max()),'connected',p)
                    val=r.assets.evaluate(wind,dep,family='tu',threshold=25.7,delta_isr=None,kappa=ZERO_KAPPA)[:,:,1:].sum(axis=1)
                    wet=int(np.count_nonzero(dep[r.use<4]))
                    assert np.isfinite(val).all()
                    np.testing.assert_allclose(val[:,0],dp0[i,:,0],rtol=1e-12,atol=.001)
                    if m=='site_plus_tide':
                        errs=(np.max(np.abs(val-dp1[i])),np.max(np.abs(val.sum(axis=0)-tide[list(MEAS)].to_numpy(dtype=float))),abs(stage.max()-tide.TWL_m),abs(dep.max()-tide.max_depth_m))
                        np.testing.assert_allclose(val,dp1[i],rtol=1e-11,atol=.001)
                        np.testing.assert_allclose(val.sum(axis=0),tide[list(MEAS)].to_numpy(dtype=float),rtol=1e-11,atol=.001)
                        assert wet==int(tide.wet_buildings) and errs[2]<1e-11 and errs[3]<1e-11
                        for q,x in zip(maxerr,errs):maxerr[q]=max(maxerr[q],float(x))
                        base_yes+=16
                    else:base_no+=16
                    erows.append([cat,event,year,fam,member,p,m,wet,fmt(stage.max())])
                    for d,v in zip(en,val):
                        rows.append([cat,event,p,m,d,*map(fmt,v)])
                erows.append([cat,event,year,fam,member,p,'primary',int(ref.wet_buildings),fmt(ref.TWL_m)])
                for d,v in zip(en,dp0[i]):rows.append([cat,event,p,'primary',d,*map(fmt,v)])
            print(cat,p,len(events),'complete',flush=True)
    # A parent midpoint at a month boundary can change the calendar reference used
    # by the original offshore experiment. Both arms retain the actual frozen path.
    parent_dates={e:x for e,x in phase_all['hourly'].items()}
    counts={cat:sum(t!=parent_dates[e.split('_gen')[0]] for e,t in v.items())
          for cat,v in phase_all.items()}
    def gzwrite(name,cols,records):
        with (out/name).open('wb') as f:
            with gzip.GzipFile(fileobj=f,filename='',mode='wb',mtime=0,compresslevel=8) as q:
                with io.TextIOWrapper(q,encoding='utf8',newline='') as s:
                    wr=csv.writer(s,lineterminator='\n');wr.writerow(cols.split());wr.writerows(records)
    gzwrite('district_event.csv.gz','catalogue event profile forcing district wind_cny base_surge_cny interaction_cny total_cny',rows)
    gzwrite('events.csv.gz','catalogue event parent_year family member profile forcing wet_buildings peak_site_stage_m',erows)
    receipt=dict(status='passed',network='disabled',elapsed_seconds=round(time.monotonic()-t0,2),
        city_event_profile_forcing_rows=len(erows),district_rows=len(rows),district_replayed_with_tide=base_yes,
        district_calculated_without_tide=base_no,max_frozen_tide_replay_error=maxerr,
        member_calendar_reference_differs_from_hourly_parent=counts,
        results={n:sha(out/n) for n in ('district_event.csv.gz','events.csv.gz')},
        inputs_sha256={p.relative_to(R).as_posix():sha(p) for p in author_inputs})
    (out.parent/'author_receipt.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
    print(json.dumps(receipt,ensure_ascii=False),flush=True)
if __name__=='__main__':main()


