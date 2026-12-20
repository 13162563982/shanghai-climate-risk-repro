"""Vector S31. Run after verify.py. Uses ReportLab and the Arial family."""
from pathlib import Path
import csv,os
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor as C
D=Path(__file__).absolute().parent.parent/'recomputed'
for k,f in [('A','arial.ttf'),('B','arialbd.ttf')]:fm.registerFont(TTFont(k,str(Path(os.getenv('ARIAL_DIR',Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'))/f)))
q=[x for x in csv.DictReader(open(D/'damage_pairs.csv',encoding='utf8')) if x['profile'] in ('A','L') and x['portfolio']=='base']
s=[x for x in q if x['profile']=='A' and x['year']=='1980' and x['model']=='class' and x['onset']=='25.7' and x['offset']=='0']
assert len(q)==3024 and len(s)==6
c=Canvas(str(D/'S31.pdf'),pagesize=(842,595),invariant=True)
ink='#14384c';teal='#007b78';blue='#376a9b';orange='#b34b21';grid='#d9e3e7';slate='#476474'
def t(x,y,z,sz=11,b=False,col=ink,a=0):
 c.setFont('B' if b else 'A',sz);c.setFillColor(C(col))
 [c.drawString,c.drawCentredString,c.drawRightString][a](x,595-y,str(z))
def line(x,y,r,z,col=grid,w=.8):
 c.setStrokeColor(C(col));c.setLineWidth(w);c.line(x,595-y,r,595-z)
def dot(x,y,col,diam=False):
 c.setFillColor(C(col))
 if not diam:c.circle(x,595-y,4.2,stroke=0,fill=1)
 else:
  p=c.beginPath();p.moveTo(x,595-y+5)
  for a,b in [(5,0),(0,5),(-5,0),(0,-5)]:p.lineTo(x+a,595-y-b)
  p.close();c.drawPath(p,fill=1,stroke=0)
t(44,30,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,True,teal)
t(44,67,'Figure S31. When does the wind share change direction?',19,True)
t(44,111,'a',16,True);t(65,111,'Wind share by flood specification',13,True)
t(487,111,'b',16,True);t(508,111,'Changes by assumed floor offset',13,True)
t(65,133,'1980–2023   /   connected routing   /   no offset',10,False,slate)
t(508,133,'All periods and routes   /   756 pairs per row',10,False,slate)
for j,l in enumerate(['Native','Perturbed']):
 dot(70+93*j,159,[blue,teal][j],j);t(80+93*j,163,l,10.5)
for u in (25,50,75,100):
 x=158+3*(u-25)
 if u==50:c.setDash([3,3])
 line(x,184,x,403,slate if u==50 else grid)
 c.setDash([])
 t(x,422,u,10,False,slate,1)
for j in range(2):
 t(63,196+113*j,['Affected floors','Legacy exposure fraction'][j],10.6,True)
 for i in range(3):
  y=221+113*j+29*i;r=s[i*2+j]
  a,b=[float(r[v])*100 for v in ['native','expanded']]
  lo,hi=[158+3*(v-25) for v in [a,b]]
  t(64,y+3,['Shanghai','Scaled','Unscaled'][i],10)
  line(lo,y,hi,y,'#96bbc5',1.8);dot(lo,y,blue);dot(hi,y,teal,1)
  c.setFillColor(C("#ffffff"));c.rect(lo-31,595-y-5,24,10,stroke=0,fill=1)
  t(lo-8,y+3,f'{a:.1f}',9.7,True,blue,2);t(hi+8,y+3,f'{b:.1f}',9.7,True,teal)
t(270,441,'Share of annual loss attributed to wind (%)',10.5,False,slate,1)
for j,(lab,col) in enumerate([('Cross 50%',teal),('Other rise',blue),('Decline',orange)]):
 x=509+j*96;c.setFillColor(C(col));c.rect(x,595-163,9,9,fill=1,stroke=0);t(x+14,162,lab,9.7)
for i,u in enumerate([0,.15,.3,.5]):
 a=[r for r in q if float(r['offset'])==u]
 y=201+58*i;x=547
 n=sum(int(r['cross']) for r in a);k=sum(float(r['diff'])<0 for r in a)
 t(505,y+4,f'{u:.2f} m',10)
 for m,col in zip([n,756-k-n,k],[teal,blue,orange]):
  width=m*245/756
  if m:
   c.setFillColor(C(col));c.rect(x,595-y-11,width,22,fill=1,stroke=0)
   if width>24:t(x+width/2,y+3.5,m,10,True,'#ffffff',1)
  x+=width
 t(792,y+27,f'{k} declines',9.6,False,orange if k else slate,2)
t(667,441,'Number of paired configurations',10.5,False,slate,1)
line(44,460,798,460)
for i,z in enumerate(['a   At fixed wind damage, both the depth–damage rate and the exposed fraction of building value affect the native majority.',
 '     The scaled schedule multiplies historical rates by 0.176. All six cases use 25.7 m/s onset and the reference wind curve.',
 'b   A crossing is a change from below to above 50%. All 135 declines leave wind above 98.5% in both catalogues.',
 '     Each comparison uses open boundaries and ten variants per parent (seed 54). The counts have no probability weights.']):t(44,482+16*i,z,10.65)
line(44,553,798,553);t(44,574,'R06 revised analysis',9,True,teal);t(798,574,'177',10,True,ink,2)
c.showPage();c.save()
