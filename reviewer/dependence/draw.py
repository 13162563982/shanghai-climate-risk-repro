"""Optional vector reproduction of Supplementary Table U27, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U27.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Rank matching diagnostics | U27')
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
def read(k):return rows('dependence_'+k+'.csv')
hist=read('history');old=read('submitted');scan=read('scan');cross=read('cross')
def f(x,n=2):return f'{float(x):.{n}f}'
def get(data,**kw):return [r for r in data if all(r[k]==str(v) for k,v in kw.items())]
def row(data,**kw):
 a=get(data,**kw);assert len(a)==1
 return a[0]
def main(data,s='ssp585',n=500,**kw):return row(data,seed=42,n=n,scenario=s,**kw)
def span(rs,k='contrast',n=2):
 a=[float(i[k]) for i in rs]
 return f(min(a),n)+' to '+f(max(a),n)
sc=['baseline','ssp245','ssp585'];names=['Reference','SSP2-4.5','SSP5-8.5']
begin('Upgrade Table U27. Historical estimates and achieved rank correlations',133)
title(86,'a   Which correlation supplied the target?')
table(98,[['Index version or window','Months','Spearman','Pearson','Use in the analysis']]+[[lab,r['n'],f(r['rho'],6),f(r['pearson'],6),use] for r,lab,use in zip(hist[:5],['Earlier snapshot','Submitted version','Current price-only','Through 2019','2020-2023'],['Provenance check','Fixed target 0.358','Current target','Alternative target','Alternative target'])],[45,300,445,590,795],21)
note(240,['Common monthly levels run from December 2011 through December 2023. The two subperiods use current indices on the full scale.','The earlier Pearson value rounds to 0.358. We could not verify the origin of the fixed input. Neither submitted estimate equals 0.358.','Price-only HSI excludes physical tail losses. These windows do not identify a pandemic effect or a stable future dependence parameter.'])
title(296,'b   Submitted algorithm, 500 pairs over July 2025 to December 2050')
tab=[['Scenario','Rank at 0.358','Median','Rank at 0.323126','Median','Median change (%)']]
for i,name in enumerate(names):
 a,b=old[i*2:i*2+2];tab.append([name,f(a['achieved'],6),f(a['median']),f(b['achieved'],6),f(b['median']),f(100*(float(b['median'])/float(a['median'])-1),3)])
table(308,tab,[45,282,394,546,645,795],19)
note(400,['Only the input target changes. The second run uses the unrounded submitted Spearman estimate. Both use the original one-pass rank transform.','Medians refer to December 2050 CCHI. The archived monthly 10th, 50th and 90th percentiles were reproduced for all three scenarios.'])
title(441,'c   Revised algorithm, 500 pairs over January 2024 to December 2050, seed 42')
table(451,[['Scenario','Target','Achieved','Absolute error','Dec 2050 rank','Dec 2050 median']]+[[lab,f(r['target'],6),f(r['achieved'],6),f(abs(float(r['error'])),6),f(r['endpoint'],6),f(r['median'])] for lab,r in zip(names,[main(scan,s,rule='current') for s in sc])],[45,248,373,505,645,795],18)
note(538,['Rank refers to Spearman correlation across path means unless a date is specified. The old and current index scales differ.'])
p.showPage()
begin('Upgrade Table U27. Changing the target on the same simulated paths',134)
title(84,'d   December 2050 CCHI under SSP5-8.5 and the corresponding reference')
note(103,['Each row changes only the pairing target. The first six numerical columns use seed 42 and 500 paths. The final column spans all ten runs','per row. The first five rows repeat the submitted grid on the revised model. Each simulation uses the unrounded target.'])
rs=[['Source of target','Target','Achieved','Ref. p50','High p50','Both','Gap (%)','Gap range (%)']]
labels=['Grid 0','Grid 0.2','Grid 0.358','Grid 0.6','Grid 0.8','Submitted estimate','Current estimate','Through 2019','2020-2023','Detrended','Log changes','Alternative prices']
for r,label in zip(get(scan,scenario='ssp585',seed=42,n=500),labels):
 b=main(scan,'baseline',rule=r['rule'])
 rs.append([label,f(r['target'],5),f(r['achieved'],5),f(b['median']),f(r['median']),r['both'],f(r['contrast']),span(get(scan,scenario='ssp585',rule=r['rule']))])
table(135,rs,[45,238,320,400,482,550,644,795],21)
high=get(scan,scenario='ssp585')
note(429,['Gap = 100 × (SSP5-8.5 median / corresponding reference median - 1). Both counts pairs above both scenario-specific marginal 90th percentiles.',
'The five grid targets yield '+span([r for r in high if r['rule'].startswith('grid')])+'% across 50 contrasts. All 12 targets yield '+span(high)+'% across 120 contrasts. The separate five rules in U21 include',
'random pairing and block limits. Some comparisons overlap. Seeds 42, 1501, 2843, 4181 and 7907 use 500 or 1,000 paths. Each smaller sample',
'uses the first 500 draws before reordering. The ranges describe simulation sensitivity. They are not confidence intervals.',
'Detrending removes each linear time trend. Log changes use 144 adjacent months. The secondary-dwelling series supplies only a target',
'(Tables U8 and U12). The housing simulations still use the listing series. The 2020-2023 window has only 48 observations.',
'The calculation files give all scenarios, achieved correlations, p10, p50, p90, endpoint ranks and counts.'])
p.showPage()
begin('Upgrade Table U27. Separating the price fit from the pairing target',135)
title(86,'e   Price-only HSI and two estimation windows, December 2050')
note(105,['We estimate price dynamics on 155 or 107 monthly returns and calculate the pairing target on 145 or 97 monthly index levels. Each cell uses',
'the same December 2023 origin, initial price, observed history, normalisation, climate simulations and underlying random draws within a seed.',
'We repeat the assignment within each scenario. The first two panels use seed 42. High denotes SSP5-8.5.'])
for i,(n,y) in enumerate([(500,175),(1000,314)]):
 title(y-10,str(n)+' paths per scenario')
 rs=[['Fit through','Target period','Ref. p50','High p10','High p50','High p90','Gap (%)','Both']]
 for r in get(cross,scenario='ssp585',n=n,seed=42):
  b=main(cross,'baseline',n,rule=r['rule'],fit=r['fit'])
  rs.append(['2023' if r['fit']=='full' else '2019','Full' if r['rule']=='current' else 'Pre-2020',f(b['median']),*[f(r[k]) for k in ('p10','median','p90','contrast')],r['both']])
 table(y,rs,[45,246,345,440,540,640,729,795],21)
note(441,['With 500 paths and the full target, refitting through 2019 gives 15.25% after rematching. Holding the original assignments fixed gives 13.36%',
'(Table U26). These calculations answer different questions. With 1,000 rematched paths the corresponding refit gives 14.55%.',
'Across two fits, two target periods, five seeds and two sizes the 40 contrasts range from '+span(get(cross,scenario='ssp585'))+'%. The pre-2020 target raises the gap',
'for some draws and lowers it for others. Fitting through 2019 still uses information through 2023 for the starting state and scale.',
'Only trajectory means are matched. Monthly responses, lag structure and simultaneous extremes remain unconstrained. Sparse counts',
'cannot establish tail dependence. See Figure S22 for month-specific ranks and Table U26 for changes to the price scale.'])
p.showPage();p.save()