"""Compute event losses from the connected-depth and matched building models."""
from argparse import ArgumentParser
from pathlib import Path
import json
import pickle
import zlib

import numpy as np
import pandas as pd
from numba import njit

from physical import REVISION, DISTRICT_NAMES
from physical_defence import physical_engine
from upgrade_vulnerability import prepare_assets, LEGACY_KAPPA, ZERO_KAPPA
from upgrade_water_forcing import _sites, _stage_arrays

PROFILES = {"A":"nodef", "B":"coastal_crest_only", "C":"full_defence"}
SCENARIOS = {"hist_replay":(1.,0.),"present_2023_baseline":(1.,0.),
             "ssp245_ar6_primary":(1.0324,.20),"ssp585_ar6_primary":(1.0442,.23)}
METRICS = ["wind","base_surge","interaction","total"]
CONSTITUENTS = {"m2":28.9841042,"s2":30., "n2":28.4397295,"2n":27.8953548,
                "k2":30.0821373,"k1":15.0410686,"o1":13.9430356,"p1":14.9589314,"q1":13.3986609}
METHODS = {
    "primary":("tu","connected","regional",25.7,0.0,False),
    "local_legacy_depth":("tu","legacy","regional",25.7,0.0,False),
    "scaled_legacy_depth":("legacy_scaled_matched","legacy","regional",25.7,0.0,False),
    "unscaled_legacy_depth":("legacy_unscaled_matched","legacy","regional",25.7,0.0,False),
    "scaled_connected":("legacy_scaled_matched","connected","regional",25.7,0.0,False),
    "unscaled_connected":("legacy_unscaled_matched","connected","regional",25.7,0.0,False),
    "lower_wind_onset":("tu","connected","regional",23.,0.0,False),
    "higher_wind_onset":("tu","connected","regional",28.5,0.0,False),
    "local_runoff_kappa":("tu","connected","regional",25.7,0.0,True),
    "directional":("tu","connected","directional",25.7,0.0,False),
    "paired_offshore_tide":("tu","connected","paired_tide",25.7,0.0,False),
    "stage_lower_1m":("tu","connected","regional",25.7,-1.0,False),
    "stage_higher_0p5m":("tu","connected","regional",25.7,.5,False),
    "stage_higher_1m":("tu","connected","regional",25.7,1.0,False),
    "five_uses":("ke_five","connected","regional",25.7,0.0,False),
    "all_low":("ke_full_low","connected","regional",25.7,0.0,False),
    "all_high":("ke_full_high","connected","regional",25.7,0.0,False),
}


@njit
def mean_depth(stage, elevation, pass_level, distance, site, pathway, crest):
    result = np.zeros(len(elevation))
    for i in range(len(result)):
        k = site[i]
        if k < 0 or not np.isfinite(elevation[i]):
            continue
        level = stage[k]
        if level <= pass_level[i] or not np.isfinite(level):
            continue
        available = max(0.,level-elevation[i])
        if np.isfinite(crest):
            available = min(available,max(0.,level-crest))
        if pathway == 0:
            reach = min(45000.,max(500.,max(0.,level-max(0.,crest))/0.0001))
            if distance[i] > reach:
                continue
            h = available * np.exp(-3.*distance[i]/reach)
        else:
            u = min(1.,max(0.,(level-crest)/(4.03-crest))) if np.isfinite(crest) else min(1.,max(0.,level/4.03))
            h = min(available, 2.*np.exp(-distance[i]/1500.) * u*u*(3.-2.*u))
        if h >= .10:
            result[i] = h
    return result


def replay_constants(cfg):
    return [getattr(cfg, k) for k in (
        "SHANGHAI_CENTER_LAT","SHANGHAI_CENTER_LON","RMAX_DEFAULT_KM","HOLLAND_B_DEFAULT",
        "RHO_WATER","G","CD_MAX","FETCH_RMAX_FACTOR","RHO_AIR","L_SHELF_M","H_SHELF_M")]


