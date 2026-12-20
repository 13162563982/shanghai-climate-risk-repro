"""U32 and U33. Numeric checks on project inputs and on published aggregates."""
from pathlib import Path
import csv, json, math, statistics as st
D=Path(__file__).resolve().parent
def read(f):
    with f.open(encoding='utf-8-sig') as stream:return list(csv.DictReader(stream))
def write(dest,root=D.parent):
    dest.mkdir(exist_ok=True,parents=True)
    names=['low_rise','mid_rise','high_rise','commercial']
    rows=read(D/'nodes.csv'); extra=read(D/'extensions.csv')
    assert (len(rows),len(extra))==(28,20)
    with (dest/'spec_flood.csv').open('w',encoding='utf8',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow('class depth_m feet_unadjusted unscaled scaled origin'.split())
        for i,key in enumerate(names):
            u=[r for r in rows if r['class']==key]
            v=[r for r in extra if r['class']==key]
            assert [float(r['depth_m']) for r in u+v]==[0,.3,.6,1.2,1.8,2.4,3,4,5,6,8,10]
            assert all(int(r['project_id'])==i+11 for r in u)
            last=-1.
            for r in u+v:
                h=float(r['depth_m'])
                s=float(r['ratio'])*.176 if h<=3 else float(r['scaled_ratio'])
                assert last<=s<=.176
                last=s
                w.writerow([key,h,format(h/.3048,'.8f'),format(s/.176,'.12g'),format(s,'.12g'),'node' if h<=3 else 'extension'])
    months=read(root/'cri/cri_monthly.csv')
    assert len(months)==372
    raw=[math.prod(float(row[k]) for k in 'HEVD') for row in months]
    cri=100*st.mean(raw[-12:])/st.mean(raw[:6])
    assert abs(cri-1377.741148)<.000001
    ranks=read(root/'timing/ranks.csv')[:115]
    assert ranks[-1]['month']=='2021-06-01'
    def r(k):
        y=[float(t[k+'_level']) for t in ranks]
        return [sorted(y).index(i)+.5*y.count(i)+.5 for i in y]
    cor=[st.correlation(r('climate'),r(k)) for k in ('trailing','centred','trailing_alt','centred_alt')]
    assert [round(x,4) for x in cor]==[.7209,.7726,.7158,.7516]
    sp=[round(112.8*x,2) for x in (.80,.90,.95,1.,1.05,1.10)]
    assert sp==[90.24,101.52,107.16,112.8,118.44,124.08]
    data=read(dest/'offset_current.csv')
    pairs=[]
    for s,lev in [('ref','zero'),('245','global50'),('585','global50')]:
        a,=[x for x in data if [x[k] for k in ('catalogue','start','scenario','treatment','level')]==['n10_s54','1945',s,'raw',lev]]
        op,cl=float(a['total']),float(a['C_total'])
        pairs.append([s,round(100*(1-cl/op),4),round(cl,3)])
    assert all(0<=e[1]<=100 and e[2]>0 for e in pairs)
    assert len(pairs)==3 and len(set(e[0] for e in pairs))==3
    result=dict(base6=st.mean(raw[:6]),raw_dec23=raw[-1],mean12=st.mean(raw[-12:]),cri=cri,rank115=cor,half_ms=sp,defence_cut_pct_residual_million=pairs)
    (dest/'spec_controls.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
if __name__=='__main__':write(D.parent/'recomputed')
