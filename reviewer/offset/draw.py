from pathlib import Path
import csv,sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
H=Path(__file__).resolve().parent
O=Path(sys.argv[1]) if len(sys.argv)>1 else H.parent/'recomputed'
p=Canvas(str(O/'U31.pdf'),pagesize=(842,595),invariant=1)
p.setTitle('Supplementary Table U31. Sea-level offsets under paired wind forcing')
ink='#142F43'; teal='#00746F'; muted='#486070'; pale='#E9F2F5'
def txt(x,y,s,size=9.5,font='Helvetica',color=ink,right=False):
    width=stringWidth(s,font,size)
    assert (x-width>=51 if right else x+width<=790),(s,width,x)
    p.setFont(font,size);p.setFillColor(HexColor(color))
    (p.drawRightString if right else p.drawString)(x,595-y,s)
def line(y):
    p.setStrokeColor(HexColor('#BACCD5'));p.setLineWidth(.6);p.line(52,595-y,790,595-y)
def bar(pg,sub):
    txt(52,32,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9.4,'Helvetica-Bold',teal)
    line(42);txt(52,70,'Upgrade Table U31. Sea-level offsets under paired wind forcing',17.5,'Helvetica-Bold')
    txt(52,92,sub,12,'Helvetica-Bold',teal)
    line(555);txt(52,572,'R06 revised analysis',9,color=muted);txt(790,572,str(pg),9,color=muted,right=True)
def notes(y,*rows):
    for i,s in enumerate(rows):txt(52,y+15*i,s,color=muted)
def tbl(y,head,rows,col):
    assert sum(col)==738
    p.setFillColor(HexColor(ink));p.rect(52,595-y-14,738,20,fill=1,stroke=0)
    def body(v,yy,bold=False):
        pos=52
        for i,(s,w) in enumerate(zip(v,col)):
            boldfont='Helvetica-Bold' if bold else 'Helvetica'
            assert stringWidth(str(s),boldfont,9.2)<=w-12,(s,w)
            txt(pos+6 if i==0 else pos+w-6,yy,str(s),9.2,boldfont,'#FFFFFF' if bold else ink,i!=0)
            pos+=w
    body(head,y+7,True)
    for i,r in enumerate(rows):
        yy=y+25+i*19
        if i%2==0:
            p.setFillColor(HexColor(pale));p.rect(52,595-yy-5,738,19,fill=1,stroke=0)
        body(r,yy)
    line(y+32+(len(rows)-1)*19)
def read(name):
 with (O/('offset_'+name+'.csv')).open(encoding='utf8') as f:return list(csv.DictReader(f))
old=read('submitted')
A={(x['catalogue'],x['start'],x['scenario'],x['treatment'],x['level']):x for x in read('current')}
def get(s,l,t='raw',cat='n10_s54',year='1945'):return A[cat,year,s,t,l]
def fmt(r,k,n=2):return f'{float(r[k]):,.{n}f}'
def cols(r):return [fmt(r,'offset',3),fmt(r,'total',1),fmt(r,'growth'),fmt(r,'surge',3),fmt(r,'share'),fmt(r,'multiple',3),fmt(r,'C_surge',3),fmt(r,'cut_total'),fmt(r,'cut_surge')]
header=['Case','m','Total','Rise %','Surge','Share %','Ratio','Residual','Cut %','S cut %']
widths=[141,49,76,61,83,60,55,80,62,71]
bar(143,'a    Replaying the submitted defence calculation and changing one input at a time')
notes(113,'Amounts are millions of CNY per year in the submitted valuation. Each row uses the same 1,177 members and stored frequencies. Rise and ratio',
 'compare open total and surge EAL with their respective reference amounts. Share uses open total. Residual is defended surge. Cut and S cut use',
 'open total and open surge under the same forcing. The submitted defence contrast changes both coast and river settings.')
