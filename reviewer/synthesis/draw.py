"""Draw the two U69 pages from verified summaries (ReportLab)."""
import csv
import sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth

root=Path(__file__).resolve().parents[1]
out=Path(sys.argv[1]) if len(sys.argv)>1 else root/'recomputed'
def read(n):
    with (out/(n+'.csv')).open(encoding='utf8') as f:return list(csv.DictReader(f))
a={r['metric']:float(r['value']) for r in read('assumption_effects')}
p=Canvas(str(out/'U69.pdf'),pagesize=(842,595),invariant=1)
p.setTitle('U69. Conditional conclusions')
ink='#183E55';teal='#00746F';white='#FFFFFF'
def rect(x,y,w,h,c):
    p.setFillColor(HexColor(c));p.rect(x,595-y-h,w,h,fill=1,stroke=0)
def text(x,y,s,n=11,bold=False,c=ink,right=False):
    f='Helvetica-Bold' if bold else 'Helvetica'
    w=stringWidth(s,f,n)
    assert (x-w>=45 if right else x+w<=797),(x,w,s)
    p.setFillColor(HexColor(c));p.setFont(f,n)
    (p.drawRightString if right else p.drawString)(x,595-y,s)
def para(x,y,txt,w=742,n=10.8,bold=False,dy=15):
    f='Helvetica-Bold' if bold else 'Helvetica'
    line=''
    for word in txt.split():
        candidate=(line+' '+word).strip()
        if stringWidth(candidate,f,n)>w:
            assert line
            text(x,y,line,n,bold);y+=dy;line=word
        else:line=candidate
    text(x,y,line,n,bold)
    return y+dy
def title(page,sub):
    text(46,30,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,True,teal);rect(46,42,750,1,'#9CC1BF')
    text(46,70,'Upgrade Table U69. Conditional conclusions',18,True)
    text(46,93,sub,12,True,teal)
    rect(46,553,750,1,'#9CC1BF')
    text(46,574,'R05 model upgrade',9,True,teal);text(795,574,str(page),9,right=True)
def metric(val,dp=2):return f'{a[val]:,.{dp}f}'
title(191,'a   Storm catalogue choice and the 50% boundary')
para(46,117,'We pair native and perturbed estimates in the same year window, with identical building assets and damage assumptions. Each stratum crosses three wind onsets, seven wind functions, six flood rate and value combinations, and four first-floor heights. All cases omit astronomical tide and use open routes, seed 54 and ten variants per storm.')
head=['Start year','Routing','Pairs','Rise','Fall','Native <50%','Cross up','% of all','% of native <50%']
width=[75,82,56,57,57,95,70,70,188]
def row(y,vals,heading=False,shade=False):
    pos=46
    rect(pos,y,750,23,ink if heading else '#EAF2F6' if shade else '#F8FAFB')
    for i,(val,w) in enumerate(zip(vals,width,strict=True)):
        n=10.4; assert stringWidth(str(val),'Helvetica-Bold' if heading else 'Helvetica',n)<w-12
        if i<2:text(pos+7,y+15,str(val),n,heading,white if heading else ink)
        else:text(pos+w-7,y+15,str(val),n,heading,white if heading else ink,True)
        pos+=w
row(169,head,True)
data=read('robustness_strata')
for i,r in enumerate(data):
    row(192+i*23,[r['start'],r['routing'].title(),*[r[k] for k in ('pairs','rises','falls','native_below_half','up')],
        f"{float(r['up_per_100_pairs']):.2f}",f"{float(r['up_per_100_below']):.2f}"],shade=i%2==0)
row(330,['All','Both',metric('pairs',0),metric('rises',0),metric('falls',0),metric('eligible',0),metric('up',0),
          f"{100*a['up']/a['pairs']:.2f}",f"{100*a['up']/a['eligible']:.2f}"],shade=True)
para(46,378,'Cross up means that the wind share moves from below 50% to above 50%. No tested pair crosses down. Rises and falls compare wind shares. All 135 falls occur at offsets of 0.30 or 0.50 m. The largest fall is 0.277 percentage points. These ranges and counts describe the tested configurations. The windows and configurations share storms and do not estimate probabilities.')
text(46,443,'A separate test omits individual paths',11.6,True,teal)
para(46,463,f"In the 1980–2023 reference, the ten highest wind-loss paths account for {metric('wind_removed')}% of perturbed wind EAL. Omitting them without redistributing their weights lowers the perturbed wind share from {metric('expanded')}% to {metric('deleted')}%, below the {metric('native')}% on native tracks. Omission tests the influence of extreme paths. The factorial analysis above retains those paths.")
z=[(sum(int(r['up']) for r in data if r['start']==str(y)),sum(int(r['native_below_half']) for r in data if r['start']==str(y))) for y in (1945,1980,1995)]
para(46,523,"Pooling routes gives "+", ".join(f"{i}/{n}" for i,n in z)+" upward crossings among water-majority cases in successive windows. More cases start below 50% in the shorter windows. A larger count need not imply a higher conditional crossing rate.")
p.showPage()

title(192,'b   Where the conclusions change and what the evidence supports')
def card(y,label,body):
    text(46,y,label,11.3,True,teal)
    end=para(46,y+17,body,n=10.6,dy=14.5)
    return end+18
y=115
y=card(y,'Water-loss accounting can change the leading peril',f"With 1980–2023 perturbations and nine matched offshore tide phases, wind accounts for {metric('gross_min')}–{metric('gross_max')}% of total loss when all water loss is counted, versus {metric('increment_min')}–{metric('increment_max')}% when only the increment over background is counted. Neither rule has been validated against Shanghai building repairs by peril (U38).")
y=card(y,'Unit costs move totals more than wind shares in the matched cost test',f"In the same 1980–2023 open catalogue, at fixed damage fractions, low and high rebuilding costs give {metric('low_eal')}–{metric('high_eal')} million 2019 CNY per year, versus {metric('primary_eal')} million in the reference. Wind shares stay at {metric('low_share')}–{metric('high_share')}%. Area reweighting can still shift priorities (U50–U51).")
y=card(y,'Avoided loss is conditional on the defence design',f"For 1945–2023 perturbations without tide, the 81 river settings at +1 m give {metric('defence_1_total_min')}–{metric('defence_1_total_max')}% total reduction and {metric('defence_1_surge_min')}–{metric('defence_1_surge_max',0)}% water reduction. Each uses its own open loss denominator. These tests do not identify as-built crest heights, hydraulic connectivity or gate operation during historical events (U18, U40–U42).")
y=card(y,'Historical CRI tracks an index design as well as weather',f"Exposure and surface cover account for {metric('urban')}% of the 1993–2023 rise in the index decomposition. The rolling CRI RMSE is {metric('rmse_0')} versus {metric('rmse_seasonal_H')} for seasonal persistence under the same mapping convention. The decomposition is descriptive (U25, U63).")
y=card(y,'The same-year CCHI gap depends on how the scenarios are constructed',f"Comparing December 2050 median CCHI under SSP5-8.5 with the same-year reference (500 pairs, seed 42), the price-only gap is {metric('pure')}%. Fixing hazard drift gives {metric('unit_retained')}% with original assignments or {metric('unit_rematched')}% after rematching. Fixed and dynamic tails give {metric('fixed')}% and {metric('dynamic')}% under the price-only assignments within each scenario. The historical Spearman correlation is {metric('rho_estimate',3)} with a 95% 12-month block interval of {metric('rho_low',3)} to {metric('rho_high',3)}. This interval does not quantify future dependence (U64–U68).".replace('of -','of −'))
assert y<=548,y
p.showPage()
p.save()

