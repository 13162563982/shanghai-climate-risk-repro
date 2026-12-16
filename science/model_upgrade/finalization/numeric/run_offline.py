"""Rerun frozen follow-up experiments in a new offline working directory."""
import hashlib,json,os,shutil,subprocess,sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(ROOT),str(ROOT/'programs')]
import reproduce
from windows_paths import short_project_path

def sha(p):
    with p.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()

def run():
    with short_project_path(ROOT) as base:
        reproduce.ROOT=base
        reproduce.ARCHIVED=base/'portable/legacy/终审_R03'
        py=base/'environment/active/python.exe'
        src=base/'model_upgrade/finalization/numeric'
        dst=src/'cold_replay'
        dst.mkdir(exist_ok=True)
        for sub in ('public','public_exposure'):
            (dst/sub).mkdir(exist_ok=True)
            for p in (src/sub).iterdir():
                if p.is_file() and p.suffix in ('.py','.md'):shutil.copy2(p,dst/sub/p.name)
        for name in ['kappa_scan','river_curve_compare','exposure_replay','build_public']:
            runtime=dst/'runtime'/name
            runtime.mkdir(parents=True,exist_ok=True)
            env=reproduce.environment(py,runtime,True)
            call="""import sys,importlib.util,pathlib,os
src,run=map(pathlib.Path,sys.argv[1:3])
sys.argv=sys.argv[:1]
assert os.environ['R05_NETWORK']=='disabled'
spec=importlib.util.spec_from_file_location('numeric_replay',src)
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.HERE=run
m.OUT=run/({'build_public':'public','exposure_replay':'public_exposure'}.get(src.stem,''))
if src.stem=='build_public':m.__file__=str(src)
m.main()"""
            with (dst/(name+'.log')).open('w',encoding='utf8') as tx:
                subprocess.run([str(py),'-B','-X','utf8','-c',call,str(src/(name+'.py')),str(dst)],
                    cwd=runtime,env=env,stdout=tx,stderr=subprocess.STDOUT,check=True)
            print('Passed',name,flush=True)
        for sub,script in (('public','verify_numeric.py'),('public_exposure','verify_exposure.py')):
            runtime=dst/'runtime'/sub
            env=reproduce.environment(py,runtime,True)
            with (dst/(sub+'.log')).open('w',encoding='utf8') as tx:
                subprocess.run([str(py),'-B','-X','utf8',str(dst/sub/script)],
                    cwd=runtime,env=env,stdout=tx,stderr=subprocess.STDOUT,check=True)
        paths=[p for p in src.iterdir() if p.suffix in ('.csv','.parquet')]
        for sub in ('public','public_exposure'):
            paths.extend(p for p in (src/sub).rglob('*') if p.is_file() and p.suffix in ('.csv','.gz','.json'))
        checks=[]
        for p in paths:
            q=dst/p.relative_to(src)
            a,b=sha(p),sha(q)
            checks.append(dict(file=p.relative_to(src).as_posix(),reference_sha256=a,replay_sha256=b,identical=a==b))
        audit=dict(offline='Python process network isolation and private cache via reproduce.environment',
                   scope='New numerical checks only. Starts with the fixed wind, route, asset and loss data of the R05 run.',
                   checks=checks,all_equal=all(r['identical'] for r in checks))
        (src/'cold_replay_receipt.json').write_text(json.dumps(audit,indent=2)+'\n',encoding='utf8')
        print('Byte-identical:',sum(r['identical'] for r in checks),'/',len(checks),flush=True)
        if not audit['all_equal']:raise ValueError('See cold_replay_receipt.json')
if __name__=='__main__':run()
