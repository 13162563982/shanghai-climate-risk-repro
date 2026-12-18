"""Recalculate raw expected shortfall, matched rank associations and age counts for U20."""
import csv, gzip, json, math, statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def rows(file):
    with (gzip.open if file.endswith('.gz') else open)(ROOT/file,'rt',encoding='utf-8-sig',newline='') as f:
        yield from csv.DictReader(f)

def rank(values):
    return [sum(v<x for v in values)+(1+values.count(x))/2 for x in values]

def write(out):
    out.mkdir(exist_ok=True,parents=True)
    config=next(c for c in json.loads((ROOT/'manifest.json').read_text('utf8'))['catalogues'] if c['name']=='n10_s54')
    events=[]
    for r in rows(config['event_path']):
        if config['configurations'][int(r['configuration'])][3:]!=['present_2023_baseline','primary','full_defence'] or int(r['parent_year'])>2023:continue
        events.append((12*int(r['year'])+int(r['month'])-1,float(r['residential_loss'])/float(r['residential_exposure']),float(r['frequency'])))
    assert len(events)==1122 and len({w for t,x,w in events})==1
    last=2023*12+11
    def date(t):return f'{t//12}-{t%12+1:02d}-01'
    def tail(t,lead):
        a=sorted((x for m,x,w in events if t+lead-59<=m<=t+lead),reverse=True)
        if t+lead>last or not a:return None
        mass=len(a)/20
        j=int(mass)
        return (math.fsum(a[:j])+(mass-j)*a[j])/mass
    data=[]
    for t in range(2010*12,last+1):
        x,y=tail(t,0),tail(t,30)
        support=[r[2] for r in data[-11:] if r[2] is not None]
        if y is not None:support.append(y)
        data.append((date(t),x,y,len(support),statistics.mean(support) if len(support)>=6 else None))
    with (out/'window_support.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(['date','trailing_raw','centred_raw','centred_available_in_12m','centred_smoothed'])
        w.writerows(data)
    seq=list(rows('timing/ranks.csv'))
    assert [r['month'] for r in seq]==[date(i) for i in range(2011*12+11,2022*12)]
    report={}
    for name,col in [('strict',2),('smoothed',4)]:
        stop=max(r[0] for r in data if r[col] is not None)
        v=[r for r in seq if r['month']<=stop]
        result={'last':stop,'months':len(v),'adjacent_pairs':len(v)-1}
        for measure in ('level','change'):
            sel=v if measure=='level' else v[1:]
            def ranks(k):return rank([float(r[k+'_'+measure]) for r in sel])
            for k in ('trailing','centred','trailing_alt','centred_alt'):
                result[k+'_'+measure]=statistics.correlation(ranks(k),ranks('climate'))
        report[name]=result
    assert report['strict']['months']==115 and report['smoothed']['months']==121
    for r in rows('data/tail_history_associations.csv'):
        if r['tail_control']=='60m' and r['date_scope']=='matched_centered_window':
            k='trailing' if r['tail_window_type']=='trailing' else 'centred'
            for x,y in [('level','rank_levels'),('change','rank_adjacent_changes')]:
                assert math.isclose(report['smoothed'][k+'_'+x],float(r[y]),abs_tol=1e-9)
    counts=list(rows('timing/counts.csv'))
    assert len(counts)==8
    for r in counts:
        assert r['class']==('A' if int(r['high'])<=6 else 'B')+('_old' if int(r['last'])<=2001 else '_new')
        assert int(r['n'])==int(r['agree'])>0
    report['age_cells']=counts
    report['strict_raw_last_value']=tail(last-30,30)
    assert report['strict_raw_last_value']==tail(last,0)
    (out/'timing_U20.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    return report

if __name__=='__main__':write(ROOT/'recomputed')
