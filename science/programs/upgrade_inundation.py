"""Precompute connected inundation thresholds from mapped coastal and river sources."""
from argparse import ArgumentParser
from pathlib import Path
import heapq
import json

import numpy as np
import pandas as pd
from numba import njit
from pyproj import Transformer
import rasterio
from rasterio.features import rasterize
from rasterio.warp import reproject, Resampling
from scipy.ndimage import binary_dilation
from scipy.spatial import cKDTree
from shapely.geometry import shape
from shapely.ops import transform

from physical import REVISION

LEGACY = REVISION / "portable/legacy"
FAB = LEGACY / "data/Hazard_data/N30E120-N40E130_FABDEM_V1-2"
WORLD = REVISION / "model_upgrade/evidence/geography/ESA_WorldCover_10m_2021_v200_N30E120_Map.tif"
RIVER = LEGACY / "planner-executor-documentations/manifests/S1-direct-R01/T05/corridor_centrelines.geojson"
TILE_NAMES = ("N30E120", "N30E121", "N30E122", "N31E120", "N31E121", "N31E122")
CRS = "EPSG:32651"
# Coastal sites follow the major orientations of the Shanghai shore. River proxy
# sites carry the estuary-mouth anomaly under an explicit scenario transfer.
SITES = (
    ("jinshan",30.72,121.28,0.3,0.95,"coast"),
    ("fengxian",30.82,121.58,0.0,1.0,"coast"),
    ("lingang",30.89,121.92,-0.65,0.76,"coast"),
    ("pudong_outer",31.17,121.93,-1.0,0.0,"coast"),
    ("estuary_south",31.39,121.70,-0.72,-0.69,"coast"),
    ("chongming_southwest",31.56,121.32,0.0,1.0,"coast"),
    ("chongming_east",31.50,121.87,-0.72,0.69,"coast"),
    ("chongming_north",31.66,121.62,0.0,-1.0,"coast"),
    ("wusong_mouth",31.39,121.50,-0.72,-0.69,"river"),
)


@njit(cache=True)
def flood_path_legacy(elevation, sources, step, reaches, crest):
    """Minimax pass heights, ties resolved by route length and source index."""
    nrow, ncol = elevation.shape
    costs = np.full(elevation.shape, np.inf)
    distances = np.full(elevation.shape, np.inf)
    labels = np.full(elevation.shape, -1, dtype=np.int16)
    # Seed the typed heap with a sentinel and discard it.
    heap = [(0.,0.,0,0,0)]
    heap.pop()
    for i in range(nrow):
        for j in range(ncol):
            k = np.int64(sources[i,j])
            if k < 0 or not np.isfinite(elevation[i,j]):
                continue
            level = max(elevation[i,j],crest)
            costs[i,j] = level
            distances[i,j] = 0.
            labels[i,j] = k
            heapq.heappush(heap,(level,0.,k,i,j))
    while heap:
        cost, length, label, i, j = heapq.heappop(heap)
        if cost != costs[i,j] or length != distances[i,j] or label != labels[i,j]:
            continue
        new_length = length + step
        if new_length > reaches:
            continue
        for di,dj in ((0,-1),(-1,0),(0,1),(1,0)):
            y,x = i+di,j+dj
            if y < 0 or y >= nrow or x < 0 or x >= ncol:
                continue
            h = elevation[y,x]
            if not np.isfinite(h):
                continue
            level = max(cost,h)
            if (level,new_length,label) < (costs[y,x],distances[y,x],int(labels[y,x])):
                costs[y,x],distances[y,x],labels[y,x] = level,new_length,label
                heapq.heappush(heap,(level,new_length,label,y,x))
    return costs, distances, labels


@njit(cache=True)
def dynamic(z,so,cols,idx,step):
 # Add sites in elevation batches. Maintain shortest distances over every currently passable node.
 # A node's first reachable elevation is its minimax. Evaluate shortest paths at precisely that level.
 NN=len(z);inf=100000000;distance=np.full(NN,inf);labels=np.full(NN,-1,dtype=np.int32)
 out=np.full(NN,np.inf);dist=np.full(NN,np.inf);lab=np.full(NN,-1)
 queue=np.empty(NN,dtype=np.int32);enqueued=np.zeros(NN,dtype=np.bool_)
 seen=np.empty(NN,dtype=np.int32)
 start=0
 while start<len(idx):
  t=z[idx[start]];end=start;tail=0;head=0;count=0
  while end<len(idx) and z[idx[end]]==t:
   i=idx[end];end+=1
   if so[i]>=0:distance[i]=0;labels[i]=so[i]
   else:
    for j in (i-1,i+1,i-cols,i+cols):
     if distance[j]+1<distance[i] or (distance[j]+1==distance[i] and labels[j]<labels[i]):
      distance[i]=distance[j]+1;labels[i]=labels[j]
   if distance[i]<inf:
    queue[tail]=i;tail+=1;enqueued[i]=True;seen[count]=i;count+=1
  while head<tail:
   i=queue[head%NN];head+=1;enqueued[i]=False
   for j in (i-1,i+1,i-cols,i+cols):
    if not z[j]<=t:continue
    if distance[j]>distance[i]+1 or (distance[j]==distance[i]+1 and labels[j]>labels[i]):
     if distance[j]==inf:seen[count]=j;count+=1
     distance[j]=distance[i]+1;labels[j]=labels[i]
     if not enqueued[j]:queue[tail%NN]=j;tail+=1;enqueued[j]=True
  for k in range(count):
   j=seen[k];out[j]=t;dist[j]=distance[j]*step;lab[j]=labels[j]
  start=end
 return out,dist,lab