rows=[['Reference' if i==0 else r['scenario']+' / '+r['setup'],*cols(r)] for i,r in enumerate(old)]
tbl(168,header,rows,widths)
notes(386,'Stored uses the archived meteorological stage plus monthly anomaly, with the offset added to that sum. The submitted profile routine left wind',
 'setup unchanged, although the wind damage calculation used scenario winds. Its separate surge hazard file did not supply the profile calculation.',
 'Scaled multiplies the setup term by the square of the actual wind-field ratio (1.03244276 or 1.04415751). All other inputs within each pair are fixed.',
 'These totals use the submitted district boundaries (U24). Replaying a model does not validate its monetary estimates.')
txt(52,465,'How to read the paired comparisons',11,'Helvetica-Bold',teal)
notes(486,'Compare two offsets within a setup rule to isolate the level effect. Compare the same offset between rules to isolate wind setup. The earlier',
 '0.30 and 0.50 m assumptions have no documented quantile or local subsidence calculation. Their reference period could not be established.',
 'Panel b repeats the comparison with the revised portfolio, catalogue, routes, damage curves and valuation. Differences between generations',
 'cannot be attributed solely to sea level. The public calculation starts from stored city totals for panel a and district aggregates for panels b-d.')
p.showPage()
bar(144,'b    Sea-level offsets at fixed scenario winds in the revised model')
notes(111,'All amounts from here on are millions of 2019 CNY per year. The 1945–2023 catalogue uses ten perturbations per parent and seed 54. Columns',
 'follow panel a, with A open and C defended. Wind factors are 1.0324 and 1.0442. The A reference is 3,289.048 total and 46.228 attributed to surge.')
names={'zero':'Wind only','lower':'Likely low','global50':'Global P50','upper':'Likely high','former':'Former','grid':'Grid','grid_noBG':'Grid excl. BG','lusi':'Lüsi','lusi_noBG':'Lüsi excl. BG'}
tbl(148,header,[[s+' / '+n,*cols(get(s,l))] for s in ['245','585'] for l,n in names.items()],widths)
notes(513,'245 and 585 denote SSP2-4.5 and SSP5-8.5. Global endpoints and medians follow AR6 WGI Table 9.9 relative to 1995–2014. Grid 1005901210',
 'and Lüsi 979 are regional medians with or without the background term (BG). Each replaces the global offset. No further subsidence is added.',
 'Sources: Fox-Kemper et al., Garner et al. and Kopp et al. (main text, Section 1.2.4). The likely range describes global sea level, not local losses.')
p.showPage()
bar(145,'c    Monthly anomalies and offshore tides in the 1945–2023 perturbations')
notes(112,'Each row compares the former offset with the global median at unchanged scenario winds. Amounts are millions of 2019 CNY per year. Drops',
 'divide by the higher-offset loss. The final columns give residual C surge and percentage cuts at the median relative to A under matched forcing.')
rows=[]
for r in read('pairs'):
 if r['catalogue']!='n10_s54' or r['start']!='1945':continue
 s,t=r['scenario'],r['treatment'];u=get(s,'former',t);v=get(s,'global50',t)
 rows.append([s+' / '+t,fmt(u,'surge',3),fmt(v,'surge',3),fmt(r,'surge_drop_pct'),fmt(r,'total_drop_pct'),fmt(v,'C_surge',3),fmt(v,'cut_total'),fmt(v,'cut_surge')])
tbl(147,['Case','Old surge','New surge','Surge drop %','Total drop %','C surge','Cut %','S cut %'],rows,[147,84,86,96,98,80,71,76])
notes(403,'Raw retains monthly anomalies on observed dates and uses zero elsewhere. Of 1,177 members, 418 have observations before window selection.',
 'Centred subtracts the 1995–2014 mean (0.02946 m, 240 months). Detrended also removes 3.141 mm/year around the same midpoint, estimated',
 'over 1993–2023 with month indicators. None omits anomalies. Fill replaces missing dates with the observed 1993–2023 calendar-month mean.',
 'Tide pairs site-resolved forcing and common seasonal phases (U30). Comparing tide with raw also changes the meteorological calculation.')
