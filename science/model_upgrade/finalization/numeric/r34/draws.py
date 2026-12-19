from pathlib import Path
import sys,subprocess,os
J=Path(__file__).resolve().parent
R=J.parents[3]
sys.path[:0]=[str(R/'programs'),str(R)]
from windows_paths import short_project_path
import reproduce
with short_project_path(R) as b:
    reproduce.ROOT=b
    reproduce.ARCHIVED=b/'portable/legacy/终审_R03'
    py=b/'environment/active/python.exe'
    for seed in sys.argv[1:]:
     for n in ('outer','replay'):
        here=b/J.relative_to(R)
        rt=here/'runtime'/(n+seed)
        rt.mkdir(parents=True,exist_ok=True)
        env=reproduce.environment(py,rt,True)
        env.update(EXTRA_DRAW=seed,OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',NUMBA_NUM_THREADS='1')
        with (J/(n+seed+'.log')).open('w',encoding='utf8') as log:
            subprocess.run([str(py),'-B','-X','utf8',str(here/(n+'.py'))], cwd=rt,env=env,stdout=log,stderr=subprocess.STDOUT,check=True)
        print('passed',n,flush=True)

