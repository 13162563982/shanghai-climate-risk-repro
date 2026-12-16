"""Compare regional track characteristics and geometric coastline crossings."""
import argparse
import json
from pathlib import Path
import pickle
from types import SimpleNamespace

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import CRS, Geod, Transformer
from shapely import get_parts, make_valid, union_all
from shapely.geometry import LineString, Polygon, box
from shapely.prepared import prep
from shapely.strtree import STRtree

from physical import CATALOGUE_START_YEARS, REVISION, divide, shared_resamples
from physical_catalogue_experiment import COUNTS, DEFAULT_SEEDS, digest


GEOD = Geod(ellps="WGS84")
CENTRE = (121.47, 31.23)
SEARCH_DISTANCE_KM = 500.
MIN_ISLAND_SQKM = 20.
PROJECTION = CRS.from_proj4("+proj=aeqd +lon_0=121.47 +lat_0=31.23 +datum=WGS84 +units=m")


class ReadTrackArchive(pickle.Unpickler):
    """Load frozen Xarray data without importing the modelling runtime."""
    def find_class(self, module, name):
        if (module,name) == ("climada.hazard.tc_tracks","TCTracks"):
            return SimpleNamespace
        return super().find_class(module,name)


def track_data(path):
    with path.open("rb") as stream:
        return ReadTrackArchive(stream).load().data


class RegionalCoastline:
    def __init__(self, source):
        limits = (113., 24., 129., 39.)
        frame = gpd.read_file(source, bbox=limits).clip(limits).to_crs(PROJECTION)
        land = make_valid(union_all(frame.geometry.make_valid().to_numpy()))
        self.to_metres = Transformer.from_crs(4326, PROJECTION, always_xy=True)
        self.to_degrees = Transformer.from_crs(PROJECTION, 4326, always_xy=True)
        self.window = box(-550000,-550000,550000,550000)
        # Fill inland water holes. Ocean-facing islands on the data layer enter
        # the comparison if their area is at least 20 km².
        self.polygons = [Polygon(p.exterior).simplify(200.,preserve_topology=True)
                         for p in get_parts(land)
                         if p.geom_type=="Polygon" and p.area>=MIN_ISLAND_SQKM*1e6]
        self.boundaries = [p.boundary for p in self.polygons if p.intersects(self.window)]
        self.segments = STRtree(self.boundaries)
        self.land = prep(union_all(self.polygons))

    def land_entries(self, lon, lat):
        x,y = self.to_metres.transform(lon,lat)
        if len(x)<2 or not (np.isfinite(x).all() and np.isfinite(y).all()):
            raise ValueError("Invalid track coordinates")
        line = LineString(np.column_stack([x,y]))
        if not line.intersects(self.window):
            return []
        candidates = []
        for index in self.segments.query(line,predicate="intersects"):
            intersection = line.intersection(self.boundaries[index])
            for geometry in get_parts(intersection):
                if geometry.geom_type != "Point" or not self.window.covers(geometry):
                    continue
                along = line.project(geometry)
                if along<100 or line.length-along<100:
                    continue
                before = line.interpolate(along-100)
                after = line.interpolate(along+100)
                if self.land.contains(before) or not self.land.contains(after):
                    continue
                longitude, latitude = self.to_degrees.transform(geometry.x,geometry.y)
                distance = GEOD.inv(*CENTRE,longitude,latitude)[2]/1000
                if distance<=SEARCH_DISTANCE_KM:
                    candidates.append((distance,longitude,latitude))
        return sorted(set(candidates))


