"""Matched curve × propagation × wind-onset contrasts, no runoff or depth amplification."""
from argparse import ArgumentParser
from pathlib import Path
import numpy as np
import pandas as pd
from numba import njit
from upgrade_losses import Replay, cache_input, replay_constants
from upgrade_vulnerability import _band, _legacy_rate, LOCAL_RATES, WIND_HALF
from physical import DISTRICT_NAMES


@njit(cache=True)
def block(wind, h, use, value, fl, district, cls, theta, new, old, prob):
    out=np.zeros((3,3,16,3))
    for i in range(len(h)):
        if use[i]>=4 or (h[i]<.1 and wind[i]<=23.):
            continue
        fractions=np.zeros(3)
        if h[i]>=.10:
            fractions[0]=LOCAL_RATES[use[i],_band(h[i])]*min(fl[i],2. if h[i]>3. else 1.)/fl[i]
            fractions[1]=theta[i]*_legacy_rate(h[i],cls[i])
            fractions[2]=fractions[1]/.176
        for tid,level in enumerate((23.,25.7,28.5)):
            w=0.
            if wind[i]>level:
                xn=((wind[i]-level)/(WIND_HALF[new[i]]-level))**3
                xo=((wind[i]-level)/(WIND_HALF[old[i]]-level))**3
                w=(1-prob[i])*xn/(1+xn)+prob[i]*xo/(1+xo)
            for k in range(3):
                out[tid,k,district[i],0]+=value[i]*w
                out[tid,k,district[i],1]+=value[i]*fractions[k]
                out[tid,k,district[i],2]-=value[i]*w*fractions[k]
    return out


def generate(args):
    r=Replay(args)
    a=r.assets
    out=args.work/"factorial"
    out.mkdir(parents=True,exist_ok=True)
    district=[]
    for name in ("native","hourly","n10_s54"):
        tracks,v,index=cache_input(r.winds,name)
        snap=r.cf.compute_surge_for_tracks(tracks,*replay_constants(r.engine.cfg),label=name)
        parent_year=snap.event_id.str.slice(0,4).astype(int).to_numpy()
        sla=np.array([r.sla.get((yr,mo),0.) for yr,mo in zip(snap.event_year,snap.event_month)])
        stage=snap.S_IB_m.to_numpy()+snap.S_wind_m.to_numpy()+sla
        count=11 if name=="n10_s54" else 1
        cat="expanded" if count==11 else name
        portfolio=a.domains[4][1].sum(axis=1)
        for depth_type in ("connected","legacy"):
            values=np.empty((len(stage),3,3,16,3))
            for i,m in enumerate(stage):
                h=r.depths(np.full(len(r.sites),m),m,depth_type,"A")
                values[i]=block(v[i,index],h,a.use,a.value,a.floors,a.district,
                    a.ss_class,a.theta,a.new_class,a.old_class,a.p_old)
            for start in (1945,1980,1995):
                take=(parent_year>=start)&(parent_year<=2023)
                annual=values[take].sum(axis=0)/(count*(2024-start))
                for i,t in enumerate((23.,25.7,28.5)):
                    for k,curve in enumerate(("Tu","legacy_scaled","legacy_unscaled")):
                        for j,zone in enumerate(r.dataset.districts):
                            wind,base,overlap=annual[i,k,j]
                            district.append(dict(catalogue=cat,start_year=start,propagation=depth_type,
                                onset=t,curve=curve,district=DISTRICT_NAMES[zone],exposure=portfolio[j],
                                wind=wind,base_surge=base,overlap=overlap,surge=base+overlap,total=wind+base+overlap))
            print(cat,depth_type,flush=True)
    df=pd.DataFrame(district)
    keys=["catalogue","start_year","propagation","onset","curve"]
    df["relative"]=df.total/df.exposure*1000
    for k in ("total","relative"):
        df[k+"_rank"]=df.groupby(keys)[k].rank(ascending=False,method="min").astype(int)
    c=df.groupby(keys)[["wind","base_surge","overlap","surge","total"]].sum().reset_index()
    c["wind_share"]=c.wind/c.total
    primary=pd.read_csv(args.work/"tables/city.csv").query(
        "method=='primary' and profile=='A' and scenario in ['hist_replay','present_2023_baseline']"
        " and (catalogue!='expanded' or (seed==54 and perturbed_members==10))")
    ref=c.query("curve=='Tu' and onset==25.7 and propagation=='connected'").merge(
        primary,on=["catalogue","start_year"],validate="one_to_one")
    assert len(ref)==9 and len(c)==162 and len(df)==2592
    for k in ("wind","surge","total"):
        np.testing.assert_allclose(ref[k+"_x"],ref[k+"_y"],rtol=1e-10,atol=.001)
    paired=c.pivot(index=keys[1:],columns="catalogue",values="wind_share").reset_index()
    paired["change_pp"]=100*(paired.expanded-paired.native)
    paired["crosses_half"]=(paired.native<.5)&(paired.expanded>.5)
    for title,table in (("district",df),("city",c),("paired",paired)):
        table.to_csv(out/(title+".csv"),index=False,float_format="%.12g")
    print(paired.groupby("start_year").agg({"crosses_half":"sum","change_pp":["min","max"]}))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--upstream",type=Path,required=True)
    generate(p.parse_args())
