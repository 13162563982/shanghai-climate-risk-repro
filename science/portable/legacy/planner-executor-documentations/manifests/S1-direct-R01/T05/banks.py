"""Rebuild Huangpu banks on supported water polygons, in metres. No gap filling."""
import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import polygonize, substring, transform, unary_union

from build_templates import ARCH, CONF, GEOM, RAW, MAN, UTM, WGS, centreline, constants, read, write_json

def points(e):
    return [(q["lon"],q["lat"]) for q in e.get("geometry",[]) if q and "lon" in q]

def restore_water():
    ways=[]
    relations=[]
    for e in read(RAW/"water_polygons.json")["elements"]:
        if e["type"]=="way" and len(points(e))>=4 and points(e)[0]==points(e)[-1]:
            # The way-only layer is also computed exactly as in T00 for reference.
            ways.append(Polygon(points(e)).buffer(0))
        elif e["type"]=="relation":
            rings={}
            for role in ("outer","inner"):
                lines=[LineString(points(m)) for m in e["members"] if m.get("role")==role and len(points(m))>=2]
                ringpolys=list(polygonize(unary_union(lines))) if lines else []
                if lines and not ringpolys:
                    raise ValueError(f"Unclosed {role} ring in relation {e['id']}")
                rings[role]=unary_union(ringpolys)
            geom=rings["outer"].difference(rings["inner"])
            if geom.is_empty or not geom.is_valid:
                raise ValueError(f"Invalid reconstructed relation {e['id']}")
            relations.append((e["id"],geom))
    legacy=transform(UTM.transform,unary_union(ways))
    water=transform(UTM.transform,unary_union(ways+[p for ref,p in relations]))
    return legacy,water,[ref for ref,p in relations]

def normalize(name):
    try: return name.encode("latin-1").decode()
    except (UnicodeError,AttributeError): return name

def station_positions(center):
    script=GEOM/"脚本/合成_黄浦江防汛墙.py"
    base=constants(script,["MANUAL","SEGMENTS"])
    segments=base["SEGMENTS"]
    manual=base["MANUAL"]
    raw_pts={}
    for f in sorted(RAW.glob("anchors*.json")):
        for e in read(f)["elements"]:
            n=normalize(e.get("_qname") or e.get("tags",{}).get("name",""))
            if not n: continue
            if "center_" in f.name:
                xy=e.get("center") or {}
                coords=[(xy["lon"],xy["lat"])] if xy else []
            else:
                coords=points(e) or ([(e["lon"],e["lat"])] if e["type"]=="node" and "lon" in e else [])
                if not coords:
                    coords=[xy for m in e.get("members",[]) for xy in points(m)]
            raw_pts.setdefault(n,[]).extend(coords)
    rows={}
    for name in dict.fromkeys(n for seg in segments for n in seg[1:5]):
        coords=[manual[name]] if name in manual else raw_pts.get(name,[])
        src="manual" if name in manual else "osm"
        if not coords: continue
        mpts=[Point(UTM.transform(*xy)) for xy in coords]
        point=min(mpts,key=center.distance)
        chain=center.project(point)
        lon,lat=WGS.transform(point.x,point.y)
        rows[name]=dict(anchor=name,source=src,chainage_m=chain,src_lon=lon,src_lat=lat,lateral_dist_m=point.distance(center),n_source_vertices=len(coords))
    # T00 used the median spacing of substantive distinct anchor intervals.
    chain=np.sort([r["chainage_m"] for r in rows.values()])
    valid_gaps=np.diff(chain)
    gap=float(np.median(valid_gaps[valid_gaps>2000.0]))
    for name,start in [("西荷泾","闸港嘴"),("千步泾","金汇港")]:
        assert name not in rows
        s=rows[start]["chainage_m"]+gap
        assert s<center.length
        rows[name]=dict(anchor=name,source="extrapolated",chainage_m=s,src_lon=None,src_lat=None,lateral_dist_m=None,n_source_vertices=0)
    assert pd.Series([r["source"] for r in rows.values()]).value_counts().to_dict()=={"osm":15,"manual":4,"extrapolated":2}
    orig=pd.read_csv(GEOM/"数据/合成_黄浦江锚点.csv").set_index("锚点")
    for name,row in rows.items(): row["legacy_degree_length_x111_32_index"]=orig.loc[name,"s_km"]
    return segments,rows

