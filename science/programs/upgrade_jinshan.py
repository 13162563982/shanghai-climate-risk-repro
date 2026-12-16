"""Jinshan real-terrain matched numerical comparison on a constructed 18 h stage."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "model_upgrade/jinshan"
WATER = ROOT / "model_upgrade/evidence/water"
SIDE = 3150
CENTRE = (121.369, 30.730)
SAMPLING = 300.
THRESHOLD = .10


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def solve(dx: int, cfl: float, shoreline: Path, out: Path, hydro, geometry_only: bool):
    import anuga
    import numpy as np
    import pandas as pd
    from pyproj import Transformer
    import rasterio
    from rasterio.warp import reproject, Resampling
    from scipy.ndimage import binary_dilation, binary_propagation
    from upgrade_inundation import CRS, FAB, WORLD, SITES, read_geometry, source_cells, flood_path

    assert SIDE % dx == 0
    n = SIDE // dx
    project = Transformer.from_crs("EPSG:4326", CRS, always_xy=True).transform
    wgs = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True).transform
    xc, yc = project(*CENTRE)
    west, north = round(xc) - SIDE / 2., round(yc) + SIDE / 2.
    geo = rasterio.transform.from_origin(west, north, dx, dx)
    bed = np.full((n, n), np.nan, dtype="float32")
    terrain = FAB / "N30E121_FABDEM_V1-2.tif"
    landcover = np.zeros((n, n), dtype="uint8")
    for source, layer, method, nodata in ((terrain, bed, Resampling.bilinear, np.nan),
                                           (WORLD, landcover, Resampling.nearest, 0)):
        with rasterio.open(source) as src:
            reproject(rasterio.band(src, 1), layer, dst_transform=geo, dst_crs=CRS,
                      resampling=method, dst_nodata=nodata)
    water = (landcover == 80) | (landcover == 0)
    active = np.isfinite(bed) & (~water)
    bed = bed.astype(float)
    seaward_seed = np.zeros_like(active)
    seaward_seed[-1, :] = landcover[-1, :] == 80
    sea = binary_propagation(seaward_seed, mask=landcover == 80)
    shore = read_geometry(shoreline, project)
    labels = source_cells(shore, np.where(active, bed, np.nan), water, geo, SITES, project, "coast")
    candidates = (labels >= 0) & active
    sources = candidates & binary_dilation(sea)
    if not (sea.any() and sources.any()):
        raise ValueError(f"No mapped shoreline intersects ocean-connected cells at {dx} m")
    source_map = np.where(sources, 0, -1).astype(np.int16)
    layout = np.where(active, bed, np.nan)
    threshold, length, _ = flood_path(layout, source_map, float(dx), np.inf, -np.inf)
    xy, triangles, _ = anuga.rectangular_cross(n, n, len1=SIDE, len2=SIDE)
    # Drop water and unsurveyed cells entirely. Each remaining shore face is
    # identified from its actual adjacent ocean pixel; all others are reflective.
    locations = xy[triangles].mean(axis=1)
    row = n - 1 - (locations[:, 1] // dx).astype(int)
    col = (locations[:, 0] // dx).astype(int)
    keep = active[row, col]
    triangles, row, col = triangles[keep], row[keep], col[keep]
    used, numbering = np.unique(triangles, return_inverse=True)
    xy = xy[used]
    triangles = numbering.reshape((-1, 3))
    unpaired = {}
    for cell, nodes in enumerate(triangles):
        for opposite in range(3):
            edges = tuple(sorted((int(nodes[(opposite + 1) % 3]), int(nodes[(opposite + 2) % 3]))))
            if edges in unpaired:
                del unpaired[edges]
            else:
                unpaired[edges] = (cell, opposite)
    faces, inlet_faces = {}, []
    anuga_inlet = np.zeros_like(active)
    for edges, (cell, opposite) in unpaired.items():
        r, c = row[cell], col[cell]
        edge_centre = xy[list(edges)].mean(axis=0)
        next_xy = 2 * edge_centre - np.array([(c + .5)*dx, (n - r - .5)*dx])
        next_row, next_col = n - 1 - int(np.floor(next_xy[1]/dx)), int(np.floor(next_xy[0]/dx))
        inlet = (sources[r, c] and 0 <= next_row < n and 0 <= next_col < n and sea[next_row, next_col])
        faces[cell, opposite] = "inlet" if inlet else "wall"
        if inlet:
            anuga_inlet[r, c] = True
            inlet_faces.append((r, c, next_row, next_col, west + edge_centre[0],
                                north - SIDE + edge_centre[1], float(bed[r, c])))
    if not np.array_equal(anuga_inlet, sources):
        raise ValueError("The static and routed shore masks do not match")
    detail = {"grid_m": dx, "cfl": cfl, "n_triangles": len(triangles), "n_land": int(active.sum()),
              "n_source_cells": int(sources.sum()), "n_coastal_faces": len(inlet_faces),
              "nonmissing_cover_cells": int(np.count_nonzero(landcover)),
              "utm_west": west, "utm_north": north,
              "minimum_shore_m": float(bed[sources].min()), "maximum_shore_m": float(bed[sources].max())}
    print(json.dumps(detail), flush=True)
    if geometry_only:
        return detail, None
    suffix = f"{dx}m_cfl{round(cfl*100):02d}"
    pd.DataFrame(inlet_faces, columns=["row", "col", "sea_row", "sea_col", "utm_easting_m", "utm_northing_m",
                                       "inlet_bed_m"]).to_csv(out/f"inlet_{suffix}.csv", index=False)
    domain = anuga.Domain(xy, triangles, faces)
    domain.set_flow_algorithm("DE0")
    domain.set_cfl(cfl)
    domain.set_store(False)
    domain.set_quantity("friction", .035)
    solver_bed = bed[row, col]
    domain.set_quantity("elevation", solver_bed, location="centroids")
    domain.set_quantity("stage", solver_bed.copy(), location="centroids")
    stage_at = lambda t: float(np.interp(t, hydro.time_s, hydro.boundary_stage_m))
    coast = anuga.Time_stage_zero_momentum_boundary(domain, function=stage_at)
    domain.set_boundary({"inlet": coast, "wall": anuga.Reflective_boundary(domain)})
    np.testing.assert_allclose(domain.centroid_coordinates, locations[keep], atol=.0001)
    areas = domain.areas
    area_per_cell = np.zeros_like(bed)
    np.add.at(area_per_cell, (row, col), areas)
    np.testing.assert_allclose(area_per_cell[active], dx**2)
    track = []
    peak = np.zeros_like(bed)
    hydrostatic_peak = np.zeros_like(bed)
    route_peak = np.zeros_like(bed)
    for elapsed in domain.evolve(yieldstep=SAMPLING, finaltime=float(hydro.time_s.iloc[-1])):
        stage = stage_at(elapsed)
        # Four triangles per cell. Aggregate at each step *before* updating
        # cell maxima, so one wet corner cannot classify a whole grid cell.
        depths = np.maximum(0., domain.quantities["stage"].centroid_values - solver_bed)
        routed = np.zeros_like(bed)
        np.add.at(routed, (row, col), depths * areas / (dx * dx))
        off_land = np.where(active, bed, stage)
        connected = active & (stage > threshold)
        hydrostatic = np.where(connected, np.maximum(stage - off_land, 0.), 0.)
        reach = min(45000., max(500., stage / .0001))
        proxy = np.where((length <= reach) & connected, hydrostatic * np.exp(-3.*length/reach), 0.)
        peak = np.maximum(peak, routed)
        hydrostatic_peak = np.maximum(hydrostatic_peak, hydrostatic)
        route_peak = np.maximum(route_peak, proxy)
        record = dict(time_s=elapsed, stage_m=stage, volume_m3=domain.get_water_volume(),
                      boundary_flux_m3=domain.get_boundary_flux_integral(),
                      routed_wet_cells=int((routed >= THRESHOLD).sum()),
                      static_connected_wet_cells=int((hydrostatic >= THRESHOLD).sum()),
                      proxy_wet_cells=int((proxy >= THRESHOLD).sum()),
                      routed_peak_depth_m=float(routed.max()))
        track.append(record)
    diag = pd.DataFrame(track)
    residual = (diag.volume_m3 - diag.volume_m3.iloc[0]) - (diag.boundary_flux_m3 - diag.boundary_flux_m3.iloc[0])
    relative = float(abs(residual).max() / max(1., diag.volume_m3.max()))
    diag["mass_residual_m3"] = residual
    diag.to_csv(out/f"evolution_{suffix}.csv", index=False, float_format="%.12g")
    rr, cc = np.where(active)
    x, y = rasterio.transform.xy(geo, rr, cc)
    longitude, latitude = wgs(np.asarray(x), np.asarray(y))
    cell_summary = pd.DataFrame(dict(row=rr, col=cc, utm_easting_m=x, utm_northing_m=y,
                                     lon=longitude, lat=latitude, bed_m=bed[active],
                                     shore_source=sources[active], route_distance_m=length[active],
                                     pass_height_m=threshold[active], routed_depth_m=peak[active],
                                     connected_depth_m=hydrostatic_peak[active], proxy_depth_m=route_peak[active]))
    cell_summary.to_csv(out/f"cells_{suffix}.csv", index=False, float_format="%.12g")
    score = active
    wet_routed = (peak >= THRESHOLD) & score
    detail.update({"stage_peak_m": float(hydro.boundary_stage_m.max()), "mass_error": relative,
                   "peak_volume_m3": float(diag.volume_m3.max()), "wet_cells": int(wet_routed.sum()),
                   "wet_km2": float(wet_routed.sum() * dx * dx / 1e6), "step_count": int(domain.get_number_of_timesteps())
                   if hasattr(domain, "get_number_of_timesteps") else None,
                   "peak_routed_depth_m": float(peak.max())})
    for name, estimate in [("connected", hydrostatic_peak), ("proxy", route_peak)]:
        wet = (estimate >= THRESHOLD) & score
        detail[name + "_wet_cells"] = int(wet.sum())
        detail[name + "_wet_km2"] = float(wet.sum() * dx * dx / 1e6)
        detail[name + "_overlap_cells"] = int((wet_routed & wet).sum())
        detail[name + "_jaccard"] = float((wet_routed & wet).sum() / max(1, (wet_routed | wet).sum()))
        detail[name + "_depth_mae_m"] = float(np.mean(np.abs(peak[active] - estimate[active])))
    if not np.all(np.isfinite(peak)) or relative > .005:
        raise ValueError(f"ANUGA failed depth/mass check {detail}")
    print(json.dumps(detail, ensure_ascii=False), flush=True)
    return detail, (active, peak)


def child(args):
    import numpy as np
    import pandas as pd
    from upgrade_inundation import FAB, WORLD
    import anuga
    source = WATER / "pudong_boundary_conditions.csv"
    hydro = pd.read_csv(source)
    if tuple(hydro.time_s.iloc[[0, -1]]) != (0, 64800) or not np.isclose(hydro.boundary_stage_m.max(), 4.5):
        raise ValueError("Unexpected forcing series")
    hydro.to_csv(args.out / "constructed_boundary.csv", index=False)
    results, states = [], {}
    for dx, cfl in [(150,.90), (90,.90), (90,.45)]:
        record, fields = solve(dx, cfl, args.shoreline, args.out, hydro, args.geometry_only)
        results.append(record)
        states[dx, cfl] = fields
    if args.geometry_only:
        return
    tests = []
    for compare, reference, field in [((150,.9),(90,.9),"mesh_and_terrain"), ((90,.9),(90,.45),"temporal")]:
        coarse, p = states[compare]
        fine, q = states[reference]
        factor1, factor2 = compare[0]//30, reference[0]//30
        p = np.repeat(np.repeat(p, factor1, axis=0), factor1, axis=1)
        q = np.repeat(np.repeat(q, factor2, axis=0), factor2, axis=1)
        support = (np.repeat(np.repeat(coarse, factor1, axis=0), factor1, axis=1) &
                   np.repeat(np.repeat(fine, factor2, axis=0), factor2, axis=1))
        assert support.shape == (105, 105)
        first, second = p[support] >= THRESHOLD, q[support] >= THRESHOLD
        tests.append({"type": field, "common_land_km2": float(support.sum() * .0009),
                      "first_wet_km2": float(first.sum() * .0009),
                      "second_wet_km2": float(second.sum() * .0009),
                      "wet_mask_jaccard": float((first & second).sum() / max(1, (first | second).sum())),
                      "peak_depth_mae_m": float(np.mean(abs(p[support]-q[support])))})
    pd.DataFrame(results).to_csv(args.out/"matched_jinshan.csv", index=False, float_format="%.12g")
    info = {"solver": f"ANUGA {anuga.__version__}", "scope": "Constructed coastal-only stress test on FABDEM terrain",
            "historical_validation": False, "centre_lonlat": CENTRE, "common_crop_width_metres": SIDE,
            "crs": "EPSG:32651", "threshold_m": THRESHOLD, "output_step_s": SAMPLING,
            "boundary": "4.5 m at 6 h, 0 m at 0 and 18 h. No astronomical tide or river entrance.",
            "timing": "Model comparisons share an inlet stage function. Finite-volume CFL adapts the internal step.",
            "geometry": "Mapped shoreline buffered by one grid cell, intersecting land edges with south-connected WorldCover water. Interior water, cropped perimeter and other edges reflective.",
            "context": "The mapped geometry varies at each resolution. Mesh/terrain comparison is not a pure numerical convergence order. No surveyed crest, structure failures or local absolute stage reconstruction.",
            "source_hashes": {path.name: digest(path) for path in (FAB/"N30E121_FABDEM_V1-2.tif", WORLD,
                               args.shoreline, source)},
            "model_groups": results, "comparisons": tests}
    (args.out/"jinshan_receipt.json").write_text(json.dumps(info, indent=2, allow_nan=False)+"\n", "utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT)
    p.add_argument("--shoreline", type=Path, default=ROOT/"work/closure-cold-author/upstream/results/cold/coast/shoreline.geojson")
    p.add_argument("--geometry-only", action="store_true")
    p.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    if args.worker:
        child(args)
        return
    sys.path.insert(0, str(ROOT))
    import reproduce
    from windows_paths import short_project_path
    with short_project_path(ROOT) as short:
        reproduce.ROOT = short
        relative = Path(args.out).resolve().relative_to(ROOT)
        shoreline = args.shoreline.resolve().relative_to(ROOT)
        target = short / relative
        private = short / "model_upgrade/jinshan/runtime"
        private.mkdir(exist_ok=True, parents=True)
        exe = short / "environment/active/python.exe"
        env = reproduce.environment(exe, private, True)
        dependencies = short / "model_upgrade/evidence/water/solver_runtime"
        if not (dependencies / "anuga/__init__.py").is_file():
            dependencies = private / "dependencies"
            subprocess.run([str(exe), "-B", "-m", "pip", "install", "--no-index", "--no-deps",
                            "--find-links", str(short/"model_upgrade/evidence/water/wheels"),
                            "--target", str(dependencies), "anuga==4.2.0", "dill==0.4.1", "meshpy==2026.1.1"],
                           cwd=private, env=env, check=True)
        env["PYTHONPATH"] = str(dependencies) + os.pathsep + env.get("PYTHONPATH", "")
        cmd = [str(exe), "-B", "-X", "utf8", str(short/"programs/upgrade_jinshan.py"), "--worker",
               "--out", str(target), "--shoreline", str(short/shoreline)]
        if args.geometry_only:
            cmd.append("--geometry-only")
        subprocess.run(cmd, cwd=private, env=env, check=True)


if __name__ == "__main__":
    main()
