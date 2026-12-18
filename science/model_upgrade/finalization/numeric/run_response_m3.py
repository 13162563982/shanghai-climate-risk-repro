"""Execute the additional Reviewer 1 comparison offline with the R05 runtime."""
from pathlib import Path
import sys,subprocess
ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT),str(ROOT/'programs')]
import reproduce
from windows_paths import short_project_path
with short_project_path(ROOT) as base:
    reproduce.ROOT=base
    reproduce.ARCHIVED=base/'portable/legacy/终审_R03'
    py=base/'environment/active/python.exe'
    src=base/'model_upgrade/finalization/numeric'
    dst=src/'response_m3'
    runtime=dst/'runtime'
    runtime.mkdir(exist_ok=True,parents=True)
    env=reproduce.environment(py,runtime,True)
    with (dst/'scan.log').open('w',encoding='utf8') as log:
        subprocess.run([str(py),'-B','-X','utf8',str(src/'response_m3_scan.py')],cwd=runtime,env=env,
                       stdout=log,stderr=subprocess.STDOUT,check=True)
