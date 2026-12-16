"""Audit annual differences and fold errors with Python 3.11+ standard library."""
from pathlib import Path
from collections import defaultdict
import csv, json, math, statistics as st, gzip, contextlib, io, runpy, sys

def save(path,rows):
    with path.open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
def read(p):
    with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def run(root,manifest,out):
    for folder,src in [('rates','verify_rate.py'),('cri','verify_cri.py'),('coupling','verify_numeric.py'),('exposure','verify_exposure.py')]:
        with contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(root/folder/src),run_name="__main__")
        for p in (root/folder/'recomputed').glob("*.csv"):
            (out/(folder+'_'+p.name)).write_bytes(p.read_bytes())
    cat=next(c for c in manifest['catalogues'] if c['name']=='native')
    amt=defaultdict(float)
    for e in read(root/cat['event_path']):
        c=cat['configurations'][int(e['configuration'])]
        if c[4]=='primary' and c[3]=='hist_replay':
            amt[int(e['year']),c[5]]+=float(e['base_surge'])+float(e['interaction'])
    ann=[]
    for b in read(root/'data/bulletin.csv'):
        y=int(b['year'])
        v={k:amt[y,s]/1e6 for k,s in zip('ABC',['nodef','coastal_crest_only','full_defence'])}
        ann.append(dict(year=y,reported_million_2019_cny=float(b['amount'])/1e6 if b['amount'] else None,scope=b['scope'],**v))
    assert [a['year'] for a in ann]==list(range(1995,2024))
    save(out/'figure3e.csv',ann)
    errors=[]
    for start,end in [(1995,2023),(1995,2014),(2015,2023)]:
        r=[x for x in ann if start<=x['year']<=end and x['reported_million_2019_cny'] is not None]
        obs=[a['reported_million_2019_cny'] for a in r]
        for k in 'ABC':
            e=[a[k]-b for a,b in zip(r,obs)]
            ss=sum(t*t for t in e)
            errors.append(dict(start=start,end=end,profile=k,n=len(e),zero=obs.count(0),mean=st.fmean(e),
                rmse=math.sqrt(ss/len(e)),R2=1-ss/sum((b-st.fmean(obs))**2 for b in obs),max_year=r[max(range(len(e)),key=lambda i:abs(e[i]))]['year'],max_share_pct=100*max(t*t for t in e)/ss))
    save(out/'annual_cross_scope.csv',errors)
    if len(ann)!=29 or errors[0]['n']!=18 or errors[0]['zero']!=6 or abs(errors[0]['rmse']-667.91223)>.0001:raise ValueError('Annual data mismatch')
    fold=list(read(root/'data/folds.csv'))
    r={'n':len(fold),'origins':len(set(x['origin'] for x in fold))}
    for key in ['p50','persistence']:
        r[key+'_rmse']=math.sqrt(st.fmean((float(x[key])-float(x['actual']))**2 for x in fold))
    r['coverage']=st.fmean(float(x['p10'])<=float(x['actual'])<=float(x['p90']) for x in fold)
    if r['n']!=156 or abs(r['p50_rmse']-135.370416)>.0001 or abs(r['persistence_rmse']-122.645396)>.0001:raise ValueError('Incomplete retrospective check')
    save(out/'figure7d.csv',[r])
    inventory=list(read(root/'data/building_inventory_by_district_use.csv'))
    if len(inventory)!=96 or sum(int(x['count']) for x in inventory)!=585033 or sum(int(x['source_l1']) for x in inventory)!=497848 or sum(int(x['source_l2']) for x in inventory)!=87185:
        raise ValueError('District-by-use inventory coverage failed')
    save(out/'building_inventory_by_district_use.csv',inventory)
    return dict(annual=errors[0],later=errors[6],folds=r)
def stage(base,work,staging):
    import shutil
    import pandas as pd
    F=base/'model_upgrade/finalization'
    files=[]
    def add(p,dest):
        target=staging/dest
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(p,target)
        files.append(target)
    add(Path(__file__),'upgrade_public.py')
    for folder,src in [('rates',F/'numeric/rate/public_rate'),('cri',F/'github_preview/public_cri'),('coupling',F/'numeric/public'),('exposure',F/'numeric/public_exposure')]:
        for p in src.iterdir():
            if p.is_file() and p.suffix in ['.md','.json','.csv','.gz','.py']:add(p,folder+'/'+p.name)
    add(base/'results/physical/regional_catalogue_diagnostics.csv','data/regional_catalogue_diagnostics.csv')
    add(work/'indices/cri_retrospective_folds.csv','data/folds.csv')
    assets=pd.read_parquet(base/'work/closure-cold-author/upstream/results/cold/assets/assets.parquet')
    mm=[]
    for (district,use),g in assets.groupby(['district','use'],sort=True):
        mm.append(dict(district=district,use=use,count=len(g),floor_area_m2=g.floor_area_m2.sum(),
             reconstruction_cny=g.value_rebuild_2019.sum(),source_l1=int(g.price_source_level.eq(1).sum()),
             source_l2=int(g.price_source_level.eq(2).sum()),source_city=int(g.price_source_level.eq(3).sum()),
             building_age_proxy=int(g.old_cmab.notna().sum()),missing_community_age=int(g.old_community.isna().sum())))
    if sum(r['count'] for r in mm)!=585033 or sum(r['source_l1'] for r in mm)!=497848 or sum(r['source_l2'] for r in mm)!=87185:
        raise ValueError('Inventory source-tier or count check failed')
    inv=staging/'data/building_inventory_by_district_use.csv'
    pd.DataFrame(mm).to_csv(inv,index=False,float_format='%.17g',lineterminator='\n')
    files.append(inv)
    for f in ['tail_history_associations','external_annual_robustness','cri_case_settings','housing_parameter_contrasts']:
        add(work/('indices_diagnostics/'+f+'.csv'),'data/'+f+'.csv')
    b=pd.read_csv(base/'results/closure/damage/annual_observation_status.csv')
    t=staging/'data/bulletin.csv'
    b[['year','reported_surge_2019_CNY','status','source_url','source_locator']].rename(columns={'reported_surge_2019_CNY':'amount','status':'scope'}).to_csv(t,index=False,lineterminator='\n',float_format='%.17g')
    files.append(t)
    add(F/'citations/source_locations.csv','sources.csv')
    add(F/'release_access.md','ACCESS.md')
    return files
