"""Optional vector reproduction of Supplementary Table U22 and Figure S23, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U22_S23.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Stage offsets | U22 and S23')
ink='#17354B';teal='#00756F';slate='#455F70';rust='#B54D22';grey='#D2DDE2';light='#F0F5F7'
def text(x,y,s,size=10,c=ink,b=False,align='l'):
 f='Helvetica-Bold' if b else 'Helvetica'
 p.setFillColor(HexColor(c));p.setFont(f,size)
 {'l':p.drawString,'r':p.drawRightString,'c':p.drawCentredString}[align](x,595-y,s)
def line(a,b,x,y,c=grey,w=.55):
 p.setStrokeColor(HexColor(c));p.setLineWidth(w);p.line(a,595-b,x,595-y)
def begin(s,i):
 text(37,25,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,teal,True)
 line(37,34,805,34,teal,1)
 text(37,59,s,17,ink,True)
 line(37,560,805,560)
 text(37,577,'R05 model upgrade',9,slate);text(805,577,str(i),9,slate,False,'r')
def table(y,rs,xs,dy):
 for i,row in enumerate(rs):
  p.setFillColor(HexColor(ink if i==0 else (light if i%2 else '#FFFFFF')))
  p.rect(37,595-y-dy*(i+1),768,dy,stroke=0,fill=1)
  for j,(x,s) in enumerate(zip(xs,row)):
   width=p.stringWidth(s,'Helvetica-Bold' if i==0 else 'Helvetica',10)
   assert width<((xs[j]-xs[j-1]-8) if j>=2 else 158),(s,width)
   text(x,y+i*dy+dy*.5+3.4,s,10,'#FFFFFF' if not i else ink,not i,'r' if j else 'l')
 line(37,y+dy*len(rs),805,y+dy*len(rs))
def note(y,lines):
 for i,s in enumerate(lines):
  assert p.stringWidth(s,'Helvetica',10)<768,s
  text(37,y+14*i,s,10,slate)
C={(int(v['start']),v['catalogue'],v['profile'],int(v['cm'])):v for v in rows('stage_city.csv')}
B={(int(v['start']),v['catalogue'],v['profile']):v for v in rows('stage_brackets.csv')}
A=rows('stage_area.csv')
cats=['native','hourly','n10_s54']
labels=['Native','Hourly','Perturbed']
windows=[1945,1980,1995]
ens=sorted({k[1] for k in C if '_s' in k[1]})
def w(y,cat,i,pf='A'):return float(C[y,cat,pf,i]['wind_pct'])
def bracket(y,cat,pf):
 v=B[y,cat,pf]['bracket_cm']
 return {'above_at_zero':'Already','not_reached':'None'}.get(v,v)
begin('Upgrade Table U22. Flood extent and annual building loss measure different outcomes',114)
text(37,84,'a    Shanghai inundation in Liang et al. (2026)',12,teal,True)
note(102,['Case 1 includes sea-level rise (SLR). Case 2 adds subsidence and Case 3 also includes a prescribed 6 m surge. Areas are in km².',
'The last column compares Case 3 with Case 2 for the same year. The sea-level and subsidence estimates use a 1995-2014 baseline.'])
t=[['Year','SLR (m)','Subsidence (m)','Sum (m)','Case 1','Case 2','Case 3','3 / 2']]
for v in A:
 t.append([v['year']]+['%.2f'%float(v[k]) for k in ('slr_m','subsidence_m','relative_m','case1','case2','case3','ratio')])
table(127,t,[46,188,311,398,500,600,700,793],18)
note(216,['Adapted from Liang et al., PLOS ONE 21, e0343974, Tables 3 and 5, doi:10.1371/journal.pone.0343974 (CC BY 4.0). We selected three',
'years, checked Case 3 against the district totals in Table 4 and calculated the ratios. The corresponding increases are 922.35, 922.35',
'and 870.94 km². Section 4.4 of that study uses the prescribed surge height and a nearshore slope to estimate inundation width.'])
text(37,275,'b    Shanghai building losses at fixed winds, 1980-2023, open profile A',12,teal,True)
note(294,['Annual wind and attributed surge losses in million 2019 CNY. Each track type has 59 parent storms with the same annual weights.',
'Each offset is added once to the reference water level. The perturbed catalogue uses ten perturbations per parent and seed 54.'])
t=[['Catalogue','Wind','Surge +0','+20 cm','+23 cm','+32 cm','+60 cm','+100 cm']]
for name,cat in zip(labels,cats):
 t.append([name,'%.2f'%(float(C[1980,cat,'A',0]['wind'])/1e6)]+['%.2f'%(float(C[1980,cat,'A',i]['surge'])/1e6) for i in [0,20,23,32,60,100]])
table(320,t,[46,201,304,395,492,589,687,793],19)
note(417,['Only reference stages change. We hold wind fields, terrain, routes, defences and the four-use portfolio fixed within each catalogue.',
'The 32 and 60 cm offsets borrow magnitudes from panel a. We do not introduce a 6 m surge, local subsidence fields or astronomical',
'tides. Our 6 m parameter represents an idealised coastal crest in profiles B and C only. A common vertical datum is unverified.',
'',
'Area in one flood scenario does not determine annual reconstruction loss. Here, the latter depends on event rates, wind speed, depth,',
'building use and exposed value. The separate 2050 runs in Table U13 change wind and sea level together. They do not isolate a',
'water-level effect. None of these comparisons validates the model against observed repair bills or historical inundation.'])
p.showPage()
begin('Upgrade Table U22. When does attributed surge loss reach wind loss?',115)
text(37,84,'c    First crossing on the 0-100 cm offset grid',12,teal,True)
note(102,['A is open, B adds the coastal crest, and C adds river protection to B. Intervals in centimetres give adjacent grid points on either side',
'of the switch. Already means surge dominates at zero. None means no switch through +100 cm. Wind shares refer to A.'])
t=[['Start / tracks','A (cm)','B (cm)','C (cm)','Wind +0 (%)','+60 cm (%)','+100 cm (%)']]
for y in windows:
 for name,c in zip(labels,cats):
  t.append([str(y)+' / '+name]+[bracket(y,c,v) for v in 'ABC']+['%.2f'%w(y,c,i) for i in [0,60,100]])
table(127,t,[46,244,318,393,536,660,793],17)
text(37,320,'d    Sensitivity to the perturbation sample',12,teal,True)
t=[['Window','Wind +60 cm, A (%)','A by +60 cm','A by +100 cm','B by +100 cm','C by +100 cm']]
for y in windows:
 a=[w(y,c,60) for c in ens]
 t.append([str(y)+'-2023',f'{min(a):.2f} to {max(a):.2f}']+[str(sum(w(y,c,i,pf)<=50 for c in ens))+' / 15' for pf,i in [('A',60),('A',100),('B',100),('C',100)]])
table(334,t,[46,275,400,534,667,793],18)
note(427,['All windows end in 2023. Panel c uses ten perturbations and seed 54. Panel d includes that sample and extends the comparison to',
'10, 30 and 50 perturbations per parent with seeds 54, 1501, 2843, 4181 and 7907. Counts describe ensembles, not probabilities.',
'For 1980-2023 in A the eight crossings first appear at grid points from 77 to 98 cm. The remaining seven are beyond the tested range',
'or do not occur. Discrete damage bands and the wetting threshold preclude interpreting these brackets as exact equal-loss levels.',
'',
'For the 1980-2023 reference perturbations at +100 cm, residual surge losses in A, B and C are 632.64, 630.52 and 8.17 million CNY.',
'At +60 cm all 15 open ensembles rank Pudong first in total loss and Huangpu first in loss per unit of reconstruction value. The public',
'stage_district.csv reports both rankings for all 16 districts at six offsets, including all three idealised defence profiles.'])
p.showPage()
begin('Figure S23. Storm sampling changes where the dominant source of loss switches',116)
note(82,['Wind share of annual building loss (%) under uniform additions to event water levels, open profile A'])
blue='#295BA1';gold='#B94D22';pale='#C4E5DF'
for x,color,s,dash in [(40,blue,'Native',0),(172,gold,'Hourly',1),(300,teal,'Perturbed, seed 54 (10)',0),(548,pale,'Range over 15 ensembles',2)]:
 if dash==1:p.setDash(4,2)
 line(x,107,x+25,107,color,8 if dash==2 else 1.9)
 p.setDash()
 text(x+32,110,s,10,ink)
for j,y in enumerate(windows):
 x=65+j*253
 X=lambda i:x+2.23*i
 Y=lambda v:385-2.36*v
 text(x-19,137,'abc'[j],14,ink,True);text(x+2,137,str(y)+'-2023',12,ink,True)
 for t in (0,25,50,75,100):
  line(x,Y(t),X(100),Y(t))
  if j==0:text(x-7,Y(t)+3,str(t),9,slate,False,'r')
 for i in (0,20,40,60,80,100):
  line(X(i),Y(0),X(i),Y(0)+4,slate)
  text(X(i),401,str(i),9,slate,False,'c')
 lo=[min(w(y,c,i) for c in ens) for i in range(101)]
 hi=[max(w(y,c,i) for c in ens) for i in range(101)]
 path=p.beginPath();path.moveTo(x,595-Y(lo[0]))
 for i in range(1,101):path.lineTo(X(i),595-Y(lo[i]))
 for i in reversed(range(101)):path.lineTo(X(i),595-Y(hi[i]))
 path.close();p.setFillColor(HexColor(pale));p.drawPath(path,fill=1,stroke=0)
 p.setDash(2,2);line(x,Y(50),X(100),Y(50),slate,1);line(X(60),Y(0),X(60),Y(100),slate,.75);p.setDash()
 for c,col in zip(cats,[blue,gold,teal]):
  if c=='hourly':p.setDash(5,2)
  path=p.beginPath();path.moveTo(x,595-Y(w(y,c,0)))
  for i in range(1,101):path.lineTo(X(i),595-Y(w(y,c,i)))
  p.setStrokeColor(HexColor(col));p.setLineWidth(1.8);p.drawPath(path);p.setDash()
  p.setFillColor(HexColor(col));p.circle(X(60),595-Y(w(y,c,60)),2.7,fill=1,stroke=0)
text(430,423,'Uniform water-level offset (cm)',11,ink,True,'c')
note(453,['Each panel holds the wind field for each event and its occurrence weight fixed as the water level increases. The horizontal guide',
'marks equal wind and attributed surge contributions. The vertical guide marks +60 cm, the magnitude of the relative rise reported',
'for 2050 in Liang et al. (2026). Points on that guide show values for the three reference catalogues. The shaded envelope gives the',
'minimum and maximum at each offset across 15 perturbed catalogues. It is a sensitivity range, not a probability interval.',
'',
'The reference perturbed catalogue includes the hourly track and ten perturbations per storm. The curves connect evaluations 1 cm',
'apart. Table U22 gives the crossing brackets, the equivalent checks under protection and the limits of the comparison.'])
p.showPage();p.save()