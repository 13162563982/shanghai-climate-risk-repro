"""Check arrival changes while retaining original event identities in all existing monthly arrivals."""
from pathlib import Path
from scipy.stats import poisson
import numpy as np
import pandas as pd
import rate_sensitivity as analysis
u=analysis.u
HERE=Path(__file__).resolve().parent
OUT=HERE/'paired'
OUT.mkdir(exist_ok=True)
analysis.HERE=OUT
class NestedArrival(analysis.Stress):
    def sample(self,scenario,months,rate,shift):
        if self.rate==1.:return super().sample(scenario,months,rate,shift)
        k=u.k
        c=self.catalog
        original=c.sample(scenario,months,1.,0.)
        loss=original.copy()
        count_u=k.rng(11).uniform(size=(1000,months))
        sev0=c.values[k.IDS['baseline']].to_numpy()
        sev1=c.values[k.IDS[scenario]].to_numpy()
        for m in range(1,13):
            eligible=np.where(c.month==m)[0]
            if not len(eligible):continue
            unit=len(eligible)*c.freq
            u_month=count_u[:,m-1::12]
            base=poisson.ppf(u_month,unit).astype(int)
            more=poisson.ppf(u_month,unit*self.rate).astype(int)
            extra=more-base
            assert extra.min()>=0
            flat=np.repeat(np.arange(extra.size),extra.ravel())
            path,year=np.unravel_index(flat,extra.shape)
            t=year*12+m-1
            ids=k.rng(1020+m).choice(eligible,len(flat),replace=True)
            frac=(t//12+1)/(months//12)
            np.add.at(loss,(path,t),(1-frac)*sev0[ids]+frac*sev1[ids])
        assert np.all(loss>=original)
        return loss
analysis.Stress=NestedArrival
analysis.main()
receipt=OUT/'receipt.json'
import json
r=json.loads(receipt.read_text(encoding='utf8'))
r['inputs'][Path(__file__).relative_to(analysis.ROOT).as_posix()]=analysis.sha(Path(__file__))
r['scope']='Poisson inverse-CDF counts share the original uniform draws. Baseline event IDs are preserved and extra monthly IDs are drawn independently. Other cases unchanged.'
receipt.write_text(json.dumps(r,indent=2,ensure_ascii=False)+'\n',encoding='utf8')
paths=pd.read_csv(OUT/'rate_paths.csv.gz')
for sc in ('ssp245','ssp585'):
    a=paths.loc[(paths.scenario==sc)&(paths.test=='primary')]
    b=paths.loc[(paths.scenario==sc)&(paths.test=='arrival_only')]
    assert (b.CRI.to_numpy()>=a.CRI.to_numpy()-1e-10).all()
    print(sc,'strictly positive endpoint change',sum(b.CRI.to_numpy()>a.CRI.to_numpy()+1.e-6))
