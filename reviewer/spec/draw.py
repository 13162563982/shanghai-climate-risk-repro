from pathlib import Path
import csv,sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.colors import HexColor
from reportlab.pdfbase.pdfmetrics import stringWidth
H=Path(__file__).resolve().parent
O=Path(sys.argv[1]) if len(sys.argv)>1 else H.parent/'recomputed'
p=Canvas(str(O/'U32_U33.pdf'),pagesize=(842,595),invariant=1)
p.setTitle('Supplementary Tables U32 and U33')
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
    line(42);txt(52,70,('Upgrade Table U32. Earlier flood damage functions' if pg==147 else 'Upgrade Table U33. Parameters used in the revised analysis'),17.5,'Helvetica-Bold')
    txt(52,92,sub,12,'Helvetica-Bold',teal)
    line(555);txt(52,572,'R06   |   Shanghai typhoon risk',9,color=muted);txt(790,572,str(pg),9,color=muted,right=True)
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
import json
v=json.loads((O/'spec_controls.json').read_text('utf8'))
with (O/'spec_flood.csv').open(encoding='utf8') as f:data=list(csv.DictReader(f))
bar(147,'a   Project nodes at ground depths of 0 to 3 m')
notes(114,'The four pairs of columns give unscaled / scaled damage percentages of the historical exposed value. The scale is 0.176.',
 'IDs 11–14 identify project functions. The metre-to-foot conversion changes units only. It supplies no finished-floor elevation.')
def row(i):
 r=data[i]
 return [r['depth_m'],f"{float(r['feet_unadjusted']):.3f}"]+[f"{100*float(x['unscaled']):.0f} / {100*float(x['scaled']):.3f}" for x in data[i::12]]
tbl(150,['Ground m','Feet','11  Low-rise','12  Mid-rise','13  High-rise','14  Non-residential'],[row(i) for i in range(7)],[85,74,140,140,140,159])
txt(52,321,'b   What can be traced to the manual?',12,'Helvetica-Bold',teal)
notes(340,'FEMA, Hazus-MH 2.1 Flood Model Technical Manual (ref. 38), Ch. 5, Table 5.3, pp. 5-17 to 5-18 (PDF 319–320) lists source families.',
 'Low-rise homes could fall under RES1 or RES3. Apartments could fall under RES3. The table does not identify these height splits.',
 'The pooled non-residential function spans candidate classes including COM1 (retail) and COM4 (office), as well as industrial uses.',
 'The project did not assign riverine, coastal A or coastal V zones or building-specific floor offsets. No numbered FEMA curve has been',
 'verified for any of the 28 nodes. The inherited scale used an assumed peril split (U9). Neither source establishes local repair fractions.')
txt(52,430,'c   Additional knots retained in the historical sensitivity calculation',12,'Helvetica-Bold',teal)
def col(i):return [f"{float(x['scaled'])*100:.5f}" for x in data[i::12]]
tbl(448,['Depths (m)','11  Scaled %','12  Scaled %','13  Scaled %','14  Scaled %'],[['4, 5 and 6']+col(7),['8 and 10']+col(10)],[150,147,147,147,147])
notes(514,'Linear interpolation uses all twelve depths per class. The last five knots are project extensions with the scale already applied.',
 'The primary analysis instead uses Tu et al. (Table 3) and Ke (Table 4.7), by occupancy and physically inundated floor (main Table 8).')
p.showPage()
def panel(page,title,rows,foot):
 bar(page,title)
 y=118
 assert len(rows)<=16
 widths=[142,200,224,172]
 for i,fields in enumerate([['Parameter','Primary setting','Source or status','Check or alternative']]+rows):
  assert len(fields)==4
  x=52
  if not i or i%2:
   p.setFillColor(HexColor(ink if not i else pale));p.rect(52,595-y-6,738,22,fill=1,stroke=0)
  for j,(w,s) in enumerate(zip(widths,fields)):
   font='Helvetica-Bold' if i==0 or j==0 else 'Helvetica'
   assert stringWidth(s,font,9.2)<w-9,(s,w)
   txt(x+5,y,s,9.2,font,'#FFFFFF' if not i else ink);x+=w
  y+=22
 line(y-13)
 notes(y+7,*foot)
 assert y+7+(len(foot)-1)*15<550
 p.showPage()
