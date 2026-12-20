from pathlib import Path
import csv,sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
H=Path(__file__).resolve().parent
O=Path(sys.argv[1]) if len(sys.argv)>1 else H.parent/'recomputed'
with (O/'tide_U30_city.csv').open(encoding='utf8') as f:
    allrows={(x['catalogue'],int(x['start_year']),x['profile'],x['forcing']):x for x in csv.DictReader(f)}
p=Canvas(str(O/'U30.pdf'),pagesize=(842,595),invariant=1)
p.setTitle('Supplementary Table U30. Astronomical tide switch under common site forcing')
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
    line(42);txt(52,70,'Upgrade Table U30. Astronomical tide under common site forcing',17.5,'Helvetica-Bold')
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
def fmt(r,key):return f"{float(r[key])/1e6:,.3f}"
def pct(r,key):return f"{float(r[key]):.2f}"
def get(cat,yr,p,f):return allrows[cat,yr,p,f]
bar(141,'A | Same tracks, assets and terrain paths in the 1945–2023 reference perturbations')
notes(113,
 'Annual loss is in million 2019 CNY. Seed 54, ten perturbations plus the original track per storm. All profiles share the winds.',
 'A is open. B adds a 6 m model-coordinate coastal threshold. C keeps B’s coastal setting and adds the river response.',
 'At each site, the two scalar cases take a peak over the same timestamps, before or after adding nine offshore harmonics.')
rows=[]
for label,force in [('Regional, tide-free','primary'),('Site scalar, tide-free','site_no_tide'),('Site scalar plus tide','site_plus_tide')]:
    a,b,c=[get('n10_s54',1945,q,force) for q in ('A','B','C')]
    rows.append((label,fmt(a,'total_cny'),fmt(a,'surge_cny'),fmt(c,'coast_avoided_cny'),fmt(c,'river_additional_cny'),fmt(c,'surge_cny'),c['wet_members']))
tbl(166,['Stage calculation','A total','A surge','A–B avoided','B–C avoided','C residual surge','Wet C tracks'],rows,
 [163,88,88,100,100,110,89])
rows=[]
for label,force in [('Regional, tide-free','primary'),('Site scalar, tide-free','site_no_tide'),('Site scalar plus tide','site_plus_tide')]:
    b,c=[get('n10_s54',1945,q,force) for q in ('B','C')]
    rows.append((label,fmt(c,'total_cny'),f"{float(b['total_cut_pct']):.5f}",pct(c,'total_cut_pct'),pct(c,'surge_cut_pct')))
tbl(280,['Stage calculation','C residual total','A–B total cut (%)','A–C total cut (%)','A–C surge cut (%)'],
 rows,[194,138,132,136,138])
notes(390,'Avoided amounts use the same forcing on both sides of each profile comparison. Each percentage divides by its matching',
 'open total or attributed surge loss. Wet counts use a minimum connected depth of 0.10 m anywhere in the four-use portfolio.',
 'The separated tide effect compares the two site-scalar rows. The regional row also differs in meteorological forcing.',
 'This test retains the imposed geometry and event-stage zero. It does not link an observed tide to a surveyed wall or gate.')
p.showPage()
bar(142,'B | Repeating the site-scalar comparison across track treatments and historical windows')
notes(113,'Annual loss is in million 2019 CNY. Each comparison holds the site meteorological stage and profiles fixed.',
 'The perturbed catalogue uses seed 54 with ten variants. A window retains its storm-free years.')
rr=[]
for label,cat in [('Native','native'),('Hourly','hourly'),('Perturbed','n10_s54')]:
    for yr in (1945,1980,1995):
        a0,c0=[get(cat,yr,q,'site_no_tide') for q in ('A','C')]
        a1,c1=[get(cat,yr,q,'site_plus_tide') for q in ('A','C')]
        rr.append((f'{label}, {yr}–2023',fmt(a0,'surge_cny'),fmt(a1,'surge_cny'),fmt(c0,'surge_cny'),fmt(c1,'surge_cny'),
                   pct(c0,'total_cut_pct'),pct(c1,'total_cut_pct')))
tbl(154,['Track treatment/window','A surge, off','A surge, on','C surge, off','C surge, on','Total cut, off (%)','Total cut, on (%)'],
    rr,[149,90,90,90,90,114,115])
notes(387,'The offshore oscillation is centred on the tidal-grid mean. A parent-specific draw selects day and hour in the track-midpoint',
 'month. Each matched off/on test uses the same track time support. The sampled dates matched across the three treatments',
 'for the tested members. The test does not reproduce observed tidal phases or provide an absolute water-level datum.',
 'The public tables report all three profiles and 16 districts. Off/on numbers describe this particular constructed coastal forcing.')
p.save()



