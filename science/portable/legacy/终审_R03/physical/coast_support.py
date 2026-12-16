"""Internal paired check of buildings entering/leaving positive water depth after shoreline replacement."""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
from compute import Engine, S2, S4, MAIN, VIEWS, cf, model

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--coast",required=True,type=Path)
    ap.add_argument("--out",required=True,type=Path)
    args=ap.parse_args();out=args.out.resolve()
    p=Engine(None,S4/"twl/ssp_event_twl.csv",S2/"assets/assets.parquet",None)
    old=p.distance;new=np.load(args.coast).astype(float)
    assert len(old)==len(new)
    current=pd.read_parquet(out/"cases/central/events.parquet").set_index(["catalog","scenario_id","profile","event_key"],verify_integrity=True)
    rows=[]
    for scenario in MAIN:
        code="hist" if scenario=="hist_replay" else "synth"
        w=p.water_group(code,scenario);cat=p.cats[code]
        years=w.parent_event_key.str[:4].to_numpy(int)
        for prof in model.PROFILES:
            def depth(level,dist,ix):
                return cf.compute_coastal_inundation_depth(level,p.elevation[ix],dist[ix],p.cfg,
                                 river_template=p.templates[prof][ix],defense_profile=p.profiles[prof])
            heights=w.TWL_m.to_numpy()
            support=np.flatnonzero((depth([heights.max()],old,slice(None))[0]>0)|(depth([heights.max()],new,slice(None))[0]>0))
            cells=p.a.dist[support]
            state={v:[np.zeros(len(support),bool),np.zeros(len(support),bool),np.zeros(16,int),np.zeros(16,int),0,0] for v in VIEWS}
            now=current.loc[(code,scenario,prof)].reindex(cat.keys)
            for start in range(0,len(w),16):
                end=min(len(w),start+16)
                before=depth(heights[start:end],old,support)>0
                after=depth(heights[start:end],new,support)>0
                np.testing.assert_array_equal(after.sum(axis=1),now.wet_buildings.iloc[start:end].to_numpy())
                for v,(limit,n) in VIEWS.items():
                    eligible=years[start:end]<=limit
                    b=before[eligible];a=after[eligible]; acc=state[v]
                    if not len(a):continue
                    enter=a&~b;leave=b&~a
                    acc[0]|=enter.any(axis=0);acc[1]|=leave.any(axis=0)
                    acc[2]+=np.bincount(cells,weights=enter.sum(axis=0),minlength=16).astype(int)
                    acc[3]+=np.bincount(cells,weights=leave.sum(axis=0),minlength=16).astype(int)
                    acc[4]+=int(enter.any(axis=1).sum());acc[5]+=int(leave.any(axis=1).sum())
            for v,(a,b,na,nb,ea,eb) in state.items():
                for j,dist in enumerate(p.a.districts):
                    rows.append(dict(view=v,catalog=code,scenario_id=scenario,profile=prof,district=dist,
                             buildings_wet_only_with_OSM=int((a&(cells==j)).sum()),
                             buildings_wet_only_with_legacy=int((b&(cells==j)).sum()),
                             event_building_entries=int(na[j]),event_building_exits=int(nb[j])))
            print(code,scenario,prof,flush=True)
    pd.DataFrame(rows).to_csv(out/"shoreline_wet_footprint_switch.csv",index=False)

if __name__=="__main__":main()
