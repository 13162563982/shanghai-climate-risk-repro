"""Run upgrade stages with the isolated R05 scientific environment."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import os
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import reproduce
from windows_paths import short_project_path


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--work", default="model_upgrade/run")
    parser.add_argument("--upstream-run", default="work/closure-cold-author")
    parser.add_argument("--allow-network", action="store_true")
    parser.add_argument("stage", choices=("wind", "flood", "loss", "indices", "water", "observed_wind", "paper", "responses", "revision", "hydraulics", "summary", "robustness", "factorial", "r34"))

    args, options = parser.parse_known_args()
    with short_project_path(ROOT) as local:
        reproduce.ROOT = local
        reproduce.ARCHIVED = local / "portable/legacy/终审_R03"
        work = local / args.work
        source = local / args.upstream_run
        python = local / "environment/active/python.exe"
        private = work / "runtime" / f"{args.stage}-{os.getpid()}"
        private.mkdir(parents=True,exist_ok=True)
        env = reproduce.environment(python, private, not args.allow_network)
        scripts = local / "programs"
        use = {
            "wind": ["upgrade_wind_cache.py", "--upstream", source / "upstream",
                     "--checkpoints", work / "winds"],
            "flood": ["upgrade_inundation.py", "--upstream", source / "upstream", "--out", work / "flood"],
            "loss": ["upgrade_losses.py", "--upstream", source / "upstream", "--work", work],
            "factorial": ["upgrade_factorial.py", "--upstream", source / "upstream", "--work", work],
            "indices": ["upgrade_indices.py", "--upstream-run", source, "--work", work],
            "paper": ["upgrade_editorial.py", "--work", work, "paper"],
            "responses": ["upgrade_editorial.py", "--work", work, "responses"],
            "revision": ["upgrade_editorial.py", "--work", work, "revision"],
            "summary": ["upgrade_summarize.py", "--work", work],
            "robustness": ["upgrade_robustness.py", "--work", work],
            "hydraulics": ["upgrade_hydro_offline.py", "--out", work / "hydraulics"],
            "water": ["upgrade_water.py", "--out", work / "water"],
            "observed_wind": ["upgrade_wind.py", "--offline", "--output", work / "observed_wind"],
            "r34": ["upgrade_r34.py", "--offline", "--wind", work / "observed_wind", "--out", work / "r34"],
        }[args.stage]
        subprocess.run([str(python), "-B", "-X", "utf8", str(scripts / use[0]), *map(str, use[1:]),
                        *options], cwd=private, env=env, check=True)


if __name__ == "__main__":
    main()

