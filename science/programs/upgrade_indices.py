"""Run climate and housing calculations against upgraded common-portfolio events."""
from argparse import ArgumentParser
import subprocess
import sys
from pathlib import Path

from physical import REVISION


def main():
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-run",type=Path,required=True)
    parser.add_argument("--work",type=Path,required=True)
    args=parser.parse_args()
    source=args.upstream_run
    destination=args.work/"indices"
    inputs=["--events",destination/"upgraded_events.parquet",
            "--monthly",source/"historic/s5-rebuilt/cri_base_inputs.csv",
            "--annual",source/"science/observations/annual_diagnostic.csv",
            "--geo",source/"geography/annual_inputs.csv"]
    subprocess.run([sys.executable,"-B","-X","utf8",str(REVISION/"programs/upgrade_index_model.py"),
                    "--out",str(destination),"--source-kind","R05 upgraded hazard and loss model",
                    "--audit-paths",*map(str,inputs)],check=True)
    subprocess.run([sys.executable,"-B","-X","utf8",str(REVISION/"programs/index_closure.py"),
                    "--out",str(args.work/"indices_diagnostics"),
                    "--cfdid",str(source/"results/observations/cfdid_shanghai_matching.csv"),
                    *map(str,inputs)],check=True)


if __name__=="__main__":
    main()

