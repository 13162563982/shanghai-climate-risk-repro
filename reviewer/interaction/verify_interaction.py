"""Aggregate the submitted-model replay and present-day kappa stress tests."""
from collections import defaultdict, Counter
from pathlib import Path
from math import fsum, isclose
import csv
import gzip

HERE=Path(__file__).resolve().parent
COUPLING=HERE.parent/'coupling'
START=(1945,1980,1995)
TRACKS=('native','hourly','n10_s54')
PROFILES=('A','B','C')

def read(path):
    opener=gzip.open if path.suffix=='.gz' else open
    with opener(path,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def save(path, rows):
    with path.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        for row in rows:
            w.writerow({k:format(v,'.16g') if isinstance(v,float) else v for k,v in row.items()})

def legacy(configs):
    data={(r['config'],r['profile']):tuple(float(r[k]) for k in ('wind','surge','base_surge')) for r in read(HERE/'v18_profiles.csv')}
    assert len(data)==len(configs)*2
    rows=[]
    for k in configs:
        wa,sa,ba=data[k,'baseline_nodef']
        wc,sc,bc=data[k,'current_def_gap']
        a,c=wa+sa,wc+sc
        ref=wa+data['legacy_vector','baseline_nodef'][1]
        assert isclose(wc,wa,abs_tol=1e-5) and isclose(wc,data['all_zero','current_def_gap'][0],abs_tol=1e-5)
        rows.append(dict(config=k,open_total=a,defended_total=c,open_wind=wa,open_surge=sa,defended_surge=sc,
            open_physical_surge=ba,defended_physical_surge=bc,avoided_total=a-c,total_cut=(a-c)/a,
            surge_cut=(sa-sc)/sa,zero_based_open_increment=sa-data['all_zero','baseline_nodef'][1],
            difference_from_submitted_open_eal=a-ref))
    r=next(q for q in rows if q['config']=='legacy_vector')
    assert abs(r['open_total']-24203512264.30165)<.02
    assert abs(r['defended_total']-19005591655.28066)<.02
    return rows

def current(configs):
    rows={}
    family={}
    ex={}
    sizes=defaultdict(set)
    for r in read(COUPLING/'event_district.csv.gz'):
        if r['scenario']!='reference':
            continue
        t,p,d,e=r['track'],r['profile'],r['district'],r['event_key']
        z=float(r['stage_offset_m'])
        assert z in (0.,1.)
        if int(r['parent_year'])>2023:
            continue
        y,f=int(r['parent_year']),r['parent_event_key']
        if (t,e) in family:assert family[t,e]==(y,f)
        family[t,e]=y,f
        sizes[t,f].add(e)
        assert (z,t,p,e,d) not in rows
        rows[z,t,p,e,d]=float(r['wind']),float(r['surge'])
        ex[d]=float(r['exposure'])
    assert len(ex)==16 and len(rows)>100_000
    b=defaultdict(lambda:[0.,0.])
    for (z,t,p,e,d),(w,s) in rows.items():
        yr,f=family[t,e]
        for start in START:
            if yr>=start:
                den=(2024-start)*len(sizes[t,f])
                x=b[z,t,p,start,d]
                x[0]+=w/den
                x[1]+=s/den
    adj=defaultdict(float)
    supports=defaultdict(Counter)
    for z,path in [(0.,COUPLING/'kappa_extra.csv.gz'),(1.,HERE/'stress_extra.csv.gz')]:
        seen=set()
        for r in read(path):
            t,e,p,d,k=(r[q] for q in ('track','event_key','profile','district','config'))
            if (t,e) not in family:continue
            assert (z,t,p,e,d) in rows and k in configs and k!='all_zero'
            key=(t,e,p,d,k)
            assert key not in seen
            seen.add(key)
            y,f=family[t,e]
            v=float(r['extra_cny'])
            assert v>0
            for start in START:
                if y>=start:
                    gap=v/((2024-start)*len(sizes[t,f]))
                    adj[z,t,p,start,d,k]+=gap
                    if k=='all_1':
                        supports[z,t,p,start][f]+=gap
    cities=[]
    districts=[]
    support=[]
    def ranks(vals):
        order=sorted(vals,reverse=True)
        return [1+order.index(x) for x in vals]
    for z in (0.,1.):
        for t in TRACKS:
            for start in START:
                for k in configs:
                    row=dict(stage_offset_m=z,catalogue=t,start_year=start,config=k)
                    for p in PROFILES:
                        wb,sb=zip(*(b[z,t,p,start,d] for d in ex))
                        extra=[adj[z,t,p,start,d,k] for d in ex]
                        sv=[s+c for s,c in zip(sb,extra)]
                        totals=[w+s for w,s in zip(wb,sv)]
                        a1=ranks(totals); r1=ranks([v/ex[d] for d,v in zip(ex,totals)])
                        base=[w+s for w,s in zip(wb,sb)]
                        a0=ranks(base); r0=ranks([v/ex[d] for d,v in zip(ex,base)])
                        row.update({p+'_wind':fsum(wb),p+'_surge':fsum(sv),p+'_total':fsum(totals),
                             p+'_increment':fsum(extra),p+'_absolute_changed':sum(i!=j for i,j in zip(a0,a1)),
                             p+'_relative_changed':sum(i!=j for i,j in zip(r0,r1))})
                        for i,d in enumerate(ex):
                            districts.append(dict(stage_offset_m=z,catalogue=t,start_year=start,config=k,profile=p,district=d,
                                exposure=ex[d],wind=wb[i],surge=sv[i],total=totals[i],increment=extra[i],
                                absolute_rank=a1[i],relative_rank=r1[i],
                                absolute_baseline_rank=a0[i],relative_baseline_rank=r0[i]))
                    for p in ('B','C'):
                        row[p+'_total_cut']=(row['A_total']-row[p+'_total'])/row['A_total']
                        row[p+'_surge_cut']=(row['A_surge']-row[p+'_surge'])/row['A_surge']
                    cities.append(row)
                for p in PROFILES:
                    amounts=supports[z,t,p,start]
                    m=amounts.most_common()
                    total=fsum(amounts.values())
                    support.append(dict(stage_offset_m=z,catalogue=t,start_year=start,profile=p,positive_parent_count=len(m),
                        kappa_increment=total,largest_parent=m[0][0] if m else '',largest_fraction=m[0][1]/total if m else 0.,
                        largest_two_fraction=fsum(v for _,v in m[:2])/total if m else 0.))
    assert len(cities)==468 and len(districts)==22464
    r=next(q for q in cities if (q['catalogue'],q['stage_offset_m'],q['start_year'],q['config'])==('n10_s54',1.,1945,'all_zero'))
    assert abs(r['C_surge']-17407000)<2000
    ref=next(q for q in cities if (q['catalogue'],q['stage_offset_m'],q['start_year'],q['config'])==('n10_s54',0.,1945,'all_1'))
    assert abs(ref['A_increment']-229640.527619442)<1e-5
    return cities,districts,support

def write(output):
    output.mkdir(exist_ok=True,parents=True)
    configs=[r['config'] for r in read(COUPLING/'kappa_designs.csv')]
    assert len(configs)==len(set(configs))==26 and configs[:2]==['all_zero','legacy_vector']
    v=legacy(configs)
    for n,r in zip(('v18','r05','districts','support'),(v,*current(configs))):
        save(output/f'interaction_{n}.csv',r)

if __name__=='__main__':
    write(HERE.parent/'recomputed')