txt(52,476,'d    Additive decomposition of the change in open loss at global medians',11,'Helvetica-Bold',teal)
e=[x for x in read('effects') if x['catalogue']=='n10_s54' and x['start']=='1945' and x['profile']=='A' and x['level']=='global50' and x['component']=='total']
tbl(494,['SSP','Wind forcing alone','Level alone','Remainder','Joint change'],[[x['scenario']]+[fmt(x,k,3) for k in ['wind_forcing','level_only','remainder','joint']] for x in e],[100,183,154,146,155])
p.showPage()
txt(52,32,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9.4,'Helvetica-Bold',teal)
line(42)
txt(52,70,'Figure S28. When does the sea-level assumption change the dominant peril?',17,'Helvetica-Bold')
txt(52,94,'Share of annual open loss attributed to surge (%)',11,'Helvetica-Bold',muted)
def dot(x,y,filled):
 p.setStrokeColor(HexColor(teal if filled else '#A74824'));p.setFillColor(HexColor(teal if filled else '#FFFFFF'));p.setLineWidth(1.6)
 p.circle(x,595-y,3.8,stroke=1,fill=1)
dot(428,90,False);txt(439,94,'Former assumption',10)
dot(587,90,True);txt(598,94,'AR6 global median',10)
p.setLineWidth(.55)
for i,(sc,name) in enumerate([('245','a   SSP2-4.5     0.30 to 0.20 m'),('585','b   SSP5-8.5     0.50 to 0.23 m')]):
 x0=214+300*i
 txt(x0,129,name,12,'Helvetica-Bold',ink)
 for tick in range(0,101,25):
  x=x0+2.55*tick
  p.setStrokeColor(HexColor('#718592' if tick==50 else '#D6E1E5'));p.setLineWidth(.8 if tick==50 else .45)
  if tick==50:p.setDash(3,2)
  p.line(x,595-142,x,595-420);p.setDash()
  txt(x-5,438,str(tick),9,color=muted)
 for j,y in enumerate(('1945','1980','1995')):
  for k,(cat,lab) in enumerate([('native','Native'),('hourly','Hourly'),('n10_s54','Perturbed')]):
   yy=161+96*j+26*k
   if i==0:
    if k==0:txt(52,yy+3,y+'–2023',10,'Helvetica-Bold',teal)
    txt(125,yy+3,lab,10)
   a,b=[float(get(sc,l,'raw',cat,y)['share']) for l in ['former','global50']]
   xa=x0+2.55*a;xb=x0+2.55*b
   p.setStrokeColor(HexColor('#788D9C'));p.setLineWidth(1.6);p.line(xb,595-yy,xa,595-yy)
   dot(xa,yy,False);dot(xb,yy,True)
   if (a-50)*(b-50)<0:
    txt(xb-8,yy+3,f'{b:.1f}',9,'Helvetica-Bold',teal,True)
    txt(xa+8,yy+3,f'{a:.1f}',9,'Helvetica-Bold','#A74824')
notes(471,'Each line holds winds, assets and routes fixed within a catalogue and window. The dashed line marks equal wind and surge loss. Labels identify',
 'crossings. The regional calculation omits astronomical tide. Perturbed tracks use ten perturbations per parent and seed 54. Closely spaced',
 'symbols may overlap. The fractions are conditional on this model and do not estimate the observed citywide division of losses.',
 'In Table U31d, wind forcing includes direct damage and wind setup. The remainder is the joint change less the two separate changes. It need',
 'not vanish when the vulnerability coupling parameter is zero. Rounding can affect the displayed sum.')
line(555);txt(52,572,'R06 revised analysis',9,color=muted);txt(790,572,'146',9,color=muted,right=True)
p.save()
