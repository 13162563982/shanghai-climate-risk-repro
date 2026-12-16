"""Compute event losses for every defence and SSP from joined building, wind and water inputs.

The fixed building portfolio is reconstructed retrospectively. Parent IDs and observation
years define which event families may enter the 2023-12 event-support comparison.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SHANGHAI_PROJECT", HERE.parents[1])).resolve()
MF = ROOT / "planner-executor-documentations/manifests"
S1, S2, S3, S4 = [MF / ("S%d-direct-R01" % n) for n in range(1, 5)]
sys.path.insert(0, str(S2/"engine"))
sys.path.insert(0, str(S1/"candidate_code/Climate"))
import model
from scenarios import CATEGORIES, scenarios
import climate_functions as cf

MAIN = ["hist_replay", "present_2023_baseline", "ssp245_ar6_primary", "ssp585_ar6_primary"]
COMP = ["wind", "base_surge", "interaction", "total"]
VIEWS = {"asof": (2023,79), "full": (2025,81)}

def sha(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def signature(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def dump(p,obj):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf8")
    os.replace(tmp,p)

def cases(decision):
    par=decision["selected_parameters"]
    half,scale=par["wind_half_multiplier"],par["surge_scale"]
    if not (0.95<=half<=1.05 and .10<=scale<=.30):
        raise ValueError("Parameter decision is outside the S3 protocol")
    old=scenarios(ROOT)
    primary=dict(old["primary"], half=half, scale=scale)
    result={"central":primary}
    for row in json.loads((ROOT/"config/sensitivity_sweep.json").read_text(encoding="utf-8-sig"))["sweeps"]:
        key=row["id"]
        kind={"SURGE_MDR_CALIBRATION_SCALE":"scale","TC_V_HALF_BASE_SCALE":"half",
              "TC_IMPACT_V_THRESH":"threshold","GAMMA_SVI":"legacy_gamma"}.get(key)
        if kind is None and not key.startswith("V_HALF_ADJ_"):
            continue
        for i,val in enumerate(row["values"]):
            c=primary.copy()
            if kind:
                c[kind]=val
            else:
                adj=list(c["adj"])
                adj[CATEGORIES.index(key.removeprefix("V_HALF_ADJ_"))]=val
                c["adj"]=adj
            result[f"{key}__{i}"]=c
    # Use the S2 named behavioural changes, applying their differences relative
    # to the scientific centre to the current S3 decision.
    for key,case in old.items():
        delta={k:v for k,v in case.items() if v!=old["primary"][k]}
        if key.startswith("joint_"):
            delta["scale"]=case["scale"]
        result[key]=dict(primary,**delta)
    result["SVI_direct_zero"]=dict(primary,legacy_gamma=0.)
    return result

class WindInputs(model.Locked):
    def __init__(self,cold):
        super().__init__()
        self.cold=cold

    def source(self,name):
        if self.cold and name=="building_skeleton.parquet":
            path=self.cold/"exposure/Climate/output/intermediate"/name
            self.hashes["exposure/"+name]=sha(path)
            return path
        if self.cold and name.startswith("haz_TC_"):
            path=self.cold/"wind"/name
            self.hashes["wind/"+name]=sha(path)
            return path
        return super().source(name)

class Engine:
    def __init__(self,coast,water,assets,cold):
        self.lock=WindInputs(cold)
        self.a=model.Buildings(self.lock,assets)
        a=self.a
        geo=pd.read_parquet(S1/"T06/asset_index.parquet",columns=["building_id","elevation_m","coast_distance_m"]).set_index("building_id",verify_integrity=True)
        np.testing.assert_array_equal(geo.index,a.b.index)
        self.elevation=geo.elevation_m.to_numpy(float)
        if cold:
            raw=cold/"exposure/Climate/output/intermediate/building_elevation.npy"
            current=np.load(raw).astype(float)
            np.testing.assert_array_equal(current,self.elevation)
            self.elevation=current
            self.lock.hashes["exposure/building_elevation.npy"]=sha(raw)
        self.distance=(geo.coast_distance_m.to_numpy(float) if coast is None else np.load(coast).astype(float))
        if self.distance.shape!=self.elevation.shape or not np.all(np.isfinite(self.distance)&(self.distance>=0)):
            raise ValueError("Invalid shoreline distance vector")
        spec=importlib.util.spec_from_file_location("profile_config",S1/"candidate_code/Climate/00_config.py")
        self.cfg=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.cfg)
        if cold:
            self.cfg.S1_TEMPLATE_DIR=cold/"templates"
            for n in ("template_contract.json","osm_nodef.npy","huangpu_template_primary.npy"):
                self.lock.hashes["templates/"+n]=sha(self.cfg.S1_TEMPLATE_DIR/n)
        self.profiles={p:cf.s1_profile(p) for p in model.PROFILES}
        self.templates={p:cf.load_s1_template(self.cfg,d,a.b.reset_index()) for p,d in self.profiles.items()}
        self.water=pd.read_csv(water,float_precision="round_trip")
        self.meta=pd.read_csv(S3/"catalog/catalog_events.csv").set_index(["catalog","event_key"],verify_integrity=True)
        self.cats={k:model.Catalogue(k,a,self.lock) for k in ("hist","synth")}
        self.banks={}
        self.cases_science={}

    def water_group(self,code,scenario,policy="outside_zero",slr=None):
        cat=self.cats[code]
        df=self.water[self.water.scenario_id.eq(scenario)&self.water.catalog.eq(code)&self.water.SLA_policy.eq(policy)].set_index("event_key",verify_integrity=True).loc[cat.keys].copy()
        if slr is not None:
            df["SLR_m"]=slr
        df["TWL_m"]=df.S_IB_m+df.S_wind_raw_m*df.tc_intensity_factor**2+df.SLA_used_m+df.SLR_m+df.astronomical_tide_m
        meta=self.meta.loc[code].loc[cat.keys]
        np.testing.assert_array_equal(df.parent_event_key,meta.parent_event_key)
        return df

    def bank(self,water,profile,shift):
        dp=dict(self.profiles[profile])
        if shift and profile=="full_defence":
            for field in ("huangpu_trigger_twl_m","huangpu_reference_twl_m","huangpu_full_response_twl_m"):
                dp[field]+=shift
        heights=water.TWL_m.to_numpy()
        key=(heights.tobytes(),tuple(dp.items()))
        if key in self.banks:
            return self.banks[key]
        def depth(h,ix):
            return cf.compute_coastal_inundation_depth(h,self.elevation[ix],self.distance[ix],self.cfg,
                                        river_template=self.templates[profile][ix],defense_profile=dp)
        upper=depth([heights.max()],slice(None))[0]
        support=np.flatnonzero(upper>0).astype("int32")
        wet=np.zeros(len(water),dtype="int64")
        maxh=np.zeros(len(water))
        ids=[];values=[]
        if len(support):
            for start in range(0,len(water),16):
                end=min(start+16,len(water))
                h=depth(heights[start:end],support)
                rr,cc=np.nonzero(h)
                wet[start:end]=np.bincount(rr,minlength=end-start)
                maxh[start:end]=h.max(axis=1)
                ids.append(support[cc]); values.append(h[rr,cc])
            ids=np.concatenate(ids); values=np.concatenate(values)
        else:
            ids=np.empty(0,dtype="int32"); values=np.empty(0)
        ends=np.cumsum(wet)
        out=SimpleNamespace(starts=ends-wet,ends=ends,ids=ids,h=values,wet=wet,highest=maxh,
                            unique=len(support),trigger=dp["huangpu_trigger_twl_m"])
        self.banks[key]=out
        return out

    def evaluate(self,case,code,scenario,water,shift=0.,details=False):
        a=self.a;cat=self.cats[code]
        ft,floors=a.area(case)
        value=a.valuations(case,ft,floors)
        nw,ow,sg,pold,theta=a.vulnerability(case,floors)
        factor=water.tc_intensity_factor.iloc[0]
        base=cat.velocity_nodes
        try:
            cat.cache={}
            cat.velocity_nodes=base*factor
            table=cat.wind_table(a,case)
        finally:
            cat.velocity_nodes=base;cat.cache={}
        wind=model.grouped_wind(a,cat,table,nw,ow,pold,value)
        activation=None
        if details:
            active=(value>0).astype(float)
            activation=model.grouped_wind(a,cat,(table>0).astype(float),nw,ow,pold,active).sum(axis=1)
        exposure=np.bincount(a.grp,weights=value,minlength=model.DOMAIN_COUNT).reshape(16,6,2).sum(axis=2)
        multiplier=np.repeat(a.adj_mean,12)[None,:] if case["modifier"] else 1.
        rows=[];district=[];detail=[]
        meta=self.meta.loc[code].loc[cat.keys]
        for profile in model.PROFILES:
            bank=self.bank(water,profile,shift)
            if len(bank.ids):
                base_surge,coupled,_=model.wet_kernel(bank.starts,bank.ends,bank.ids,bank.h,np.arange(cat.n),
                    cat.cent_idx,cat.velocity_idx,table,nw,ow,pold,sg,theta,a.delta,np.asarray(case["kappa"]),
                    a.grp,a.use,floors,value,a.ss_x,a.ss_y,case["scale"]/.176,case["family"]=="tu")
            else:
                base_surge=coupled=np.zeros_like(wind)
            arrays=[(x*multiplier).reshape(cat.n,16,6,2).sum(axis=3) for x in (wind,base_surge,coupled-base_surge,wind+coupled)]
            city=pd.DataFrame({name:y.sum(axis=(1,2)) for name,y in zip(COMP,arrays)})
            city["residential_loss"]=arrays[-1][:,:,0].sum(axis=1)
            city["residential_exposure"]=exposure[:,0].sum()
            city["exposure"]=exposure.sum()
            city["year"]=cat.years;city["month"]=cat.months;city["event_key"]=cat.keys
            city["parent_event_key"]=meta.parent_event_key.to_numpy()
            city["parent_year"]=city.parent_event_key.str[:4].astype(int)
            city["member_id"]=meta.member_id.to_numpy()
            city["frequency"]=water.frequency.to_numpy()
            city["profile"]=profile;city["catalog"]=code;city["scenario_id"]=scenario
            alpha=np.array([a.alpha.get(int(y),1.) for y in cat.years])
            gamma=case.get("legacy_gamma",.15)
            district_arrays=[x.sum(axis=2) for x in arrays]
            city["legacy_adjusted_total"]=np.einsum("ed,d->e",district_arrays[-1],1+gamma*a.svi)*alpha
            city["wet_buildings"]=bank.wet;city["max_depth_m"]=bank.highest;city["TWL_m"]=water.TWL_m.to_numpy()
            if activation is not None: city["expected_wind_damaged_buildings"]=activation
            np.testing.assert_allclose(city.wind+city.base_surge+city.interaction,city.total,rtol=2e-12,atol=.0001)
            for view,(end,years) in VIEWS.items():
                ix=city.parent_year.to_numpy()<=end
                f=water.frequency_factor.to_numpy()[ix]/(years*(1 if code=="hist" else 11))
                d=pd.DataFrame({k:(mat[ix]*f[:,None]).sum(axis=0) for k,mat in zip(COMP,district_arrays)})
                d["exposure"]=exposure.sum(axis=1);d["district"]=a.districts
                d["view"]=view;d["catalog"]=code;d["scenario_id"]=scenario;d["profile"]=profile
                d["absolute_rank"]=d.total.rank(method="min",ascending=False).astype(int)
                d["relative_rank"]=(d.total/d.exposure).rank(method="min",ascending=False).astype(int)
                np.testing.assert_allclose(d.total.sum(),np.dot(city.total[ix],f),rtol=2e-12,atol=.001)
                district.append(d)
            if details:
                frame=pd.DataFrame({k:mat.ravel() for k,mat in zip(COMP,district_arrays)})
                for k in ("event_key","parent_event_key","parent_year","year"):
                    frame[k]=np.repeat(city[k].to_numpy(),16)
                frame["district"]=np.tile(a.districts,cat.n);frame["exposure"]=np.tile(exposure.sum(axis=1),cat.n)
                frame["profile"]=profile;frame["scenario_id"]=scenario;frame["catalog"]=code
                detail.append(frame)
            rows.append(city)
        return rows,district,detail

def stage_inputs(engine,parameters,coast,water,assets):
    files=[Path(__file__),parameters,water,assets,S1/"T05/osm_nodef.npy",S1/"T05/huangpu_template_primary.npy",
           S1/"T05/template_contract.json",S1/"T05/building_corridor_distances.parquet",
           S1/"T06/asset_index.parquet",S1/"T06/district_assets.csv",S1/"T06/defense_profile_metadata.json",
           S1/"candidate_code/Climate/00_config.py",S1/"candidate_code/Climate/climate_functions.py",
           S2/"engine/model.py",S2/"engine/scenarios.py",S3/"catalog/catalog_events.csv",
           ROOT/"config/sensitivity_sweep.json"]
    if coast is not None: files.append(coast)
    hashes=dict(engine.lock.hashes)
    for p in files:
        label=p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.name
        hashes[label]=sha(p)
    import numba,pyarrow,scipy,importlib.metadata
    return dict(files=hashes,python=platform.python_version(),numpy=np.__version__,pandas=pd.__version__,
                scipy=scipy.__version__,numba=numba.__version__,pyarrow=pyarrow.__version__,
                climada=importlib.metadata.version("climada"),views=VIEWS)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,required=True)
    ap.add_argument("--coast",type=Path)
    ap.add_argument("--parameters",required=True,type=Path)
    ap.add_argument("--upstream",type=Path,help="Output of upstream.py with results/cold")
    ap.add_argument("--only",nargs="+")
    ap.add_argument("--comparison",action="store_true",help="Require all R02 primary event components to match")
    args=ap.parse_args()
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    cold=(args.upstream.resolve()/"results/cold") if args.upstream else None
    assets=(cold/"assets/assets.parquet" if cold else S2/"assets/assets.parquet")
    water=(cold/"water/ssp_event_twl.csv" if cold else S4/"twl/ssp_event_twl.csv")
    coast=args.coast.resolve() if args.coast else None
    decision=json.loads(args.parameters.read_text(encoding="utf-8-sig"))
    engine=Engine(coast,water,assets,cold)
    source=stage_inputs(engine,args.parameters.resolve(),coast,water,assets)
    dump(out/"inputs.json",source)
    registry=cases(decision)
    names=args.only or list(registry)
    for key in names:
        start=datetime.now(timezone.utc).isoformat()
        case=registry[key]
        label=signature(dict(inputs=signature(source),case=case,key=key))
        folder=out/"cases"/key;folder.mkdir(parents=True,exist_ok=True)
        receipt=folder/"receipt.json"
        if receipt.exists():
            prior=json.loads(receipt.read_text(encoding="utf8"))
            if prior.get("input_signature")==label and all((folder/p).is_file() and sha(folder/p)==h for p,h in prior["outputs"].items()):
                print(key,"verified existing",flush=True);continue
        panels=[];districts=[];details=[]
        for scenario in MAIN:
            code="hist" if scenario=="hist_replay" else "synth"
            w=engine.water_group(code,scenario)
            events,d,detail=engine.evaluate(case,code,scenario,w,details=(key=="central"))
            panels.extend(events);districts.extend(d);details.extend(detail)
        all_events=pd.concat(panels,ignore_index=True)
        all_dist=pd.concat(districts,ignore_index=True)
        all_events.to_parquet(folder/"events.parquet",compression="zstd",index=False)
        all_dist.to_csv(folder/"district.csv",index=False)
        outputs=["events.parquet","district.csv"]
        if details:
            pd.concat(details,ignore_index=True).to_parquet(folder/"event_district.parquet",compression="zstd",index=False)
            outputs.append("event_district.parquet")
        if args.comparison and key=="central":
            s4=pd.read_csv(S4/"loss/event_loss_components.csv").query("SLA_policy=='outside_zero' and scenario_id in @MAIN")
            keys=["catalog","scenario_id","event_key","profile"]
            test=all_events.set_index(keys,verify_integrity=True).sort_index()
            ref=s4.set_index(keys,verify_integrity=True).sort_index()
            pd.testing.assert_index_equal(test.index,ref.index)
            errors={}
            for col in COMP:
                np.testing.assert_allclose(test[col],ref[col+"_cny"],rtol=2e-12,atol=.0001)
                errors[col]=float(abs(test[col]-ref[col+"_cny"]).max())
            dump(folder/"old_event_crosscheck.json",dict(event_profiles=len(ref),maximum_error_CNY=errors))
            outputs.append("old_event_crosscheck.json")
        dump(receipt,dict(case=key, effective=case, start=start,end=datetime.now(timezone.utc).isoformat(),
            input_signature=label,inputs_digest=signature(source),outputs={p:sha(folder/p) for p in outputs},exit_code=0))
        print(key, len(all_events),flush=True)

if __name__=="__main__":
    main()