def ring_candidates(water):
    polys=list(water.geoms) if water.geom_type=="MultiPolygon" else [water]
    return [(p,LineString(r.coords)) for p in polys for r in [p.exterior,*p.interiors]]

def crossing(p,tangent,bank,poly_and_ring):
    # Direction is upstream. Western bank is on the right, eastern bank on the left.
    tangent=tangent/np.hypot(*tangent)
    normal=np.array([-tangent[1],tangent[0]])*(1 if bank=="浦东" else -1)
    ray=LineString([p.coords[0],np.asarray(p.coords[0])+normal*2000.0])
    found=[]
    for i,(poly,ring) in enumerate(poly_and_ring):
        if not shapely.contains(poly,p): continue
        hits=ray.intersection(ring)
        for h in shapely.get_parts(hits):
            if h.geom_type=="Point": found.append((p.distance(h),i,h))
    if not found: return None
    w,i,h=min(found,key=lambda q:q[0])
    if w<120 or w>800: return None
    return i,h

def connect(prev,hit,rings,spacing):
    if prev is None or hit is None or prev[0]!=hit[0]: return None
    ring=rings[hit[0]][1]
    s0,s1=ring.project(prev[1]),ring.project(hit[1])
    reverse=s0>s1
    a,b=sorted([s0,s1])
    if b-a<=ring.length/2:
        line=substring(ring,a,b)
    else:
        x,y=substring(ring,b,ring.length),substring(ring,0,a)
        coords=list(x.coords)+list(y.coords)[1:]
        line=LineString(coords[::-1]) if len(coords)>1 else None
    if line is None or line.geom_type!="LineString" or line.length==0: return None
    # Reject detours into side channels/berths that jump more than four transect spacings.
    if line.length>4*spacing: return None
    return shapely.reverse(line) if reverse else line

def compare_local_corridor(out, center, water, arcs, intervals):
    """Pair an asset only to the supported reach on its own side at its chainage."""
    b=pd.read_parquet(ARCH/"building_skeleton.parquet",columns=["building_id","centroid_lon","centroid_lat","district"])
    distances=pd.read_parquet(out/"building_corridor_distances.parquet",columns=["building_id","dist_osm_m"])
    assert distances.building_id.equals(b.building_id)
    cfg=constants(CONF,["HYBRID_HUANGPU_PRIORITY_DISTRICTS","HYBRID_HUANGPU_BANKFULL_DEPTH_M","HYBRID_HUANGPU_DECAY_DISTANCE_M","HYBRID_HUANGPU_MAX_REACH_M","HYBRID_HUANGPU_MIN_RIVER_DEPTH_M"])
    # Include any point that can be reached under a bank offset of up to 800 m.
    keep=b.district.isin(cfg["HYBRID_HUANGPU_PRIORITY_DISTRICTS"]).values & (distances.dist_osm_m.to_numpy() <= cfg["HYBRID_HUANGPU_MAX_REACH_M"]+800)
    b=b.loc[keep].copy().reset_index(drop=True)
    x,y=UTM.transform(b.centroid_lon.values,b.centroid_lat.values)
    pts=shapely.points(x,y)
    s=shapely.line_locate_point(center,pts)
    curs=shapely.get_coordinates(shapely.line_interpolate_point(center,s))
    leads=shapely.get_coordinates(shapely.line_interpolate_point(center,np.minimum(center.length,s+20)))
    tails=shapely.get_coordinates(shapely.line_interpolate_point(center,np.maximum(0,s-20)))
    vec=leads-tails
    side=np.where(vec[:,0]*(y-curs[:,1])-vec[:,1]*(x-curs[:,0])>0,"浦东","浦西")
    dry=~shapely.covers(water,pts)
    baseline=np.load(out/"huangpu_template_primary.npy")[keep]
    base_dist=distances.dist_osm_m.to_numpy()[keep]
    details=[]
    totals=[]
    for (seg,bank),blocks in intervals.items():
        left=np.array([a for a,d in blocks])
        right=np.array([d for a,d in blocks])
        match=np.searchsorted(left,s,side="right")-1
        valid=(match>=0)&(s<right[np.clip(match,0,len(right)-1)])&(side==bank)&dry
        k=np.flatnonzero(valid)
        if len(k)==0: continue
        line=unary_union(arcs[seg,bank])
        bd=shapely.distance(pts[k],line)
        alt=cfg["HYBRID_HUANGPU_BANKFULL_DEPTH_M"]*np.exp(-bd/cfg["HYBRID_HUANGPU_DECAY_DISTANCE_M"])
        alt[(bd>cfg["HYBRID_HUANGPU_MAX_REACH_M"])|(alt<cfg["HYBRID_HUANGPU_MIN_RIVER_DEPTH_M"])]=0
        for district in sorted(b.district.iloc[k].unique()):
            ii=np.flatnonzero(b.district.values[k]==district)
            gi=k[ii]
            h0=baseline[gi]
            h1=alt[ii]
            dd=bd[ii]-base_dist[gi]
            totals.append({"seg":seg,"bank":bank,"district":district,"matched_buildings":len(gi),"median_distance_change_m":float(np.median(dd)),"p90_abs_distance_change_m":float(np.quantile(np.abs(dd),.9)),"mean_abs_template_change_m":float(np.mean(np.abs(h1-h0))),"centreline_nonzero":np.count_nonzero(h0),"bank_nonzero":np.count_nonzero(h1),"unit_response_only":True})
        details.append(pd.DataFrame({"building_id":b.building_id.values[k],"district":b.district.values[k],"seg":seg,"bank":bank,"chainage_m":s[k],"osm_centre_dist_m":base_dist[k],"supported_bank_dist_m":bd,"centreline_unit_response_m":baseline[k],"bank_unit_response_m":alt}))
    frame=pd.concat(details,ignore_index=True)
    assert frame.building_id.is_unique
    frame.to_parquet(out/"local_bank_pairing.parquet",index=False)
    pd.DataFrame(totals).to_csv(out/"local_bank_comparison.csv",index=False)
    return len(frame)

