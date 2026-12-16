"""Offline reaggregation of paired index sensitivities."""
import csv,gzip,hashlib,json,math,statistics
from collections import defaultdict
from pathlib import Path
HERE=Path(__file__).resolve().parent
OUT=HERE/'recomputed'
def run():
    fn=HERE/'rate_paths.csv.gz'
    if hashlib.sha256(fn.read_bytes()).hexdigest()!=json.loads((HERE/'checksums.json').read_text(encoding='utf8'))[fn.name]:
        raise ValueError('SHA-256 mismatch for '+fn.name)
    panel=defaultdict(dict)
    with gzip.open(fn,'rt',encoding='utf8',newline='') as f:
        for row in csv.DictReader(f):
            sc,condition,i=row['scenario'],row['test'],int(row['path'])
            if row['seed']!='42' or row['n_paths']!='500' or i in panel[sc,condition]:
                raise ValueError('Unexpected path configuration')
            panel[sc,condition][i]=tuple(float(row[k]) for k in ('CRI','HSI','HSI_rematched'))
    if len(panel)!=11:raise ValueError('Expecting 11 settings')
    rows=[]
    for (sc,condition),obs in panel.items():
        if set(obs)!=set(range(1,501)):raise ValueError('Invalid path support')
        if not all(v[1]==panel[sc,'primary'][i][1] for i,v in obs.items()):raise ValueError('Fixed housing assignment changed')
        if condition=='arrival_only' and not all(v[0]>=panel[sc,'primary'][i][0]-1e-8 for i,v in obs.items()):
            raise ValueError('Invalid nested arrival comparison')
        if condition=='old_drift_only' and sc=='ssp585' and obs!=panel[sc,'primary']:raise ValueError('High drift identity failed')
        c,h,re=zip(*obs.values())
        if sorted(h)!=sorted(re):raise ValueError('Housing marginal changed')
        med=statistics.median
        rows.append(dict(scenario=sc,test=condition,CRI_p50=med(c),HSI_p50=med(h),
            CCHI_p50=med(math.sqrt(x*y) for x,y in zip(c,h)),CCHI_rematched_p50=med(math.sqrt(x*y) for x,y in zip(c,re))))
    baseline=next(x['CCHI_p50'] for x in rows if x['scenario']=='baseline')
    for x in rows:
        for k in ('CCHI_p50','CCHI_rematched_p50'):
            x[k+'_same_year_pct']=100*(x[k]/baseline-1.)
    OUT.mkdir(exist_ok=True)
    with (OUT/'rate_sensitivity.csv').open('w',encoding='utf8',newline='') as f:
        out=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        out.writeheader()
        out.writerows(rows)
    print('Verified 11 settings with 500 paths each.')
if __name__=='__main__':run()
