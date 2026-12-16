"""Building-keyed exposure and frequency-weighted loss kernel."""
import hashlib
import json
import pickle
from functools import lru_cache
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from climada.entity.exposures import Exposures
from climada.entity.impact_funcs.trop_cyclone import ImpfSetTropCyclone, ImpfTropCyclone
from climada.hazard import Hazard
from numba import njit
from scipy.sparse import coo_matrix
from scenarios import CATEGORIES, CENTRAL_ADJ, DEFAULT_K, FX, USES

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[3]
S1=HERE.parent.parent/"S1-direct-R01"
T06=S1/"T06"
A08=HERE.parent.parent/"S1-T01-T03-A08"/"subtasks"/"T03"
DOMAIN_COUNT=16*6*2
PROFILES=["nodef","coastal_crest_only","full_defence"]
POLICIES=["outside_zero","month_climatology_sensitivity"]
# Damage fractions of the affected floors in Tu et al. (2023) Table 3.
TU=np.array([[.03,.06,.09,.12,.16,.19,.22], [.03,.07,.12,.14,.18,.20,.25],
             [.05,.09,.13,.18,.22,.27,.31], [.03,.08,.11,.15,.19,.22,.25]],dtype=float)

def digest(path):
    with open(path,"rb") as reader:return hashlib.file_digest(reader,"sha256").hexdigest().upper()

def check(ok,msg):
    if not ok:raise ValueError(msg)

class Locked:
    def __init__(self):
        self.by_name={Path(i["path"]).name:i for i in json.loads((S1/"archive_batch_inputs.json").read_text("utf-8-sig")) if "/Climate/output/" in i["path"]}
        self.hashes={}
        self.meta=json.loads((T06/"defense_profile_metadata.json").read_text())
    @lru_cache(None)
    def source(self,name):
        item=self.by_name[name]; p=ROOT/item["path"]
        actual=digest(p)
        check(actual==item["sha256"],"batch SHA "+name)
        self.hashes[str(p.relative_to(ROOT))]=actual
        return p
    def s1file(self,path,expected):
        actual=digest(path);check(actual==expected,"S1 SHA "+str(path))
        self.hashes[str(path.relative_to(ROOT))]=actual
        return path

