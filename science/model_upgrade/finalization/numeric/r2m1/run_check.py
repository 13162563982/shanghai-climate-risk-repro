from pathlib import Path
import sys,subprocess
ROOT=Path(__file__).resolve().parents[4]
sys.path[:0]=[str(ROOT),str(ROOT/'programs')]
import reproduce
from windows_paths import short_project_path
with short_project_path(ROOT) as base:
 reproduce.ROOT=base
 reproduce.ARCHIVED=base/'portable/legacy/终审_R03'
 py=base/'environment/active/python.exe'
 dst=base/Path(__file__).resolve().parent.relative_to(ROOT)
 runtime=dst/'runtime'
 runtime.mkdir(exist_ok=True,parents=True)
 env=reproduce.environment(py,runtime,True)
 with (dst/('extended.log' if '--extended' in sys.argv else ('repeat.log' if '--repeat' in sys.argv else 'direct.log'))).open('w',encoding='utf8') as log:
  subprocess.run([str(py),'-B','-X','utf8',str(dst/'check_direct.py')]+sys.argv[1:],cwd=runtime,env=env,
                       stdout=log,stderr=subprocess.STDOUT,check=True)