def describe_tracks(tracks, coastline, seed, count, catalogue):
    rows=[]
    for track in tracks:
        sid=str(track.sid)
        parent, marker, member=sid.partition("_gen")
        lat,lon=track.lat.to_numpy(),track.lon.to_numpy()
        metres=GEOD.inv(lon,lat,np.full(len(lat),CENTRE[0]),np.full(len(lat),CENTRE[1]))[2]
        i=int(np.argmin(metres))
        in_region=np.hypot(lon-CENTRE[0],lat-CENTRE[1])<3
        wind=track.max_sustained_wind.to_numpy()
        if track.attrs["max_sustained_wind_unit"]!="kn":
            raise ValueError("Unknown track winds")
        maximum=np.nanmax(wind[in_region])*1852/3600 if in_region.any() else np.nan
        intersections=coastline.land_entries(lon,lat)
        crossings=len(intersections)
        near=intersections[0] if crossings else (np.nan,np.nan,np.nan)
        closest_time=pd.Timestamp(track.time.to_numpy()[i],tz="UTC").tz_convert("Asia/Shanghai")
        rows.append(dict(catalogue=catalogue,seed=seed,perturbed_members=count,event_key=sid,
                         parent_event_key=parent,parent_year=int(parent[:4]),member_id=int(member) if marker else 0,
                         nearest_distance_km=metres[i]/1000,local_nearest_month=closest_time.month,
                         within_3deg=bool(in_region.any()),within_3deg_peak_ms=maximum,
                         land_entries_within_500km=crossings,nearest_land_entry_km=near[0],
                         nearest_land_entry_lon=near[1],nearest_land_entry_lat=near[2]))
    return pd.DataFrame(rows)


def empirical_quantiles(numbers, families, weight_matrix, quantiles):
    valid=np.isfinite(numbers)
    order=np.argsort(numbers[valid],kind="stable")
    values=numbers[valid][order]
    ids=families[valid][order]
    output=np.full((len(weight_matrix),len(quantiles)),np.nan)
    if not len(values):
        return output
    for offset in range(0,len(weight_matrix),128):
        weight=weight_matrix[offset:offset+128][:,ids]
        ecdf=weight.cumsum(axis=1)
        total=ecdf[:,-1]
        for j,q in enumerate(quantiles):
            valid_rows=total>0
            positions=(ecdf<total[:,None]*q).sum(axis=1)
            indices=np.nonzero(valid_rows)[0]
            output[offset+indices,j]=values[positions[indices]]
    return output


def calculated_metrics(table, families, weights, years, n_path):
    group_ids=families.get_indexer(table.parent_event_key)
    if (group_ids<0).any():
        raise ValueError("Family identities changed")
    def rate(selected):
        number=np.bincount(group_ids[selected],minlength=len(families))
        return weights @ number / (years*n_path)
    in_region=table.within_3deg.to_numpy()
    crossing=table.land_entries_within_500km.to_numpy()>0
    regional_rate=rate(in_region)
    metrics={"regional_passage_rate":regional_rate,"coast_crossing_rate_500km":rate(crossing)}
    for month in range(1,13):
        metrics[f"month_{month:02d}_regional_share"]=divide(rate(in_region&(table.local_nearest_month==month)),regional_rate)
    for label,values in {
        "nearest_regional_km":table.nearest_distance_km.where(in_region).to_numpy(),
        "regional_peak_wind_ms":table.within_3deg_peak_ms.to_numpy(),
        "nearest_coast_crossing_km":table.nearest_land_entry_km.to_numpy(),
    }.items():
        q=empirical_quantiles(values,group_ids,weights,[.5,.9])
        metrics[label+"_p50"],metrics[label+"_p90"]=q.T
    return metrics