class Buildings:
    def __init__(self, locked, asset_path):
        upstream=pd.read_parquet(locked.source("building_skeleton.parquet")).set_index("building_id",verify_integrity=True)
        asset_index=pd.read_parquet(T06/"asset_index.parquet").sort_values("building_index")
        check(np.array_equal(asset_index.building_index,np.arange(585033)),"S1 building index")
        ids=pd.Index(asset_index.building_id,name="building_id")
        check(ids.is_unique and set(upstream.index)==set(ids),"S0 / S1 IDs")
        order_sha=hashlib.sha256(("\n".join(ids)+"\n").encode()).hexdigest().upper()
        check(order_sha==locked.meta["building_order_sha256"],"S1 original order")
        frame=pd.read_parquet(asset_path).set_index("building_id",verify_integrity=True)
        check(set(frame.index)==set(ids),"S2 inventory not identical to S1")
        self.b=b=frame.reindex(ids); self.old=old=upstream.reindex(ids)
        check(b.district.equals(old.district) or np.array_equal(b.district,old.district),"district alignment")
        self.districts,self.dist=np.unique(old.district,return_inverse=True)
        self.use=pd.Categorical(b["cmab_function"] if "cmab_function" in b else b["use"],categories=USES).codes.astype(np.int64)
        check(len(self.districts)==16 and np.all(self.use>=0),"economic use or district invalid")
        self.g=self.dist*len(USES)+self.use
        geo=pd.read_parquet(S1/"T05/building_corridor_distances.parquet").set_index("building_id",verify_integrity=True)
        check(set(geo.index)==set(ids),"corridor IDs")
        # Positive S1 revised defended template: fixed corridor footprint across profiles and ages.
        corridor=np.load(S1/"T05/huangpu_template_primary.npy")>0
        self.corridor=corridor
        self.grp=self.g*2+corridor.astype(int)
        self.uses=np.repeat(np.array(USES,dtype=object),2)
        self.grp_dist=np.repeat(self.districts,len(USES)*2)
        attrs=pd.read_csv(T06/"district_assets.csv").set_index("district").loc[self.districts]
        self.delta=attrs.delta_isr.to_numpy()[self.dist]
        self.svi=attrs.svi.to_numpy()
        self.adj_mean=attrs.svi_alpha_multiplier.to_numpy()
        self.alpha=pd.read_csv(locked.source("alpha_temp_series.csv")).set_index("year").alpha_temp
        self.legacy_value=old.value.to_numpy()
        self.height=old.Height.to_numpy()
        self.foot=old.footprint_area_m2.to_numpy()
        self.cap=old.effective_footprint_m2.to_numpy()
        self.age={k:b["p_old_"+k].to_numpy(float) for k in ["primary","legacy","reverse","mix"]}
        self.centralcost=(b["unit_cost"] if "unit_cost" in b else b["unit_cost_2019"]).to_numpy(float)
        self.size=len(b)
        self.surge_fn=self.read_functions(locked,"SS")
        self.wind_fn=self.read_functions(locked,"TC")
        self.wp3=float(ImpfSetTropCyclone.calibrated_regional_vhalf(calibration_approach="TDR")["WP3"])
        self.ss_x=np.stack([self.surge_fn[i].intensity for i in range(11,15)])
        self.ss_y=np.stack([self.surge_fn[i].mdd*self.surge_fn[i].paa for i in range(11,15)])
        self.pts=Exposures(gpd.GeoDataFrame({"value":np.ones(len(old))},geometry=gpd.points_from_xy(old.centroid_lon,old.centroid_lat),crs=4326))
    @staticmethod
    def read_functions(lock,kind):
        with open(lock.source(f"impf_set_{kind}.pkl"),"rb") as f:
            return {p.id:p for p in pickle.load(f).get_func(haz_type=kind)}
    def area(self,case):
        floors=self.b["floors"].to_numpy(float).copy() if case["floor_height"]==3 else np.ceil(self.height/case["floor_height"])
        floors[~np.isfinite(floors)]=1
        footprint=self.cap if case["cap"] else self.foot
        return footprint,floors
    def valuations(self,case,ft,fl):
        name=case["price"]; uc=self.centralcost.copy()
        if name=="legacy":return self.legacy_value.copy()
        if name=="legacyD":uc[self.use!=0]=9800.
        if name=="oldD9800":uc[self.use!=0]=9800.
        if name=="business9800":uc[self.use==2]=9800.
        if name in ("market2019","market_district2019","market_city2019"):
            uc[self.use==0]=self.b[name].to_numpy()[self.use==0]
        if name=="yearbook":
            for us,val,area in [(0,965.31,1453.28),(1,252.64,259.36),(2,252.76,324.55)]:
                uc[self.use==us]=10000*val/area
        for nm,us,lo,hi in [("office",1,868,1445),("industrial",3,432,540)]:
            if name in (nm+"_low",nm+"_high"):uc[self.use==us]=FX*(lo if name.endswith("low") else hi)
        if name.startswith("proxy_"):uc[self.use>=4]=FX*(486 if name.endswith("low") else 1157)
        for nm,us,lo,hi in [("residential",0,446,1697),("business",2,1228,1585)]:
            if case[nm]!="center":uc[self.use==us]=FX*(lo if case[nm]=="low" else hi)
        check(np.isfinite(uc).all() and min(uc)>0,"invalid valuation")
        if case["domain"]=="tu_four_uses":uc[self.use>=4]=0
        return ft*fl*uc
    def vulnerability(self,case,floors):
        wind_new=np.where(self.use!=0,5,np.where(floors<=6,1,np.where(floors<=30,3,4)))
        wind_new[(self.use==0)&~np.isfinite(self.height)]=3
        wind_old=np.where(wind_new==1,0,np.where(wind_new==3,2,wind_new))
        ss=np.select([wind_new==1,wind_new==3,wind_new==4],[0,1,2],default=3)
        p=self.age[case["age"]].copy()
        if case["floor_height"] != 3.0:
            active=(self.use==0)&(wind_new!=4)&np.isfinite(self.height)
            old_cm=self.b["old_cmab"]
            old_comm=self.b["old_community"]
            if case["age"]=="primary":
                source=old_cm.fillna(old_comm)
            elif case["age"]=="reverse":
                source=old_comm.fillna(old_cm)
            else:
                source=old_comm.copy()
            p=source.to_numpy(float,copy=True)
            missing=active & ~np.isfinite(p)
            if case["age"]=="legacy":
                p[missing]=1.
            elif np.any(missing):
                groups=pd.DataFrame({"district":self.dist,"low":floors<=6,"source":source.to_numpy(float)})
                observed=groups.loc[active].groupby(["district","low"]).source.mean()
                p[missing]=observed.reindex(pd.MultiIndex.from_frame(groups.loc[missing,["district","low"]])).to_numpy()
            check(np.isfinite(p[active]).all(),"missing age donor in revised height group")
        p[(self.use!=0)|(wind_new==4)|~np.isfinite(self.height)]=0
        theta=np.ones(self.size)
        for i,eq,bot,top in ((1,1.5,.08,.30),(2,1.2,.05,.20),(3,2,.12,.40)):
            m=ss==i;theta[m]=np.clip(eq/floors[m],bot,top)
        return wind_new,wind_old,ss,p,theta