def reconstruct(out):
    _,center=centreline()
    legacy,water,relids=restore_water()
    rings=ring_candidates(water)
    for p,_ in rings: shapely.prepare(p)
    segments,anchors=station_positions(center)
    pd.DataFrame(anchors.values()).sort_values("chainage_m").to_csv(out/"metric_anchor_chainage.csv",index=False)
    official=pd.read_csv(GEOM.parent/"黄浦江防汛墙_墙顶标高_2025年版.csv")
    previous=gpd.read_file(GEOM/"数据/合成_黄浦江防汛墙.geojson").to_crs(32651).set_index(["seg","bank"])
    total=float(previous.geometry.length.sum()/1000)
    assert abs(total-127.58)<0.05
    rows=[]
    vertices=[]
    features=[]
    expanded=[]
    arcs_by_reach={}
    intervals_by_reach={}
    oldnums={(d["seg"],d["bank"]):d["median_m"] for d in read(MAN/"S1-T00-A01/recompute_core.json")["wall_to_water_boundary"]}
    stations=[]
    for seg,w0,w1,e0,e1,crest in segments:
        assert np.isclose(official.loc[official["序号"]==seg,"防汛墙设计标高_m"].iloc[0],crest)
        for bank,a,b in [("浦西",w0,w1),("浦东",e0,e1)]:
            lo,hi=[anchors[n]["chainage_m"] for n in [a,b]]
            assert hi>lo
            old=previous.loc[(seg,bank)].geometry
            vs=shapely.points(np.asarray(old.coords))
            od=shapely.distance(vs,legacy.boundary)
            ud=shapely.distance(vs,water.boundary)
            assert abs(float(np.median(od))-oldnums[seg,bank])<0.3
            for idx,(p,d,u) in enumerate(zip(vs,od,ud)):
                vertices.append((seg,bank,idx,p.x,p.y,d,u))
            ss=np.linspace(lo,hi,max(2,int(np.ceil((hi-lo)/75))+1))
            hits=[]
            for s in ss:
                c=center.interpolate(s)
                lead=np.array(center.interpolate(min(center.length,s+20)).coords[0])
                tail=np.array(center.interpolate(max(0,s-20)).coords[0])
                hit=crossing(c,lead-tail,bank,rings)
                hits.append(hit)
                stations.append({"seg":seg,"bank":bank,"chainage_m":s,"water_supported":hit is not None,"easting_m":None if hit is None else hit[1].x,"northing_m":None if hit is None else hit[1].y,"halfwidth_m":None if hit is None else hit[1].distance(c)})
            spacing=ss[1]-ss[0]
            arcs=[connect(i,j,rings,spacing) for i,j in zip(hits,hits[1:])]
            n_arcs=sum(l is not None for l in arcs)
            full=n_arcs==len(arcs)
            issue=seg in (3,9,10)
            accept=n_arcs>0 and (not issue or full) and anchors[b]["source"]!="extrapolated"
            usage=("full_supported" if full else "supported_subsections_only") if accept else "excluded"
            for idx,line in enumerate(arcs):
                if line is None: continue
                coords=np.asarray(line.coords)
                fit=shapely.distance(shapely.points(coords),water.boundary)
                if fit.max()>0.01: raise ValueError("Bank link left the water boundary")
                expanded.append({"seg":seg,"bank":bank,"interval":idx,"s_from_m":ss[idx],"s_to_m":ss[idx+1],"length_m":line.length,"max_vertex_distance_m":fit.max(),"max_station_to_station_m":spacing,"eligible":accept})
                if accept:
                    arcs_by_reach.setdefault((seg,bank),[]).append(line)
                    intervals_by_reach.setdefault((seg,bank),[]).append((ss[idx],ss[idx+1]))
                    features.append({"type":"Feature","geometry":mapping(transform(WGS.transform,line)),"properties":{"seg":seg,"bank":bank,"s_from_m":ss[idx],"s_to_m":ss[idx+1],"source":"OSM contiguous water boundary","use":"local geometry sensitivity","wall_elevation_used":False}})
            rows.append({"seg":seg,"bank":bank,"from":a,"to":b,"from_source":anchors[a]["source"],"to_source":anchors[b]["source"],"s_from_m":lo,"s_to_m":hi,"s_length_m":hi-lo,"old_geom_km":old.length/1000,"old_way_median_m":float(np.median(od)),"old_way_p90_m":float(np.quantile(od,.9)),"old_way_max_m":float(np.max(od)),"old_to_restored_water_median_m":float(np.median(ud)),"old_to_restored_water_p90_m":float(np.quantile(ud,.9)),"old_to_restored_water_max_m":float(np.max(ud)),"valid_cross_sections":sum(h is not None for h in hits),"cross_sections":len(ss),"connected_section_pairs":n_arcs,"possible_section_pairs":len(arcs),"used_station_length_m":n_arcs*spacing if accept else 0.0,"used_bank_length_m":sum(l.length for l in arcs if l is not None) if accept else 0.0,"engineering_design_crest_wusong_m":crest,"usage":usage})
    assert len(rows)==20 and len(features)>0
    pd.DataFrame(vertices,columns=["seg","bank","old_vertex","utm_x","utm_y","old_way_boundary_m","reconstructed_water_boundary_m"]).to_csv(out/"legacy_bank_vertices.csv",index=False)
    pd.DataFrame(stations).to_csv(out/"bank_transects.csv",index=False)
    pd.DataFrame(rows).to_csv(out/"huangpu_geometry_audit.csv",index=False)
    pd.DataFrame(expanded).to_csv(out/"reconstructed_bank_arc_fit.csv",index=False)
    write_json(out/"supported_bank_sections.geojson",{"type":"FeatureCollection","features":features})
    paired=compare_local_corridor(out,center,water,arcs_by_reach,intervals_by_reach)
    return {"old_total_bank_length_km":total,"relation_count":len(relids),"relation_ids":relids,"valid_local_arc_count":len(features),"land_buildings_paired_to_same_bank_and_supported_chainage":paired,"n_banks":len(rows),"issue_lines":[{k:r[k] for k in ("seg","bank","old_way_median_m","valid_cross_sections","cross_sections","connected_section_pairs","possible_section_pairs","usage")} for r in rows if r["seg"] in (3,9,10)],"section_rules":"Upstream-normal cross-sections at <=75 m; nearest crossing of a polygon containing the centre point within old supported 120–800 m half-width. Consecutive hits must share a ring; retained arc follows that ring, max 4x spacing. No bridging; known problematic banks require complete attachment; extrapolated termini excluded."}
