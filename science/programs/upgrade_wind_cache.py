"""Build preferred-agency H10 without the damage-irrelevant wind storage cutoff."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import pickle
from types import SimpleNamespace

import numpy as np
from physical_catalogue_experiment import TrackPool, checkpoint_valid, write_checkpoint
from physical_defence import input_arguments
from physical import REVISION


def track_inputs(args):
    base = args.upstream / "results/cold/wind/tc_tracks_shanghai.pkl"
    yield "native", base
    yield "hourly", None
    for count in args.counts:
        for seed in args.seeds:
            yield f"n{count}_s{seed}", None


def build(args):
    from climada.hazard import Centroids, TCTracks
    from climada.hazard.trop_cyclone import TropCyclone

    from physical_defence import physical_engine
    engine, _, _, _, _, _ = physical_engine(args)
    left, bottom, right, top = engine.cfg.SHANGHAI_BBOX
    step = engine.cfg.MODEL_RESOLUTION_DEG
    lon, lat = np.meshgrid(np.arange(left, right+step/2, step), np.arange(bottom, top+step/2, step))
    used, inverse = np.unique(engine.a.pts.gdf.centr_TC, return_inverse=True)
    grid = Centroids(lat=lat.ravel(), lon=lon.ravel())
    centroids = Centroids(lat=grid.lat[used], lon=grid.lon[used])
    centroids.gdf["dist_coast"] = grid.get_dist_coast()[used]
    fingerprint = hashlib.sha256(used.tobytes()).hexdigest()
    base = args.upstream / "results/cold/wind/tc_tracks_shanghai.pkl"
    with base.open("rb") as stream:
        native = pickle.load(stream)
    after = hashlib.sha256(base.read_bytes()).hexdigest()
    pool = TrackPool(args.workers) if args.workers > 1 else None
    try:
        for name, _ in track_inputs(args):
            if args.select and name not in args.select:
                continue
            contract = dict(native_sha256=after, selected_grid_indices=fingerprint,
                            catalogue=name, threshold_ms=.0001, max_dist_km=300, version=1)
            folder = args.checkpoints / name
            if checkpoint_valid(folder, "wind", contract):
                print(f"Verified {name}", flush=True)
                continue
            folder.mkdir(parents=True, exist_ok=True)
            tracks = TCTracks([track.copy(deep=True) for track in native.data])
            if name != "native":
                tracks.equal_timestep()
            if name.startswith("n") and name != "native":
                count, seed = (int(a[1:]) for a in name.split("_"))
                tracks.calc_perturbed_trajectories(nb_synth_tracks=count, seed=seed)
            hazard = TropCyclone.from_tracks(tracks, centroids=centroids, model="H10",
                pool=pool, max_memory_gb=.75, intensity_thres=.0001, max_dist_eye_km=300)
            hazard.pool = None
            with (folder / "tracks.pkl").open("wb") as stream:
                pickle.dump(tracks, stream)
            hazard.write_hdf5(str(folder / "wind.hdf5"))
            np.save(folder / "asset_wind_index.npy", inverse)
            write_checkpoint(folder, "wind", contract, ("tracks.pkl", "wind.hdf5", "asset_wind_index.npy"))
            print(f"Rebuilt {name} for {len(tracks.data)} tracks", flush=True)
    finally:
        if pool:
            pool.close()


def main():
    parser = ArgumentParser(description=__doc__)
    input_arguments(parser)
    parser.add_argument("--checkpoints", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--counts", type=int, nargs="+", default=[10,30,50])
    parser.add_argument("--seeds", type=int, nargs="+", default=[54,1501,2843,4181,7907])
    parser.add_argument("--select", nargs="+")
    args = parser.parse_args()
    if args.upstream is None:
        parser.error("--upstream is required")
    build(args)


if __name__ == "__main__":
    main()