class Catalogue:
    def __init__(self, code, assets,lock):
        hz=Hazard.from_hdf5(str(lock.source(f"haz_TC_{code}.hdf5")))
        k=pd.Index(hz.event_name,name="event_key");check(k.is_unique,"duplicate wind key")
        self.keys=k.sort_values(); rows=k.get_indexer(self.keys)
        self.freq=np.asarray(hz.frequency)[rows]
        check(len(k)==(107 if code=="hist" else 1177) and np.allclose(self.freq,1/(81 if code=="hist" else 891),rtol=0,atol=1e-16),"frequency")
        waterfile=A08/f"normalized_event_twl_{code}.csv"
        lock.s1file(waterfile,lock.meta["A08_water_tables"][waterfile.name])
        w=pd.read_csv(waterfile).query("scenario_id=='baseline_physical' and catalog==@code")
        self.twl={}
        for pol in POLICIES:
            wp=w[w.SLA_policy==pol].set_index("event_key",verify_integrity=True)
            check(set(k)==set(wp.index),"water IDs");wp=wp.loc[self.keys]
            self.twl[pol]=wp.TWL_m.to_numpy()
            np.testing.assert_allclose(self.freq,wp.frequency,rtol=1e-12)
            times=pd.to_datetime(wp.event_time_track,utc=True)
            self.years=times.dt.year.to_numpy();self.months=times.dt.month.to_numpy()
        assets.pts.assign_centroids(hz,overwrite=True)
        cents=np.asarray(assets.pts.gdf.centr_TC,dtype=int)
        check(min(cents)>=0 and max(cents)<hz.intensity.shape[1],"unmatched centroid")
        centers,self.cent_idx=np.unique(cents,return_inverse=True)
        self.vel=hz.intensity[rows,:].tocsc()[:,centers].toarray()
        self.velocity_nodes,self.velocity_idx=np.unique(self.vel,return_inverse=True)
        self.velocity_idx=self.velocity_idx.reshape(self.vel.shape)
        self.cent_idx=self.cent_idx.ravel()
        self.cent_count=len(centers)
        self.n=len(k)
        self.cache={}
    def wind_table(self,assets,case):
        key=case["threshold"],case["half"],tuple(case["adj"])
        if key in self.cache:return self.cache[key]
        rows=[]
        for i in range(6):
            if (case["threshold"],case["half"],case["adj"][i])==(25.7,1.,CENTRAL_ADJ[i]):
                f=assets.wind_fn[i+1]
            else:
                f=ImpfTropCyclone.from_emanuel_usa(impf_id=i+1,intensity=assets.wind_fn[i+1].intensity,
                    v_thresh=case["threshold"],v_half=assets.wp3*case["half"]*case["adj"][i],scale=1.)
            rows.append(f.calc_mdr(self.velocity_nodes))
        table=np.ascontiguousarray(np.stack(rows));self.cache[key]=table
        return table

def grouped_wind(assets,cat,table,nw,ow,p,val):
    # Sparse sums over (building group, wind curve, centroid). Asset-level
    # wind MDR is evaluated before averaging the two possible age classes.
    dest=np.concatenate([nw*cat.cent_count+cat.cent_idx,ow*cat.cent_count+cat.cent_idx])
    weights=np.concatenate([val*(1.-p),val*p])
    agg=coo_matrix((weights,(np.tile(assets.grp,2),dest)),shape=(DOMAIN_COUNT,6*cat.cent_count)).tocsr()
    result=np.zeros((cat.n,DOMAIN_COUNT))
    for i in range(0,cat.n,50):
        codes=cat.velocity_idx[i:i+50]
        wind=np.transpose(table[:,codes],(0,2,1)).reshape(6*cat.cent_count,len(codes))
        result[i:i+len(codes)]=(agg @ wind).T
    return result

