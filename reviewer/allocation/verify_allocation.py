"""Recompute Supplementary Table U19 from the shareable aggregates and paths."""
from collections import defaultdict
from pathlib import Path
import math, statistics, csv, gzip, json
ROOT=Path(__file__).resolve().parents[1]
def rows(n):
    p=ROOT/n
    with (gzip.open if n.endswith('.gz') else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def allocation(x,a):
    w,s,d=x
    total=w+s-d
    wa=w-a*d
    sa=s-(1-a)*d
    assert min(wa,sa,d)>=-0.01 and math.isclose(wa+sa,total,abs_tol=1e-6) and total>0
    return wa,sa,total

def summarize(grid,n):
    counts=defaultdict(list)
    gaps=[]
    paired=[]
    shifts=[]
    near=[]
    for key,group in sorted(grid.items()):
        for cat,p in sorted(group.items()):
            if cat in ('native','hourly'):continue
            profiles=[group['native'],group['hourly'],p]
            reference=None
            for a in (0,.5,1):
                rates=[100*allocation(x,a)[0]/sum((x[0],x[1],-x[2])) for x in profiles]
                if reference is None:reference=rates
                diff=rates[2]-rates[0]
                cross=rates[0]<50<rates[2]
                counts[str(a)].append((diff,cross))
                shifts.append(max(abs(x-y) for x,y in zip(rates,reference)))
                near.extend(abs(x-50) for x in rates)
                gaps.append((diff,key,cat,a))
                paired.append([key,cat,a,*rates,diff,cross])
    assert len(paired)==3*n
    flags=lambda r:tuple(v>50 for v in r[3:6])
    changed=[paired[i][:2] for i in range(0,len(paired),3) if flags(paired[i])!=flags(paired[i+2])]
    return dict(pairs=n,by_alpha={k:dict(rises=sum(d>0 for d,c in v),crossings=sum(c for d,c in v),min_gain_pp=min(d for d,c in v)) for k,v in counts.items()},
                max_shift_pp=max(shifts),min_margin_pp=min(near),smallest_gain=min(gaps),changed=changed),paired

def grids():
    u5=defaultdict(lambda:defaultdict(lambda:[0.,0.,0.]))
    lines=0
    for r in rows('data/factorial_district.csv'):
        key=(int(r['start_year']),r['propagation'],float(r['onset']),r['curve'])
        x=u5[key][r['catalogue']]
        x[0]+=float(r['wind'])
        x[1]+=float(r['base_surge'])
        x[2]-=float(r['overlap'])
        lines+=1
    assert lines==2592 and len(u5)==54
    yield 'U5',summarize(u5,54)
    for name,src,dest,n in [('river','city','water',1215),('connected','factorial','water_factorial',729)]:
        keys=['start','full','cap','decay']
        if src=='factorial':keys+=['wind_onset','curve']
        def key(r):return tuple(float(r[t]) if t!='curve' else r[t] for t in keys)
        base={(key(r),r['catalogue']):float(r['base']) for r in rows('allocation/'+dest+'.csv')}
        out=defaultdict(dict)
        for r in rows('river/'+src+'.csv'):
            if float(r['full'])==4.04:continue
            if src=='city' and (r['profile']!='A' or float(r['offset'])!=0):continue
            k=key(r)
            c=r['catalogue']
            s=base.pop((k,c))
            out[k][c]=(float(r['wind']),s,s-float(r['surge']))
        assert not base
        yield name,summarize(out,n)

def report():
    results={}
    pairs=[]
    for name,(summary,data) in grids():
        results[name]=summary
        pairs.extend([[name,*r] for r in data])
    configs=next(c['configurations'] for c in json.loads((ROOT/'manifest.json').read_text('utf8'))['catalogues'] if c['name']=='n10_s54')
    cases=defaultdict(lambda:defaultdict(list))
    for r in rows('data/n10_s54_events.csv.gz'):
        _,seed,n,scenario,method,profile=configs[int(r['configuration'])]
        if scenario!='present_2023_baseline' or method not in ('primary','stage_higher_1m','paired_offshore_tide') or int(r['parent_year'])>2023:continue
        w,s,d,t=[float(r[k]) for k in ('wind','base_surge','interaction','total')]
        assert abs(w+s+d-t)<.01 and n==10 and seed==54
        cases[method][profile].append([w,s,-d])
    results['defence']={}
    for method,gr in cases.items():
        abc=[]
        for prof in ('nodef','coastal_crest_only','full_defence'):
            assert len(gr[prof])==1122
            abc.append(tuple(math.fsum(col)/869/1e6 for col in zip(*gr[prof])))
        assert math.isclose(abc[0][0],abc[2][0])
        rec={'standalone_million':abc}
        for a in [0,.5,1]:
            v=[allocation(x,a) for x in abc]
            rec[str(a)]=dict(losses_million=v,avoided_pct=[[100*(v[0][k]-y[k])/v[0][k] for k in [2,1]] for y in v[1:]])
        results['defence'][method]=rec
    def select(r):return r['branch']=='dynamic_ev' and r['variant']=='pure'
    anchor=next(float(r['CCHI_2023']) for r in rows('data/index_origin_2023.csv') if select(r) and r['scenario']=='baseline')
    z=defaultdict(list)
    for r in rows('data/index_paired_endpoints.csv.gz'):
        if select(r):z[r['scenario']].append(math.sqrt(float(r['HSI_last'])*float(r['CRI_last'])))
    assert all(len(v)==500 for v in z.values())
    base,high=[statistics.median(z[k]) for k in ['baseline','ssp585']]
    results['CCHI']=dict(anchor=anchor,base=base,high=high,vs_origin=100*(high/anchor-1),vs_base=100*(high/base-1),base_vs_origin=100*(base/anchor-1))
    amp=defaultdict(dict)
    rec={}
    count=0
    for r in rows('allocation/amplification.csv'):
        w,s,g,d=[float(r[k])/1e6 for k in ('wind','base','depth_change','deduction')]
        for a in [0,.5,1]:allocation((w,s+g,d),a)
        if r['profile']=='A':
            cat='expanded' if r['catalogue']=='n10_s54' else r['catalogue']
            amp[r['start'],r['design']][cat]=(w,s+g,d)
            if cat=='expanded' and r['start']=='1945':
                rec[r['design']]=dict(base=s,lookup_change=g,overlap=d,surge=s+g-d)
        count+=1
    assert count==729
    results['optional'],data=summarize(amp,81)
    pairs.extend([['optional',*r] for r in data])
    results['amplification_million']=rec
    return results,pairs

def write(out):
    out.mkdir(exist_ok=True,parents=True)
    stats,detail=report()
    (out/'attribution_U19.json').write_text(json.dumps(stats,indent=2,allow_nan=False)+'\n',encoding='utf8')
    with (out/'attribution_pairs.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['grid','parameters','sample','alpha','native_pct','hourly_pct','expanded_pct','gain_pp','crossing'])
        w.writerows(detail)
    return stats

if __name__=='__main__':write(ROOT/'recomputed')