def compute_diagnostics(table, out, draws):
    rows, intervals = [],[]
    for start in CATALOGUE_START_YEARS:
        years=2024-start
        regional=table[table.parent_year.between(start,2023)]
        native=regional[regional.catalogue=="native"]
        hourly=regional[regional.catalogue=="hourly"]
        families=pd.Index(sorted(native.parent_event_key.unique()))
        samplings=shared_resamples(families,start,years,draws)
        boot=np.vstack([np.ones(len(families),dtype=int),samplings["parent_families"],samplings["calendar_years"]])
        hist=calculated_metrics(native,families,boot,years,1)
        hist_hourly=calculated_metrics(hourly,families,boot,years,1)
        comparisons=[("native",0,0,hist),("hourly",0,0,hist_hourly)]
        for (seed,count),subset in regional[regional.catalogue=="expanded"].groupby(["seed","perturbed_members"]):
            assert subset.groupby("parent_event_key").size().eq(count+1).all()
            comparisons.append(("expanded",seed,count,calculated_metrics(subset,families,boot,years,count+1)))
        for label,seed,count,metrics in comparisons:
            meta=dict(catalogue=label,seed=seed,perturbed_members=count,start_year=start,end_year=2023,
                      years=years,parent_families=len(families),zero_family_years=years-native.parent_year.nunique())
            for metric,vals in metrics.items():
                rows.append(dict(**meta,metric=metric,value=vals[0],
                                 different_from_hourly=vals[0]-hist_hourly[metric][0]))
                if label=="expanded":
                    for name, sl in [("parent_families",slice(1,1+draws)),("calendar_years",slice(1+draws,None))]:
                        deltas=vals[sl]-hist_hourly[metric][sl]
                        ok=np.isfinite(deltas)
                        ci=np.quantile(deltas[ok],[.025,.5,.975]) if ok.any() else [np.nan]*3
                        intervals.append(dict(**meta,metric=metric,scheme=name,contrast=float(vals[0]-hist_hourly[metric][0]),
                                              p025=ci[0],median=ci[1],p975=ci[2],n_defined=ok.sum()))
    pd.DataFrame(rows).to_csv(out/"regional_catalogue_diagnostics.csv",index=False)
    pd.DataFrame(intervals).to_csv(out/"regional_catalogue_paired_differences.csv",index=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy",type=Path,default=REVISION/"portable/legacy")
    parser.add_argument("--checkpoints",type=Path,default=REVISION/"work/catalogue_experiment")
    parser.add_argument("--coast",type=Path,default=REVISION/"environment/resources/.local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_land.shp")
    parser.add_argument("--out",type=Path,default=REVISION/"results/physical")
    parser.add_argument("--counts",nargs="+",type=int,choices=COUNTS,default=COUNTS)
    parser.add_argument("--seeds",nargs="+",type=int,default=DEFAULT_SEEDS)
    parser.add_argument("--draws",type=int,default=2000)
    parser.add_argument("--available-only",action="store_true")
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    coastline=RegionalCoastline(args.coast)
    land_inputs={file.name:digest(file) for file in args.coast.parent.glob(args.coast.stem+".*")}
    diagnostic_contract={"diagnostic":digest(Path(__file__)),"land_inputs":land_inputs}
    archive=args.legacy/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    native=archive/"tc_tracks_shanghai.pkl"
    hourly=archive/"tc_tracks_all.pkl"
    panels=[describe_tracks(track_data(native),coastline,0,0,"native"),
            describe_tracks([track for track in track_data(hourly) if "_gen" not in track.sid],coastline,0,0,"hourly")]
    included=[]
    for count in args.counts:
        for seed in args.seeds:
            folder=args.checkpoints/f"members_{count:02d}"/f"seed_{seed}"
            marker=folder/"wind_receipt.json"
            if not marker.is_file() and args.available_only:
                continue
            source=folder/"tracks.pkl"
            record=json.loads(marker.read_text(encoding="utf-8"))
            source_hash=digest(source)
            if record["outputs"]["tracks.pkl"]!=source_hash:
                raise ValueError(f"Track file differs from its receipt: {source}")
            from physical_catalogue_experiment import checkpoint_valid, write_checkpoint
            expected=diagnostic_contract | {"track_sha256":source_hash}
            if not checkpoint_valid(folder,"coast_crossing_receipt",expected):
                panel=describe_tracks(track_data(source),coastline,seed,count,"expanded")
                panel.to_parquet(folder/"coast_crossing.parquet",index=False)
                write_checkpoint(folder,"coast_crossing_receipt",expected,["coast_crossing.parquet"])
            panels.append(pd.read_parquet(folder/"coast_crossing.parquet"))
            included.append({"perturbed_members":count,"seed":seed,"track_sha256":source_hash})
            print(f"Processed maritime land entries for {count} and seed {seed}",flush=True)
    table=pd.concat(panels,ignore_index=True)
    table.to_parquet(args.out/"regional_catalogue_tracks.parquet",index=False)
    compute_diagnostics(table,args.out,args.draws)
    (args.out/"regional_catalogue_diagnostics_receipt.json").write_text(json.dumps({
        "historical_native_sha256":digest(native),"historical_hourly_container_sha256":digest(hourly),
        "land_input_hashes":land_inputs,
        "expanded_catalogues":included,"draws_per_scheme":args.draws,
        "land_entry":"Open-water to land intersection within 500 km of Shanghai centre, Natural Earth 1:10m land, 20 km2 island threshold and 200 m generalisation. Geometric proxy from interpolated track segments."
    },indent=2,ensure_ascii=False),encoding="utf-8")


if __name__=="__main__":
    main()
