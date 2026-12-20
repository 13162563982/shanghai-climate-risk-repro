"""Optional vector reproduction of Supplementary Table U21 and Figure S22, ReportLab."""
import csv,json,statistics as st,sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
D=Path(__file__).resolve().parent
src=Path(sys.argv[1]) if len(sys.argv)>1 else D.parent/'recomputed'
def rows(n):return list(csv.DictReader((src/n).open(encoding='utf8')))
data=rows('pair_controls.csv')
stats=json.loads((src/'pairing_U21.json').read_text('utf8'))
p=Canvas(str(src/'U21_S22.pdf'),pagesize=(842,595),invariant=True)
p.setTitle('Climate and housing path pairing | U21 and S22')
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
begin('Upgrade Table U21. Climate and housing associations under trajectory pairing',112)
text(37,83,'a    Spearman correlations across the same 500 pairs at different time scales',12,teal,True)
text(37,101,'Seed 42, price-only housing stress. Each month contributes one cross-sectional correlation over 500 pairs. The last five columns',10)
text(37,115,'summarise 324 monthly correlations from January 2024 to December 2050. The historical monthly level target is 0.46125 (Table U8).',10)
rs=[['Scenario','Path means','Dec 2050','Mean','Median','Minimum','Maximum','Months < 0']]
for name,v in zip(['Reference','SSP2-4.5','SSP5-8.5'],stats.values()):
 rs.append([name]+[f'{v[k]:.5f}' for k in ('mean_path','dec2050','monthly_mean','monthly_median','minimum','maximum')]+[str(v['negative'])])
table(126,rs,[46,236,330,415,506,599,692,795],19)
text(37,224,'b    December 2050 median contrasts and joint exceedances across five simulation seeds',12,teal,True)
text(37,242,'Contrast = 100 × (SSP5-8.5 median CCHI / reference median CCHI - 1), with the same rule, size and seed in each comparison.',10)
text(37,256,'SD is the sample standard deviation of five contrasts in percentage points. The last column gives the range of counts under SSP5-8.5.',10)
rs=[['Pairing rule','Target','Paths','Mean (%)','Range (%)','SD (pp)','Joint count']]
for n in (500,1000):
 for m,name in [('historical_path_means','Historical estimate'),('random_independent','Random permutation'),('zero_path_rank','Zero rank target'),('low_block_limit','Lower block limit'),('high_block_limit','Upper block limit')]:
  r=[v for v in data if v['scenario']=='ssp585' and int(v['n'])==n and v['method']==m]
  z=[float(v['contrast']) for v in r];k=[int(v['joint']) for v in r]
  rs.append([name,'None' if not r[0]['target'] else '%.5f'%float(r[0]['target']),f'{n:,}',f'{st.mean(z):.2f}',f'{min(z):.2f} to {max(z):.2f}',f'{st.stdev(z):.2f}',f'{min(k)} to {max(k)}'])
table(267,rs,[46,270,352,454,585,681,795],18)
for i,s in enumerate([
'Seeds 42, 1501, 2843, 4181 and 7907 use common simulations across rules. Each 500-path sample is the first half of the 1,000-path',
'ensemble before pairing. The two sizes overlap. Each target applies to time means. Random permutation has no target. Block limits',
'come from the historical 12-month moving-block interval. Ranges across runs describe numerical sensitivity, not confidence intervals.',
'A joint exceedance requires both indices to exceed their respective scenario-specific 90th percentiles in December 2050. The counts',
'are too small to infer tail dependence. None of these diagnostics measures the future response of observed prices to a climate shock.']):
 text(37,484+i*14,s,10,slate)
p.showPage()
begin('Figure S22. Pairing trajectory means leaves monthly correlations unconstrained',113)
rs=[r for r in rows('pair_ranks.csv') if r['scenario']=='ssp585']
def panel(x,y,s,t):
 text(x,y,s,15,ink,True);text(x+21,y,t,12,ink,True)
def ylabel(x,y,s):
 p.saveState();p.translate(x,595-y);p.rotate(90);text(0,595,s,9.5,slate,False,'c');p.restoreState()
for k,x,col,lab in [('mean',101,teal,'324-month means'),('end',503,rust,'December 2050')]:
 panel(x-63,86,'a' if k=='mean' else 'b',lab)
 v=stats['ssp585']['mean_path' if k=='mean' else 'dec2050']
 text(x+290,86,f'Spearman = {v:.5f}',10,col,True,'r')
 for t in (0,100,200,300,400,500):
  u=x+290*t/500;y=271-168*t/500
  line(u,103,u,271);line(x,y,x+290,y)
  text(u,284,str(t),9,slate,False,'c');text(x-7,y+3,str(t),9,slate,False,'r')
 text(x+145,299,'Climate index rank',10,slate,False,'c');ylabel(x-35,187,'Housing index rank')
 p.saveState();p.setFillColor(HexColor(col));p.setFillAlpha(.73)
 for r in rs:p.circle(x+290*float(r[k+'_cri'])/500,595-271+168*float(r[k+'_hsi'])/500,1.72,stroke=0,fill=1)
 p.restoreState()
panel(38,325,'c','Monthly correlations across paired paths')
text(793,325,'SSP5-8.5   /   500 pairs',10,slate,True,'r')
xs=lambda i:101+692*i/323
ys=lambda r:457-182*(r+.15)
for t in [-.1,0,.1,.2,.3,.4,.5]:
 line(101,ys(t),793,ys(t),slate if t==0 else grey)
 text(93,ys(t)+3,f'{t:.1f}',9,slate,False,'r')
ylabel(64,390,'Spearman correlation')
for year in [2024,2028,2032,2036,2040,2044,2048,2050]:
 x=xs((year-2024)*12);text(x,474,str(year),9,slate,False,'c');line(x,457,x,461,slate)
p.setDash(4,3);line(101,ys(stats['ssp585']['mean_path']),793,ys(stats['ssp585']['mean_path']),teal,1.1);p.setDash()
text(110,ys(.4614)+13,'Correlation of path means   0.46140',9,teal,True)
v=[float(r['rho']) for r in rows('pair_monthly.csv') if r['scenario']=='ssp585']
p.setLineJoin(1)
for i in range(323):line(xs(i),ys(v[i]),xs(i+1),ys(v[i+1]),rust,1.1)
p.setFillColor(HexColor(rust));p.circle(793,595-ys(v[-1]),2.6,fill=1,stroke=0)
for i,s in enumerate(['Each dot shows one simulated pair (seed 42). Ranks run from 1 to 500. The same paths are ranked by their time means in a and by',
'their final values in b. Panel c reranks the pairs separately in each month. The dashed line marks the correlation in a. The historical',
'coefficient used as a target comes from a single 145-month series. These simulation diagnostics cannot establish a change in the',
'underlying historical relationship. Table U21 compares all scenarios and checks sensitivity to pairing, sample size and seed.']):
 text(38,498+14*i,s,10,slate)
p.showPage();p.save()
