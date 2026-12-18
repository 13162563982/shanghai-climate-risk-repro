"""Author-side rerun of R05 kappa under the frozen +1 m stage stress."""
from pathlib import Path
from types import SimpleNamespace
import sys,os,csv,io,gzip,hashlib,time,json
J=Path(__file__).absolute().parent
R=J.parents[3]
N=J.parent
sys.path[:0]=[str(R/'portable/legacy/终审_R03/release/environment'),str(R/'programs'),str(N)]
import sitecustomize
import numpy as np
import pandas as pd
from upgrade_losses import Replay, cache_input
from upgrade_vulnerability import _evaluate,WIND_HALF
from kappa_scan import class_scan,PROFILE_NAMES,CATALOGUES
from river_curve_compare import SCENARIO
from physical import DISTRICT_NAMES
assert os.environ.get('R05_NETWORK')=='disabled'
tic=time.monotonic()
W=R/'model_upgrade/run'
U=R/'work/closure-cold-author/upstream'
r=Replay(SimpleNamespace(work=W,upstream=U))
a=r.assets
T=25.7
cube=(np.maximum(0,np.arange(181)-T)[None,:]/(WIND_HALF[:,None]-T))**3
tbl=cube/(1+cube)
use=a.domains[4][0]
D=class_scan()
K=np.array([[v['kappa_'+g] for g in ('low','mid','high','nonres')] for v in D])
dnames=[str(n) for n in r.dataset.districts]
assert len(dnames)==16
out=J/'interaction'
out.mkdir(exist_ok=True)
def loss(w,h,ii,k):
    return _evaluate(w[ii],h[ii],a.district[ii],a.use[ii],use[ii],a.floor_cost[ii],
        a.floors[ii],a.new_class[ii],a.old_class[ii],a.p_old[ii],a.ss_class[ii],
        a.theta[ii],a.zero_delta[ii],k,True,0,1.,T,tbl,False,.10)[:,:,3].sum(axis=1)
rows=[]
maxerr=0.
cells=0
for cat in CATALOGUES:
    tr, winds, idx=cache_input(W/'winds',cat)
    ev=[str(t.sid) for t in tr.data]
    def frozen(key,extra=[]):
        q=pd.read_parquet(W/'loss'/f'{key}_{cat}.parquet')
        return q[(q.scenario_id==SCENARIO[cat])&(q.method=='stage_higher_1m')].set_index(['event_key','profile']+extra).sort_index()
    city=frozen('event')
    district=frozen('district',['district'])
    for i,event in enumerate(ev):
        wind=winds[i,idx]
        for p,pn in PROFILE_NAMES.items():
            c=city.loc[event,pn]
            dv=district.loc[(event,pn),:].reindex(dnames)
            # District source contains all sixteen districts for every event/profile.
            assert dv.total.notna().all()
            stage=float(c.TWL_m)
            h=r.depths(np.full(len(r.sites),stage),stage,'connected',p)
            assert int(np.count_nonzero(h[a.use<4]>0))==c.wet_buildings
            np.testing.assert_allclose(float(dv.total.sum()),c.total,rtol=1e-11,atol=.01)
            act=np.flatnonzero((h>=.1)&(wind>T)&(use>0))
            base=loss(wind,h,act,K[0]) if len(act) else np.zeros(16)
            err=float(np.max(np.abs(base-dv.interaction.to_numpy())))
            maxerr=max(maxerr,err)
            np.testing.assert_allclose(base,dv.interaction.to_numpy(),rtol=1e-10,atol=.01)
            cells+=16
            if len(act):
                for q,k in zip(D[1:],K[1:]):
                    delta=loss(wind,h,act,k)-base
                    assert np.min(delta)>=-1e-8
                    for j in np.flatnonzero(delta>0):
                        rows.append([cat,event,p,q['config'].replace('baseline','legacy_vector'),
                                     DISTRICT_NAMES[dnames[j]],format(delta[j],'.17g')])
        if (i+1)%150==0:print(cat,i+1,flush=True)
    print(cat,len(ev),'completed',flush=True)
with (out/'stress_extra.csv.gz').open('wb') as fb:
    with gzip.GzipFile(fileobj=fb, mode='wb',filename='',mtime=0,compresslevel=8) as fp:
        with io.TextIOWrapper(fp,encoding='utf8',newline='') as txt:
            wr=csv.writer(txt,lineterminator='\n')
            wr.writerow('track event_key profile config district extra_cny'.split())
            wr.writerows(rows)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
inputs=[R/'programs'/n for n in ('upgrade_losses.py','upgrade_vulnerability.py','upgrade_inundation.py')]+[
    U/'results/cold/assets/assets.parquet',W/'flood/asset_routes.npz',W/'flood/sites.csv',N/'kappa_scan.py',R/'programs/physical.py']
for c in CATALOGUES:
    inputs += [W/'loss'/f'{s}_{c}.parquet' for s in ('event','district')]
    inputs += [W/'winds'/c/n for n in ('tracks.pkl','wind.hdf5','asset_wind_index.npy')]
rec=dict(status='passed',rows=len(rows),zero_kappa_district_event_profile_checks=cells,maximum_zero_kappa_difference_cny=maxerr,
    seconds=round(time.monotonic()-tic,2),inputs={p.relative_to(R).as_posix():sha(p) for p in inputs},
    output_sha256=sha(out/'stress_extra.csv.gz'))
(J/'stress_receipt.json').write_text(json.dumps(rec,ensure_ascii=False,indent=2)+'\n','utf8')

