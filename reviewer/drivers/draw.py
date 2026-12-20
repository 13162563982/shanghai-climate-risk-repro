"""Optional vector reproduction of Supplementary Table U25, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U25.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Index attribution and sensitivity | U25')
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
def load(n,key):return {r[key]:r for r in rows('drivers_'+n+'.csv')}
def fmt(n):return f'{float(n):,.2f}' if n!='' else '-'
def cols(r,n):return [fmt(r[k]) for k in n.split()]
l=load('levels','case');g=load('geometry','structure')
tr=rows('drivers_trend.csv');w=rows('drivers_weather.csv');br=rows('drivers_bridge.csv')[-1]
begin('Upgrade Table U25. What drove the historical index?',124)
note(82,['The earlier specification (V18) and current one (R05) both start at 100 in June 1993. The four contributions below sum to the change',
'through December 2023 before rounding. E + V is the share of the change allocated to population and impervious cover.'])
table(111,[['Specification','Dec 2023','Hazard H','Population E','Cover V','Damage D','E + V (%)']]+[[n]+cols(l[n],'CRI H E V D EV_pct') for n in ('V18','R05')],[45,267,363,479,572,677,796],22)
title(202,'Changing dates and changing definitions are separate comparisons')
note(223,['For each index we switch factors between the base and final windows, averaging over all 72 month pairs and 24 switch orders (ref. 55).',
'Allowing H alone to vary gives 134.14 and 137.06. Varying E and V alone gives 319.93 and 932.05. Setting D to one gives 429.15 and',
'1,277.44. Removing D assigns all its interactions to the change. The Shapley contribution instead shares them among the factors.',
'To explain the gap between versions, we switch entire series and recompute the base in each of 16 combinations. The changes in points are',
'H '+fmt(br['H'])+', E '+fmt(br['E'])+', V '+fmt(br['V'])+' and D '+fmt(br['D'])+'. The total is +937.48. The cover effect includes spatial aggregation, source and scaling changes.',
'V18 rescaled both E and V to 0.5-1. Before LandScan coverage E was 0.5. V stayed at its 2020 value. R05 uses ratios to 1993.'])
title(327,'Annual trends in complete calendar years, 1994-2023')
table(342,[['Points per year','CRI','H','E','V','D','E + V (%)','5-year blocks (%)']]+[[r['edition']]+cols(r,'total H E V D EV_pct')+[fmt(r['low'])+' to '+fmt(r['high'])] for r in tr if r['block']=='5'],[46,222,287,353,422,503,601,796],21)
note(428,['We regress annual means of the monthly contributions and CRI on calendar year. Joint circular blocks of centred residuals preserve paired',
'errors. We add each draw to the fitted trends and refit. The last column gives 2.5th and 97.5th percentiles over 2,000 replicates per version.',
'All total slopes were positive. These ranges condition on the trend and model. They exclude structural and measurement uncertainty.',
'R05 ranges with three- and seven-year blocks are 80.32-89.20% and 79.69-89.67%. Omitting one year at a time gives 83.85-85.28%.',
'Using only the 31 December values from 1993 onward and a full-year 1993 base gives 82.48% (V18) and 86.92% (R05).',
'The files drivers_monthly, drivers_levels, drivers_trend and drivers_bridge contain the underlying results.'])
p.showPage()
begin('Upgrade Table U25. Timing, weather weights and surface estimates',125)
note(82,['H is a broad weather and sea-level index. Each scaled series has equal weight in the reference. The moving mean first uses six months,',
'then expands to twelve. A later or longer base changes the denominator and each comparison window used for attribution.'])
table(111,[['Change from R05','Dec 2023','H','E','V','D','E + V (%)']]+[[n]+cols(l[k],'CRI H E V D EV_pct') for k,n in [('R05','Reference'),('base_12','1993 full year'),('base_60','1993-1997 base'),('no_heat','Exclude heat'),('marine','Marine emphasis'),('sla_0.1','Sea-level weight 0.10'),('sla_0.5','Sea-level weight 0.50'),('hold','Hold 2020 cover'),('CISC','CISC change'),('CLCD','CLCD change')]], [45,282,382,480,573,661,796],17.5)
title(331,'Contributions to H in index points')
table(344,[['Base','Sea level','Monthly wind','Rainfall','Heat','Total H']]+[[n]+[fmt(r[k]) for r in w]+[fmt(sum(float(r[k]) for r in w))] for k,n in [('june_base','January-June 1993'),('december_base','Full year 1993')]],[45,303,432,557,674,796],19)
note(420,['We split the H margin by linearity, keeping the full index denominator. The signs for wind and rainfall depend on the base months.',
'Marine emphasis uses 0.35, 0.35, 0.20 and 0.10 in the order above. In sea-level sweeps we divide the balance equally. Cyclone count,',
'peak wind and their mean each give zero in December 2023 because the screened catalogue contains no 2023 entry. These three tests',
'use a 1993-1997 base and cannot represent a positive endpoint rise. Missing local effects remain possible. Table U8 gives separate projections.',
'For R05 we scale mapped 2020 cover by each annual Esri built-share ratio to 2020. In two tests we apply 45.63/47.85 or 38.79/37.65 to',
'the 2020 anchor, interpolate 2021 and hold the adjusted 2022 value in 2023. These rounded ratios use different classes (Table S37, p. 99).',
'The tests probe map sensitivity. They do not validate imperviousness or flood susceptibility. See Sections 1.6 and 2.5-2.8 for inputs.'])
p.showPage()
begin('Upgrade Table U25. Population and surface assumptions',126)
note(82,['Denote the population and cover ratios by E and V. We replace their product by the indicated function, leaving hazard and damage feedback',
'unchanged. Each row uses its own 2023 origin. The last three columns use SSP5-8.5 in December 2050 with the same 500 pairs (seed 42).'])
future={r['structure']:r for r in rows('drivers_future.csv') if r['scenario']=='ssp585'}
names=['Power 0 (E only)','Power 0.25','Power 0.50','Power 0.75','Power 1 (reference)','Power 1.25','Arithmetic mean','Geometric mean','V only','Neither','V on rain only']
rws=[['Geographic term','CRI 2023','E + V (%)','CRI 2050','Joint 2050','Joint vs ref. (%)']]
for n,(k,r) in zip(names,g.items()):
 rws.append([n]+cols(r,'CRI EV_pct')+(cols(future[k],'CRI CCHI CCHI_vs_ref_pct') if k in future else ['-']*3))
table(111,rws,[45,273,392,509,637,796],19.5)
title(371,'What the comparisons hold fixed')
note(395,['Power rows multiply E by V raised to the indicated exponent. Unit elasticity is a convention. Neither the exponent nor the weights were',
'fitted to repair costs. Arithmetic and geometric means use (E + V)/2 and the square root of EV. The last row multiplies only the rainfall',
'term of H by V, keeping E and D. The projection simulates aggregate hazard, so we apply this last comparison only to the historical period.',
'The E + V column allocates the historical increase above 100. Population and cover vary together. Their assigned shares describe the formula.',
'The December window lies wholly within one year. For each scenario we multiply each CRI endpoint by the alternative geographic term',
'divided by EV. We keep housing paths and assignments fixed and recompute the geometric mean for each pair before taking the median.',
'The final column compares each median to its own same-year reference. The common V path cancels exactly across scenarios for every',
'power. The identical 14.23% contrasts therefore provide no evidence for a particular exponent. Table U8 uses 1,000 paths with rematching.',
'Files drivers_geometry and drivers_future also give contributions, all three scenarios and changes in CRI from 2023.'])
p.showPage()
begin('Figure S25. Index growth depends on the treatment of surface cover',127)
text(38,89,'a',15,ink,True);text(58,89,'Share of the increase since June 1993 (%)',12,ink,True)
pal=['#40699B',teal,'#D58429','#745395']
for j,n in enumerate(['Hazard','Population','Impervious cover','Feedback']):
 x=[120,261,405,619][j];line(x,114,x+16,114,pal[j],6);text(x+23,118,n,10)
for j,n in enumerate(('V18','R05')):
 y=146+j*35;x=120
 text(50,y+4,n,11,ink,True)
 for i,k in enumerate('HEVD'):
  pct=100*float(l[n][k])/(float(l[n]['CRI'])-100);dx=pct*6.2
  p.setFillColor(HexColor(pal[i]));p.rect(x,595-y-12,dx,24,stroke=0,fill=1)
  text(x+dx/2 if i<3 else 750,y+3.5,f'{pct:.2f}',10,('#FFFFFF' if i<2 else ink),True,'c' if i<3 else 'l')
  x+=dx
line(37,218,805,218)
text(38,246,'b',15,ink,True);text(58,246,'December 2023 CRI',12,ink,True)
text(439,246,'c',15,ink,True);text(459,246,'2050 joint contrast (%)',12,ink,True)
for x,limit,ticks in [(99,2200,[0,1000,2000]),(500,16,[0,5,10,15])]:
 def at(u):return x+260*u/limit
 for j in ticks:
  line(at(j),265,at(j),446);text(at(j),462,str(j),9,slate,False,'c')
 for i,k in enumerate(list(future)[:6]):
  y=277+i*31;v=float(g[k]['CRI'] if x==99 else future[k]['CCHI_vs_ref_pct'])
  col=rust if i==4 else teal
  text(x-12,y+4,f'{i/4:.2f}',10,col,i==4,'r')
  line(x,y,at(v),y,col,1.3);p.setFillColor(HexColor(col));p.circle(at(v),595-y,3.8,stroke=0,fill=1)
  text(at(v)+8,y+3,f'{v:,.0f}' if x==99 else f'{v:.2f}',9,col,i==4)
note(494,['a, Shapley shares of the increase above 100 in each specification. b,c, Rows show the exponent on cover, with the reference value of one',
'in orange. Panel b uses the historical index. Panel c compares SSP5-8.5 to the same-year reference with fixed pairs and common cover.',
'The exponent alters index levels but cancels in this particular contrast. Changes in aggregation or hazard composition need not cancel.'])
p.save()