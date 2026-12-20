"""Reaggregate the spatial-support sensitivity in Supplementary Table U75."""
from pathlib import Path
import csv, json, hashlib, math
ROOT=Path(__file__).resolve().parent
def check(ok,message):
    if not ok:
        raise ValueError(message)
def read(key):
    path=ROOT/(key+'.csv')
    hashes=json.loads((ROOT/'input_checksums.json').read_text('utf-8'))
    check(hashlib.sha256(path.read_bytes()).hexdigest()==hashes[key],'Changed source: '+key)
    with path.open(encoding='utf-8',newline='')as f:
        return list(csv.DictReader(f))
def selected(rows,key,value,field,expected):
    a=sorted([row for row in rows if row[key]==value],key=lambda x:x[field])
    check([x[field] for x in a]==expected,'Unexpected support or duplicate rows: '+value)
    return a
def year_range(lo,hi):
    return [str(n) for n in range(lo,hi+1)]
def compute():
    result={}
    a=read('cell_summary')
    check(len(a)==124,'Annual group count')
    for key in ['wind_mps','precip_mm','tmax_C','sla_m']:
        sub=selected(a,'series',key,'year',year_range(1993,2023))
        count={int(x['original_cells'])for x in sub}
        new={int(x['interior_cells'])for x in sub}
        check(len(count)==len(new)==1 and 0<min(new)<min(count),'Invalid sample size')
        n=sum(int(x['months'])for x in sub)
        check(n==372,'Expected 372 months')
        result[key]=[min(count),min(new),math.fsum(float(x['sum_abs_difference'])for x in sub)/n]
    b=read('cri_windows')
    check(len(b)==72,'Monthly endpoint support')
    dates=['1993-%02d'%j for j in range(1,7)]+['2023-%02d'%j for j in range(1,13)]
    anchor=None
    for name in ['raw','sla_d19','weather_interior','both']:
        sub=selected(b,'definition',name,'date',dates)
        unchanged=[[float(z[k])for k in ('E','V','D')]for z in sub]
        if anchor is None:anchor=unchanged
        check(anchor==unchanged,'Unexpected change in E, V or D')
        terms=[math.prod(float(z[k]) for k in ('H','E','V','D'))for z in sub]
        check(min(terms)>0,'Non-positive CRI input')
        result['CRI_'+name]=100*(math.fsum(terms[6:])/12)/(math.fsum(terms[:6])/6)
    c=read('annual_sums')
    check(len(c)==396,'Catalogue-year support')
    for catalogue in ['native','hourly','n10_s54']:
        pool=[z for z in c if z['catalogue']==catalogue]
        baseline=None
        m=11 if catalogue=='n10_s54' else 1
        for kind in ['raw','sla_d19','none']:
            sub=selected(pool,'treatment',kind,'year',year_range(1980,2023))
            check(all(int(z['tracks_per_family'])==m for z in sub),'Bad family weight')
            check(sum(int(z['member_count'])for z in sub)==59*m,'Parent count')
            wind=math.fsum(float(z['wind_cny'])for z in sub)/(44*m)
            water=math.fsum(float(z['attributed_water_cny'])for z in sub)/(44*m)
            if baseline is None:baseline=wind
            check(wind==baseline and wind>0 and water>=0,'Inconsistent wind or water losses')
            result[catalogue+'_'+kind]=[wind,water,100*wind/(wind+water)]
    return result
def write(dest):
    values=compute()
    dest=Path(dest)
    dest.mkdir(exist_ok=True,parents=True)
    (dest/'spatial_support_U75.json').write_text(json.dumps(values,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print('Reaggregated U75 from year sums and monthly components.')
if __name__=='__main__':
    write(ROOT.parent/'recomputed')