def hourly_directional(tracks, sites, factor):
    arr = _sites(sites)
    rows = []
    for track in tracks.data:
        data = _stage_arrays(track,arr,factor,55.,550000.)
        levels = data["meteorological_m"]
        rows.append(np.max(np.where(np.isfinite(levels),levels,-np.inf),axis=0))
    result = np.asarray(rows)
    if not np.isfinite(result).all():
        raise ValueError("Water forcing is unavailable at one or more shoreline sites")
    return result


def tidal_peaks(tracks, sites, factor):
    # Approximate offshore oscillation about the scenario datum. Phases use a
    # season-matched date sampled per parent and reused across all catalogue types.
    arr = _sites(sites)
    tides = pd.read_csv(REVISION/"results/observations/hamtide_coastal_constituents.csv")
    named = ["Luchaogang_coast"] * 3 + ["Pudong_offshore"] + ["Yangtze_estuary_offshore"] * 5
    tides = tides.set_index(["site","constituent"])
    amplitude = np.array([[tides.at[(s,c),"amplitude_m"] for c in CONSTITUENTS] for s in named])
    phase = np.array([[tides.at[(s,c),"phase_native"] for c in CONSTITUENTS] for s in named])
    speed = np.array(list(CONSTITUENTS.values()))
    rows = []
    for track in tracks.data:
        packed = str(track.sid).split("_gen")[0]
        r = np.random.default_rng(zlib.crc32(packed.encode("ascii"),20261216))
        time = pd.DatetimeIndex(track.time.values)
        month = int(time[len(time)//2].month)
        sampled = pd.Timestamp(2010,month,int(r.integers(1,29)),int(r.integers(0,24)))
        sampled_hours = (sampled-pd.Timestamp(2000,1,1)).total_seconds()/3600
        dt = (time-time[len(time)//2]).total_seconds().to_numpy()/3600 + sampled_hours
        astronomical = np.sum(amplitude[None,:,:]*np.cos(np.deg2rad(
            dt[:,None,None]*speed[None,None,:]-phase[None,:,:])),axis=-1)
        # A residual candidate for this sensitivity uses the same time support
        # as the astronomical tide. Neither component is assigned a local datum.
        data = _stage_arrays(track,arr,factor,55.,550000.)["scalar_stage_m"]
        rows.append(np.max(np.where(np.isfinite(data),data+astronomical,-np.inf),axis=0))
    result = np.asarray(rows)
    if not np.isfinite(result).all():
        raise ValueError("Water forcing is unavailable during a tidal sensitivity")
    return result


def cache_input(folder,name):
    from climada.hazard import Hazard
    from physical_catalogue_experiment import digest
    folder = folder/name
    receipt = json.loads((folder/"wind.json").read_text(encoding="utf-8"))
    for fname, expected in receipt["outputs"].items():
        if digest(folder/fname)!=expected:
            raise ValueError(f"Wind checkpoint checksum differs for {folder/fname}")
    with (folder/"tracks.pkl").open("rb") as file:
        tracks = pickle.load(file)
    wind = Hazard.from_hdf5(str(folder/"wind.hdf5"))
    if list(wind.event_name)!=[str(x.sid) for x in tracks.data]:
        raise ValueError(f"Differing wind and track order: {folder}")
    return tracks,wind.intensity.toarray(),np.load(folder/"asset_wind_index.npy")


class Replay:
    def __init__(self,args):
        from types import SimpleNamespace
        inp = SimpleNamespace(legacy=REVISION/"portable/legacy",upstream=args.upstream,coast=None,parameters=None)
        self.engine,case,_,_,_,_ = physical_engine(inp)
        self.case = case
        from compute import cf
        self.cf = cf
        self.dataset = self.engine.a
        a = self.dataset
        foot,floors = a.area(case)
        new,old,_,age,_ = a.vulnerability(case,floors)
        self.assets = prepare_assets(a.valuations(case,foot,floors),foot,floors,a.centralcost,a.use,a.dist,new,old,age)
        self.out = args.work/"loss"
        self.out.mkdir(parents=True,exist_ok=True)
        self.winds = args.work/"winds"
        flood = args.work/"flood"
        with np.load(flood/"asset_routes.npz") as src:
            order = pd.Index(src["building_id"]).get_indexer(a.b.index.astype(str))
            if np.any(order<0) or len(np.unique(order))!=a.size:
                raise ValueError("Connected inundation arrays do not match the building inventory")
            self.z = src["z"][order]
            self.routes = {key: tuple(src[key+x][order] for x in ("_pass","_distance","_site"))
                           for key in ("sea_open","sea_crest","river_open","river_crest")}
        self.sites = pd.read_csv(flood/"sites.csv").to_dict("records")
        self.sla = pd.read_csv(args.upstream/"results/cold/water/sla_monthly.csv").set_index(["year","month"]).SLA_observed_m
        self.sla = self.sla.dropna().to_dict()
        self.use = a.use

    def depths(self,stage,regional,depth_kind,profile):
        if depth_kind=="legacy":
            d = PROFILES[profile]
            return self.cf.compute_coastal_inundation_depth([regional],self.engine.elevation,self.engine.distance,
                        self.engine.cfg,river_template=self.engine.templates[d],defense_profile=self.engine.profiles[d])[0]
        coast = "sea_open" if profile=="A" else "sea_crest"
        river = "river_open" if profile!="C" else "river_crest"
        sea = mean_depth(stage,self.z,*self.routes[coast],0,-np.inf if profile=="A" else 6.)
        estuary = mean_depth(stage,self.z,*self.routes[river],1,-np.inf if profile!="C" else 2.86)
        return np.maximum(sea,estuary)

    def catalogue(self,name,reference_only=False):
        tracks,winds,index = cache_input(self.winds,name)
        snap = self.cf.compute_surge_for_tracks(tracks,*replay_constants(self.engine.cfg),label=name)
        ids = snap.event_id.to_numpy()
        parent = snap.event_id.str.split("_gen",n=1).str[0]
        parent_year = parent.str[:4].astype(int).to_numpy()
        member = snap.event_id.str.split("_gen",n=1).str[1].fillna("0").astype(int)
        count,seed = (map(lambda x:int(x[1:]),name.split("_")) if name.startswith("n") and name!="native" else (0,0))
        names = ["primary"] if reference_only or name not in ("native","hourly","n10_s54") else list(METHODS)
        catalogue = "expanded" if count else name
        scenarios = ["hist_replay" if catalogue=="native" else "present_2023_baseline"]
        if name in ("native","hourly","n10_s54"):
            scenarios += ["ssp245_ar6_primary","ssp585_ar6_primary"]
        sla = np.array([self.sla.get((y,m),0.) for y,m in zip(snap.event_year,snap.event_month)])
        city,district = [],[]
        group = self.dataset.districts
        common = pd.DataFrame({"event_key":ids,"parent_event_key":parent,"parent_year":parent_year,
                            "member_id":member,"frequency":1./((count+1)*81),
                            "catalog":{"expanded":"synth","native":"hist","hourly":"hourly"}[catalogue],
                            "catalogue":catalogue,"seed":seed,"perturbed_members":count,
                            "year":snap.event_year,"month":snap.event_month})
        for scenario in scenarios:
            factor,slr = SCENARIOS[scenario]
            regional = snap.S_IB_m.to_numpy()+factor**2*snap.S_wind_m.to_numpy()+sla+slr
            forcings = {"regional":np.repeat(regional[:,None],len(self.sites),axis=1)}
            sequence = names if scenario in ("hist_replay","present_2023_baseline") else [
                x for x in names if x in ("primary","stage_higher_1m","paired_offshore_tide","all_low","all_high")]
            if name in ("native","hourly") and scenario.startswith("ssp"):
                sequence=["primary"]
            if "directional" in sequence:
                forcings["directional"] = hourly_directional(tracks,self.sites,factor)+(sla+slr)[:,None]
            if "paired_offshore_tide" in sequence:
                forcings["paired_tide"] = tidal_peaks(tracks,self.sites,factor)+(sla+slr)[:,None]
            for profile in PROFILES:
                needed = {}
                for method in sequence:
                    family,depth_kind,forcing,onset,offset,modified = METHODS[method]
                    needed.setdefault((depth_kind,forcing,offset),[]).append(method)
                matrices = {method:np.empty((len(ids),16,2,5)) for method in sequence}
                wet = {kind:np.zeros((len(ids),4)) for kind in needed}
                for i in range(len(ids)):
                    wind = winds[i,index]*factor
                    for kind,related in needed.items():
                        depth_kind,forcing,offset = kind
                        stage = forcings[forcing][i]+offset
                        depth = self.depths(stage,regional[i]+offset,depth_kind,profile)
                        wet[kind][i] = np.count_nonzero(depth[self.use<4]),depth.max(),stage.max(),np.count_nonzero((depth>0)&(self.use==0))
                        for method in related:
                            family,_,_,onset,_,modified = METHODS[method]
                            old = family.startswith("legacy")
                            matrices[method][i] = self.assets.evaluate(wind,depth,family=family,threshold=onset,
                                delta_isr=self.dataset.delta if modified or old else None,
                                kappa=LEGACY_KAPPA if modified or old else ZERO_KAPPA)
                for method,values in matrices.items():
                    _,depth_kind,forcing,_,offset,_ = METHODS[method]
                    value = values.sum(axis=1).sum(axis=1)
                    rec = common.copy()
                    rec["method"],rec["scenario_id"],rec["profile"] = method,scenario,PROFILES[profile]
                    rec["exposure"] = value[:,0]
                    rec[METRICS] = value[:,1:]
                    rec["residential_loss"] = values[:,:,1,4].sum(axis=1)
                    rec["residential_exposure"] = values[:,:,1,0].sum(axis=1)
                    rec["residential_wind"]=values[:,:,1,1].sum(axis=1)
                    rec["residential_gross_water"]=values[:,:,1,2].sum(axis=1)
                    rec["residential_net_water"]=rec.residential_gross_water+values[:,:,1,3].sum(axis=1)
                    rec["residential_overlap"]=-values[:,:,1,3].sum(axis=1) if not METHODS[method][-1] and not METHODS[method][0].startswith("legacy") else np.nan
                    np.testing.assert_allclose(rec.residential_loss,rec.residential_wind+rec.residential_net_water,rtol=1e-12,atol=.0001)
                    rec[["wet_buildings","max_depth_m","TWL_m","residential_wet_buildings"]] = wet[depth_kind,forcing,offset]
                    rec["legacy_adjusted_total"] = value[:,4]
                    city.append(rec)
                    d = values.sum(axis=2)
                    dr = rec[list(common.columns)+["method","scenario_id","profile"]].loc[
                           rec.index.repeat(len(group))].reset_index(drop=True)
                    dr["district"] = np.tile(group,len(ids))
                    dr[["exposure"]+METRICS] = d.reshape((-1,5))
                    district.append(dr)
                print(name,scenario,profile,len(sequence),flush=True)
        events, districts = pd.concat(city,ignore_index=True),pd.concat(district,ignore_index=True)
        keys = ["event_key","method","scenario_id","profile"]
        if events.duplicated(keys).any():
            raise ValueError("Event loss keys are duplicated")
        for column in ["exposure"]+METRICS:
            d = districts.groupby(keys,sort=False)[column].sum().reindex(pd.MultiIndex.from_frame(events[keys]))
            np.testing.assert_allclose(d,events[column],rtol=1e-12,atol=.0001)
        np.testing.assert_allclose(events.total,events.wind+events.base_surge+events.interaction,rtol=1e-12,atol=.0001)
        for e,prefix in [(districts,"district"),(events,"event")]:
            target=self.out/f"{prefix}_{name}.parquet"
            temporary=target.with_suffix(".part")
            e.to_parquet(temporary,index=False,compression="zstd")
            temporary.replace(target)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--upstream",type=Path,required=True)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--select",nargs="+")
    parser.add_argument("--reference-only",action="store_true")
    parser.add_argument("--pending",action="store_true")
    args=parser.parse_args()
    r=Replay(args)
    candidates=args.select or [x.name for x in sorted(r.winds.iterdir()) if (x/"wind.json").is_file()]
    for name in candidates:
        if args.pending and (r.out/f"event_{name}.parquet").exists():
            continue
        r.catalogue(name,args.reference_only)


if __name__=="__main__":
    main()

