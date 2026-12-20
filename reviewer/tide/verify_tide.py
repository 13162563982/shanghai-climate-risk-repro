"""Reaggregate stage and district losses for the matched astronomical tide switch."""
import argparse,csv,gzip,math,re
from collections import defaultdict
from pathlib import Path
HERE=Path(__file__).resolve().parent
WINDOWS=(1945,1980,1995)
CATS=('native','hourly','n10_s54')
FORCES=('primary','site_no_tide','site_plus_tide')
PROFILES=('A','B','C')
DISTRICTS="Baoshan Changning Chongming Fengxian Hongkou Huangpu Jiading Jinshan Jing'an Minhang Pudong Putuo Qingpu Songjiang Xuhui Yangpu".split()

def read(name):
    with gzip.open(HERE/name,'rt',encoding='utf8',newline='') as f:yield from csv.DictReader(f)

def tabulate():
    ev={}
    for u in read('events.csv.gz'):
        k=tuple(u[n] for n in ('catalogue','event','profile','forcing'))
        assert k not in ev and k[0] in CATS and k[2] in PROFILES and k[3] in FORCES
        y,f,i=int(u['parent_year']),u['family'],int(u['member'])
        assert y==int(f[:4]) and f==k[1].split('_gen')[0] and 1945<=y<=2025
        assert i==(int(k[1].split('_gen')[1]) if '_gen' in k[1] else 0)
        ev[k]=(y,f,i,int(u['wet_buildings']),float(u['peak_site_stage_m']))
    events={(c,e) for c,e,_,_ in ev}
    assert len(ev)==9*len(events)
    for c,e in events:
        assert len({ev[c,e,p,m][:3] for p in PROFILES for m in FORCES})==1
        for m in FORCES:assert len({ev[c,e,p,m][4] for p in PROFILES})==1
    parentsets={}
    for c in CATS:
        ec={e:ev[c,e,'A','primary'][:3] for a,e in events if a==c}
        groups=defaultdict(list)
        for _,f,i in ec.values():groups[f].append(i)
        assert len(groups)==107 and all(sorted(lst)==list(range(11 if c=='n10_s54' else 1)) for lst in groups.values())
        parentsets[c]=set(groups)
    assert len({frozenset(v) for v in parentsets.values()})==1
    sums=defaultdict(lambda:[[] for _ in range(3)])
    dset={}
    for r in read('district_event.csv.gz'):
        k=tuple(r[n] for n in ('catalogue','event','profile','forcing'))
        d=r['district']
        n=tuple(float(r[s+'_cny']) for s in ('wind','base_surge','interaction','total'))
        assert all(math.isfinite(x) for x in n) and math.isclose(n[3],math.fsum(n[:3]),rel_tol=1e-11,abs_tol=.002)
        assert k in ev and d in DISTRICTS and (k,d) not in dset
        dset[k,d]=n
    assert len(dset)==16*len(ev)
    wet=defaultdict(set)
    for k,m in ev.items():
        c,e,p,f=k
        y=m[0]
        for w in WINDOWS:
            if not(w<=y<=2023):continue
            if m[3]>0:wet[c,w,p,f].add(e)
            for d in DISTRICTS:
                ns=dset[k,d]; n0=dset[(c,e,'A','primary'),d][0]
                assert math.isclose(ns[0],n0,rel_tol=1e-12,abs_tol=.002)
                v=sums[c,w,p,f,d]
                for l,a in zip(v,(ns[0],math.fsum(ns[1:3]),ns[3])):l.append(a)
    def val(c,w,p,f,d):
        k=1 if c!='n10_s54' else 11
        return tuple(math.fsum(j)/(2024-w)/k for j in sums[c,w,p,f,d])
    rows=[]; districts=[]
    for c in CATS:
        for w in WINDOWS:
            for f in FORCES:
                v={p:{d:val(c,w,p,f,d) for d in DISTRICTS} for p in PROFILES}
                tot={p:tuple(math.fsum(j) for j in zip(*vs.values())) for p,vs in v.items()}
                for p,(wind,surge,total) in tot.items():
                    ref=tot['A']; mb=tot['B']
                    rows.append(dict(catalogue=c,start_year=w,profile=p,forcing=f,
                     families=len({ev[c,e,'A','primary'][1] for ca,e in events if ca==c and w<=ev[c,e,'A','primary'][0]<=2023}),
                     wind_cny=wind,surge_cny=surge,total_cny=total,wet_members=len(wet[c,w,p,f]),
                     coast_avoided_cny=ref[2]-mb[2],river_additional_cny=mb[2]-tot['C'][2],
                     total_cut_pct=100*(ref[2]-total)/ref[2],surge_cut_pct=100*(ref[1]-surge)/ref[1] if ref[1] else '',
                     wind_pct=100*wind/total))
                    for d,ns in v[p].items():
                        districts.append(dict(catalogue=c,start_year=w,profile=p,forcing=f,district=d,
                         wind_cny=ns[0],surge_cny=ns[1],total_cny=ns[2]))
    lookup={(q['catalogue'],q['start_year'],q['profile'],q['forcing']):q for q in rows}
    rc=lookup['n10_s54',1945,'C','primary']
    tc=lookup['n10_s54',1945,'C','site_plus_tide']
    assert abs(rc['total_cut_pct']-1.40552371)<1e-6 and rc['surge_cny']==0
    assert abs(tc['surge_cny']/1e6-47.24668)<1e-5 and abs(tc['surge_cut_pct']-97.54982957362276)<1e-5
    return rows,districts

def write(output):
    output.mkdir(exist_ok=True,parents=True)
    for name,vals in zip(('tide_U30_city.csv','tide_U30_district.csv'),tabulate()):
        with (output/name).open('w',encoding='utf8',newline='') as f:
            wr=csv.DictWriter(f,fieldnames=vals[0],lineterminator='\n')
            wr.writeheader();wr.writerows(vals)

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=HERE.parent/'recomputed')
    write(p.parse_args().output)