def flood_path(elevation, sources, step, reaches, crest):
    """Snapshot the shortest path and smallest source id at first accessible height.
    Higher passes never replace a cell's snapshot, but can shorten its live label
    for use by destinations whose lowest pass is higher. Apply reach afterwards.
    """
    if step <= 0 or reaches < 0 or sources.shape != elevation.shape:
        raise ValueError('incompatible grid or range')
    level=np.where(np.isfinite(elevation),np.maximum(elevation,crest),np.nan)
    z=np.pad(level,1,constant_values=np.nan)
    origin=np.pad(sources.astype(np.int32),1,constant_values=-1)
    order=np.argsort(z.ravel(),kind='stable')
    order=order[np.isfinite(z.ravel()[order])]
    vals=dynamic(z.ravel(),origin.ravel(),z.shape[1],order,step)
    h,d,k=[x.reshape(z.shape)[1:-1,1:-1].copy() for x in vals]
    over=d>reaches
    h[over]=np.inf; d[over]=np.inf; k[over]=-1
    return h,d,k.astype(np.int16)

def verify_topology():
    terrain = np.array([[0.,0.,0.,5.,0.],[0.,0.,0.,5.,0.],[np.nan,0.,3.,5.,0.]])
    origin = np.full(terrain.shape,-1,dtype=np.int16)
    origin[1,0] = 0
    s,_,_ = flood_path(terrain,origin,1.,20.,-np.inf)
    assert s[0,0] == 0. and s[0,4] == 5. and np.isinf(s[2,0])
    b,_,_ = flood_path(terrain,origin,1.,20.,6.)
    assert np.all(b[np.isfinite(b)] == 6.)


def read_geometry(path, project):
    return [transform(project,shape(x["geometry"]))
            for x in json.loads(path.read_text(encoding="utf-8"))["features"]]


def input_grid(upstream, step):
    path = upstream / "results/cold/exposure/Climate/output/intermediate/building_skeleton.parquet"
    buildings = pd.read_parquet(path,columns=["building_id","centroid_lon","centroid_lat"])
    buildings = buildings.sort_values("building_id")
    project = Transformer.from_crs(4326,CRS,always_xy=True).transform
    x,y = project(buildings.centroid_lon.to_numpy(),buildings.centroid_lat.to_numpy())
    # Include a five-kilometre outer margin around the assigned assets.
    west = (int(np.floor(min(x)/step))-35)*step
    north = (int(np.ceil(max(y)/step))+35)*step
    ncol = int(np.ceil((max(x)-west)/step))+35
    nrow = int(np.ceil((north-min(y))/step))+35
    grid = rasterio.transform.from_origin(west,north,step,step)
    z = np.full((nrow,ncol),np.nan,dtype=np.float32)
    for name in TILE_NAMES:
        s = FAB / f"{name}_FABDEM_V1-2.tif"
        with rasterio.open(s) as dem:
            local = np.full_like(z,np.nan)
            reproject(rasterio.band(dem,1),local,dst_transform=grid,dst_crs=CRS,
                      dst_nodata=np.nan,resampling=Resampling.bilinear)
            np.copyto(z,local,where=np.isfinite(local))
    lc = np.zeros(z.shape,dtype=np.uint8)
    with rasterio.open(WORLD) as src:
        reproject(rasterio.band(src,1),lc,dst_transform=grid,dst_crs=CRS,
                  dst_nodata=0,resampling=Resampling.nearest)
    seaward = (lc == 80) | (lc == 0)
    return buildings,np.asarray(x),np.asarray(y),project,grid,z,seaward


