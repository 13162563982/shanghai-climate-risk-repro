"""Generate and evaluate independently constructed 10/30/50-member catalogues."""
import argparse
from functools import partial
import hashlib
import json
import logging
import os
from pathlib import Path
import pickle
import time

for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import numpy as np
import pandas as pd

from physical import REVISION
from physical_defence import input_arguments
from physical_perturbation import DEFAULT_SEEDS


COUNTS = (10, 30, 50)


def run_single_track(function, track, centroid_arguments):
    logging.getLogger("climada.hazard.trop_cyclone.trop_cyclone_windfields").setLevel(logging.ERROR)
    return function(track, *centroid_arguments)


class TrackPool:
    """Send the common centroid arguments once per batch to the process pool."""
    def __init__(self, size):
        from pathos.pools import ProcessPool
        self.ncpus = size
        self.pool = ProcessPool(nodes=size)

    def map(self, function, tracks, *fixed_arguments, chunksize=None):
        return self.pool.map(partial(run_single_track, function, centroid_arguments=tuple(
            next(argument) for argument in fixed_arguments
        )), tracks, chunksize=8)

    def close(self):
        self.pool.close()
        self.pool.join()
        self.pool.clear()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checkpoint_valid(folder, key, expected):
    receipt_file = folder / f"{key}.json"
    if not receipt_file.is_file():
        return False
    receipt = json.loads(receipt_file.read_text(encoding="utf-8"))
    return receipt["inputs"] == expected and all(
        (folder / name).is_file() and digest(folder / name) == value for name, value in receipt["outputs"].items()
    )


def write_checkpoint(folder, key, inputs, files):
    receipt = folder / f"{key}.json"
    scratch = folder / f"{key}.part"
    scratch.write_text(json.dumps({"inputs": inputs, "outputs": {name: digest(folder / name) for name in files}},
                                  indent=2, ensure_ascii=False), encoding="utf-8")
    scratch.replace(receipt)


def build_hazards(args):
    from climada.hazard import Centroids, TCTracks
    from climada.hazard.trop_cyclone import TropCyclone

    cold = (args.upstream / "results/cold").absolute() if args.upstream else None
    archive = args.legacy / "output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate"
    track_file = (cold / "wind" if cold else archive) / "tc_tracks_shanghai.pkl"
    with track_file.open("rb") as stream:
        native = pickle.load(stream)

    from physical_defence import physical_engine
    engine, _, _, _, _, _ = physical_engine(args)
    previous = engine.cats["synth"]
    bbox = engine.cfg.SHANGHAI_BBOX
    spacing = engine.cfg.MODEL_RESOLUTION_DEG
    lon, lat = np.meshgrid(np.arange(bbox[0], bbox[2] + spacing / 2, spacing),
                           np.arange(bbox[1], bbox[3] + spacing / 2, spacing))
    grid = Centroids(lat=lat.ravel(), lon=lon.ravel())
    # Use the exact centroid assignment made by the building model. The wind field
    # is pointwise, so wind calculations at unused centroids do not enter any loss.
    assigned = np.asarray(engine.a.pts.gdf.centr_TC, dtype=int)
    used, inverse = np.unique(assigned, return_inverse=True)
    np.testing.assert_array_equal(previous.cent_idx, inverse)
    centroids = Centroids(lat=grid.lat[used], lon=grid.lon[used])
    centroids.gdf["dist_coast"] = grid.get_dist_coast()[used]
    np.testing.assert_array_equal(centroids.lat, grid.lat[used])
    signature = {"track_sha256": digest(track_file), "protocol": 1, "centres": len(used),
                 "selected_grid_indices_sha256": hashlib.sha256(used.tobytes()).hexdigest()}
    pool = TrackPool(args.workers) if args.workers > 1 else None
    try:
        for count in args.counts:
            for seed in args.seeds:
                start = time.monotonic()
                folder = args.checkpoints / f"members_{count:02d}" / f"seed_{seed}"
                folder.mkdir(parents=True, exist_ok=True)
                contract = signature | {"seed": seed, "perturbed_members": count}
                if checkpoint_valid(folder, "wind_receipt", contract):
                    print(f"Checkpoint wind for {count} members and seed {seed}", flush=True)
                    continue
                tracks = TCTracks([track.copy(deep=True) for track in native.data])
                tracks.equal_timestep()
                tracks.calc_perturbed_trajectories(nb_synth_tracks=count, seed=seed)
                hazard = TropCyclone.from_tracks(tracks, centroids=centroids, model="H10",
                                                  pool=pool, max_memory_gb=.75)
                hazard.pool = None
                # Save only the original matrix columns required by the frozen loss model.
                order = pd.Index(hazard.event_name).get_indexer(previous.keys)
                if count == 10 and seed == 54:
                    assert (order >= 0).all()
                    np.testing.assert_allclose(hazard.intensity[order].toarray(), previous.vel, rtol=0, atol=1e-9)
                with (folder / "tracks.pkl").open("wb") as stream:
                    pickle.dump(tracks, stream)
                hazard.write_hdf5(str(folder / "hazard.hdf5"))
                np.save(folder / "centroid_index.npy", inverse)
                write_checkpoint(folder, "wind_receipt", contract, ("tracks.pkl", "hazard.hdf5", "centroid_index.npy"))
                print(f"Completed wind for {count} members and seed {seed} in {time.monotonic()-start:.1f}s", flush=True)
    finally:
        if pool:
            pool.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    input_arguments(parser)
    parser.add_argument("--physical-source", type=Path)
    parser.add_argument("--counts", nargs="+", type=int, choices=COUNTS, default=COUNTS)
    parser.add_argument("--seeds", nargs="+", type=int, default=DEFAULT_SEEDS)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--checkpoints", type=Path, default=REVISION/"work/catalogue_experiment")
    parser.add_argument("--stage", choices=("wind", "loss", "all"), default="all")
    parser.add_argument("--draws", type=int, default=2000)
    parser.add_argument("--available-only", action="store_true", help="Summarise completed sets as an intermediate check")
    args = parser.parse_args()
    if args.stage in ("wind", "all"):
        build_hazards(args)
    if args.stage in ("loss", "all"):
        from physical_catalogue_evaluate import evaluate
        evaluate(args)


if __name__ == "__main__":
    main()
