"""Download ancillary public comparisons only. Prior author data are separate."""
from pathlib import Path
import json,hashlib,urllib.request,shutil
J=Path(__file__).absolute().parent
D=J/'sources';D.mkdir(exist_ok=True)
for name,r in json.loads((J/'sources.json').read_text('utf8')).items():
 p=D/name
 assert p.parent==D and r['url'].startswith('https://')
 if not p.exists():
  with urllib.request.urlopen(urllib.request.Request(r['url'],headers={'User-Agent':'Mozilla/5.0'}),timeout=120) as a,p.with_suffix(p.suffix+'.part').open('wb') as b:shutil.copyfileobj(a,b)
  q=Path(b.name)
  if hashlib.sha256(q.read_bytes()).hexdigest()!=r['sha256']:raise ValueError('Check updated source '+name)
  q.rename(p)
 if hashlib.sha256(p.read_bytes()).hexdigest()!=r['sha256']:raise ValueError('Source mismatch '+name)
 info=D/(name+'.json')
 if not info.exists():info.write_text(json.dumps(r),'utf8')
