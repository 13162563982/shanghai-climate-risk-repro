"""Optional vector reproduction of Supplementary Table U28, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U28.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Fixed tail and conditional joint stress | U28')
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
 text(37,577,'R06   |   Shanghai typhoon risk',9,slate);text(805,577,str(i),9,slate,False,'r')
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
  sz=min(10,7660/p.stringWidth(s,'Helvetica',10))
  assert sz>=9,s
  text(37,y+14*i,s,sz,slate)
def title(y,s):text(37,y,s,12,teal,True)
def q(x,n=2):return f'{float(x):,.{n}f}'
def data(k):return rows('composite_'+k+'.csv')
ep=data('endpoints');monthly=data('monthly');support=data('support')
def at(ver,s,v,idx):
 a=[r for r in ep if (r['version'],r['scenario'],r['variant'],r['index'])==(ver,s,v,idx)]
 assert len(a)==1
 return a[0]
def mm(a):return q(a['p50'])+' ('+q(a['p10'])+' to '+q(a['p90'])+')'
sc=['baseline','ssp245','ssp585'];sl=['Reference','SSP2-4.5','SSP5-8.5']
begin('Upgrade Table U28. Freezing the submitted climate tail in housing stress',136)
title(87,'a   December 2050 percentiles on the V18 scale, original 500 pairs in each scenario')
note(107,['V18 projected the housing tail as the last historical CVaR times the projected CRI median divided by December 2023 CRI.',
'The fixed-tail replay sets that ratio to one. It keeps the original price paths, scenario jump rates, warm-up, scale and path assignments.'])
rs=[['Scenario','Tail','HSI median (p10 to p90)','CCHI median (p10 to p90)','vs 2023 (%)','vs ref. (%)']]
for s,lab in zip(sc,sl):
 for v in ['linked','fixed']:
  h,j=[at('V18',s,v,idx) for idx in ('HSI','CCHI')]
  rs.append([lab,'CRI linked' if v=='linked' else 'Fixed',mm(h),mm(j),q(j['since2023']),q(j['sameyear'])])
table(141,rs,[45,202,386,582,693,795],23)
note(322,['The joint forecast starts in July 2025. The price model used observations through June 2025. The comparison origin is December 2023.',
'The shift applies equally to every housing path in a scenario. The archived and fixed replays have identical time-mean ranks.',
'The last two columns compare the joint median with its December 2023 value (313.44) and the matching same-year reference.'])
title(391,'b   Submitted and revised high-forcing growth from December 2023')
rs=[['Specification','CRI growth (%)','HSI growth (%)','CCHI growth (%)','CCHI via marginal medians (%)']]
for version,v,label in [('V18','linked','V18: linked CVaR'),('V18','fixed','V18: fixed CVaR'),('R05','pure','R05: price only')]:
 a=[at(version,'ssp585',v,k) for k in ('CRI','HSI','CCHI')]
 zz=100*((float(a[0]['p50'])*float(a[1]['p50'])/(float(a[0]['origin'])*float(a[1]['origin'])))**.5-1)
 rs.append([label,*[q(r['since2023']) for r in a],q(zz)])
table(403,rs,[45,300,445,598,795],20)
note(503,['On each path the log growth of CCHI is the mean of the two log growth rates. The joint median takes the geometric mean',
'before sorting. The last column shows the difference if the two marginal medians are combined instead. The V18 and R05 scales differ.'])
p.showPage()
begin('Upgrade Table U28. Fixed, dynamic and price-only housing comparisons',137)
title(86,'c   December 2050 percentiles on each R05 scale, seed 42 and 500 pairs')
rs=[['Scenario','Housing','HSI median (p10 to p90)','CCHI median (p10 to p90)','vs 2023 (%)','vs ref. (%)']]
labs={'pure':'Price only','fixed':'Fixed tail','dynamic':'Dynamic tail'}
for s,lab in zip(sc,sl):
 for v in labs:
  h,j=[at('R05',s,v,idx) for idx in ('HSI','CCHI')]
  rs.append([lab,labs[v],mm(h),mm(j),q(j['since2023']),q(j['sameyear'])])
table(98,rs,[45,207,388,581,693,795],19.5)
note(314,['The last two columns compare each joint median with its own 2023 or 2050 reference (December). December 2023 CCHI is',
'653.38 for price-only HSI and 1,258.16 with a physical tail. Reference fixed and dynamic paths give the same results.',
'The price distribution is held common. The dynamic branch adds only event-loss changes relative to zero forcing, applied to the',
'December 2023 tail anchor. The origin ratios, event weights and exposed residential portfolio remain fixed within each comparison.'])
title(388,'d   Sensitivity of the dynamic tail to the event sample')
rs=[['Window','Supported events','SSP5-8.5 CCHI vs ref. (%), five seeds']]
for case,lab in [('tail_36m_common_recent_window','36 months'),('tail_60m_common_recent_window','60 months'),('tail_120m_common_recent_window','120 months'),('tail_60m_omit_muifa_common_recent_window','60 months without Muifa')]:
 r=next(r for r in support if r['case']==case)
 rs.append([lab,'Matched recent sample',q(r['min'])+' to '+q(r['max'])])
table(400,rs,[45,445,795],19)
note(512,['Separate 1,000-path diagnostic with the same model assumptions. Only two families have positive weight in the 60-month high-forcing',
'tail, and the largest supplies 87.2% of that tail. The full-catalogue checks in the data files use different support (Table U8).',
'These results quantify model sensitivity. The physical-tail branch cannot establish a housing response or a feedback mechanism.'])
p.showPage()
begin('Figure S27. What changes when housing includes a physical tail?',138)
text(37,82,'Reference',10.5,slate,True)
line(99,79,129,79,slate,1.45)
text(152,82,'SSP5-8.5',10.5,teal,True)
line(211,79,241,79,teal,1.45)
text(263,82,'Bands mark the 10th-90th percentiles across 500 paths.',10.5,slate)
for row,index in enumerate(['HSI','CCHI']):
 for j,(v,head) in enumerate([('pure','Price only'),('fixed','Fixed tail'),('dynamic','Dynamic tail')]):
  left=79+j*246;top=121+row*185;w=215;h=143
  ymin,ymax=(-50,210) if row==0 else (-25,170)
  X=lambda n:left+n*w/324
  Y=lambda f:top+h-(f-ymin)*h/(ymax-ymin)
  label='abcdef'[row*3+j]
  text(left,top-9,label,11,teal,True);text(left+19,top-9,head,10.6,ink,True)
  if j==0:text(38,top-9,index,9.4,teal,True)
  for k in ([0,50,100,150,200] if row==0 else [0,40,80,120,160]):
   line(left,Y(k),left+w,Y(k),grey,.48)
   if j==0:text(left-8,Y(k)+3.2,str(k)+'%',8.3,slate,False,'r')
  line(left,top+h,left+w,top+h,slate,.57)
  line(left,top,left,top+h,slate,.57)
  for n,l in [(0,'2023'),(84,'2030'),(204,'2040'),(324,'2050')]:
   line(X(n),top+h,X(n),top+h+3,slate,.5);text(X(n),top+h+14,l,8.3,slate,False,'c')
  curves=[]
  for s,clr,fill in [('baseline',slate,'#E1E5EA'),('ssp585',teal,'#CDE8E4')]:
   a=[r for r in monthly if (r['scenario'],r['variant'],r['index'])==(s,v,index)]
   assert len(a)==324
   triples=[(0,0,0)]+[tuple(float(r[k]) for k in ('p10pct','p50pct','p90pct')) for r in a]
   curves.append((clr,triples))
   p.setFillColor(HexColor(fill));p.setFillAlpha(.70)
   path=p.beginPath();path.moveTo(X(0),595-Y(0))
   for k,(lo,mid,hi) in enumerate(triples[1:],1):path.lineTo(X(k),595-Y(hi))
   for k in range(324,0,-1):path.lineTo(X(k),595-Y(triples[k][0]))
   path.close();p.drawPath(path,fill=1,stroke=0);p.setFillAlpha(1)
  for ii,(clr,triples) in enumerate(curves):
   p.setStrokeColor(HexColor(clr));p.setLineWidth(1.03)
   if ii==0:p.setDash(3,2)
   path=p.beginPath();path.moveTo(X(0),595-Y(0))
   for k,(_,val,_) in enumerate(triples[1:],1):path.lineTo(X(k),595-Y(val))
   p.drawPath(path,stroke=1,fill=0);p.setDash()
note(489,['Each curve is a monthly median change from the December 2023 value for that index and housing definition. The two HSI curves',
'overlap in panels a and b. Only the dynamic tail transmits event-loss changes to the housing index. All panels use the same price draws.',
'Bands describe dispersion of the simulated paths. They are not confidence intervals. Table U28 gives December 2050 values for all scenarios.'])
p.showPage();p.save()
