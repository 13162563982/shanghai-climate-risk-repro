"""Regenerate R06 Figure 1 from archived inputs (closed author environment). The DEM used for display is ETOPO, not the simulation terrain. Adapted from draw_shanghai.py and make_study_map.py."""
from pathlib import Path
import os
import sys
import json
import numpy as np
import pandas as pd
import rasterio
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds
from scipy.ndimage import gaussian_filter
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
os.environ.setdefault("MPLCONFIGDIR", str(HERE / "mpl_cache"))
import hashlib
import json
import os
from pathlib import Path
import pickle
from types import SimpleNamespace

import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, patheffects as pe
from matplotlib.collections import LineCollection, PolyCollection
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
from pyproj import CRS, Transformer
from shapely import box

INK = "#172F3A"
WIND = "#B94724"
WATER = "#226395"
SEA = "#e3f0f5"
LAND = "#f4f4ef"
PLAIN = "#ffffff"
EDGE = "#92a9b5"
CITY = (121.47, 31.23)
FONT_DIR = Path(os.environ.get("WINDIR","C:/Windows")) / "Fonts"
for path in ("arial.ttf", "arialbd.ttf", "ariali.ttf"):
    if (FONT_DIR/path).is_file():
        font_manager.fontManager.addfont(str(FONT_DIR/path))
font_manager.findfont("Arial",fallback_to_default=False)
matplotlib.rcParams.update({"font.family":"Arial","font.size":7.5,"axes.linewidth":.44,
                            "pdf.fonttype":42,"ps.fonttype":42,"text.color":INK,
                            "hatch.linewidth":.3,"axes.unicode_minus":False})


class ArchiveReader(pickle.Unpickler):
    """Only substitute the TCTracks container for this verified local archive."""
    def find_class(self, module, name):
        if (module,name)==("climada.hazard.tc_tracks","TCTracks"):
            return SimpleNamespace
        return super().find_class(module,name)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def project(crs):
    tr=Transformer.from_crs(4326,crs,always_xy=True)
    def xy(lon,lat):
        x,y=tr.transform(lon,lat)
        return np.asarray(x)/1000,np.asarray(y)/1000
    return xy


def label(ax,x,y,t,*,rotation=0,style="normal",color=INK,weight="normal",size=7.1,align="center",halo=1.6):
    artist=ax.text(x,y,t,fontsize=size,ha=align,va="center",fontstyle=style,color=color,
                   fontweight=weight,rotation=rotation,zorder=14,clip_on=False)
    if halo:
        artist.set_path_effects([pe.withStroke(linewidth=halo,foreground="white")])
    return artist


