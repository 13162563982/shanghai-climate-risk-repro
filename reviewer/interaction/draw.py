"""Render the two vector pages of Table U29 from the public summaries."""
from pathlib import Path
import csv,sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
J=Path(__file__).resolve().parent
D=Path(sys.argv[1]) if len(sys.argv)>1 else (J.parent if J.name=='interaction' else J)/'recomputed'
D.mkdir(exist_ok=True,parents=True)
w,h=842,595
ink='#142F43'; teal='#00746F'; muted='#486070'; pale='#E9F2F5'
p=Canvas(str(D/'U29.pdf'),pagesize=(w,h),invariant=1)
p.setTitle('Table U29. Wind–surge damage interaction')
def text(x,y,s,size=10,font='Helvetica',c=ink,right=False):
    assert (x-stringWidth(s,font,size)>=51 if right else x+stringWidth(s,font,size)<=790),(x,s,size)
    p.setFillColor(HexColor(c));p.setFont(font,size)
    (p.drawRightString if right else p.drawString)(x,h-y,s)
def line(y):
    p.setStrokeColor(HexColor('#BACCD5'));p.setLineWidth(.6);p.line(52,h-y,790,h-y)
def top(page,subtitle):
    text(52,32,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9.4,'Helvetica-Bold',teal)
    line(42)
    text(52,70,'Upgrade Table U29. Wind–surge damage interaction',20,'Helvetica-Bold')
    text(52,92,subtitle,12,'Helvetica-Bold',teal)
    line(555);text(52,572,'R06 revised analysis',9,c=muted);text(790,572,str(page),9,c=muted,right=True)
def note(y,*ss):
    for i,s in enumerate(ss):text(52,y+15*i,s,9.5,c=muted)
def table(y,header,rows,widths):
    assert sum(widths)<=738
    x=52
    for i,(n,a) in enumerate(zip(header,widths)):
        p.setFillColor(HexColor(ink));p.rect(x,h-y-17,a,20,fill=1,stroke=0)
        text(x+7 if i==0 else x+a-7,y+10,n,9.25,'Helvetica-Bold','#FFFFFF',right=i!=0);x+=a
    for i,r in enumerate(rows):
        x=52; yy=y+30+i*18
        if i%2==0:
            p.setFillColor(HexColor(pale));p.rect(x,h-yy-5,sum(widths),18,fill=1,stroke=0)
        for k,(n,a) in enumerate(zip(r,widths)):
            text(x+7 if k==0 else x+a-7,yy,n,9.5,right=k!=0)
            x+=a
    line(y+35+(len(rows)-1)*18)
def rd(n):
    return list(csv.DictReader((D/f'interaction_{n}.csv').open(encoding='utf8')))
v={r['config']:r for r in rd('v18')}
c={(float(x['stage_offset_m']),x['catalogue'],int(x['start_year']),x['config']):x for x in rd('r05')}
g={(float(x['stage_offset_m']),x['catalogue'],int(x['start_year']),x['profile']):x for x in rd('support')}
m=lambda v:f'{float(v)/1e6:,.3f}'
pct=lambda v:f'{100*float(v):.4f}'
ks=['all_zero','all_0.25','all_0.5','all_0.75','all_1','legacy_vector']
labels=['All 0','All 0.25','All 0.50','All 0.75','All 1','Submitted vector']
top(139,'A | Submitted model and the original defence estimate')
note(113,'Annual loss in million CNY at the submitted valuation. The defended profile changes the coastal and Huangpu settings.',
     'Only the coefficients change. The original wind, weights, runoff, damage curves and district multipliers are retained.')
h1=['Coefficient case','Open total','Open surge','Defended total','Residual surge','Total cut (%)','Surge cut (%)']
table(153,h1,[(lab,*(m(v[k][j]) for j in ('open_total','open_surge','defended_total','defended_surge')),
                 pct(v[k]['total_cut']),pct(v[k]['surge_cut'])) for k,lab in zip(ks,labels)],[132,95,97,100,100,102,112])
text(52,305,'Changing one class from 0 to 1 while retaining the other submitted entries',11,'Helvetica-Bold',teal)
one=[]
for n,k in zip(['Low-rise','Mid-rise','High-rise','Commercial'],['low_rise','mid_rise','high_rise','non_residential']):
    a,b=v[k+'_0'],v[k+'_1']
    one.append((n,f"{float(b['open_total'])-float(a['open_total']):,.0f}",
                f"{float(b['defended_total'])-float(a['defended_total']):,.0f}",
                f"{100*(float(b['total_cut'])-float(a['total_cut'])):+.6f}",
                f"{100*(float(b['surge_cut'])-float(a['surge_cut'])):+.6f}"))
table(322,['Class varied','Open change (CNY/yr)','Defended change (CNY/yr)','Total cut change (pp)','Surge cut change (pp)'],
    one,[127,153,156,151,151])
note(441,'The submitted coefficient vector was (0.60, 0.40, 0.25, 0.50). The archived 21.5% is 21.4759% before rounding.',
     'The replay matches district wind, base surge, attributed surge and total EAL to within CNY 0.000006 per year.',
     'Total and surge cuts divide the avoided amount by open EAL of the same loss measure. pp denotes percentage points.',
     'The full 26 settings are in interaction_v18.csv. This historical replay does not measure actual defence performance.')
p.showPage()
top(140,'B | Revised model with and without an extra metre of water level')
note(112,'Annual loss in million 2019 CNY. Seed 54, ten perturbations per parent, 1945–2023. Runoff is off in every row.',
     'The +1 m stress holds wind fixed, has no assigned probability and uses the revised river response and terrain routes.')
rows=[]
for z in (0,1):
    for k,lab in [('all_zero','0'),('legacy_vector','V18 vector'),('all_1','1')]:
        x=c[z,'n10_s54',1945,k]
        rows.append((f'{z:+} m / {lab}',m(x['A_total']),m(x['C_total']),m(x['C_surge']),
                     pct(x['B_total_cut']),pct(x['C_total_cut']),pct(x['C_surge_cut'])))
table(152,['Stage / coeff.','A total','C total','C residual surge','A–B total cut (%)','A–C total cut (%)','A–C surge cut (%)'],rows,
      [112,96,96,105,108,110,111])
text(52,306,'All coefficients 0 to 1 under +1 m, across catalogues and windows',11,'Helvetica-Bold',teal)
rr=[]
for cat,lab in zip(['native','hourly','n10_s54'],['Native','Hourly','Perturbed']):
    for yr in [1945,1980,1995]:
        x=c[1,cat,yr,'all_1']
        rr.append((lab,f'{yr}–2023',m(x['A_increment']),m(x['C_increment']),m(x['C_surge']),
                   str(g[1,cat,yr,'C']['positive_parent_count'])))
table(320,['Catalogue','Window','A total change','C total change','C residual surge at 1','C contributing families'],rr,
    [117,115,122,122,132,130])
note(513,'No absolute or exposure-normalised district ranks change in 1,404 catalogue, window, profile and coefficient comparisons.',
     'One storm family supplies the entire increase in residual surge in C. Reference and +1 m remain model sensitivities.')
p.save()