panel(148,'a   Catalogue, loading and water levels',[
['Historical selection','Within 3° of 31.23° N, 121.47° E','IBTrACS v4r01, USA (refs. 63–64)','CMA and radius (U1, U43–U44)'],
['Years in annual mean','79, 44 or 29 through 2023','Window design, §1.1.2','Blocks, omissions (U6, U35)'],
['Storm representation','Native, hourly, perturbed','Study design, parent rate 1/Y','Weights (U6, U43, U46)'],
['Variants per family','10 plus parent, seed 54','Sampling choice, §1.1.2','30 and 50, five seeds (U6, U45)'],
['Wind field','H10, 0.01° grid, 300 km','CLIMADA 6.1.0 (refs. 17–19)','Fields and support (U1)'],
['Stored wind floor','0.0001 m/s','Numerical setting, §1.1.1','Yagi and reports (U2, U34)'],
['Wind multiplier','1.0324 / 1.0442 in 2050','Basin median conversion (20–21)','Fixed-wind pairs (U31)'],
['Air / water density','1.225 / 1,025 kg per cubic m','Physical constants, A.3','Gravity 9.81 m per s²'],
['Shelf and fetch','55 m deep, fetch up to 550 km','Regional assumptions, §1.2.1','Fetch capped at 3 radii'],
['Surface drag','(0.75 + 0.067 V) / 1000','10 m wind, Garratt (1977), A.3','Assumed cap 0.0025'],
['Water level','Pressure, setup, monthly anomaly','Refs. 22, 24–27. Missing anomaly 0','Site tests (U3, U30, U36–U37)'],
['Astronomical tide','Omitted in primary run','Design switch, §1.2.1','9 harmonics (23, U30, U38)'],
['Sea-level offset','+0.20 / +0.23 m from 1995–2014','AR6 global medians (31–33)','Regional and former (U31)'],
['Terrain','150 m, four neighbours','FABDEM, WorldCover (44, 65–66)','Local tests, radar (U4, U39)'],
['Coastal entry','A open, B and C at 6 m','Idealised crest, §1.5','Evidence (45–49, U40–U42)'],
['Coastal reach','0.5–45 km, slope 0.0001','Assumed exponential decay, A.3','Exponent coefficient 3']
],['Paired values refer to SSP2-4.5 / SSP5-8.5. Y counts calendar years. The annual member weight is 1 / [Y (1 + number of variants)].',
'Garratt fit at 4–21 m/s, extrapolated. A.3 defines coastal wind. Scale setup once by the squared wind factor. No common vertical datum.',
'The crest and distances are idealised. U38 and U41 separate storm increments from background water over nine matched tidal phases.'])
panel(149,'b   River routing, reconstruction and damage',[
['River response','A and B start at 0 m, C at 2.86 m','Bounded cubic assumption, A.3','C onset 2.36–3.36 m (U18)'],
['Saturation','4.03 m in A, B and C','Assumed transfer (ref. 30, §1.2.3)','3.53–4.53 m (U18, U42)'],
['Path cap','5 km in all profiles','Routing assumption, §1.5','2.5, 5 and 10 km'],
['Decay length','1.5 km in all profiles','Routing assumption, §1.5','0.9, 1.5 and 3 km'],
['River depth bound','2 m times response and decay','Template limited by available depth','81 joint settings (U18)'],
['Wet-depth cutoff','0.10 m after attenuation','Study threshold, A.3','0.01 m arithmetic test (U18)'],
['Building sample','555,111 in four uses','CMAB and local matches (67–68)','585,033 (U5), checks U47–U51'],
['Area proxy','3 m per floor, one if missing','Footprint times floors, §2.4','Non-residential cap 5,000 m²'],
['Costs, CNY per m²','6,038 / 7,993 / 9,720 / 3,357','Housing / office / retail / industry (36)','Cost and area (U15, U49–U51)'],
['Flood bands','0.10 to 3 m, then above 3 m','Tu and Ke (36–37), Table 8','Earlier rates (U32, U54)'],
['Affected storeys','One floor, two above 3 m depth','Depth rule capped by actual storeys','Offsets 0–0.50 m (U55–U57)'],
['Wind onset','25.7 m/s','Transferred function (34–35)','23 and 28.5 m/s (U5)'],
['Half-damage speed','112.8 m/s, WP3','Mainland China TDR fit (34)','80.2 m/s alternative (U52–U53)'],
['Age and height','Older through 2001 for 1–30 floors','CMAB proxy first, Table 7','Age checks (U15, U20, U50)'],
['Depth adjustments','Runoff and coupling both zero','Optional mechanism, §1.4.2','Each coupling 0–1 (U29)'],
['Overlap allocation','Full overlap deducted from surge','Accounting choice, §1.4.1','Wind deduction 0–100% (U19)']
],['The reference level conversion uses an assumed 1.69 m subtraction. Neither anchor measures overtopping. Parameter ranges are stress tests.',
'Wind multipliers 0.80, 0.90, 0.95, 1.00, 1.05 and 1.10 are assumptions. In Table 7 order, half-damage speeds are',
', '.join(f'{x:.2f}' for x in v['half_ms'])+' m/s. Earlier low-, mid-, high-rise and non-residential coupling values were 0.60, 0.40, 0.25 and 0.50.'])
panel(150,'c   Monthly indices and paired projections',[
['CRI hazard','Sea level, wind, rain, heat at ¼ each','Design weights, §§1.6, 2.7–2.8','Weights, hazards (U25, U58–U60)'],
['Scaling','Percentiles 1 and 99, clip to 0–1','Historical inputs, heat above 28°C','Fixed scales in projection'],
['Exposure / surface','Population / cover ratios to 1993','Refs. 43, 71–79, §§2.5–2.6','Surface, base (U25, U63)'],
['Damage signal','Log loss, 0.85 retention','Assumed weight 0.50, historical C','Memory, cap (U61–U62)'],
['Smoothing and base','Trailing 12 months, minimum 6','CRI June 1993 = 100, A.6','Full-year and 5-year bases'],
['Drift multipliers','1.25 / 2.00','Assumed transfer (54), §1.6.2','1 / 1 (U69) and 1.50 / 2.00'],
['Loss arrival multiplier','1 / 1','Fixed frequency by design','1.05 / 1.08 (U14)'],
['Extra severity shift','0 / 0 on log scale','Additional adjustment omitted','0.068 / 0.095 (U14)'],
['Price gap','One-sided HP, 129,600','Monthly scaling (56–57)','Detrending tests (U26)'],
['Realised volatility','12 log returns, minimum 6','Window choice, §1.7.1','Price histories (U26)'],
['Primary HSI','Gap and volatility at ½ each','December 2011 = 100, A.7','Three terms (U20, U28, U66)'],
['Physical tail test','Upper 5%, prior 60 months incl. t','Expected shortfall (58), §1.7.1','Centred, fixed, dynamic'],
['Price dynamics','Diffusion with drift, reversion 0','Estimated through 2023, §1.7.2','Jump multipliers 1.10 / 1.20'],
['Joint index','Geometric mean by path pair','Index definition, A.8','Tail and pairing (U28, U66–U68)'],
['Pairing target','0.46125 across 324-month means','Historical estimate, assumed future target','Blocks (U27, U64–U65)'],
['Simulation','500 pairs, percentiles 10, 50, 90','Shared innovations by scenario','1,000 pairs (U21, U27, U67)']
],[f"December 2023 raw CRI is {v['raw_dec23']:.5f}. The latest 12-month mean ({v['mean12']:.5f}) divided by the first six-month mean ({v['base6']:.6f}) times 100 gives {v['cri']:,.2f}.",
'The damage term uses smoothed losses. Pairing (ref. 60) transfers a monthly estimate to path means. U64 reports sampling uncertainty.',
'The alternative three-term weights are 0.40, 0.30 and 0.30 for gap, volatility and tail. See U20 for the same 115 complete months.'])
p.save()