@njit
def tu_rate(depth,use):
    if depth<=0:return 0.
    if depth<.5: idx=0
    elif depth<1.:idx=1
    elif depth<1.5:idx=2
    elif depth<2.:idx=3
    elif depth<2.5:idx=4
    elif depth<=3.:idx=5
    else:idx=6
    return TU[use,idx]

@njit
def interp1(x,nodes,values):
    j=np.searchsorted(nodes,x)
    if j==0:return values[0]
    if j==len(nodes):return values[-1]
    return values[j-1]+(x-nodes[j-1])*(values[j]-values[j-1])/(nodes[j]-nodes[j-1])

@njit
def wet_kernel(starts,ends,build_ids,depths,depth_ptr,cells,vel_codes,wind,nw,ow,pold,sg,theta,delta,
               kappa,group,use,floors,vals,ss_x,ss_y,scale,tu):
    n=len(depth_ptr)
    base=np.zeros((n,DOMAIN_COUNT)); coupled=np.zeros((n,DOMAIN_COUNT)); counts=np.zeros((4,3),np.int64)
    for ev in range(n):
        did=depth_ptr[ev]
        for j in range(starts[did],ends[did]):
            b=build_ids[j];v=vals[b]
            if v==0:continue
            h=depths[j];ss=sg[b];g=group[b];c=use[b];fl=floors[b]
            scaled=h*(1+delta[b]); wind_idx=vel_codes[ev,cells[b]]
            if tu:
                vbase=v*min(fl,(2. if h>3. else 1.))/fl
                base[ev,g]+=vbase*tu_rate(h,c)
            else:
                vbase=v*theta[b]
                base[ev,g]+=vbase*interp1(h,ss_x[ss],ss_y[ss])*scale
            w_positive=False; maxeff=0.
            for branch in range(2):
                weight=pold[b] if branch==1 else 1.-pold[b]
                if weight==0:continue
                curve=ow[b] if branch==1 else nw[b]
                w=wind[curve,wind_idx]; eff=scaled*(1.+kappa[ss]*w)
                if tu:
                    vex=v*min(fl,(2. if eff>3. else 1.))/fl
                    loss=vex*tu_rate(eff,c)
                else:
                    loss=vbase*interp1(eff,ss_x[ss],ss_y[ss])*scale
                coupled[ev,g]+=weight*(1.-w)*loss
                w_positive |= w>0;maxeff=max(maxeff,eff)
            counts[ss,0]+=1
            if w_positive:counts[ss,1]+=1
            if maxeff>4.:counts[ss,2]+=1
    return base,coupled,counts

class Depths:
    def __init__(self):
        self.index=pd.read_parquet(T06/"event_depth_index.parquet")
        vec=pd.read_parquet(T06/"depth_vectors.parquet").set_index("depth_id",verify_integrity=True).sort_index()
        check(np.array_equal(vec.index,np.arange(len(vec))),"noncontiguous depth_id")
        frame=pq.read_table(T06/"defense_profile_event_depths.parquet").combine_chunks()
        did=np.asarray(frame["depth_id"]);self.ids=np.asarray(frame["building_index"]);self.h=np.asarray(frame["depth_m"])
        check(np.all(did[1:]>=did[:-1]) and self.h.min()>0 and self.ids.max()<585033 and self.ids.min()>=0,"invalid wet depth bank")
        check(np.all((did[1:]!=did[:-1])|(self.ids[1:]>self.ids[:-1])),"duplicate or unordered building in depth_id")
        counts=np.bincount(did,minlength=len(vec));check(np.array_equal(counts,vec.wet_buildings),"incomplete depth vector")
        self.ends=np.cumsum(counts);self.starts=self.ends-counts
        self.vec=vec
    def keys(self,code,cat,policy,profile):
        df=self.index.query("catalog==@code and SLA_policy==@policy and profile==@profile").set_index("event_key",verify_integrity=True)
        check(set(df.index)==set(cat.keys),"missing or extra depth key")
        did=df.loc[cat.keys].depth_id.to_numpy()
        np.testing.assert_allclose(self.vec.loc[did,"TWL_m"],cat.twl[policy],rtol=0,atol=1e-12)
        check((self.vec.loc[did,"profile"]==profile).all(),"wrong depth profile")
        return did
