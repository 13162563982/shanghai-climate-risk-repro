"""Optional vector reproduction of Supplementary Table U24, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U24.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Historical calibration and wind evidence | U24')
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
  sz=min(10,7660/p.stringWidth(s,'Helvetica',10))
  assert sz>=9,s
  text(37,y+14*i,s,sz,slate)
def title(y,s):text(37,y,s,12,teal,True)
def num(x):return f'{float(x)/1e6:,.6f}'.rstrip('0').rstrip('.') if x else '-'
a=rows('trace_annual.csv')
sc=rows('trace_scores.csv')
m=rows('trace_summary.csv')[0]
begin('Upgrade Table U24. Annual reporting and model reconciliation',121)
note(78,['All losses in million CNY. D21 and the old target use nominal amounts. The wind replay uses the old valuation. The final two columns use 2019 CNY.',
'Cells refer to the earlier Shanghai transcription. The public trace_annual.csv includes the bulletin URL, table or page locator and conversion factor for each year.'])
rs=[['Year','D21 cell','D21','Old target','Wind replay','Status','Revised','CPI ratio','Report 2019','A surge 2019']]
for r in a:
 rs.append([r['year'],r['cell'],num(r['old_cny']),num(r['target_cny']),num(r['fit_cny']),r['status'],num(r['revised_cny']),f"{float(r['cpi_ratio']):.4f}",num(r['cny2019']),num(r['A_surge_cny2019'])])
for i,row in enumerate(rs):
 y=105+i*12.7
 p.setFillColor(HexColor(ink if i==0 else '#DCEFEA' if row[0] in ('2000','2004') else light if i%2 else '#FFFFFF'))
 p.rect(37,595-y-12.7,768,12.7,stroke=0,fill=1)
 for j,(s,x) in enumerate(zip(row,[44,143,214,287,374,444,518,599,694,797])):
  text(x,y+9.4,s,9,'#FFFFFF' if not i else teal if j==5 and s=='inferred' else ink,not i,'r' if j else 'l')
note(501,['A dash means unavailable. The 1995 event table supplies no annual Shanghai amount. Empty indicates a placeholder. Absent indicates no Shanghai entry.',
'The nominal column uses the disaster year as a convention where unstated. Headings switch from 100 million to 10,000 CNY in 2020. CPI ratio = Shanghai CPI 2019 / CPI of year.',
'The revised series includes five zeros inferred from explicit zero marine totals and one direct zero (2023). Missing years remain blank. A is the open native-track model.',
'The wind replay uses the 104.26 m/s base on p. 122. The old target includes 17 filled zeros and one reported zero. Sources: Marine Disaster Bulletins (ref. 9) and Shanghai CPI (ref. 42).'])
p.showPage()
begin('Upgrade Table U24. What did the earlier fit measure?',122)
title(85,'The historical target and the two changes in scope')
note(104,['The 12 Shanghai direct economic loss entries sum to CNY 2,612,210,700. Rounding each year to four decimals in units of 100 million CNY gave CNY 2,612,210,000.',
'Filling 17 absent amounts with zero and dividing by 29 gave CNY 90.0762 million per year. The 2000 marine total (Table 1) included losses beyond surge.',
'Using Table 2 instead removed CNY 10 million. Restoring the 2004 entry from Table 2 added CNY 14 million. Both tables include nearshore waves.',
'The 18 revised amounts total CNY 2,616,210,700 nominal or CNY 3,794.76 million at 2019 purchasing power. General CPI cannot reconstruct historical buildings or protection.'])
title(180,'Replaying the earlier wind calculation against its own reporting target')
note(198,['The March 23 run used 35 events over 1995-2023 and 585,033 assets valued at CNY 109.14 trillion. Peak water level was 4.39 m, below a 6 m crest (no surge damage).',
'Both curves use a 25.7 m/s onset, 1 m/s grid and six class factors (0.80, 0.90, 0.95, 1, 1.05, 1.10). Means and RMSE below use million CNY. R squared uses the subset mean.'])
rs=[['Old target subset','Base (m/s)','Years','Reported mean','Model mean','Mean ratio','RMSE','R squared']]
for j in [0,3,1,4,2,5]:
 r=sc[j]
 rs.append([['Zero-filled','Recorded only','Positive only'][j%3],r['base'],r['n']]+[f"{float(r[k]):.{n}f}" for k,n in [('target',3),('model',3),('ratio',4),('rmse',2),('r2',3)]])
table(227,rs,[45,234,303,421,534,625,712,796],18)
note(369,['Both archived March 23 logs record a 0.9999 ratio. The surviving annual file belongs to March 24. We reconstructed the earlier calculation using the archived fields,',
'building values and rounded half-damage parameter. At 104.255 and 104.265 m/s the 29-year RMSE was 305.08 and 305.03 million. These are rounding checks.',
'Six positive years had zero model loss (1997, 2000, 2002, 2011, 2012 and 2015). They represent CNY 775 million, or 29.67% of the old target. This is a cross-peril comparison.'])
title(425,'Separate production run on 1,177 tracks, with a different portfolio valuation')
prod=rows('trace_production.csv')
rs=[['Original profiles','Wind (bn CNY)','Surge (bn CNY)','Total (bn CNY)','Wind share (%)']]
for z,n in zip(prod,['Open','Legacy defence']):rs.append([n]+[f"{float(z[k]):.3f}" for k in ('wind','surge','total','wind_pct')])
table(435,rs,[45,327,485,640,796],18)
note(507,['That run used a 112.8 m/s base, CNY 63.33 trillion of exposure and the separate March 24 transfer behind the 0.176 multiplier (U9). Annual losses sum over 16 districts.',
'The old wind share and 21.46% reduction did not follow from the March 23 fit. The production scripts did not read D21 at runtime. No independent repair series is implied.',
'Current estimates use the four-use reconstruction portfolio, literature wind parameters and regional flood curves. U10 and U23 assess the revised model.'])
p.showPage()
begin('Upgrade Table U24. What can local wind accounts test?',123)
title(87,'District comparison for four historical storms')
note(106,['The two money columns give modelled structural wind loss in million 2019 CNY on native tracks under A. The local reports give damage descriptions only.',
'We paired the named event and reporting district. A positive district sum does not identify a particular building. The five purposively selected accounts have no control sample.'])
rs=[['Storm','District','Local account','City','District loss']]
for r in rows('trace_cases.csv'):rs.append([r['storm'],r['region'],r['mechanism'],num(r['city']),num(r['district'])])
table(138,rs,[45,243,551,664,795],21)
note(282,['Only Songjiang during Lekima had a positive district estimate. The report describes partial roof collapse followed by water entry. The amount covers the whole district.',
'The Yagi reports distinguish direct panel uplift from branch impact. The Yangpu report during In-fa describes wind-blown attachments. The Muifa account does not isolate wind.',
'These accounts reveal omissions in the coverage of damage mechanisms. Four district zeros cannot be interpreted as a structural wind false-negative rate.'])
title(341,'Community evidence and monetary limits')
note(361,[f"Wen et al. (ref. 16, sections 3.2 and 4.1) used 159 questionnaires and interviews. Their 12% annual exceedance scenario assigned wind losses to {m['fululi_n']} of 340 buildings",
'(15.3%, including 47 residential buildings). The reported groups were 34 at CNY 0-100, 11 at 150-200, four at 300, one at 500 and two at 600.',
f"Summing the category endpoints gives CNY {int(m['low']):,}-{int(m['high']):,} in the original scenario. This arithmetic range includes signs and roof damage. It is not a confidence interval.",
'The scenario refers to exceedance of 17.2 m/s, not a common wind at every roof. We cannot assign one event, common price year or matching contemporary inventory.',
'A 2024 Fengxian report describes roof uplift during Bebinca, later rain during Pulasan and damaged contents. It falls outside the study window and supplies no settled repair split.'])
title(447,'Source locations')
note(466,['Yagi: U12 G1 and G2. Lekima: Shanghai Public Security Bureau, 10 August 2019, www.sina.cn/news/detail/4403788934762983.html.',
'In-fa: Yangpu District, Pingliang Road, 17 August 2021, www.shyp.gov.cn/shypq/yqyw-jd-pll-tszl-plggfw/20210817/390027.html.',
'Muifa: Jing’an District, 15 September 2022, www.jingan.gov.cn/rmtzx/003001/20220915/4560d19b-6581-49cf-9f7b-68d790dcad6d.html.',
'Fululi: U12 G5. Fengxian: The Paper, government channel, 23 September 2024, www.thepaper.cn/newsDetail_forward_28836035.',
'The mixed household settlement (U12 G3) and procurement estimate (G4) also fail the single-peril structural repair criterion.'])
p.showPage()
p.save()