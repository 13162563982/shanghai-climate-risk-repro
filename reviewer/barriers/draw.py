"""Draw S29 after running the reviewer verifier. Requires reportlab."""
from pathlib import Path
import csv
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent.parent/'recomputed'
a=list(csv.DictReader((D/'barrier_city.csv').open()))
c=Canvas(str(D/'S29.pdf'),pagesize=(842,595),invariant=True)
ink='#15374A';teal='#006E73';red='#B64921';gray='#597481'
def t(x,y,z,n=10,b=False,col=ink):
 c.setFont('Helvetica-Bold' if b else 'Helvetica',n); c.setFillColor(HexColor(col));c.drawString(x,595-y,z)
def line(x,y,u,v,col='#CEDCE1',w=.7):
 c.setStrokeColor(HexColor(col));c.setLineWidth(w);c.line(x,595-y,u,595-v)
def dot(x,y,col,full):
 c.setFillColor(HexColor(col));c.setStrokeColor(HexColor(col));c.setLineWidth(1)
 if full:c.circle(x,595-y,3.8,stroke=0,fill=1)
 else:c.rect(x-3.1,595-y-3.1,6.2,6.2,stroke=0,fill=1)
t(44,30,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,True,teal)
t(44,64,'Figure S29. Background water and the apparent benefit of joint protection',18,True)
t(44,91,'Reduction in combined wind and water loss relative to open profile A (%)',11,True)
for x,col,label,full in [(494,teal,'Above background',True),(645,red,'All water loss',False)]:
 dot(x,87,col,full);t(x+10,91,label,10,True,col)
for k,cat in enumerate(['native','hourly','n10_s54']):
 x=86+248*k
 t(x-16,125,'abc'[k],14,True);t(x+3,125,['Native tracks','Hourly tracks','Perturbed tracks'][k],12,True)
 for j,y in enumerate([1945,1980,1995]):
  v=159+95*j;t(x,v-10,str(y)+'-2023',9,True,gray)
  for n in range(5):line(x+n*51,v-3,x+n*51,v+73,'#D6E4E7')
  for i in range(9):
   sel=[q for q in a if q['catalogue']==cat and q['start']==str(y) and q['phase']=='p'+str(i)]
   f,b=[x+2.04*float(next(q['total_pct'] for q in sel if q['mode']==m)) for m in ['gross','increment']]
   h=v+i*8.6
   line(b,h,f,h,'#A9BBC2',1.2);dot(b,h,teal,True);dot(f,h,red,False)
   if k==0:t(x-21,h+2.7,str(i+1),8,False,gray)
 for n in range(5):t(x+51*n-5,443,str(n*25),9)
line(44,460,798,460)
for i,s in enumerate(['Each line connects two calculations for one offshore tidal draw. Draws 1 to 9 run from top to bottom within each period.',
 'The square includes all water loss in the storm window. The circle subtracts matched water loss without meteorological forcing',
 'from both A and C before computing the reduction. The wind loss and overlap rule stay fixed. The two percentages',
 'use different open denominators (Table U41). Paired draws are sensitivity tests and carry no assigned probabilities.']):
 t(44,482+i*16,s,10.6)
line(44,553,798,553);t(44,574,'R06 revised analysis',9,True,teal);t(780,574,'160',10,True)
c.showPage();c.save()
