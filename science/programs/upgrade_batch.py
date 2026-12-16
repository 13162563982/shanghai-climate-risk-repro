"""Evaluate completed wind catalogues in parallel from isolated worker directories."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",default="model_upgrade/run")
    p.add_argument("--upstream-run",default="work/closure-cold-author")
    p.add_argument("--workers",type=int,default=3)
    a=p.parse_args()
    work=ROOT/a.work
    names=[f"n{i}_s{seed}" for i in (10,30,50) for seed in (54,1501,2843,4181,7907)
           if (i,seed)!=(10,54)]
    def run(n):
        receipt=work/"winds"/n/"wind.json"
        for _ in range(360):
            if receipt.is_file():
                break
            time.sleep(10)
        else:
            raise FileNotFoundError(receipt)
        with (ROOT/"model_upgrade/logs"/f"loss_{n}.log").open("wb") as log:
            subprocess.run([sys.executable,"-B","-X","utf8",str(ROOT/"programs/upgrade_run.py"),"--work",a.work,
                "--upstream-run",a.upstream_run,"loss","--select",n,"--pending"],stdout=log,
                stderr=subprocess.STDOUT,check=True)
        print(n,flush=True)
    with ThreadPoolExecutor(a.workers) as pool:
        list(pool.map(run,names))


if __name__=="__main__":
    main()

