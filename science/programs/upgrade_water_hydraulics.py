"""Finite-volume checks and a comparable synthetic local Huangpu test."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import anuga
import numpy as np
import pandas as pd
import rasterio
from scipy.ndimage import binary_propagation

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "model_upgrade/evidence/water"
OUTPUT = ROOT / "model_upgrade/water"


def make_domain(nx, ny, dx, n=.035, inlet_columns=None, archive_cell_m=90.):
    coordinates, triangles, boundary = anuga.rectangular_cross(nx, ny, len1=nx * dx, len2=ny * dx)
    if inlet_columns is not None:
        centres = coordinates[triangles].mean(axis=1)
        for face, tag in list(boundary.items()):
            if tag == "top" and int(centres[face[0], 0] // archive_cell_m) in inlet_columns:
                boundary[face] = "inlet"
    domain = anuga.Domain(coordinates, triangles, boundary)
    domain.set_flow_algorithm("DE0")
    domain.set_store(False)
    domain.set_quantity("friction", n)
    return domain


def closed_check(case, dx):
    domain = make_domain(round(400 / dx), round(200 / dx), dx)
    xy = domain.centroid_coordinates
    stage = np.full(len(xy), 1.)
    bed = np.zeros(len(xy))
    if case == "lake_at_rest":
        bed[xy[:, 0] >= 200] = .35
    else:
        stage[xy[:, 0] >= 240.] = 0.
        if case == "dry_barrier":
            bed[(xy[:, 0] >= 160.) & (xy[:, 0] < 240.)] = 2.5
    wall = anuga.Reflective_boundary(domain)
    domain.set_boundary({side: wall for side in domain.get_boundary_tags()})
    domain.set_quantity("elevation", bed, location="centroids")
    domain.set_quantity("stage", np.maximum(stage, bed), location="centroids")
    volumes = []
    shoreline_x = []
    dry_depth = []
    max_momentum = []
    obs_time_s = 20.
    for t in domain.evolve(yieldstep=5., finaltime=obs_time_s):
        depth = domain.quantities["stage"].centroid_values - bed
        volumes.append(float(np.dot(domain.areas, depth)))
        dry_depth.append(float(depth[xy[:, 0] >= 240].max()))
        max_momentum.append(float(np.hypot(domain.quantities["xmomentum"].centroid_values,
                                           domain.quantities["ymomentum"].centroid_values).max()))
        wet = depth >= .01
        shoreline_x.append(float(xy[wet, 0].max()))
    rel_mass = np.max(np.abs(np.asarray(volumes) - volumes[0])) / volumes[0]
    return {"test": case, "cell_m": dx, "n_triangles": len(xy), "initial_volume_m3": volumes[0],
            "relative_mass_error": rel_mass, "max_momentum": max(max_momentum),
            "max_depth_beyond_barrier_m": max(dry_depth), "final_wet_front_x_m": shoreline_x[-1],
            "final_time_s": obs_time_s}


def local_trial(resolution_m, output):
    with rasterio.open(DATA / "pudong_domain_dem_90m_nodef.tif") as ds:
        source_bed = ds.read(1).astype(float)
    with rasterio.open(DATA / "pudong_domain_mask_90m_nodef.tif") as ds:
        source_mask = ds.read(1)
    hydro = pd.read_csv(DATA / "pudong_boundary_conditions.csv")
    # Archived local corridor, from north end and 5.76 km along the channel.
    col_min, col_max = 83, 158
    nr, nc = 64, col_max - col_min
    archive_bed = source_bed[:nr, col_min:col_max]
    kind = source_mask[:nr, col_min:col_max]
    active = kind >= 5
    terrain = np.where(active, archive_bed, 9.)
    terrain[kind == 8] = np.minimum(terrain[kind == 8], -1.)
    # Use the same bed at both resolutions. Refined intersections inherit the input cell value.
    scale = 90 // resolution_m
    inlet_columns = set(np.flatnonzero(kind[0] == 9).tolist())
    domain = make_domain(nc * scale, nr * scale, resolution_m, inlet_columns=inlet_columns)
    xy = domain.centroid_coordinates
    # One archived cell is four solver triangles at 90 m.
    row = nr - 1 - (xy[:, 1] // 90.).astype(int)
    col = (xy[:, 0] // 90.).astype(int)
    bed = terrain[row, col]
    domain.set_quantity("elevation", bed, location="centroids")
    domain.set_quantity("stage", np.maximum(bed, 0.), location="centroids")
    def stage_at(t):
        return float(np.interp(t, hydro.time_s, hydro.boundary_stage_m))
    wall = anuga.Reflective_boundary(domain)
    source = anuga.Time_stage_zero_momentum_boundary(domain, function=stage_at)
    bounds = {name: source if name == "inlet" else wall for name in domain.get_boundary_tags()}
    if "inlet" not in bounds:
        raise RuntimeError("No preserved inlet segments in the selected crop")
    domain.set_boundary(bounds)
    max_depth = np.zeros(len(row))
    balance = []
    for _ in domain.evolve(yieldstep=1800., finaltime=float(hydro.time_s.iloc[-1])):
        depth = domain.quantities["stage"].centroid_values - bed
        max_depth = np.maximum(max_depth, depth)
        balance.append((domain.get_time(), domain.get_water_volume(), domain.get_boundary_flux_integral()))
    routed = np.zeros((nr, nc))
    np.maximum.at(routed, (row, col), max_depth)
    peak = hydro.boundary_stage_m.max()
    seed = np.zeros_like(active)
    seed[0] = kind[0] == 9
    connected = binary_propagation(seed, mask=active & (terrain < peak))
    static = np.where(connected, np.maximum(0., peak - terrain), 0.)
    score = kind == 7
    offsets = np.array(np.where(score)).T
    fields = pd.DataFrame({"archive_row": offsets[:, 0], "archive_col": offsets[:, 1] + col_min,
                           "elevation_m": terrain[score], "connected_hydrostatic_peak_depth_m": static[score],
                           "routed_peak_depth_m": routed[score]})
    fields.to_csv(output / f"pudong_river_only_{resolution_m}m_cells.csv", index=False)
    pd.DataFrame(balance, columns=["elapsed_s","volume_m3","boundary_flux_integral_m3"]).to_csv(
        output / f"pudong_river_only_{resolution_m}m_mass.csv", index=False)
    volumes = np.array(balance)
    if np.max(np.abs(volumes[:, 2])) < 1.:
        raise RuntimeError("Open boundary did not transmit water")
    error = volumes[:, 1] - volumes[0, 1] - (volumes[:, 2] - volumes[0, 2])
    gate = max(volumes[:, 1].max(), 1.)
    return {"cell_m": resolution_m, "n_triangles": len(row), "crop_archived_cells": [nr, nc],
            "n_land_cells": int(score.sum()), "peak_boundary_m": float(peak),
            "relative_peak_storage_mass_error": float(np.abs(error).max() / gate),
            "static_wet_cells_0p10m": int((static[score] >= .10).sum()),
            "routed_wet_cells_0p10m": int((routed[score] >= .10).sum()),
            "routed_peak_depth_m": float(routed[score].max()), "inlet_only": True,
            "scope": "A synthetic 18-hour shared inflow with an archived directional crop and reflective open-crop faces. Historical levels and defences remain unobserved."}


def two_inlet_structure(profile, dx):
    nx, ny = 2700 // dx, 1800 // dx
    coordinates, triangles, boundary = anuga.rectangular_cross(nx, ny, len1=2700, len2=1800)
    centre = coordinates[triangles].mean(axis=1)
    for face, tag in list(boundary.items()):
        x, y = centre[face[0]]
        if profile in ("coast", "joint") and tag == "right" and 300. <= y <= 1500.:
            boundary[face] = "coastal_inlet"
        if profile in ("river", "joint") and tag == "top" and 450. <= x <= 900.:
            boundary[face] = "river_inlet"
    domain = anuga.Domain(coordinates, triangles, boundary)
    domain.set_flow_algorithm("DE0")
    domain.set_store(False)
    domain.set_quantity("friction", .035)
    x, y = np.meshgrid((np.arange(nx) + .5) * dx, (np.arange(ny) + .5) * dx)
    ground = .50 + .00016 * (2700. - x) + .00012 * (1800. - y)
    coast = (x > 2300.) & (y > 300.) & (y < 1500.)
    river = (x > 450.) & (x < 900.) & (y > 450.)
    protected = (x >= 1650.) & (x < 1890.) & (y > 300.) & (y < 1500.) & ((y <= 720.) | (y >= 1000.))
    ground[protected] = 3.2
    ground[coast | river] = -.8
    row = (centre[:, 1] // dx).astype(int)
    col = (centre[:, 0] // dx).astype(int)
    bed = ground[row, col]
    domain.set_quantity("elevation", bed, location="centroids")
    domain.set_quantity("stage", np.maximum(bed, 0.), location="centroids")
    wall = anuga.Reflective_boundary(domain)

    def coastal_stage(t):
        return float(np.interp(t, [0., 7200., 21600.], [0., 1.6, 0.]))

    def river_stage(t):
        return float(np.interp(t, [0., 10800., 21600.], [0., 2., 0.]))

    forcing = {"coastal_inlet": anuga.Time_stage_zero_momentum_boundary(domain, function=coastal_stage),
               "river_inlet": anuga.Time_stage_zero_momentum_boundary(domain, function=river_stage)}
    domain.set_boundary({tag: forcing.get(tag, wall) for tag in domain.get_boundary_tags()})
    max_depth = np.zeros(len(row))
    balance = []
    for _ in domain.evolve(yieldstep=300., finaltime=21600.):
        max_depth = np.maximum(max_depth, domain.quantities["stage"].centroid_values - bed)
        balance.append((domain.get_water_volume(), domain.get_boundary_flux_integral()))
    volume_and_flux = np.asarray(balance)
    volume = volume_and_flux[:, 0]
    net_flux = volume_and_flux[:, 1]
    error = float(np.max(np.abs(volume - volume[0] - (net_flux - net_flux[0]))) / np.max(volume))
    assert np.max(net_flux) > 1. and error < .005
    routed = np.zeros((ny, nx))
    np.maximum.at(routed, (row, col), max_depth)
    seeds_coast = np.zeros_like(ground, dtype=bool)
    seeds_river = np.zeros_like(ground, dtype=bool)
    seeds_coast[:, -1] = (y[:, -1] > 300.) & (y[:, -1] < 1500.)
    seeds_river[-1, :] = (x[-1, :] > 450.) & (x[-1, :] < 900.)
    static = np.zeros_like(ground)
    for present, peak, seed in ((profile in ("coast", "joint"), 1.6, seeds_coast),
                                (profile in ("river", "joint"), 2., seeds_river)):
        if present:
            connection = binary_propagation(seed, mask=ground < peak)
            static = np.maximum(static, np.where(connection, peak - ground, 0.))
    support = ~coast & ~river
    km2 = dx ** 2 / 1e6
    wet_routed = routed[support] >= .10
    wet_static = static[support] >= .10
    return {"profile": profile, "dx_m": dx, "same_boundary_scope": True,
            "off_channel_evaluation_km2": float(support.sum() * km2),
            "connected_static_wet_km2": float(wet_static.sum() * km2),
            "finite_volume_wet_km2": float(wet_routed.sum() * km2),
            "both_wet_km2": float((wet_routed & wet_static).sum() * km2),
            "wet_area_difference_relative_to_finite_volume": float(wet_static.sum() / wet_routed.sum() - 1.),
            "mass_balance_peak_storage_relative_error": error,
            "stage_design": "Constructed separate east coastal (1.6 m) and north river (2.0 m) triangular stage peaks.",
            "case_scope": "Synthetic two-source terrain and barriers. Comparable source masks, bed and threshold within each model pair."}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUTPUT)
    p.add_argument("--skip-local", action="store_true")
    p.add_argument("--two-inlet-only", action="store_true",
                   help="Run and write only the synthetic matched coast/river/joint experiments")
    p.add_argument("--resolution", nargs="+", type=int, choices=(90, 45), default=(90, 45))
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    joint_cases = [two_inlet_structure(branch, dx) for branch in ("coast", "river", "joint") for dx in (150, 90)]
    pd.DataFrame(joint_cases).to_csv(args.out / "anuga_coast_river_joint.csv", index=False)
    if args.two_inlet_only:
        return
    cases = [closed_check(case, dx) for case in ("lake_at_rest", "dry_barrier", "dam_break") for dx in (20,10,5)]
    checks = pd.DataFrame(cases)
    checks.to_csv(args.out / "anuga_synthetic_checks.csv", index=False)
    assert checks.relative_mass_error.max() < .005
    assert checks.loc[checks.test.eq("lake_at_rest"), "max_momentum"].max() < 1e-6
    assert checks.loc[checks.test.eq("dry_barrier"), "max_depth_beyond_barrier_m"].max() < .001
    local = [local_trial(resolution, args.out) for resolution in args.resolution] if not args.skip_local else []
    receipt = {"solver": "ANUGA " + anuga.__version__, "synthetic": checks.to_dict(orient="records"),
               "pudong_river_only": local, "two_inlet_structure": joint_cases,
               "historic_validation": False}
    (args.out / "anuga_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf8")
    print(checks.to_string(index=False), flush=True)
    print(local, flush=True)


if __name__ == "__main__":
    main()
