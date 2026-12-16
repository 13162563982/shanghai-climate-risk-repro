"""Rebuild population and imperviousness drivers from the archived local originals."""
from pathlib import Path
import argparse
import importlib.util

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / "portable/legacy"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location(
        "shanghai_geographic_drivers", LEGACY / "修订_R04/inputs/prepare_geography.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.OUT = args.output.resolve()
    module.run()


if __name__ == "__main__":
    main()


