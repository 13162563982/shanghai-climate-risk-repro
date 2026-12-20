"""Build a compact numerical supplement from district-event reconstruction amounts."""
from pathlib import Path
import hashlib,json,csv,io,gzip,subprocess,sys
import pandas as pd
import numpy as np
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
RUN=ROOT/"model_upgrade/run"
OUT=HERE/"public"
sys.path.insert(0,str(ROOT/"programs"))
from physical import DISTRICT_NAMES,PROFILES
def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def save_gz(frame,name):
    with (OUT/name).open('wb') as stream, gzip.GzipFile(fileobj=stream, mode="wb",mtime=0) as gz, io.TextIOWrapper(gz,encoding="utf8",newline="") as tx:
        frame.to_csv(tx,index=False,lineterminator='\n',float_format="%.17g")
def main():
    OUT.mkdir(exist_ok=True)
    manifest=[]
    for receipt in ("kappa_receipt.json","river_curve_receipt.json"):
        info=json.loads((HERE/receipt).read_text(encoding='utf8'))
        for key,h in info["outputs"].items():
            if digest(HERE/key)!=h:raise ValueError(key)
        manifest.append(HERE/receipt)
    order=json.loads((HERE/'kappa_receipt.json').read_text(encoding='utf8'))["district_vector_order"]
    assert len(order)==16
    groups=[]
    for c in ('native','hourly','n10_s54'):
        raw=RUN/'loss'/f'district_{c}.parquet'
        manifest.append(raw)
        d=pd.read_parquet(raw)
        d=d.loc[d.method.isin(['primary','stage_higher_1m']) & d.parent_year.between(1945,2023)]
        if c!='n10_s54': d=d.loc[d.scenario_id.isin(['hist_replay','present_2023_baseline'])]
        d=d.loc[(d.method=='primary') | ((d.method=='stage_higher_1m') & d.scenario_id.isin(['hist_replay','present_2023_baseline']))].copy()
        d["track"]=c
        d["stage_offset_m"]=d.method.map({'primary':0,'stage_higher_1m':1})
        d["scenario"]=d.scenario_id.map({'hist_replay':'reference','present_2023_baseline':'reference','ssp245_ar6_primary':'ssp245','ssp585_ar6_primary':'ssp585'})
        d["profile"]=d.profile.map(PROFILES)
        d["district"]=d.district.map(DISTRICT_NAMES)
        d["surge"]=d.base_surge+d.interaction
        cols=['track','scenario','stage_offset_m','profile','event_key','parent_event_key','parent_year','district','exposure','wind','surge']
        assert not d[cols].isna().any().any()
        groups.append(d[cols])
    db=pd.concat(groups,ignore_index=True)
    save_gz(db,'event_district.csv.gz')
    k=pd.read_parquet(HERE/'kappa_events.parquet')
    k=k.loc[k.parent_year.between(1945,2023)].copy()
    k['config']=k.config.replace({'baseline':'legacy_vector'})
    k[['config','kappa_low','kappa_mid','kappa_high','kappa_nonres']].drop_duplicates().to_csv(OUT/'kappa_designs.csv',index=False)
    sparse=[]
    for r in k.loc[k.interaction_delta_city!=0].itertuples():
        delta=json.loads(r.interaction_delta_by_district)
        np.testing.assert_allclose(sum(delta),r.interaction_delta_city,atol=1e-6)
        for district,v in zip(order,delta):
            if v!=0:sparse.append((r.catalogue,r.event_key,r.profile,r.config,district,v))
    save_gz(pd.DataFrame(sparse,columns=['track','event_key','profile','config','district','extra_cny']), 'kappa_extra.csv.gz')
    r=pd.read_parquet(HERE/'river_curve_district_events.parquet')
    r=r.loc[r.parent_year.between(1945,2023)&r.delta_old_minus_new.ne(0)]
    save_gz(r[['catalogue','event_key','offset_m','district','delta_old_minus_new']], 'river_extra.csv.gz')
    rc=pd.read_parquet(HERE/'river_curve_events.parquet')
    save_gz(rc.loc[rc.parent_year.between(1945,2023),['catalogue','event_key','offset_m','stage_m']], 'river_stage.csv.gz')
    files=sorted([*OUT.glob('*.gz'),OUT/'kappa_designs.csv'])
    (OUT/'checksums.json').write_text(json.dumps({f.name:digest(f) for f in files},indent=2)+'\n',encoding='utf8')
    subprocess.run([sys.executable,"-B",str(OUT/"verify_numeric.py")],check=True,cwd=OUT)
    verify=OUT/'recomputed'
    fresh=pd.read_csv(verify/'kappa_defence.csv')
    orig=pd.read_csv(HERE/'kappa_city.csv')
    orig['config']=orig.config.replace({'baseline':'legacy_vector'})
    for p in 'ABC':
        m=fresh.merge(orig.loc[orig.profile==p],on=['catalogue','start_year','config'],validate='one_to_one')
        assert len(m)==234
        for var in ('total','surge','wind'):
            np.testing.assert_allclose(m[p+'_'+var],m[var+'_eal_cny_per_year'],atol=.02,rtol=1e-10)
    a=pd.read_csv(verify/'kappa_ranks.csv')
    b=pd.read_csv(HERE/'kappa_district_ranks.csv')
    b['config']=b.config.replace({'baseline':'legacy_vector'})
    m=a.merge(b,on=['catalogue','start_year','profile','district','config'],validate='one_to_one',suffixes=('_a','_b'))
    assert len(a)==len(b)==len(m)==11232
    for col in ('absolute_rank','relative_rank','total_eal_cny_per_year'):
        np.testing.assert_allclose(m[col+'_a'],m[col+'_b'],atol=.01,rtol=1e-10)
    for fname in ('river_curve_city','river_curve_district_ranks'):
        a=pd.read_csv(verify/(fname+'.csv'))
        b=pd.read_csv(HERE/(fname+'.csv'))
        keys=['catalogue','offset_m','start_year'] + (['district'] if 'district' in fname else [])
        m=a.merge(b,on=keys,validate='one_to_one',suffixes=('_new','_old'))
        assert len(a)==len(b)==len(m)
        for key in (set(a)&set(b))-set(keys)-{'profile'}:
            np.testing.assert_allclose(m[key+'_new'],m[key+'_old'],atol=1e-6,rtol=1.e-10,err_msg=key)
    q=pd.read_csv(verify/'ar6_scenarios.csv')
    ref=pd.read_csv(RUN/'tables/city.csv').query("method=='primary' and catalogue=='expanded' and seed==54 and perturbed_members==10").copy()
    ref['scenario']=ref.scenario.map({'present_2023_baseline':'reference','ssp245_ar6_primary':'ssp245','ssp585_ar6_primary':'ssp585'})
    for p in 'ABC':
        m=q.merge(ref.loc[ref.profile==p],on=['scenario','start_year'],validate='one_to_one')
        assert len(m)==9
        for var in ('total','surge','wind'):
            np.testing.assert_allclose(m[p+'_'+var],m[var],atol=.02,rtol=1e-10)
    print(q.loc[q.start_year==1945].to_string(index=False))
    manifest+=[Path(__file__),OUT/'verify_numeric.py',RUN/'tables/city.csv',HERE/'kappa_events.parquet',HERE/'river_curve_district_events.parquet',HERE/'river_curve_events.parquet']
    record=dict(files={p.relative_to(ROOT).as_posix():digest(p) for p in manifest}, outputs={p.relative_to(OUT).as_posix():digest(p) for p in OUT.rglob('*') if p.is_file()},verification='All nine AR6 rows, 702 kappa scenario profiles, 18 river contrasts and 288 district river contrasts checked against the author outputs.')
    (HERE/'public_receipt.json').write_text(json.dumps(record,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':main()
