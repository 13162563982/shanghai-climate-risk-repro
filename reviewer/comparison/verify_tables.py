"""Rebuild the reader tables from transcribed facts and simulated native events."""
from pathlib import Path
from collections import defaultdict,Counter
from statistics import mean
import csv,gzip,json,math,io
D=Path(__file__).resolve().parent

def read(p):
    with (gzip.open if p.suffix=='.gz' else open)(p,'rt',encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))

def generate(root,out,freeze=False):
    out=Path(out)
    out.mkdir(exist_ok=True,parents=True)
    def save(name,records):
        stream=io.StringIO(newline='')
        w=csv.DictWriter(stream,fieldnames=list(records[0]),lineterminator='\n')
        w.writeheader()
        for r in records:
            w.writerow({k:format(x,'.12g') if isinstance(x,float) else x for k,x in r.items()})
        b=stream.getvalue().encode('utf-8-sig')
        (out/name).write_bytes(b)
        if freeze:(D/name).write_bytes(b)
        elif (D/name).read_bytes()!=b:raise ValueError('Comparison mismatch: '+name)
    cat=next(x for x in json.loads((root/'manifest.json').read_text('utf8'))['catalogues'] if x['name']=='native')
    profiles={'nodef':'A','coastal_crest_only':'B','full_defence':'C'}
    cfg={str(i):profiles[x[5]] for i,x in enumerate(cat['configurations']) if x[3:5]==['hist_replay','primary']}
    assert len(cfg)==3 and cat['members_per_family']==1
    events={};tot=defaultdict(float)
    for r in read(root/cat['event_path']):
        y=int(r['year'])
        if r['configuration'] not in cfg or y<1995 or y>2023:continue
        k=cfg[r['configuration']];sid=r['event_key']
        net=(float(r['base_surge'])+float(r['interaction']))/1e6
        assert (sid,k) not in events and int(r['parent_year'])==y and abs(float(r['total'])-float(r['wind'])-net*1e6)<.01
        events[sid,k]=net,float(r['wind'])/1e6,int(float(r['wet_buildings']))
        tot[y,k]+=net
    assert len(events)==105
    annual=[];storms=[];stages=[]
    def valued(x):return None if x=='' else float(x)
    def adjust(v,y):return None if v is None else v*factor[y]
    factor={int(r['year']):float(r['cpi_ratio']) for r in read(root/'trace/replay.csv')}
    # Annual amounts in bulletin units. Inferred zeros come from all-marine rows.
    raw={1997:6,2000:1.4,2002:.02,2004:.14,2005:17.28,2011:.12,2012:.06,2013:0,2014:0,2015:.05,2016:0,2017:0,2018:.54,2019:.03,2020:0,2021:5147.39,2022:73.68,2023:0}
    src={int(r['year']):r for r in read(root/'data/bulletin.csv')}
    for y in range(1995,2024):
        r=src[y];v=raw.get(y);u=100000000 if y<2020 else 10000
        status='missing' if v is None else 'positive' if v else 'inferred_zero' if 'inferred' in r['scope'] else 'direct_zero'
        obs=adjust(None if v is None else v*u/1e6,y)
        assert (obs is None and not r['amount']) or abs(obs-float(r['amount'])/1e6)<1e-8
        item=dict(year=y,status=status,source_value=v,source_unit_CNY=u if v is not None else None,cpi_2019_over_year=factor[y],reported_million_2019_CNY=obs)
        for k in 'ABC':
            item[k+'_surge_million_2019_CNY']=tot[y,k]
            item[k+'_minus_report_million_2019_CNY']=None if obs is None else tot[y,k]-obs
        annual.append(dict(**item,scope=r['scope'],source_url=r['source_url'],locator=r['source_locator']))
    assert Counter(r['status'] for r in annual)==dict(positive=12,direct_zero=1,inferred_zero=5,missing=11)
    save('annual.csv',annual)
    reports={}
    for r in read(D/'reported_events.csv'):
        y=int(r['year']);key=r['sid'];name=r['storm']
        v=valued(r['reported_nominal_million_CNY']);obs=adjust(v,y);reports[name]=obs
        a,w,wet=events[key,'A']
        assert key.startswith(str(y)) and all(events[key,k][1]==w for k in 'BC')
        storms.append(dict(year=y,storm=name,sid=key,status='no_separate_entry' if v is None else 'reported',
            reported_nominal_million_CNY=v,reported_million_2019_CNY=obs,
            wind_million_2019_CNY=w,A_surge_million_2019_CNY=a,B_surge_million_2019_CNY=events[key,'B'][0],
            C_surge_million_2019_CNY=events[key,'C'][0],A_wet_centres=wet,reported_damaged_rooms=r['damaged_rooms'],
            A_annual_surge_share_pct=100*a/tot[y,'A'],source_url=src[y]['source_url'],locator=r['locator']))
    assert len(storms)==8 and len(reports)==8 and sum(v is None for v in reports.values())==2
    assert [r['A_wet_centres'] for r in storms[:2]]==[1,522] and [r['reported_damaged_rooms'] for r in storms[:2]]==['15600','765']
    assert abs(reports['Matsa']+reports['Khanun']-adjust(1728,2005))<1e-7
    assert abs(reports['In-fa']+adjust(.047,2021)-adjust(51.4739,2021))<1e-7
    assert abs(sum(r['A_annual_surge_share_pct'] for r in storms if r['storm'] in ('Ampil','Rumbia'))-99.994619)<1e-6
    save('events.csv',storms)
    cfd={r['name']:r for r in read(root/'transfer/cfdid.csv')}
    for r in read(root/'transfer/events.csv'):
        name=r['name'];k=r['profile'];sid=r['event'];cm=int(r['cm'])
        base,w,wet=events[sid,k];net=float(r['surge'])/1e6
        if cm==0:assert abs(net-base)<1e-8 and int(r['wet'])==wet
        item=dict(storm=name,sid=sid,profile=k,offset_cm=cm,stage_m=float(r['level']),wet_centres=r['wet'],first_band=r['band1'],
                  wind_million_2019_CNY=w,report_million_2019_CNY=reports[name])
        for col in ('gross','deduction','surge','coast','river','tie','district_surge'):
            item[col+'_million_2019_CNY']=float(r[col])/1e6
        stages.append(dict(**item,lead_district=r['lead_district'],CFDID=cfd[name]['record_id'],CFDID_nominal_million_CNY=cfd[name]['nominal_million_CNY']))
    assert len({(r['sid'],r['profile'],r['offset_cm']) for r in stages})==len(stages)==54
    save('stages.csv',stages)
    stats=[]
    for lo,hi in [(1995,2023),(1995,2014),(2015,2023)]:
        for k in 'ABC':
            kept=[r for r in annual if lo<=r['year']<=hi and r['status']!='missing']
            obs=[r['reported_million_2019_CNY'] for r in kept]
            err={r['year']:r[k+'_minus_report_million_2019_CNY'] for r in kept}
            ss=sum(e**2 for e in err.values());peak=max(err,key=lambda y:abs(err[y]))
            stats.append(dict(start=lo,end=hi,profile=k,n=len(kept),bias_million_2019_CNY=mean(err.values()),rmse_million_2019_CNY=math.sqrt(ss/len(kept)),
                              R2=1-ss/sum((v-mean(obs))**2 for v in obs),peak_year=peak,peak_sse_pct=100*err[peak]**2/ss))
    assert abs(stats[0]['rmse_million_2019_CNY']-669.030106)<1e-6 and abs(stats[6]['R2']+280.136323)<1e-6
    save('scores.csv',stats)

def write(out):
    generate(D.parent,out)
if __name__=='__main__':write(D.parent/'recomputed')
