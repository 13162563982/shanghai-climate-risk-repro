"""Recompute the numerical response checks with the Python 3.11 standard library."""
import csv, gzip, hashlib, json
from collections import defaultdict
from pathlib import Path
from math import fsum
ROOT = Path(__file__).resolve().parent
OUT = ROOT / "recomputed"
YEARS = (1945,1980,1995)
TRACK = ('native','hourly','n10_s54')
PROFILES = 'ABC'

def rows(name):
    opener=gzip.open if name.endswith('.gz') else open
    with opener(ROOT/name, 'rt', encoding='utf8', newline='') as f:
        yield from csv.DictReader(f)

def save(name,data):
    with (OUT/name).open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(data)

def rank(d):
    return {name:1+sum(z>v for z in d.values()) for name,v in d.items()}

def relative(d,exposure):
    return {name:v/exposure[name] for name,v in d.items()}

def row_profile(base,cat,sc,offset,yr,extra=None):
    result={}
    for p in PROFILES:
        values=base[cat,sc,offset,yr,p]
        w=fsum(x[0] for x in values.values())
        s=fsum(x[1] for x in values.values())+(fsum(extra[p].values()) if extra else 0.)
        result[p+'_wind']=w
        result[p+'_surge']=s
        result[p+'_total']=w+s
        result[p+'_wind_share']=w/(w+s)
        if p!='A':
            result[p+'_avoided_total_fraction']=1-(w+s)/result['A_total']
            result[p+'_avoided_surge_fraction']=1-s/result['A_surge'] if result['A_surge'] else None
    return result

