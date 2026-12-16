"""Rebuild R05 upgraded model from archived input data without network access."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
PREREQUISITES=("eligibility","wind","exposure","geometry","assets","water","physical-upstream",
               "annual","weather","geography","observations")


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--run",default="upgrade-cold",help="Directory name under work")
    p.add_argument("--workers",type=int,default=12)
    p.add_argument("--resume",action="store_true")
    p.add_argument("--skip-validation",action="store_true",help="Only rebuild the losses and indices")
    a=p.parse_args()
    upstream=Path("work")/a.run
    path=(ROOT/upstream).resolve()
    path.relative_to(ROOT/"work")
    work=upstream/"upgrade"
    def invoke(program,*options):
        subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/program),*map(str,options)],
                       cwd=ROOT,check=True)
    invoke("reproduce.py","--offline","--upgrade","--check")
    invocation=["--offline","--run",a.run,"--only",*PREREQUISITES]
    if a.resume:
        invocation.append("--resume")
    invoke("reproduce.py",*invocation)
    def stage(name,*options):
        invoke("programs/upgrade_run.py","--upstream-run",upstream,"--work",work,name,*options)
    stage("wind","--workers",a.workers)
    stage("flood")
    stage("loss","--pending") if a.resume else stage("loss")
    stage("summary")
    stage("robustness")
    stage("factorial")
    stage("indices")
    if not a.skip_validation:
        stage("observed_wind")
        stage("r34")
        stage("water")
        stage("hydraulics")
        invoke("programs/upgrade_jinshan.py","--out",ROOT/work/"jinshan",
               "--shoreline",ROOT/upstream/"upstream/results/cold/coast/shoreline.geojson")
    print(f"Model and summary tables written to {work}")


if __name__=="__main__":
    main()

