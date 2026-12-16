"""Run the R05 calculations from the relocated project."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

REAL_ROOT = Path(__file__).resolve().parent
ROOT = REAL_ROOT
LEGACY = ROOT / "portable/legacy"
MANIFEST = ROOT / "audit/private_inputs.csv"
ARCHIVED = LEGACY / "终审_R03"


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_inputs():
    with MANIFEST.open(encoding="utf-8") as stream:
        records = list(csv.DictReader(stream))
    for name in ("r05_inputs.csv", "closure_inputs.csv"):
        manifest = ROOT / "audit" / name
        if manifest.is_file():
            with manifest.open(encoding="utf-8") as stream:
                records.extend(csv.DictReader(stream))
    for record in records:
        relative_path = record["path"]
        path = ROOT / relative_path
        path.resolve().relative_to(REAL_ROOT)
        if not path.is_file():
            raise FileNotFoundError(f"Missing frozen input: {relative_path}")
        if path.stat().st_size != int(record["bytes"]) or file_hash(path) != record["sha256"]:
            raise ValueError(f"Invalid frozen input: {relative_path}")
    return len(records)


def environment(python, run_dir, offline):
    env = os.environ.copy()
    dll = python.parent / "Library"
    for name in ("tmp", "mpl", "cache", "user", "user/AppData/Local", "user/AppData/Roaming"):
        (run_dir / name).mkdir(parents=True, exist_ok=True)
    for var in ("PYTHONHOME", "PYTHONSTARTUP", "CLIMADA_CONFIG_PATH"):
        env.pop(var, None)
    runtime = ROOT / "environment/runtime"
    isolated_parent = REAL_ROOT.parent
    for ancestor in REAL_ROOT.parents:
        if (ancestor / "programs/windows_paths.py").is_file() and (ancestor / "audit/private_inputs.csv").is_file():
            isolated_parent = ancestor
            break
    env.update({
        "R05_ROOT": str(ROOT),
        "R05_NETWORK": "disabled" if offline else "enabled",
        "R05_PARENT": str(isolated_parent),
        "R05_REAL_ROOT": str(REAL_ROOT),
        "TEMP": str(run_dir/"tmp"),
        "TMP": str(run_dir/"tmp"),
        "MPLCONFIGDIR": str(run_dir/"mpl"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": os.pathsep.join((str(runtime), str(ARCHIVED / "release/environment"))),
        "CARTOPY_DATA_DIR": str(ROOT/"environment/resources/.local/share/cartopy"),
        "XDG_DATA_HOME": str(run_dir/"cache"),
        "XDG_CACHE_HOME": str(run_dir/"cache"),
        "R05_USER_DIR": str(run_dir/"user"),
        "GDAL_DATA": str(dll/"share/gdal"),
        "PROJ_DATA": str(dll/"share/proj"),
        "PROJ_LIB": str(dll/"share/proj"),
        "PROJ_NETWORK": "OFF",
        "CONDA_PREFIX": str(python.parent),
        "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1", "OMP_NUM_THREADS": "1",
        "NUMBA_NUM_THREADS": "6",
        "NUMBA_CACHE_DIR": str(run_dir/"cache"),
        "S5_OUT": str(run_dir/"index_imports"),
        "PATH": os.pathsep.join([str(dll/"bin"), str(dll/"usr/bin"), str(python.parent), env["PATH"]]),
    })
    config = {
        "local_data": {
            "system": (ROOT/"environment/resources/climada/data").as_posix(),
            "demo": (ROOT/"environment/resources/climada/demo/data").as_posix(),
            "save_dir": (run_dir/"climada").as_posix(),
        },
        "data_api": {
            "cache_db": (run_dir/"cache/climada.sqlite").as_posix(),
            "cache_dir": (run_dir/"cache/climada").as_posix(),
        },
    }
    conf = run_dir / "climada.conf"
    conf.write_text(json.dumps(config, indent=2, ensure_ascii=True), encoding="utf-8")
    return env


def run(args):
    run_dir = ROOT / "work" / args.run
    run_dir.resolve().relative_to(REAL_ROOT / "work")
    if args.check or (not args.resume and not args.only):
        checked = verify_inputs()
        print(f"Verified {checked:,} frozen files", flush=True)
        if args.check:
            return
    python = args.python or (ROOT / "environment/active/python.exe")
    if not python.is_file():
        raise FileNotFoundError("Install the offline environment with environment/install.py or set --python.")
    run_dir.mkdir(parents=True, exist_ok=True)
    logs = run_dir / "logs"
    logs.mkdir(exist_ok=True)
    env = environment(python, run_dir, args.offline)
    archives = ARCHIVED / "release"
    bootstrap = archives / "environment/bootstrap.py"
    upstream = run_dir / "upstream"
    cold = upstream / "results/cold"
    science = run_dir / "science"
    physical = science / "physical"
    observations = science / "observations"
    coast = cold / "coast/building_coast_distance_m.npy"
    events = physical / "cases/central/events.parquet"
    decision = observations / "parameter_decision.json"
    monthly = run_dir / "historic/s5-rebuilt/cri_base_inputs.csv"
    geography = run_dir / "geography"
    annual = observations / "annual_diagnostic.csv"
    scripts = ROOT / "programs"
    output = ROOT / "results" if args.publish_results else run_dir / "results"
    output.mkdir(parents=True, exist_ok=True)
    tasks = {
        "eligibility": [bootstrap, ARCHIVED/"observations/eligibility.py", "--out", observations],
        "wind": [bootstrap, ARCHIVED/"physical/upstream.py", "wind", upstream],
        "exposure": [bootstrap, archives/"upstream_support.py", "exposure", "--work", cold],
        "geometry": [bootstrap, archives/"upstream_support.py", "geometry", "--work", cold],
        "assets": [bootstrap, ARCHIVED/"physical/upstream.py", "assets", upstream],
        "water": [bootstrap, ARCHIVED/"physical/upstream.py", "water", upstream],
        "physical-upstream": [bootstrap, ARCHIVED/"physical/compute.py", "--upstream", upstream,
                              "--parameters", decision, "--coast", coast, "--out", physical],
        "sea-level": [bootstrap, ARCHIVED/"physical/forcing.py", "--upstream", upstream,
                     "--parameters", decision, "--coast", coast, "--out", physical],
        "annual": [bootstrap, ARCHIVED/"observations/score.py", "--out", observations, "--events", events],
        "weather": [bootstrap, archives/"upstream_support.py", "historic-fields", "--work", run_dir/"historic"],
        "geography": [scripts/"geography.py", "--output", geography],
        "pudong-grid": [bootstrap, ARCHIVED/"physical/pudong_grid.py", "--out", physical,
                       "--shoreline", cold/"coast/shoreline.geojson"],
        "physical": [scripts/"physical.py", "--physical-source", physical, "--asset-file", cold/"assets/assets.parquet",
                     "--out", output/"physical"],
        "defence": [scripts/"physical_defence.py", "--upstream", upstream, "--parameters", decision,
                    "--out", output/"physical"],
        "indices": [scripts/"indices.py", "--out", output/"indices", "--events", events, "--monthly", monthly,
                    "--annual", annual, "--geo", geography/"annual_inputs.csv", "--source-kind", "cold raw-input reconstruction"],
    }
    if (scripts/"observations.py").is_file():
        tasks["observations"] = [scripts/"observations.py", "--out", output/"observations", "--upstream", upstream, "--physical-source", physical]
    tasks["closure-observed"] = [scripts/"closure_physical_evidence.py", "--out", output/"closure/observed",
                                 "--upstream", upstream, "--science-physical", physical, "--results", output]
    tasks["closure-sar"] = [scripts/"closure_sar.py", "--out", output/"closure/observed", "--upstream", upstream]
    tasks["closure-indices"] = [scripts/"index_closure.py", "--out", output/"closure/indices",
                                 "--events", events, "--monthly", monthly, "--annual", annual,
                                 "--geo", geography/"annual_inputs.csv",
                                 "--cfdid", output/"observations/cfdid_shanghai_matching.csv"]
    tasks["closure-catalogue"] = [scripts/"physical_catalogue_experiment.py", "--upstream", upstream,
                                   "--parameters", decision, "--physical-source", physical,
                                   "--checkpoints", run_dir/"catalogue", "--out", output/"physical"]
    tasks["perturbations"] = [scripts/"physical_perturbation.py", "--upstream", upstream, "--parameters", decision,
                              "--physical-source", physical, "--work", run_dir, "--out", output/"physical",
                              "--checkpoints", run_dir/"catalogue"]
    tasks["closure-landfall"] = [scripts/"physical_catalogue_diagnostics.py",
                                  "--checkpoints", run_dir/"catalogue", "--out", output/"physical"]
    tasks["closure-damage"] = [ROOT/"证据/逐项终审/灾损/build_damage_audit.py",
                                "--out", output/"closure/damage",
                                "--observations", output/"observations", "--science-observations", observations]
    for step, invocation in tasks.items():
        if args.only and step not in args.only:
            continue
        marker = run_dir / ("completed-"+step)
        if args.resume and marker.is_file():
            continue
        logfile = logs/(step+".log")
        if marker.exists():
            marker.unlink()
        print(f"Running {step}",flush=True)
        child_env = {**env,"SHANGHAI_PROJECT":str(LEGACY),"SHANGHAI_PROJECT_ROOT":str(LEGACY)}
        with logfile.open("wb") as log:
            process = subprocess.run([str(python),"-B","-X","utf8",*map(str, invocation)],
                                     cwd=run_dir, env=child_env, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            raise RuntimeError(f"{step} failed. Read {logfile.relative_to(ROOT)}")
        marker.touch()
    print(f"Completed selected stages in {run_dir.relative_to(ROOT)}",flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Decline Python network access during computation")
    parser.add_argument("--run", default="cold", help="Relative name for this run under work/")
    parser.add_argument("--python", type=Path, help="Test with an already installed compatible environment")
    parser.add_argument("--resume", action="store_true", help="Continue from completed stage markers")
    parser.add_argument("--check", action="store_true", help="Verify all staged input hashes without running")
    parser.add_argument("--publish-results", action="store_true", help="Write final tables under results/")
    parser.add_argument("--only", nargs="+", help="Run only the named stages")
    parser.add_argument("--upgrade", action="store_true", help="Rebuild the latest R05 physical model, indices and validation")
    args = parser.parse_args()
    if args.upgrade:
        if args.check:
            print(f"Verified {verify_inputs():,} baseline inputs", flush=True)
        invocation = [sys.executable, "-B", "-X", "utf8"]
        if args.check:
            invocation.append(str(REAL_ROOT/"programs/upgrade_inputs.py"))
        else:
            default = "upgrade-cold" if args.run == "cold" else args.run
            invocation += [str(REAL_ROOT/"programs/reproduce_upgrade.py"), "--run", default]
            if args.resume:
                invocation.append("--resume")
        subprocess.run(invocation, cwd=REAL_ROOT, check=True)
        return
    global ROOT, LEGACY, MANIFEST, ARCHIVED
    if args.python:
        args.python = args.python.resolve()
    if args.check:
        run(args)
        return
    sys.path.insert(0, str(REAL_ROOT / "programs"))
    from windows_paths import short_project_path
    with short_project_path(REAL_ROOT) as mapped:
        ROOT = mapped
        LEGACY = ROOT / "portable/legacy"
        ARCHIVED = LEGACY / "终审_R03"
        MANIFEST = ROOT / "audit/private_inputs.csv"
        run(args)


if __name__ == "__main__":
    main()


