"""Redraw Figure S30 after running verify.py. Requires reportlab."""
from pathlib import Path
import math,csv,gzip,json
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
R=D.parent/'recomputed'
def make(base=D.parent):
 data={x['sample']:x for x in csv.DictReader((R/'selection_region.csv').open()) if x['start']=='1980'}
 city=list(csv.DictReader((R/'selection_city.csv').open()))
 m=json.loads((base/'manifest.json').read_text('utf8'))
 cat=next(x for x in m['catalogues'] if x['name']=='n10_s54')
 cfg=next(j for j,r in enumerate(cat['configurations']) if r[-2:]==['primary','nodef'] and r[3]=='present_2023_baseline')
 with gzip.open(base/cat['event_path'],'rt') as f:w={x['event_key']:float(x['wind']) for x in csv.DictReader(f) if int(x['configuration'])==cfg and 1980<=int(x['parent_year'])<=2023}
 with gzip.open(D/'paths.csv.gz','rt') as f:pts=[x for x in csv.DictReader(f) if x['sample']=='n10_s54' and x['event'] in w and x['inside']=='True']
 c=Canvas(str(R/'S30.pdf'),pagesize=(842,595),invariant=True)
 navy='#16364a';blue='#376B9B';rust='#B44B2C';teal='#00786D';pale='#D3E1E5';slate='#476577'
 def t(x,y,s,size=10,b=False,col=navy,align=0):
  c.setFillColor(HexColor(col));c.setFont('Helvetica-Bold' if b else 'Helvetica',size)
  [c.drawString,c.drawCentredString,c.drawRightString][align](x,595-y,s)
 def line(x,y,a,b,col=navy,lw=.6):
  c.setStrokeColor(HexColor(col));c.setLineWidth(lw);c.line(x,595-y,a,595-b)
 def dot(x,y,col,r=2.8):
  c.setFillColor(HexColor(col));c.circle(x,595-y,r,stroke=0,fill=1)
 def axes(x,y,lo,hi,ticks,title,tag,unit):
  t(x-36,y-29,tag,15,True,teal);t(x-15,y-29,title,13,True)
  t(x,y-10,unit,9,False,slate)
  def Y(v):return y+121*(1-(v-lo)/(hi-lo))
  for v in ticks:
   line(x,Y(v),x+314,Y(v),pale)
   t(x-7,Y(v)+3,str(v),9,False,slate,2)
  line(x,y+121,x+314,y+121,slate)
  return Y
 t(43,29,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,True,teal)
 t(43,56,'Figure S30. Parent selection and the concentration of wind loss',18,True)
 keys=['n10_s54','buffer4','buffer5','buffer6','buffer8']
 for j in range(2):
  x=80+395*j
  Y=axes(x,114,0,3.2 if j else 1.8,[0,1,2,3] if j else [0,.5,1,1.5],['Regional occurrence','Wind loss inside the target'][j],'ab'[j],['Events per year','Billion 2019 CNY per year'][j])
  for i,key in enumerate(keys):
   u=x+20+i*68
   t(u,250,str([3,4,5,6,8][i])+'°',10,False,navy,1)
  t(x+157,265,'Parent selection radius',9.5,False,slate,1)
  if not j:
   for label,col,off in [('passage',teal,0),('crossing',blue,134)]:
    xx=x+off
    t(xx,127,'Passage' if not off else 'Coast crossing',9,True,col)
    c.setDash(3,3);line(x,Y(float(data['native'][label])),x+314,Y(float(data['native'][label])),col);c.setDash()
    for i,k in enumerate(keys):
     u=x+20+i*68;v=Y(float(data[k][label]))
     if i:line(u-68,old,u,v,col,1.5)
     dot(u,v,col,3);old=v
  else:
   for i,key in enumerate(keys):
    u=x+20+i*68
    rows=[a for a in city if a['start']=='1980' and (a['sample'].startswith('n10_') if i==0 else a['sample'].startswith(key)) and a['case']==('F1' if i==0 else 'F3_gate')]
    assert len(rows)==5
    vs=[float(a['wind'])/1000 for a in rows]
    line(u,Y(min(vs)),u,Y(max(vs)),slate,1.2)
    for h,a in enumerate(rows):
     if a['sample']!=key:dot(u+(h-2)*4,Y(vs[h]),blue,2.4)
    dot(u,Y(vs[0]),rust,3.6)
   t(x+8,130,'Seed 54',9,True,rust);t(x+61,130,'Other seeds',9,True,blue)
 Y=axes(80,323,0,65,[0,15,30,45,60],'Proximity and regional intensity','c','Peak sustained wind in region (m/s)')
 for i in [0,100,200,300]:t(80+i*314/340,458,str(i),9,False,slate,1)
 order=sorted(w,key=w.get,reverse=True)
 for a in sorted(pts,key=lambda a:w[a['event']]):
  high=a['event'] in order[:10]
  dot(80+float(a['distance'])*314/340,Y(float(a['peak'])),rust if high else '#94B4C7',3.3 if high else 1.7)
 t(393,336,'Ten largest wind losses',9,True,rust,2)
 t(237,474,'Closest approach to Shanghai (km)',9.5,False,slate,1)
 Y=axes(475,323,0,100,[0,25,50,75,100],'Cumulative share of wind loss','d','Wind loss (%)')
 old=0;tot=sum(w.values())
 for j in range(40):
  u=475+j*314/40
  v=old+100*w[order[j]]/tot
  line(u,Y(old),u+314/40,Y(v),teal,1.75);old=v
 for i in [0,10,20,30,40]:t(475+i*314/40,458,str(i),9,False,slate,1)
 ten=100*sum(w[i] for i in order[:10])/tot
 dot(553.5,Y(ten),rust,3.6);t(562,354,'10 paths: %.2f%%'%ten,10,True,rust)
 t(632,474,'Members ranked by decreasing wind loss',9.5,False,slate,1)
 for i,s in enumerate(['Open profile, 1980–2023. a, Ten variants per parent, seed 54. Dashed lines show native rates for the original parent set. Sea-to-land entries',
 'within 500 km may occur outside the 3° target. b, The same 3° loss screen at all parent radii. Lines span five draws. Points are offset for visibility.',
 'c, Members entering the target (510 of 649) at 3°, seed 54. Peak wind and closest approach need not coincide. d, First 40 members ranked among',
 'all 649. The ten highlighted in c belong to seven families. Neither the draw ranges nor the selected extremes estimate historical probabilities.']):
  t(44,499+i*14,s,10)
 line(44,554,798,554,pale);t(44,575,'R06 revised analysis',9,True,teal);t(798,575,'165',10,True,navy,2)
 c.showPage();c.save()
if __name__=='__main__':make()
