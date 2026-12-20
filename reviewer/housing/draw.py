"""Optional vector reproduction of Supplementary Table U26, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
p=Canvas(str(src/'U26.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Housing stress diagnostics | U26')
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
def records(n):return rows('housing_'+n+'.csv')
def orig(n):return list(csv.DictReader((D/(n+'.csv')).open(encoding='utf8')))
def fmt(x,d=2):return f'{float(x):,.{d}f}' if x!='' else 'NA'
def vals(r,keys,d=2):return [fmt(r[k],d) for k in keys.split()]
h={r['case']:r for r in records('history')}
labels=['Original, three terms','Remove tail only','Current, prices only','2019 scale, continuous','Restart, common scale','Restart, 2019 scale','Replace April','Replace May','Replace both','Linked, common scale','Linked, own scale']
begin('Upgrade Table U26. What determined the February 2023 result?',128)
note(81,['February columns are index points after smoothing. Gap, volatility and tail sum to the total before rounding. Peaks cover December 2011 to June 2025.',
'We scanned all available months. NA marks a gap. Levels with different normalisers or trends are not measures of the same amount of stress.'])
table(113,[['Specification','Peak date','Maximum','Feb gap','Feb vol.','Feb tail','Feb total','Dec 2024','Jun 2025']]+[[l,r['peak'][:7],*vals(r,'maximum gap vol tail feb23 dec24 jun25')] for l,r in zip(labels,h.values())],[44,252,334,409,477,549,626,712,795],20)
title(375,'Removing the physical term and excluding observations answer different questions')
note(395,['The original tail supplied 49.80% of 254.18. Removing it keeps the earlier two-sided trend and rescales the two price components to December 2011.',
'The current one-sided filter uses only prices observed to date. The two component means use months with both features available through 2023 or 2019.',
'After deletion, returns and trends start anew in January 2024. Six returns and six valid volatility estimates are needed. Only seven post-gap months remain.',
'In the continuous test we retain observed prices, including 2020–23, but learn both normalisers through 2019. Deletion also resets the trend.'])
title(464,'Price-source sensitivity during the 2022 Shanghai lockdown')
note(484,['Replace each specified log return, propagate levels and refit the trend while fixing the original listing scale. Switching both reduces volatility by 46.15%.',
'The 12 smoothed volatility estimates use 23 distinct returns from April 2021 through February 2023. The recursive price trend has a longer memory.',
'Linked uses all 173 published relatives, first with the listing scale and base, then with its own. Sources are U12 H1, H3 and H4. See Fig. S26 for releases.',
'Index sensitivity cannot distinguish transaction constraints, changes in listing composition, pandemic effects and other market movements.'])
p.showPage()
begin('Upgrade Table U26. Threshold estimates and likelihood fits',129)
title(86,'Original Table B1 method  |  173 returns through June 2025')
bs=records('bootstrap')
table(100,[['Parameter','Estimate','SE, 6 mo','SE, 12 mo','SE, 24 mo','12 mo, 2.5%','97.5%','Valid, 12 mo']]+[[l,fmt(r['estimate'],5),*[fmt(bs[i+j]['SE'],5) for j in (0,5,10)],*vals(r,'lo hi',5),r['eligible']] for i,(l,r) in enumerate(zip(['Reversion','Diffusion SD','Jump rate','Jump mean','Jump SD'],bs[5:10]))],[44,251,333,421,508,610,692,797],20)
note(240,['Use log returns centred on their mean. Strict exceedances of 1.5, 2 and 2.5 population SDs flagged 14, 8 and 5 months. Five of eight fell in 2020–23.',
'The original 2-SD rule estimated jump rate by frequency, jump moments from flagged returns and diffusion SD from unflagged returns. Reversion is the',
'negative regression slope of the change in proportional price gap on its lag, floored at 0.01. The two-sided HP filter uses the full sample (lambda 129,600).',
'For each block length, resample overlapping return blocks with replacement to 173 returns, reconstruct levels and refit 2,000 times. Jump sizes require',
'at least two flags. Bounds are empirical percentiles. Original estimates use the later evaluation period and play no role in choosing the current model.'])
title(329,'Revised jump alternative  |  monthly conditional maximum likelihood')
fit=records('fit')
table(341,[['Parameter','155 returns','SE','Valid fits','107 returns','SE','Valid fits']]+[[l,*[v for x in (fit[i],fit[i+6]) for v in vals(x,'estimate se_boot',5)+[x['identified_bootstrap_n']]]] for i,l in enumerate(['Drift','Reversion','Diffusion SD','Jump rate','Jump mean','Jump SD'])],[44,276,379,475,596,697,796],19)
note(495,['Training ends in December 2023 or December 2019. Table U14 reports diffusion fits and the resampling audit. SEs use 12-month blocks of paired lagged',
'regressors and returns. Rate estimates include converged zeros. Jump moments use positive rates only. Units are per month for reversion and rate,',
'log units for jumps and monthly log-return units for drift and diffusion SD. At the reversion boundary zero, normal approximations can mislead.'])
p.showPage()
begin('Upgrade Table U26. Influence of extreme months and choice of model',130)
note(82,['The likelihood ratio (LR) is twice the gain in log likelihood over diffusion. The fitted diffusion reversion coefficient is zero throughout. We refit both',
'models after deleting individual likelihood terms and holding lagged covariates fixed. Rows selected by the observed extremes are descriptive.'])
infl=records('influence')
table(112,[['Training end / omit','Returns','Diffusion SD','LR','Jump rate','Jump mean','Jump SD','SD floor']]+[[r['sample']+'  /  '+r['omit'],r['n'],fmt(r['sigma'],5),fmt(r['LR'],3),*vals(r,'rate mean_jump jump_sd',5),'yes' if r['floor']=='True' else 'no'] for r in infl],[44,249,358,421,518,619,717,796],19)
note(340,['The six omissions use the 155-return, two-SD flags. The 2019 check removes the only such flag before 2020. Re-estimating the threshold on 107 returns',
'flags two months instead. Counts at 1.5, 2 and 2.5 SD are 12, 6, 4 for 155 returns and 8, 2, 1 for 107. The conditional likelihood integrates 0–11 jumps.',
'The five-start fits reproduce the original LR values. Jump intensity is bounded above at 0.50 per month and jump SD below at 0.05 times the null SD.',
'Under diffusion, 999 simulations gave p = 0.001 in both undeleted samples. Counting all 13 and 15 unresolved null fits as exceedances gives 0.014 and',
'0.016. No p values are assigned to selected omissions. The pre-2020 fit is sensitive to one month and the jump-size bound.'])
title(429,'Predictive checks on monthly log price')
table(442,[['Model','Development score','Holdout score','Fixed RMSE','80% covered']]+[['Diffusion','2.1567','1.9631','0.1421','4 / 18'],['Jump alternative','2.1035','1.9992','0.1426','2 / 18'],['Last observed price','NA','NA','0.0661','17 / 18']],[44,348,520,670,795],18)
note(531,['Higher mean one-step log scores are better (84 development and 18 evaluation months). RMSE and coverage use one fixed December 2023 origin.',
'The holdout was excluded from revised fitting and selection but visible in the earlier analysis. This is a retrospective check. See U14, pp. 53–57.'])
p.showPage()
begin('Upgrade Table U26. December 2050 sensitivity to the estimation period',131)
sc=records('scenarios');fixed=records('fixed')
title(86,'1,000 simulations per seed  |  December 2023 origin and common scale')
table(98,[['Seed','Full median','Pre-2020 fit','Change (%)','Joint full (%)','Joint pre-2020 (%)']]+[[a['seed'],fmt(a['median']),fmt(b['median']),fmt(b['pct_change']),fmt(a['joint_pct']),fmt(b['joint_pct'])] for a,b in zip(sc[::7],sc[2::7])],[44,240,375,510,641,795],19)
note(230,['Use identical innovations per seed. HSI changes compare medians. Joint columns show SSP5-8.5 relative to its same-year reference after rematching.',
'At seed 42, HSI 10th–90th percentiles are 242.08–460.28 (full) and 205.20–393.66 (pre-2020 fit). These spreads condition on fitted parameters.'])
title(278,'500 pairs, seed 42  |  fixed assignments from the reference calculation')
names=['Full fit','Full fit, 2019 scale','Pre-2020 fit','Pre-2020 fit and scale','Half drift','Zero drift']
table(292,[['Price specification','HSI','Reference joint','SSP2-4.5 joint','SSP5-8.5 joint','High vs ref. (%)']]+[[l,*vals(r,'HSI baseline ssp245 ssp585 contrast')] for l,r in zip(names,fixed)],[44,263,402,534,665,795],19)
note(444,['Hold all climate paths and assignments fixed. Replacing housing values can change the achieved rank correlation. Drift is 0.007234 per month before',
'halving or setting to zero. Dispersion and the price gap still contribute when drift is zero. These sensitivity runs use 324 months of simulated prices.',
'In the 1,000-path run with seed 42, using both the 2019 fit and 2019 scale gives 280.53. Starting in December 2019 and using no later prices gives',
'276.79 over 372 months. This last test also changes the horizon and starting state. Neither comparison estimates the causal contribution of COVID-19.',
'The common scale uses training means through December 2023. The 2019 scale re-estimates both means and the December 2011 base. See Fig. S26.'])

p.showPage()
begin('Figure S26. Housing stress depends on index design and price history',132)
from reportlab.lib.colors import HexColor
def rect(x,y,w,h,c):
 p.setFillColor(HexColor(c));p.rect(x,595-y-h,w,h,fill=1,stroke=0)
def dot(x,y,c,r=3):
 p.setFillColor(HexColor(c));p.circle(x,595-y,r,fill=1,stroke=0)
def panel(x,y,a,s):
 text(x,y,a,15,ink,True);text(x+21,y,s,12,ink,True)
panel(37,91,'a','Timing of the historical maximum')
panel(436,91,'b','February 2023 composition (%)')
panel(37,301,'c','Monthly changes during lockdown (%)')
panel(436,301,'d','Housing stress in December 2050')
for x,k,c in [(41,'Earlier',ink),(112,'Remove tail',rust),(215,'Revised',teal)]:
 line(x,110,x+14,110,c,2);text(x+18,113,k,9)
lv=orig('levels')
for v in [0,.5,1]:
 y=243-111*v;line(70,y,394,y);text(63,y+3,str(v),9,slate,False,'r')
text(70,126,'Share of own maximum',8.5,slate)
def tx(n):return 70+324*n/162
for year in range(2012,2026,3):text(tx(1+(year-2012)*12),258,str(year),9,slate,False,'c')
for k,c in [('original',ink),('drop_tail',rust),('current',teal)]:
 v=[float(x['index']) for x in lv if x['case']==k];top=max(v);ys=[243-111*i/top for i in v]
 for j in range(1,len(v)):line(tx(j-1),ys[j-1],tx(j),ys[j],c,1.3)
 dot(tx(v.index(top)),132,c,2.8)
for x,k,c in [(457,'Gap',ink),(533,'Volatility',teal),(632,'Physical tail',rust)]:
 rect(x,105,10,8,c);text(x+15,113,k,9)
for i,(k,l) in enumerate(zip(('original','drop_tail','current','both'),('Earlier','Remove tail','Revised','Replace both'))):
 x=535;y=130+32*i;text(525,y+13,l,9,ink,False,'r');r=h[k]
 for z,c in [('gap',ink),('vol',teal),('tail',rust)]:
  pct=100*float(r[z])/float(r['feb23']);w=pct*2.65
  if w:
   rect(x,y,w,19,c);text(x+w/2,y+13,fmt(pct,1),8.5,'#ffffff',True,'c');x+=w
for v in [-10,-5,0,5,10]:
 y=391-6*v;line(70,y,394,y,slate if not v else grey);text(62,y+3,str(v),9,slate,False,'r')
for i,r in enumerate(orig('comparison')):
 x=145+i*160;v=float(r['asking_pct']);z=391-6*v
 rect(x-19,min(391,z),38,abs(z-391),rust)
 text(x,z+12 if v<0 else z-5,fmt(v),9,ink,True,'c')
 dot(x+37,391,teal,4);text(x+45,385,'0.00',9,teal)
 text(x+13,479,['April 2022','May 2022'][i],9,ink,False,'c')
rect(79,311,10,8,rust);text(94,319,'Asking price',9);dot(198,315,teal);text(206,319,'Published relative',9)
for v in [200,300,400,500]:
 x=577+(v-200)*.72;line(x,325,x,451);text(x,467,str(v),9,slate,False,'c')
for i,r in enumerate(sc[:7]):
 yy=333+19*i;c=teal if i in (2,3,6) else ink
 text(568,yy+3,(names+['2019 origin and scale'])[i],9,ink,False,'r')
 a,b,m=[577+(float(r[k])-200)*.72 for k in ['lo','hi','median']]
 line(a,yy,b,yy,c,1.2);dot(m,yy,c,3.5)
text(581,316,'Median and 10th–90th percentiles',9,slate)
line(37,491,805,491)
note(508,['a  Lines are rescaled only for visual comparison. The maxima occur in February 2023, March 2017 and February 2017, respectively (Table U26).',
'b  Shares of index points before rounding. Replace both recalculates prices and trends with April and May changes from the published series.',
'c  National Bureau of Statistics of China, April and May 2022 releases, Table 2, Shanghai (note 4). No sales can be recorded as no change.',
'd  Conditional HSI, 1,000 paths, seed 42. The last row changes origin and horizon. Simulated ranges omit uncertainty in parameters and model choice.'])
for i,code in enumerate(('1901470','1901496')):
 p.linkURL('https://www.stats.gov.cn/sj/zxfb/202302/t20230203_'+code+'.html',(95+160*i,110,206+160*i,268),relative=0,thickness=0)
p.showPage();p.save()
