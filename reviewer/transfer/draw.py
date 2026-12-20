"""Optional vector reproduction of Supplementary Table U23 and Figure S24, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U23_S24.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Stage offsets | U23 and S24')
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
 text(37,577,'R06 revised analysis',9,slate);text(805,577,str(i),9,slate,False,'r')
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
E={(r['name'],r['profile'],int(r['cm'])):r for r in rows('transfer_events.csv')}
S={(r['method'],r['period']):r for r in rows('transfer_scores.csv') if r['profile']=='A'}
W={(r['catalogue'],int(r['start']),r['rule']):r for r in rows('transfer_windows.csv')}
F=lambda x:f'{float(x):,.2f}'
def title(y,t):text(37,y,t,12,teal,True)
begin('Upgrade Table U23. Which events account for the annual differences?',117)
note(80,['Native tracks with fixed buildings. Amounts use million 2019 CNY except CFDID*. Reports cover multiple sectors and can include damage from nearshore waves.',
'The model estimates building damage. A omits protection, B adds the coastal crest and C adds the idealised river barrier. A dash denotes no separate',
'Shanghai amount in the event table. It does not imply zero damage. The four reported events also appear in Table U10.'])
names=['Ampil','Yagi','Rumbia','Lekima','In-fa','Muifa']
a=[['Storm','Wind','Surge A','Surge B','Surge C','Reported','Wet in A','CFDID*','PDF / table']]
for k in names:
 v=E[k,'A',0];u=E[k,'B',0]
 a.append([k+'  '+v['event'][:4],F(v['wind_m'])]+[f"{float(E[k,x,0]['surge'])/1e6:,.4f}" for x in 'ABC']+[F(v['report_m']) if v['report_m'] else '-',v['wet'],str(int(float(v['typhoon_nominal_m']))),{'2018':'16 / 3','2019':'11 / 3','2021':'12 / 3','2022':'14 / 4'}[v['event'][:4]]])
table(127,a,[45,209,294,378,456,548,624,704,795],21)
note(290,['* CFDID v1.1 (Cui et al., ref. 15, CC BY 4.0) gives nominal million CNY across typhoon impacts. Its definition differs from the marine bulletin.',
'The final column locates the marine event amounts (ref. 9). The 2021 entry excludes Chanthu.',
'In 2018 the bulletin assigns the Shanghai amount to Yagi. Ampil and Rumbia together contribute 99.995% of the modelled annual surge loss in A.',
'For Muifa the bulletin reports 1.74 m peak surge at Huangpu Park and 1.91 m at Wusong (2022, PDF p. 25, Table 8). These are site residuals.',
'A regional stage includes other terms. Differences from those station peaks would mix definitions. Table U3 compares compatible time series.'])
title(368,'Why three different storms produce the same rounded estimate')
note(387,['The same six office centres fall in the first wet depth band (0.10 to <0.50 m) in Yagi, Lekima and In-fa. Applying the 3% office rate to one floor gives',
'CNY 22,439.24 per event to the nearest cent. The wind overlap deduction is about CNY 0.0012 for Lekima and zero for the other two storms.',
'Raising the model stage by 5 cm moves one centre into the next band in Lekima and In-fa. Both then give CNY 41,849. Lowering the stage by 5 cm',
'in Yagi leaves one wet centre and CNY 14,557. This step arises from the wet threshold and damage bands. It does not resolve actual shallow damage.'])
title(456,'Which pathway controls the larger estimates?')
note(476,['In A, the river supplies the larger calculated depth at buildings accounting for more than 99.8% of surge loss in Ampil, Rumbia and Muifa.',
'Pudong leads in each case (CNY 303.69, 104.27 and 104.30 million, respectively). Under B the river remains open. Under C the imposed river and',
'coastal thresholds are never exceeded in these six storms. This contrast identifies a model dependency. It cannot establish historical overtopping.',
'The event file supplies the three profiles at the reference stage and at offsets of -5 and +5 cm. The offsets are sensitivity tests, with wind held fixed.'])
p.showPage()
begin('Upgrade Table U23. Does matching earlier losses improve the later comparison?',118)
note(81,['We use the nine years with an amount in 1995-2014 to estimate a factor and the nine in 2015-2023 to score it. The fixed model uses native-track',
'building surge loss under A. The target is reported multisector loss. Units are million 2019 CNY per year. Bias is model minus report. Each period',
'uses its own report mean for R-squared. Values below zero indicate greater squared discrepancy than that benchmark.'])
order=[('fixed','Fixed model'),('mean','Mean match'),('ls','Least squares'),('cap_mean','Mean with cap'),('cap_ls','Least squares with cap'),('early_mean','Early report mean'),('zero','Zero every year')]
a=[['Calculation','Factor','Early mean','Early RMSE','Later mean','Later bias','Later RMSE','Later R-squared']]
for k,l in order:
 e=S[k,'early'];h=S[k,'late']
 a.append([l,F(h['gain']) if h['gain'] else '-']+[F(e[x]) for x in ['model','rmse']]+[F(h[x]) for x in ['model','bias','rmse','r2']])
table(126,a,[45,226,312,411,503,592,687,795],22)
title(327,'Interpretation and constraints')
note(349,['The earlier reported mean is 408.92 and the later one is 12.72. Matching the ratio of sums exactly in the early period does not recover the later mean.',
'For annual model values x and reports y, the two factors are sum(y) / sum(x) and max(0, sum(xy) / sum(x²)). No later value enters either estimate.',
'The unbounded calculations test the scaling rule only. In the capped rows we apply min(1, factor × rate) to each flooded floor before accounting',
'for wind overlap. We do not refit after capping. Profile C has zero modelled surge throughout and supplies no information to estimate a slope.',
'We cannot distinguish repair costs from scope, protection and reporting differences. Earlier model development had access to both periods.'])
title(433,'Influence of individual years and coding decisions')
note(455,['Omitting 2005 changes the early factors from 25.43 to 11.85 and from 23.51 to 3.15. Omitting 2018 cuts the later fixed-model RMSE to 90.06,',
'but R-squared remains -29.86. Each of the 18 single-year omissions still gives a larger later RMSE for both unbounded fits than for the fixed model.',
'The same ordering holds after removing five inferred zeros, using only positive reports, assigning zero to 1995 alone or deliberately coding all',
'11 missing amounts as zeros. Our main calculation keeps missing amounts blank. Table U10 gives individual deviations and the profile comparison.',
'The public transfer_influence.csv records all omissions and coding alternatives. No reweighted damage curve enters the principal risk estimates.'])
p.showPage()
begin('Upgrade Table U23. Effects of the storm window and the loss multiplier',119)
note(82,['Total EAL is in million 2019 CNY per year. Reductions use total A as denominator. The perturbed reference uses 10 perturbations and seed 54.',
'Within each family, the hourly parent and the perturbations share one occurrence weight. The denominator includes every calendar year in each',
'window, whether or not the bulletin supplies an amount. Table U10 instead scores only years with a reported amount.'])
a=[['Sample','Window','A','B','C','Wind in A (%)','A to B (%)','A to C (%)']]
for y in [1945,1995,2015]:
 for k,l in [('native','Native'),('hourly','Hourly'),('n10_s54','Perturbed')]:
  r=W[k,y,'raw']
  a.append([l,str(y)+'-'+r['end']]+[F(r[c]) for c in ['A','B','C','wind_pct']]+[f"{float(r['AB_pct']):.3f}",F(r['AC_pct'])])
table(125,a,[45,229,318,419,513,610,702,795],19)
title(341,'Same reference storms, different damage fractions')
a=[['1945-2023 reference','A','B','C','Wind in A (%)','A to B (%)','A to C (%)']]
for k,l in [('raw','Fixed model'),('mean','Mean match, capped'),('ls','Least squares, capped')]:
 r=W['n10_s54',1945,k]
 a.append([l]+[F(r[c]) for c in ['A','B','C','wind_pct']]+[f"{float(r['AB_pct']):.3f}",F(r['AC_pct'])])
table(355,a,[45,264,371,474,593,697,795],22)
note(465,['Only the second table transfers the two fitted factors to the reference perturbations. It holds all storm weights, wind, assets and protection fixed.',
'The C result is unchanged because the specified barriers eliminate modelled surge in this sample. Both fitted rules worsen later agreement.',
'The original CNY 24.2 billion and 21.5% used different valuations, hazard calculations and defence assumptions. The similarity of any percentage',
'to the earlier figure cannot validate the old estimate. No independent repair total was available for fitting or scoring either peril.',
'Figure S24 shows the full ensemble comparison. The short periods sample different storms and do not measure changes in the actual defences.'])
p.showPage()

import math
begin('Supplementary Figure S24. Loss calibration and the choice of historical storms',120)
title(89,'a    Later discrepancy after fitting to earlier reports')
title(284,'b    Combined reduction under the same defence assumptions')
def dot(x,y,col,fill=True,r=3.6):
 p.setStrokeColor(HexColor(col));p.setFillColor(HexColor(col if fill else '#FFFFFF'));p.setLineWidth(1.25)
 p.circle(x,595-y,r,fill=1,stroke=1)
x=lambda t:217+501*math.log10(t/20)/math.log10(500)
for j in (25,100,300,1000,3000,10000):
 line(x(j),105,x(j),216)
 text(x(j),231,f'{j:,}',9,slate,False,'c')
for i,(k,l) in enumerate([order[j] for j in (6,5,0,1,3,2,4)]):
 y=111+i*16
 h=float(S[k,'late']['rmse'])
 c=teal if k=='fixed' else (slate if i<2 else rust)
 text(52,y+3,l,9.5,c,k=='fixed')
 line(217,y,x(h),y,c,1.3)
 dot(x(h),y,c,not k.startswith('cap_'),3.2)
 text(789,y+3,F(h),9.5,c,True,'r')
text(468,250,'RMSE in 2015-2023 (million 2019 CNY per year, logarithmic scale)',10,ink,False,'c')
for lab,c,X in [('1995-2014',teal,569),('2015-2023',rust,688)]:
 dot(X,280,c,c==rust);text(X+10,284,lab,10,c,True)
for j in range(3):
 x0=38+j*261
 text(x0+119,309,str([10,30,50][j])+' perturbations per parent',10.3,ink,True,'c')
 xx=lambda t:x0+57+175*t/70
 for v in [0,20,40,60]:
  line(xx(v),321,xx(v),421)
  text(xx(v),436,str(v),9,slate,False,'c')
 for b,seed in enumerate((54,1501,2843,4181,7907)):
  y=331+b*20
  q='n'+str([10,30,50][j])+'_s'+str(seed)
  v=[xx(float(W[q,s,'raw']['AC_pct'])) for s in (1995,2015)]
  line(*[v[0],y,v[1],y],'#91A7B0',1.6);dot(v[0],y,teal,False);dot(v[1],y,rust)
  text(x0+41,y+3,str(seed),9.5,slate,False,'r')
text(421,456,'A to C reduction in total EAL (%)',10,ink,True,'c')
note(484,['a   Factors estimated on nine early reporting years increase later RMSE even when damage is capped at 100% of flooded-floor cost (open circles).',
'The zero and early-mean rules are statistical benchmarks. None establishes accuracy against unobserved building repair costs.',
'b   Rows identify simulation seeds. Each line connects two historical samples at fixed seed and ensemble size. All 15 later samples have larger',
'percentage reductions, but the ranges overlap. Periods differ in length and storm composition. The points are sensitivity runs without probability weights.',
'Source data are transfer_scores.csv and transfer_windows.csv. Table U23 defines units, samples, damage constraints and profile denominators.'])
p.showPage();p.save()