def verify():
    sums=json.loads((ROOT/'checksums.json').read_text(encoding='utf8'))
    for name,h in sums.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:
            raise ValueError('Input SHA-256 mismatch: '+name)
    OUT.mkdir(exist_ok=True)
    base=defaultdict(lambda:defaultdict(lambda:[0.,0.]))
    exposure={};event_year={};counts=defaultdict(int); seen=set()
    for r in rows('event_district.csv.gz'):
        cat,sc,of,p,event,d=r['track'],r['scenario'],int(r['stage_offset_m']),r['profile'],r['event_key'],r['district']
        y=int(r['parent_year'])
        if int(r['parent_event_key'][:4])!=y:raise ValueError(event)
        key=(cat,sc,of,p,event,d)
        if key in seen: raise ValueError('Duplicate event-district '+repr(key))
        seen.add(key)
        event_year[cat,event]=y
        exposure.setdefault(d,float(r['exposure']))
        if exposure[d]!=float(r['exposure']):raise ValueError('Exposure changed: '+d)
        for start in YEARS:
            if start>y:continue
            counts[cat,sc,of,p,start]+=1
            q=base[cat,sc,of,start,p][d]
            den=(2024-start)*(11 if cat=='n10_s54' else 1)
            q[0]+=float(r['wind'])/den
            q[1]+=float(r['surge'])/den
    if len(exposure)!=16:raise ValueError('Expected 16 districts')
    for (cat,sc,of,p,start),n in counts.items():
        target={1945:102,1980:59,1995:35}[start]*(11 if cat=='n10_s54' else 1)*16
        if n!=target:raise ValueError('Unexpected event coverage')
    ar=[]
    for yr in YEARS:
        ref=row_profile(base,'n10_s54','reference',0,yr)
        for sc,slr,wf in (('reference',0,1),('ssp245',.20,1.0324),('ssp585',.23,1.0442)):
            d=row_profile(base,'n10_s54',sc,0,yr)
            ar.append(dict(scenario=sc,start_year=yr,slr_m=slr,wind_factor=wf,**d,
                A_surge_multiple=d['A_surge']/ref['A_surge'],A_total_growth_fraction=d['A_total']/ref['A_total']-1))
    save('ar6_scenarios.csv',ar)
    designs=[r['config'] for r in rows('kappa_designs.csv')]
    if len(designs)!=26:raise ValueError('Incomplete kappa panel')
    incr=defaultdict(lambda:defaultdict(lambda:defaultdict(float)))
    for r in rows('kappa_extra.csv.gz'):
        cat,ev,p,c,d=r['track'],r['event_key'],r['profile'],r['config'],r['district']
        for yr in YEARS:
            if event_year[cat,ev]<yr:continue
            den=(2024-yr)*(11 if cat=='n10_s54' else 1)
            incr[cat,c,yr][p][d]+=float(r['extra_cny'])/den
    kp=[];kr=[]
    for cat in TRACK:
        for yr in YEARS:
            for c in designs:
                delta=incr[cat,c,yr]
                z=row_profile(base,cat,'reference',0,yr,delta)
                kp.append(dict(catalogue=cat,start_year=yr,config=c,**z))
                for p in PROFILES:
                    src=base[cat,'reference',0,yr,p]
                    vals={d:sum(src[d])+delta[p][d] for d in exposure}
                    absrank=rank(vals); relrank=rank(relative(vals,exposure))
                    for d in exposure:
                        kr.append(dict(catalogue=cat,start_year=yr,config=c,profile=p,district=d,
                            total_eal_cny_per_year=vals[d],absolute_rank=absrank[d],relative_rank=relrank[d]))
    save('kappa_defence.csv',kp)
    save('kappa_ranks.csv',kr)
    river=defaultdict(lambda:defaultdict(float)); active=defaultdict(set); stages=defaultdict(list)
    for r in rows('river_extra.csv.gz'):
        cat,ev,of,d=r['catalogue'],r['event_key'],int(r['offset_m']),r['district']
        for yr in YEARS:
            if event_year[cat,ev]<yr: continue
            den=(2024-yr)*(11 if cat=='n10_s54' else 1)
            river[cat,of,yr][d]+=float(r['delta_old_minus_new'])/den
            active[cat,of,yr].add(ev)
    for r in rows('river_stage.csv.gz'):
        cat,ev,of=r['catalogue'],r['event_key'],int(r['offset_m'])
        for yr in YEARS:
            if event_year[cat,ev]>=yr:stages[cat,of,yr].append(float(r['stage_m']))
    rc=[];rd=[]
    for cat in TRACK:
        for of in (0,1):
            for yr in YEARS:
                key=dict(catalogue=cat,offset_m=of,start_year=yr)
                delta=river[cat,of,yr]
                lev=stages[cat,of,yr]
                src=base[cat,'reference',of,yr,'C']
                open_=row_profile(base,cat,'reference',of,yr)
                tw,sw=open_['A_total'],open_['A_surge']
                st={d:sum(src[d]) for d in exposure}
                ss={d:src[d][1] for d in exposure}
                ot={d:st[d]+delta[d] for d in exposure}
                os={d:ss[d]+delta[d] for d in exposure}
                rankings={v+'_rank':rank(z) for v,z in [('current_absolute',st),('current_relative',relative(st,exposure)),('current_surge',ss),('legacy_absolute',ot),('legacy_relative',relative(ot,exposure)),('legacy_surge',os)]}
                for d in exposure:
                    rd.append(dict(**key,district=d,current_total=st[d],legacy_total=ot[d],current_surge=ss[d],
                        legacy_surge=os[d],**{k:v[d] for k,v in rankings.items()}))
                changes={'changed_'+k+'_ranks':sum(rankings['current_'+k+'_rank'][d]!=rankings['legacy_'+k+'_rank'][d] for d in exposure) for k in ('absolute','relative','surge')}
                rc.append(dict(**key, members=len(lev),max_stage_m=max(lev),above_trigger=sum(x>2.86 for x in lev),
                    affected_events=len(active[cat,of,yr]), current_total=fsum(st.values()),legacy_total=fsum(ot.values()),
                    current_surge=fsum(ss.values()),legacy_surge=fsum(os.values()),old_minus_new=fsum(delta.values()),
                    current_avoided_total_fraction=1-fsum(st.values())/tw,legacy_avoided_total_fraction=1-fsum(ot.values())/tw,
                    current_avoided_surge_fraction=1-fsum(ss.values())/sw,legacy_avoided_surge_fraction=1-fsum(os.values())/sw,
                    **changes))
    save('river_curve_city.csv',rc);save('river_curve_district_ranks.csv',rd)
    ref=[r for r in kp if r['catalogue']=='n10_s54' and r['start_year']==1945]
    by={r['config']:r for r in ref}
    if abs(by['all_1']['A_total']-by['all_zero']['A_total']-231823.679)>.01:raise ValueError('Kappa result mismatch')
    stress=next(r for r in rc if r['catalogue']=='n10_s54' and r['start_year']==1945 and r['offset_m']==1)
    if stress['affected_events']!=7 or stress['changed_relative_ranks']!=2:raise ValueError('River check failed')
    if abs(ar[2]['A_surge_multiple']-2.373733)>.000001:raise ValueError('Scenario comparison mismatch')
    receipt=dict(source_files=len(sums), district_event_rows=len(seen), ar6_rows=len(ar), kappa_defence_rows=len(kp),
        kappa_district_rows=len(kr),river_pairs=len(rc),river_district_pairs=len(rd),
        scope='Reaggregation from district-event amounts and sparse differences. No hazard or asset simulation.')
    (OUT/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf8')
    print(json.dumps(receipt,indent=2))
if __name__=='__main__':verify()

