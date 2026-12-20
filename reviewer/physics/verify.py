"""Offline R06 routing and wind checks. Run with Python 3.11+."""
from __future__ import annotations
from pathlib import Path
import argparse, csv, gzip, hashlib, itertools, json, math
from collections import Counter, defaultdict

ROOT=Path(__file__).resolve().parent
SEASONS=(1945,1980,1995)
CASES={'native':1,'hourly':1,'n10_s54':11}
SOURCES={'losses.csv.gz','routing.csv','tides.csv.gz','families.csv.gz','river.csv.gz'}
def check(ok,message):
    if not ok: raise ValueError(message)
def records(name):
    p=ROOT/name
    with (gzip.open if name.endswith('.gz') else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def write(output=None):
    out=Path(output or ROOT/'recomputed')
    if not (ROOT/'checksums.json').is_file(): raise FileNotFoundError('checksums.json')
    hashes=json.loads((ROOT/'checksums.json').read_text('utf8'))
    check(set(hashes)==SOURCES,'Invalid input manifest')
    for name in sorted(SOURCES):
        p=ROOT/name
        if not p.is_file(): raise FileNotFoundError('Missing input '+name)
        with p.open('rb') as f:actual=hashlib.file_digest(f,'sha256').hexdigest()
        check(actual==hashes[name],'SHA-256 mismatch in '+name)
    out.mkdir(exist_ok=True,parents=True)
    def save(name,fields,rows):
        with (out/('physics_'+name+'.csv')).open('w',encoding='utf8',newline='') as f:
            w=csv.writer(f,lineterminator='\n');w.writerow(fields.split())
            for row in rows:w.writerow(format(x,'.12g') if isinstance(x,float) else x for x in row)

    # Count records eligible for a route under the length cap. No water level is applied.
    totals=defaultdict(Counter)
    mapped=set()
    for r in records('routing.csv'):
        key=(r['route'],r['district'])
        check(key not in mapped,'Duplicate district in routing.csv')
        mapped.add(key)
        for tag in ('buildings','local','shortest','shorter_shared','site_changes_shared'):
            totals[key[0]][tag]+=int(r[tag])
    rows=[]
    for route in ['sea','river']:
        x=totals[route]
        check(x['buildings']==585033 and x['shortest']>=x['local'],'Incomplete route inventory')
        rows.append([route,x['buildings'],x['local'],x['shortest'],x['shortest']-x['local'],x['shorter_shared'],x['site_changes_shared']])
    check(len(mapped)==32,'Incomplete routing.csv')
    save('routing','branch inventory local shortest newly_eligible shorter_shared source_switches_shared',rows)

    panel=defaultdict(dict)
    for r in records('losses.csv.gz'):
        key=r['routing'],r['wind_field'],r['catalogue']
        ev=r['event']
        v=float(r['wind_CNY']),float(r['attributed_water_CNY'])
        check(ev not in panel[key] and all(math.isfinite(x) and x>=0 for x in v),'Invalid event '+ev)
        panel[key][ev]=v
    parents=set(panel['shortest','H10','native'])
    check(len(parents)==102 and len(panel)==12,'Unexpected field coverage')
    support={y:sorted(t for t in parents if y<=int(t[:4])<=2023) for y in SEASONS}
    check([len(v) for v in support.values()]==[102,59,35],'Invalid parent windows')
    annual={};rows=[];windtable=[]
    for rule,model,cat in itertools.product(('local','shortest'),('H10','H08'),CASES):
        m=CASES[cat];events=panel[rule,model,cat]
        check(Counter(t.split('_')[0] for t in events)==Counter({s:m for s in parents}),'Member coverage error')
        for y in SEASONS:
            ids=[t for t in events if int(t[:4])>=y]
            div=(2024-y)*m*1.e6
            w,s=[math.fsum(events[t][i] for t in ids)/div for i in [0,1]]
            check(w+s>0,'Zero city loss')
            annual[rule,model,cat,y]=(w,s,100*w/(w+s))
            rows.append([rule,model,cat,y,len(ids),w,s,w+s,100*w/(w+s)])
    save('fields','routing wind_field catalogue start members wind_m water_m total_m share_pct',rows)
    for rule,model,y in itertools.product(('local','shortest'),('H10','H08'),SEASONS):
        n,h,p=[annual[rule,model,k,y][2] for k in CASES]
        windtable.append([rule,model,y,n,h,p,p-n])
    save('contrasts','routing wind_field start native_pct hourly_pct perturbed_pct change_pp',windtable)

    # Family sums of attributed water loss, with and without site meteorological terms.
    phases={}
    for r in records('tides.csv.gz'):
        key=r['routing'],r['catalogue'],r['phase'],r['parent']
        check(key not in phases,'Duplicate phase entry')
        phases[key]=tuple(float(r[k]) for k in ['A_full','A_back','C_full','C_back'])
    check(len(phases)==2*3*9*102,'Incomplete tide panel')
    tide=[]
    for rule,cat,y,k in itertools.product(('local','shortest'),CASES,SEASONS,range(9)):
        c=[phases[rule,cat,'p'+str(k),t] for t in support[y]]
        a,b,d,e=[math.fsum(col)/((2024-y)*CASES[cat]*1.e6) for col in zip(*c)]
        w=annual[rule,'H10',cat,y][0]
        check(a>=b>=0 and d>=e>=0,'Negative matched water increment')
        tide.append([rule,cat,y,k+1,w,a,b,a-b,d,d-e,100*b/a,100*w/(w+a),100*w/(w+a-b),100*(a-d)/(w+a),100*(a-b-d+e)/(w+a-b)])
    save('phases','routing catalogue start draw wind_m A_m background_m A_increment_m C_m C_increment_m background_pct wind_gross_pct wind_increment_pct cut_gross_pct cut_increment_pct',tide)

    # Sparse parent sums. Wind on row m, stand-alone water on row 21, pairwise overlap on m.
    raw={}
    for r in records('families.csv.gz'):
        key=r['routing'],r['cat'],r['parent'],int(r['m'])
        check(key not in raw and key[2] in parents,'Bad family index')
        raw[key]=[float(r['wind'])]+[float(r['h'+str(k)]) for k in range(24)]
    zero=[0.]*25;cells=[];summary=[];omit=[];persist=0
    for route,y in itertools.product(('local','shortest','legacy'),SEASONS):
        n=len(support[y]);counts=Counter()
        for m in range(21):
            data={}
            for cat in ('native','n10_s54'):
                g=[raw.get((route,cat,s,m),zero) for s in support[y]]
                h=[raw.get((route,cat,s,21),zero) for s in support[y]]
                data[cat]=(g,h,[math.fsum(t) for t in zip(*g)],[math.fsum(t) for t in zip(*h)])
            for j in range(1,25):
                def share(cat,skip=None):
                    v,t,x,z=data[cat]
                    w=x[0];water=z[j]-x[j]
                    if skip is not None:
                        w-=v[skip][0];water-=t[skip][j]-v[skip][j]
                    check(w+water>0 and water>-.01,'Invalid loss component')
                    return 100*w/(w+water)
                a=share('native');b=share('n10_s54')
                if m==0 and j==1 and route!='legacy':
                    for c,x0 in [('native',a),('n10_s54',b)]:
                        check(abs(annual[route,'H10',c,y][2]-x0)<1.e-7,'Family/event mismatch')
                cross=int(a<50<b)
                counts.update(dict(rises=int(b>a),falls=int(a>b),eligible=int(a<50),crossings=cross,down=int(b<50<a)))
                cells.append([route,y,m,j-1,a,b,b-a,cross])
                if route!='local' and m%7==0 and j in [1,4,6]:
                    stable=True
                    for i,sid in enumerate(support[y]):
                        na=share('native',i);nb=share('n10_s54',i)
                        omit.append([route,y,m,j-1,sid,na,nb,nb-na,int(na<50<nb)])
                        stable=stable and na<50<nb
                    persist+=int(stable and cross)
        summary.append([route,y,504]+[counts[k] for k in ('rises','falls','eligible','crossings','down')])
    check(len(omit)==3528 and len(cells)==4536,'Incomplete crossing comparison')
    save('pairs','routing start wind_index water_index native_pct perturbed_pct change_pp crossing',cells)
    save('strata','routing start pairs rises falls eligible crossings down',summary)
    save('omissions','routing start wind_index water_index parent_removed native_pct perturbed_pct change_pp crossing',omit)
    grouped=defaultdict(dict)
    for r in records('river.csv.gz'):
        key=tuple(float(r[k]) for k in ['offset','onset','full','cap','decay'])
        d=r['district'];check(d not in grouped[key],'Duplicate river district')
        grouped[key][d]=float(r['wind']),float(r['surge'])
    river=[]
    for key,v in sorted(grouped.items()):
        off,start,full,cap,decay=key
        if start==0:continue
        u=grouped[off,0.,full,cap,decay]
        check(len(u)==16 and u.keys()==v.keys(),'Incomplete river group')
        w,a=[math.fsum(t)/1.e6 for t in zip(*u.values())]
        z,c=[math.fsum(t)/1.e6 for t in zip(*v.values())]
        check(abs(w-z)<1.e-6 and 0<=c<=a,'Invalid river contrast')
        river.append([off,start,full,cap,decay,w,a,c,100*(a-c)/(w+a),100*(a-c)/a])
    check(len(river)==162,'Incomplete river design')
    save('river','offset onset full cap decay wind_m A_m C_m cut_total_pct cut_water_pct',river)
    results={}
    for label,route in [('before','local'),('revised','shortest')]:
        v=[sum(r[i] for r in summary if r[0] in [route,'legacy']) for i in range(2,8)]
        results[label]=dict(zip('comparisons rises declines eligible cross_up cross_down'.split(),v))
    results['family_removal']={'runs':len(omit),'rises':sum(x[-2]>0 for x in omit),'persistent_crossings':persist}
    (out/'physics_summary.json').write_text(json.dumps(results,indent=2)+'\n','utf8')
    return results

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output',type=Path,default=ROOT/'recomputed')
    print(json.dumps(write(ap.parse_args().output),indent=2))