def km_frame(ax,bounds):
    x0,y0,x1,y1=bounds
    ax.set_xlim(x0,x1)
    ax.set_ylim(y0,y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_facecolor(SEA)
    for spine in ax.spines.values():
        spine.set_edgecolor(EDGE)
        spine.set_linewidth(.5)
        spine.set_zorder(20)


def draw_geography(ax,gdf,crs,bounds,**kwargs):
    grid=gdf.to_crs(crs).geometry
    grid=grid.scale(xfact=.001,yfact=.001,origin=(0,0))
    region=grid.make_valid().intersection(box(*bounds))
    if not region.is_empty.all():
        region[~region.is_empty].plot(ax=ax,aspect="equal",**kwargs)


def scale(ax,length,x=.075,y=.059):
    x0,x1=ax.get_xlim()
    y0,y1=ax.get_ylim()
    start=x0+(x1-x0)*x
    level=y0+(y1-y0)*y
    height=(y1-y0)*.010
    ax.plot([start,start+length],[level,level],color=INK,lw=1.0,zorder=18)
    for v in [start,start+length/2,start+length]:
        ax.plot([v,v],[level,level+height],color=INK,lw=.75,zorder=18)
    label(ax,start+length*.5,level+height*3.1,f"{length} km",size=7.0)



from matplotlib.collections import PolyCollection
from matplotlib.colors import ListedColormap, BoundaryNorm, LinearSegmentedColormap, Normalize
from matplotlib.patches import Rectangle
from matplotlib.lines import Line2D
from matplotlib.cm import ScalarMappable

LEGACY = ROOT / "portable/legacy"
DATA = LEGACY / "data/Hazard_data"
GEO = LEGACY / "planner-executor-documentations/manifests"
SOURCES = {
    "etopo": DATA / "ETOPO_2022_v1_30s_N90W180_bed.tif",
    "land": ROOT / "environment/resources/.local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_land.shp",
    "districts": GEO / "S6-direct-R01/tables/districts_display.geojson",
    "river": GEO / "S1-direct-R01/T05/corridor_centrelines.geojson",
    "assets": GEO / "S2-direct-R01/assets/assets.parquet",
    "tracks": LEGACY / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/tc_tracks_shanghai.pkl",
    "offshore": ROOT / "results/observations/dong_h10_storm_peak_comparison.csv",
    "airports": ROOT / "results/observations/noaa_extra_time_pairs.csv",
}

CRS = 32651
WATER = "#263e57"
TURQUOISE = "#9ecac6"
EDGE = "#42564e"
DEPTH = LinearSegmentedColormap.from_list("bed", [WATER, "#385b70", "#508899", TURQUOISE])
TERRAIN = ListedColormap(["#e7e8cf", "#c0caa3", "#94aa83", "#758b70", "#5d735e"])
EXPOSURE = ListedColormap(["#fef2b5", "#f2d183", "#e1a258", "#c86d3d", "#a63a32", "#72273f"])
LAND_BOUNDS = [0, 5, 15, 30, 100, 450]
EXPOSURE_BOUNDS = [0, 1, 3, 5, 8, 12, 70]


def remap(path, shape, transform):
    with rasterio.open(path) as src:
        side = np.full(shape, np.nan, dtype=np.float32)
        reproject(
            rasterio.band(src, 1), side,
            src_transform=src.transform, src_crs=src.crs, src_nodata=src.nodata,
            dst_transform=transform, dst_crs=CRS, dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
    return side


def relief(ax, bounds, land):
    x0, y0, x1, y1 = bounds
    columns = 2060
    rows = round(columns * (y1-y0) / (x1-x0))
    transform = from_bounds(*(np.array(bounds)*1000), columns, rows)
    base = remap(SOURCES["etopo"], (rows, columns), transform)
    assert np.isfinite(base).all()
    is_land = geometry_mask(land.geometry, out_shape=base.shape, transform=transform, invert=True)
    height = np.maximum(base, 0)
    depth = np.maximum(-base, 0)
    image = np.where(is_land[...,None],
        TERRAIN(BoundaryNorm(LAND_BOUNDS, TERRAIN.N, clip=True)(height))[...,:3],
        DEPTH(Normalize(0, 65, clip=True)(65-depth))[...,:3])
    gy,gx = np.gradient(gaussian_filter(base, 1.15*columns/1050))
    # Low relief shading, bounded to preserve elevation and depth colours.
    lighting = 1 - .16*np.tanh((gy-gx)*columns/1050/9)
    image = np.clip(image * lighting[...,None],0,1)
    ax.imshow(image, extent=(x0,x1,y0,y1), interpolation="nearest", zorder=0)
    km_frame(ax,bounds)
    draw_geography(ax,land,CRS,bounds,facecolor="none",edgecolor="#476458",lw=.30,zorder=1)



def track_set():
    with SOURCES["tracks"].open("rb") as stream:
        archive = ArchiveReader(stream).load()
    selected = {"1956207N13145": ("Wanda, 1956","#ffe1a0"),
                "1997217N06168": ("Winnie, 1997","#d6f6f5"),
                "2018218N18134": ("Yagi, 2018","#f6ad98")}
    tracks = [(track,*selected[track.sid]) for track in archive.data if track.sid in selected]
    assert len(tracks) == len(selected)
    return sorted(tracks, key=lambda item: item[0].sid)


def north_arrow(ax):
    text = ax.text(.94,.951,"N",ha="center",va="center",fontsize=7.3,
                   weight="bold",color="#fff8e6",transform=ax.transAxes,zorder=17)
    text.set_path_effects([pe.withStroke(linewidth=1.6,foreground="#263e57")])
    arrow = ax.annotate("",xy=(.94,.928),xytext=(.94,.860),xycoords="axes fraction",
        arrowprops=dict(arrowstyle="-|>",lw=1.05,color="#fff8e6",
                        mutation_scale=9,shrinkA=0,shrinkB=0),zorder=17)
    arrow.arrow_patch.set_path_effects([pe.withStroke(linewidth=2.1,foreground="#263e57")])


def water_text(ax,x,y,text,rotation=0):
    t=ax.text(x,y,text,ha="center",va="center",fontsize=8,style="italic",
              color="#ebf5f2",rotation=rotation,zorder=15)
    t.set_path_effects([pe.withStroke(linewidth=1.9,foreground="#36586a")])


def local_exposure(ax):
    raw = pd.read_parquet(SOURCES["assets"],columns=["centroid_lon","centroid_lat","value_rebuild_2019"])
    assert len(raw)==585033
    x,y = project(CRS)(raw.centroid_lon,raw.centroid_lat)
    cells = raw.assign(x=np.floor(x).astype(int),y=np.floor(y).astype(int)).groupby(["x","y"]).value_rebuild_2019.agg(["sum","size"])
    show = cells[cells["size"]>=5]
    x0,y0,x1,y1=273,3382,428,3534
    visible=show.query("x>=@x0 and x<@x1 and y>=@y0 and y<@y1")
    assert len(visible)==len(show),(len(visible),len(show))
    assert len(show)==3269
    np.testing.assert_allclose(show["sum"].sum()/raw.value_rebuild_2019.sum(),.9999174056476069,rtol=1e-10)
    assert np.isfinite(raw.value_rebuild_2019).all() and (raw.value_rebuild_2019>=0).all()
    corner=np.array(show.index.tolist())[:,None,:]
    polygons=corner+np.array([[0,0],[1,0],[1,1],[0,1]])[None,:,:]
    colors=EXPOSURE(BoundaryNorm(EXPOSURE_BOUNDS,EXPOSURE.N,clip=True)(show["sum"]/1e9))
    group=PolyCollection(polygons,facecolors=colors,edgecolors="face",linewidths=.055,antialiased=False,zorder=4)
    ax.add_collection(group)
    return {"buildings": len(raw), "visible_cells": len(show), "shown_buildings":int(show["size"].sum()), "rebuild_cny":float(raw.value_rebuild_2019.sum()),
            "share_value_in_visible_cells": float(show["sum"].sum()/raw.value_rebuild_2019.sum())}


def label_site(ax,xy,name,target,symbol):
    ax.scatter(*xy,s=26,marker=symbol,facecolor="#fff9dc",edgecolor="#152e3d",
               linewidth=.76,zorder=18)
    ann=ax.annotate(name,xy,target,textcoords="data",ha="left",va="center",
        fontsize=7.4,color=INK,zorder=19,arrowprops=dict(arrowstyle="-",lw=.52,color="#173744",shrinkB=3.5))
    ann.set_path_effects([pe.withStroke(linewidth=1.55,foreground="white")])


def add_discrete_bar(fig,axpos,colors,text,title):
    ax=fig.add_axes(axpos)
    for j,col in enumerate(colors.colors):
        ax.add_patch(Rectangle((j,0),1,1,facecolor=col,edgecolor="white",linewidth=.24))
    ax.set(xlim=(0,len(text)),ylim=(0,1),xticks=np.arange(len(text))+.5,xticklabels=text,yticks=[])
    ax.tick_params(axis="x",labelsize=7.0,length=0,pad=2)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.set_title(title,loc="left",fontsize=7.7,pad=3)


def main():
    frozen=json.loads((ROOT/'model_upgrade/finalization/maps/figure1_open_terrain/map_sources.json').read_text(encoding="utf-8-sig"))["input_sha256"]
    for source in SOURCES.values():
        assert sha(source)==frozen[str(source.relative_to(ROOT))],source
    wide=(51,3227,646,3808)
    local=(273,3382,428,3534)
    land=gpd.read_file(SOURCES["land"],bbox=(115,26,127,37)).clip((115,26,127,37)).to_crs(CRS)
    districts=gpd.read_file(SOURCES["districts"])
    river=gpd.read_file(SOURCES["river"]).query("geometry_id=='osm_way_47088277'")
    assert len(districts)==16 and len(river)==1
    fig=plt.figure(figsize=(180/25.4,123/25.4),facecolor="white")
    a=fig.add_axes([.013,.259,.475,.696])
    b=fig.add_axes([.513,.259,.475,.696])
    relief(a,wide,land)
    relief(b,local,land)
    draw_geography(a,districts.dissolve(),CRS,wide,facecolor="#e7a955",edgecolor="#ffedbb",lw=.72,zorder=3)
    lonlat=project(CRS)
    for t,name,color in track_set():
        xs,ys=lonlat(t.lon.values,t.lat.values)
        a.plot(xs,ys,color="#263637",lw=1.95,zorder=6,alpha=.78)
        a.plot(xs,ys,color=color,lw=1.13,zorder=7)
    rect=Rectangle((local[0],local[1]),local[2]-local[0],local[3]-local[1],
        ec="white",lw=.8,linestyle="--",facecolor="none",zorder=8)
    a.add_patch(rect)
    a.annotate("Shanghai",xy=lonlat(121.47,31.23),xytext=(260,3565),ha="center",va="center",fontsize=8.5,weight="bold",color=INK,arrowprops=dict(arrowstyle="-",lw=.58,color=INK,shrinkB=1),zorder=18,path_effects=[pe.withStroke(linewidth=2.1,foreground="white")])
    label(a,162,3674,"Jiangsu",size=8.4,style="italic")
    label(a,290,3319,"Zhejiang",size=8.4,style="italic")
    water_text(a,524,3414,"East China Sea",rotation=-11)
    water_text(a,535,3724,"Yellow Sea")
    north_arrow(a)
    scale(a,100,x=.063,y=.88)
    km_frame(a,wide)
    exposure=local_exposure(b)
    draw_geography(b,districts,CRS,local,facecolor="none",edgecolor="#3e504d",lw=.44,zorder=5)
    for color,width in [("#405e6a",1.95),("#c0e3e3",1.08)]:
        draw_geography(b,river,CRS,local,color=color,lw=width,zorder=7)
    label(b,378,3501,"Chongming",size=7.4)
    label(b,379,3436,"Pudong",size=7.6,weight="bold")
    label(b,327,3413,"Jinshan",size=7.2,weight="bold")
    water_text(b,388,3401,"Hangzhou Bay")
    water_text(b,359,3489,"Yangtze estuary",rotation=-32)
    label(b,341,3424,"Huangpu R.",size=7.2,rotation=17,color="#1d4a55")
    airports=pd.read_csv(SOURCES["airports"],usecols=["airport","site_lon","site_lat","obs_utc"])
    airports=airports[airports.obs_utc.str[:4].astype(int)>=2015].drop_duplicates("airport").set_index("airport")
    station=pd.read_csv(SOURCES["offshore"]).drop_duplicates("station").set_index("station")
    for name, destination in [("Hongqiao",(283,3471)),("Pudong",(388,3468))]:
        p=airports.loc[name]
        label_site(b,lonlat(p.site_lon,p.site_lat),name+" airport",destination,"^")
    for name,destination in [("Daji",(399,3420)),("Tanxu",(344,3395))]:
        p=station.loc[name]
        label_site(b,lonlat(p.map_lon_deg,p.map_lat_deg),name,destination,"s")
    north_arrow(b)
    scale(b,20)
    km_frame(b,local)
    for left,key,title in [(.015,"a)","Regional terrain and typhoon tracks"),
                           (.515,"b)","Shanghai buildings and observing sites")]:
        fig.text(left,.963,key,fontsize=10.5,weight="bold",va="center")
        fig.text(left+.042,.963,title,fontsize=8.9,weight="bold",va="center")
    for x, (_,name,color) in zip([.019,.185,.353], track_set()):
        fig.add_artist(Line2D([x,x+.039],[.233,.233],transform=fig.transFigure,
                             color="#344e55",lw=1.9))
        fig.add_artist(Line2D([x,x+.039],[.233,.233],transform=fig.transFigure,
                             color=color,lw=1.0))
        fig.text(x+.048,.233,name,fontsize=7.4,va="center")
    for x,symbol,t in [(.526,"^","Airport"),(.673,"s","Offshore station")]:
        fig.add_artist(Line2D([x],[.233],transform=fig.transFigure,marker=symbol,
            markerfacecolor="#fff9dc",markeredgecolor="#1b3640",markersize=3.7))
        fig.text(x+.013,.233,t,fontsize=7.5,va="center")
    ca=fig.add_axes([.019,.130,.187,.022])
    cb=fig.colorbar(ScalarMappable(norm=Normalize(0,65),cmap=DEPTH.reversed()),cax=ca,
                    orientation="horizontal",ticks=[0,20,40,65])
    cb.ax.set_xticklabels(["0","20","40","≥65"])
    cb.outline.set_visible(False)
    cb.solids.set_rasterized(False)
    cb.solids.set_edgecolor("face")
    cb.solids.set_linewidth(.25)
    cb.ax.tick_params(length=0,labelsize=7,pad=2)
    ca.set_title("Seabed depth (m)",loc="left",fontsize=7.7,pad=3)
    add_discrete_bar(fig,[.225,.13,.273,.022],TERRAIN,["<5","5–15","15–30","30–100","≥100"],"Land elevation (m)")
    add_discrete_bar(fig,[.516,.13,.469,.022],EXPOSURE,
                     ["<1","1–3","3–5","5–8","8–12","≥12"],"Building reconstruction value per 1 km² (bn 2019 CNY)")
    fig.text(.019,.044,"Relief from NOAA ETOPO 2022 (30″). Land from Natural Earth. Tracks from NOAA IBTrACS v4r01.",fontsize=6.7,color=INK)
    fig.text(.019,.014,"Districts via geoBoundaries (CHN-ADM3-62558664, 2017, Lee Beryman). Districts and river © OpenStreetMap contributors, ODbL 1.0.",fontsize=6.7,color=INK,url="https://www.openstreetmap.org/copyright")
    fig.text(.985,.014,"openstreetmap.org/copyright",ha="right",fontsize=6.7,color=INK,url="https://www.openstreetmap.org/copyright")
    output=HERE/"Figure_1"
    fig.savefig(output.with_suffix(".pdf"),dpi=600,metadata={"CreationDate":None,"ModDate":None})
    fig.savefig(output.with_suffix(".png"),dpi=600)
    plt.close(fig)
    with Image.open(output.with_suffix(".png")) as image:
        preview=image.convert("RGB")
        preview.thumbnail((1400,1100))
        preview.save(HERE/"preview_1.png",optimize=True)
    receipt={**exposure,"utm_crs":CRS,"range_km":{"regional":wide,"Shanghai":local},
             "input_sha256":{str(p.relative_to(ROOT)):sha(p) for p in SOURCES.values()}}
    (HERE/"Figure_1_manifest.json").write_text(json.dumps(receipt,indent=2,ensure_ascii=False),encoding="utf-8")


if __name__=="__main__":
    main()
