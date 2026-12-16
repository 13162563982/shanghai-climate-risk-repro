"""Four-use exposure checks on fixed R05 wind and connected-inundation fields."""
import argparse,hashlib,json,sys,time,csv,gzip,io
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "portable/legacy/终审_R03/release/environment"))
import sitecustomize
sys.path.insert(0,str(ROOT/'programs'))
from physical import DISTRICT_NAMES,PROFILES
from upgrade_losses import Replay,cache_input
from upgrade_vulnerability import _evaluate,WIND_HALF,ZERO_KAPPA
HERE=Path(__file__).resolve().parent
RUN=ROOT/'model_upgrade/run'
UPSTREAM=ROOT/'work/closure-cold-author/upstream'
OUT=HERE/'public_exposure'
def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    start=time.time()
    OUT.mkdir(exist_ok=True)
    model=Replay(argparse.Namespace(work=RUN,upstream=UPSTREAM))
    a=model.dataset
    b=model.assets
    order=list(a.districts)
    assert set(order)==set(DISTRICT_NAMES)
    assert (a.use<4).sum()==555111
    excess=np.maximum(0.,np.arange(181)-25.7)
    cube=(excess[None,:]/(WIND_HALF[:,None]-25.7))**3
    table=cube/(1+cube)
    complete=(a.use==0)&(b.floors<=30)&np.isfinite(a.height)
    age_missing=complete & a.b.old_community.isna().to_numpy()
    assert age_missing.sum()==45296
    print('Age-sensitive residences',complete.sum(),'missing',age_missing.sum(),flush=True)
    designs={'primary':{},'oldest_missing':dict(age='legacy'),'district_height_mix':dict(age='mix'),
             'res_listing2019':dict(price='market2019'),'retail9800':dict(price='business9800'),
             'nonres9800':dict(price='oldD9800'),'retail_low':dict(business='low'),
             'retail_high':dict(business='high'),'uncapped':dict(cap=False)}
    cases={}; aux=[]; coverage=[]
    for name,cfg in designs.items():
        case=dict(model.case,**cfg)
        ft,fl=a.area(case)
        new,old,_,p,_=a.vulnerability(case,fl)
        assert np.array_equal(new,b.new_class) and np.array_equal(old,b.old_class)
        val=a.valuations(case,ft,fl)
        val[a.use>=4]=0.
        cost=val/fl
        values=np.bincount(a.dist,weights=val,minlength=16)
        cases[name]=(val,cost,p,values)
        for j,district in enumerate(order):
            dom=(a.dist==j)&(a.use<4)
            aux.append(dict(design=name,district=DISTRICT_NAMES[district],exposure=values[j],
                            residential_exposure=val[dom&(a.use==0)].sum()))
    for j,district in enumerate(order):
        dom=(a.dist==j)&(a.use<4)
        val=cases['primary'][0]
        mask=dom&complete
        missing=mask&age_missing
        coverage.append(dict(district=DISTRICT_NAMES[district],portfolio_n=int(dom.sum()),
            eligible_res_n=int(mask.sum()),missing_community_age=int(missing.sum()),
            missing_community_share=missing.sum()/mask.sum(),missing_value_share=val[missing].sum()/val[mask].sum(),
            missing_cmab_proxy=int(a.b.old_cmab.isna().to_numpy()[mask].sum()),capped_n=int((dom&(a.foot>a.cap)).sum())))
    assert np.allclose(cases['oldest_missing'][2][~age_missing],cases['district_height_mix'][2][~age_missing])
    assert np.all(cases['oldest_missing'][2][age_missing]==1)
    assert np.all((cases['district_height_mix'][2][age_missing]>0)&(cases['district_height_mix'][2][age_missing]<1))
    print('Check districts',len(coverage),flush=True)
    pd.DataFrame(coverage).to_csv(OUT/'coverage.csv',index=False)
    pd.DataFrame(aux).to_csv(OUT/'district_exposure.csv',index=False)
    inputs=[Path(__file__),ROOT/'programs/upgrade_losses.py',ROOT/'programs/upgrade_vulnerability.py',
            ROOT/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/engine/model.py',
            UPSTREAM/'results/cold/assets/assets.parquet',RUN/'flood/asset_routes.npz',RUN/'flood/sites.csv']
    output=[]; eventcount=0
    by_window=[]
    for cat,sc in [('native','hist_replay'),('hourly','present_2023_baseline'),('n10_s54','present_2023_baseline')]:
        tracks,winds,idx=cache_input(RUN/'winds',cat)
        event_ids=[str(x.sid) for x in tracks.data]
        mask=np.array([int(i[:4])<=2023 for i in event_ids])
        ids=np.array(event_ids)[mask]
        ev=pd.read_parquet(RUN/'loss'/f'event_{cat}.parquet').query('method=="primary" and scenario_id==@sc')
        di=pd.read_parquet(RUN/'loss'/f'district_{cat}.parquet').query('method=="primary" and scenario_id==@sc')
        for stem in ('event','district'): inputs.append(RUN/'loss'/f'{stem}_{cat}.parquet')
        for f in ('wind.hdf5','tracks.pkl','asset_wind_index.npy'):inputs.append(RUN/'winds'/cat/f)
        years=np.array([int(i[:4]) for i in ids])
        for profile,key in PROFILES.items():
            e=ev.loc[ev.profile==profile].set_index('event_key').loc[ids]
            d=di.loc[di.profile==profile]
            expected=np.stack([d.pivot(index='event_key',columns='district',values=k).loc[ids,order].to_numpy()
                               for k in ('wind','base_surge','interaction')],axis=2)
            amounts=np.zeros((len(ids),len(cases),16,3))
            for i,row in enumerate(np.flatnonzero(mask)):
                stage=e.TWL_m.iloc[i]
                wind=winds[row,idx]
                depth=model.depths(np.full(len(model.sites),stage),stage,'connected',key)
                ix=np.flatnonzero(((wind>25.7)|(depth>=.1))&(b.use<4))
                if ix.size:
                    w,h,dist,use,floors,new,old,ss,theta,zero=(x[ix] for x in (wind,depth,b.district,b.use,b.floors,b.new_class,b.old_class,b.ss_class,b.theta,b.zero_delta))
                    for n,(name,(value,cost,p,exp)) in enumerate(cases.items()):
                        m=_evaluate(w,h,dist,use,value[ix],cost[ix],floors,new,old,p[ix],ss,theta,zero,
                                        ZERO_KAPPA,True,0,1.,25.7,table,False,.10)
                        amounts[i,n]=m[:,:,1:4].sum(axis=1)
                if i%250==0:print(cat,key,i,len(ids),round(time.time()-start,2),flush=True)
            np.testing.assert_allclose(amounts[:,0],expected,atol=.002,rtol=1e-10)
            eventcount+=len(ids)
            for yr in (1945,1980,1995):
                den=(2024-yr)*(11 if cat=='n10_s54' else 1)
                totals=amounts[years>=yr].sum(axis=0)/den
                for j,(name,(_,_,_,exp)) in enumerate(cases.items()):
                    s=totals[j].sum(axis=0)
                    by_window.append(dict(catalogue=cat,profile=key,start_year=yr,design=name,
                        exposure=exp.sum(),wind=s[0],surge=s[1]+s[2],total=s.sum(),wind_share=s[0]/s.sum()))
            # A complete annual panel includes years without parent storms.
            for year in range(1945,2024):
                a_year=amounts[years==year].sum(axis=0)
                for j,name in enumerate(cases):
                    for dd,district in enumerate(order):
                        z=a_year[j,dd]
                        output.append((cat,key,name,year,DISTRICT_NAMES[district],int((years==year).sum()),z[0],z[1]+z[2]))
    df=pd.DataFrame(output,columns=['catalogue','profile','design','parent_year','district','members','wind_sum','surge_sum'])
    with (OUT/'district_year.csv.gz').open('wb') as f,gzip.GzipFile(fileobj=f,mode='wb',mtime=0) as gz,io.TextIOWrapper(gz,encoding='utf8',newline='') as text:
        df.to_csv(text,index=False,lineterminator='\n',float_format='%.17g')
    results=pd.DataFrame(by_window)
    results.to_csv(HERE/'exposure_city.csv',index=False,float_format='%.15g')
    print(results.query('catalogue=="n10_s54" and start_year==1945 and profile=="A"').to_string(index=False))
    sha_map={name:sha(OUT/name) for name in ['coverage.csv','district_exposure.csv','district_year.csv.gz']}
    (OUT/'checksums.json').write_text(json.dumps(sha_map,indent=2)+'\n',encoding='utf8')
    receipt=dict(input_hashes={p.relative_to(ROOT).as_posix():sha(p) for p in inputs},public_hashes=sha_map,
                 designs=designs,baseline_event_profiles_verified=eventcount,district_year_rows=len(df),elapsed_seconds=time.time()-start)
    (HERE/'exposure_receipt.json').write_text(json.dumps(receipt,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
if __name__=='__main__':main()
