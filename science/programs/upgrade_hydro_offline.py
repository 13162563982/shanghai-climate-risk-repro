"""Install the separate hydraulic wheels from the author archive and run the tests."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import os
import sys

from physical import REVISION


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    a.out.mkdir(exist_ok=True,parents=True)
    wheels=REVISION/"model_upgrade/evidence/water/wheels"
    libs=a.out/"dependencies"
    env=dict(os.environ)
    env["PYTHONPATH"]=str(libs)+os.pathsep+env.get("PYTHONPATH","")
    subprocess.run([sys.executable,"-B","-m","pip","install","--no-index","--no-deps","--find-links",str(wheels),
                    "--target",str(libs),"anuga==4.2.0","dill==0.4.1","meshpy==2026.1.1"],check=True)
    subprocess.run([sys.executable,"-B","-X","utf8",str(REVISION/"programs/upgrade_water_hydraulics.py"),
                    "--out",str(a.out),"--resolution","90","45"],env=env,check=True)


if __name__=="__main__":
    main()