def source_cells(geometry, terrain, water, grid, stations, project, kind):
    mapped = rasterize(geometry,out_shape=terrain.shape,transform=grid,
                       all_touched=True).astype(bool)
    buffered = binary_dilation(mapped,iterations=(1 if kind=="coast" else 4))
    # Prefer mapped shore cells that meet the permanent-water mask when possible.
    edge = buffered & np.isfinite(terrain) & ~water
    if kind == "river":
        edge &= binary_dilation(water,iterations=2)
    sources = np.full(terrain.shape,-1,dtype=np.int16)
    iy,ix = np.where(edge)
    if not len(iy):
        raise ValueError(f"No usable land sources mapped for {kind}")
    sx,sy = rasterio.transform.xy(grid,iy,ix)
    chosen = [i for i,s in enumerate(stations) if s[-1]==kind]
    points = [project(stations[i][2],stations[i][1]) for i in chosen]
    near = cKDTree(points).query(np.column_stack([sx,sy]))[1]
    sources[iy,ix] = np.asarray(chosen)[near]
    return sources


def build(upstream,out,step):
    verify_topology()
    out.mkdir(exist_ok=True,parents=True)
    buildings,x,y,project,grid,ground,water = input_grid(upstream,step)
    iy,ix = rasterio.transform.rowcol(grid,x,y)
    iy,ix = np.asarray(iy),np.asarray(ix)
    good = np.isfinite(ground[iy,ix]) & ~water[iy,ix]
    # Buildings centred on mixed water pixels are linked to the nearest terrain
    # cell within 1.5 pixel widths. Unmatched ones retain explicit zero support.
    ok_indices = np.argwhere(np.isfinite(ground)&~water)
    distance, nearest = cKDTree(ok_indices).query(np.column_stack([iy[~good],ix[~good]]))
    remapped = np.zeros(len(iy),dtype=bool)
    relink = np.flatnonzero(~good)[distance<=1.5]
    iy[relink],ix[relink] = ok_indices[nearest[distance<=1.5]].T
    remapped[relink] = True
    support = good | remapped
    coast_file = upstream / "results/cold/coast/shoreline.geojson"
    coast = read_geometry(coast_file,project)
    river_def = json.loads(RIVER.read_text(encoding="utf-8"))
    river = [transform(project,shape(f["geometry"])) for f in river_def["features"]
             if f["properties"].get("geometry_id")=="osm_way_47088277"]
    if not river:
        raise ValueError("No Huangpu centreline found in frozen corridor geometry")
    # Route propagation on land only. Channels are sources at their mapped edge,
    # so no implicit transport is allowed through unrelated water pixels.
    terrain = np.where(water,np.nan,ground).astype(np.float64)
    # A B C differ at the shore and bank thresholds only.
    layers = (("sea_open","coast",coast,45000.,-np.inf),
              ("sea_crest","coast",coast,45000.,6.0),
              ("river_open","river",river,5000.,-np.inf),
              ("river_crest","river",river,5000.,2.86))
    data = dict(building_id=buildings.building_id.to_numpy().astype(str),
                z=ground[iy,ix].astype(float),supported=support,remapped=remapped)
    receipt = {"grid_m":step,"surface":"FABDEM EGM2008 design coordinate",
               "barrier_limits":"uniform scenario levels at connected shore sources",
               "topology":"R06.1 four-neighbour minimax, shortest on complete sublevel set, smallest site id, then reach and crest",
               "assets":len(iy),"direct_assets":int(good.sum()),"remapped_assets":int(remapped.sum()),
               "unsupported_assets":int((~support).sum()),"layers":{}}
    route = {}
    for key,kind,geometry,reach,crest in layers:
        seed = source_cells(geometry,terrain,water,grid,SITES,project,kind)
        if kind not in route:
            route[kind] = flood_path(terrain,seed,float(step),np.inf,-np.inf)
        stage,dist,src = route[kind]
        actual = support & (src[iy,ix] >= 0) & (dist[iy,ix] <= reach)
        data[key+"_pass"] = np.where(actual,np.maximum(crest,stage[iy,ix]),np.inf)
        data[key+"_distance"] = np.where(actual,dist[iy,ix],np.inf)
        data[key+"_site"] = np.where(actual,src[iy,ix],-1)
        receipt["layers"][key]=dict(sources=int((seed>=0).sum()),assets=int(actual.sum()),
                                      reach_m=reach,crest_m=crest if np.isfinite(crest) else None)
    np.savez_compressed(out/"asset_routes.npz",**data)
    pd.DataFrame(SITES,columns=["name","lat","lon","shore_normal_east","shore_normal_north","kind"]).to_csv(
        out/"sites.csv",index=False)
    (out/"inundation_manifest.json").write_text(json.dumps(receipt,indent=2),encoding="utf-8")
    print(json.dumps(receipt),flush=True)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--upstream",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    parser.add_argument("--grid-m",type=int,default=150)
    args = parser.parse_args()
    build(args.upstream,args.out,args.grid_m)


if __name__ == "__main__":
    main()

