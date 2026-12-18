"""Derive release aggregates and published case values from local sources."""
from pathlib import Path
import hashlib,gzip,pandas as pd,json,xml.etree.ElementTree as ET
J=Path(__file__).resolve().parent
root=J.parents[3]
out=J/'levels';out.mkdir(exist_ok=True)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
xml=root/'portable/legacy/planner-executor-documentations/manifests/S2-direct-R01/evidence/sources/liang_manuscript.xml'
assert sha(xml)=='64c255a7992c57c843694b13b96574cd26ae26becec4f36f4afd6937b8608931'
x=ET.parse(xml)
def table(n):
 return [[''.join(c.itertext()).strip() for c in row] for row in x.findall('./body//table-wrap')[n-1].findall('.//tr')]
a,b,c=table(3),table(4),table(5)
values=[]
for k,row in enumerate(a[1:],1):
 idx=c[0].index(row[0])
 assert round(sum(float(r[k]) for r in b[1:-1]),2)==float(b[-1][k])==float(c[3][idx])
 values.append(row+[r[idx] for r in c[1:]])
pd.DataFrame(values,columns='year slr_m subsidence_m relative_m case1 case2 case3'.split()).to_csv(out/'liang.csv',index=False)
for n in ('district.csv','checks.csv'):assert sha(J/'aggregate'/n)==sha(J/'repeat'/n)
a=pd.read_csv(J/'aggregate/district.csv')
b=pd.read_csv(J/'extension/district.csv')
pd.testing.assert_frame_equal(a[a.catalogue=='n10_s54'].reset_index(drop=True),b[b.catalogue=='n10_s54'].reset_index(drop=True))
allrows=pd.concat([a,b[b.catalogue!='n10_s54']])
pv=allrows.pivot(index=['start','catalogue','profile','district','exposure','wind'],columns='cm',values='surge')
assert pv.shape==(17*3*3*16,101) and not pv.isna().any().any()
(out/'loss.csv.gz').write_bytes(gzip.compress(pv.to_csv(float_format='%.16g',lineterminator='\n').encode(),mtime=0))
check=pd.concat([pd.read_csv(J/p/'checks.csv') for p in ('aggregate','extension')]).drop_duplicates()
assert check.max_abs_error_cny.max()<.002
record={'liang_source':str(xml.relative_to(root).as_posix()),'source_sha256':sha(xml),'repeat_hash':sha(J/'repeat/district.csv'),'extra_hash':sha(J/'extension/district.csv'),'input_loss_hash':sha(out/'loss.csv.gz'),'max_event_district_abs_CNY':float(check.max_abs_error_cny.max()),'city_cells':len(allrows)//16,'district_cells':len(allrows)}
print(record)
(J/'author_replay.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),'utf8')