"""Verify the four-occupancy exposure comparisons using the standard library only."""
from collections import defaultdict
import csv, gzip, hashlib, json
from pathlib import Path
from math import fsum
ROOT=Path(__file__).resolve().parent
OUT=ROOT/'recomputed'
def read(name):
    with (gzip.open if name.endswith('.gz') else open)(ROOT/name,'rt',encoding='utf8',newline='') as f:
        yield from csv.DictReader(f)
def write(name,rows):
    with (OUT/name).open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)
def ranks(v):return {name:1+sum(x>value for x in v.values()) for name,value in v.items()}
def main():
    hashes=json.loads((ROOT/'checksums.json').read_text(encoding='utf8'))
    for name,h in hashes.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=h:raise ValueError('Incorrect SHA-256: '+name)
    OUT.mkdir(exist_ok=True)
    coverage=list(read('coverage.csv'))
    totals={key:sum(int(r[key]) for r in coverage) for key in ['portfolio_n','eligible_res_n','missing_community_age','missing_cmab_proxy','capped_n']}
    if len(coverage)!=16 or totals['portfolio_n']!=555111:raise ValueError('Incorrect coverage')
    exposure=defaultdict(dict);residential=defaultdict(dict)
    for row in read('district_exposure.csv'):
        exposure[row['design']][row['district']]=float(row['exposure'])
        residential[row['design']][row['district']]=float(row['residential_exposure'])
    panel=defaultdict(lambda:defaultdict(lambda:[0.,0.]))
    counts=defaultdict(int);seen=set()
    for row in read('district_year.csv.gz'):
        cat,p,k,y,d,n=(row['catalogue'],row['profile'],row['design'],int(row['parent_year']),row['district'],int(row['members']))
        if (cat,p,k,y,d) in seen:raise ValueError('Duplicate district-year')
        seen.add((cat,p,k,y,d))
        for start in (1945,1980,1995):
            if start>y:continue
            den=(2024-start)*(11 if cat=='n10_s54' else 1)
            pair=panel[cat,p,k,start][d]
            pair[0]+=float(row['wind_sum'])/den
            pair[1]+=float(row['surge_sum'])/den
            counts[cat,p,k,start,d]+=n
    if len(seen)!=3*3*9*79*16:raise ValueError('Unexpected panel length')
    city=[];district=[]; ranking={}
    for (cat,p,k,start),data in panel.items():
        key=dict(catalogue=cat,profile=p,start_year=start,design=k)
        if len(data)!=16:raise ValueError('Missing districts')
        for d in data:
            if counts[cat,p,k,start,d]!={1945:102,1980:59,1995:35}[start]*(11 if cat=='n10_s54' else 1):raise ValueError('Invalid parent support')
        w,s=map(fsum,zip(*data.values()))
        total={d:sum(v) for d,v in data.items()};rates={d:1000*t/exposure[k][d] for d,t in total.items()}
        aa,rr=ranks(total),ranks(rates)
        ranking[cat,p,k,start]=(aa,rr)
        city.append(dict(**key,exposure=fsum(exposure[k].values()),residential_exposure=fsum(residential[k].values()),
            wind=w,surge=s,total=w+s,wind_share=w/(w+s),absolute_first=max(total,key=total.get),relative_first=max(rates,key=rates.get)))
        for d in data:district.append(dict(**key,district=d,exposure=exposure[k][d],residential_exposure=residential[k][d],
            wind=data[d][0],surge=data[d][1],total=total[d],per_thousand=rates[d],absolute_rank=aa[d],relative_rank=rr[d]))
    for r in city:
        for i,key in enumerate(('absolute','relative')):
            base=ranking[r['catalogue'],r['profile'],'primary',r['start_year']][i]
            cand=ranking[r['catalogue'],r['profile'],r['design'],r['start_year']][i]
            r[key+'_rank_changes_vs_primary']=sum(base[d]!=cand[d] for d in base)
    write('exposure_city.csv',city)
    write('exposure_district.csv',district)
    test=next(r for r in city if r['catalogue']=='n10_s54' and r['start_year']==1945 and r['profile']=='A' and r['design']=='primary')
    if abs(test['total']-3289048051.849)>.01:raise ValueError('Frozen reference mismatch')
    receipt=dict(**totals,district_years=len(seen),city_rows=len(city),district_rows=len(district),
        scope='Reannualised and ranked from paired district-year simulations. No address or original price data included.')
    (OUT/'verification.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf8')
    print(json.dumps(receipt,indent=2))
if __name__=='__main__':main()
