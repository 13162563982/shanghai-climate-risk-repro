"""Draw the supplementary vulnerability charts from the model constants. Requires NumPy and ReportLab."""
import ast, numpy as np
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
D=Path(__file__).resolve().parent
tree=ast.parse((D.parents[3]/'programs/upgrade_vulnerability.py').read_text('utf-8-sig'))
ns={'np':np}
for stmt in tree.body:
    if isinstance(stmt,ast.Assign) and getattr(stmt.targets[0],'id','') in ('LEGACY_RATES','DEPTH_NODES','LOCAL_RATES','WIND_HALF','LEGACY_SCALE'):
        exec(compile(ast.Module(body=[stmt],type_ignores=[]),'curve_constants','exec'),ns)
W,H=A4
ink='#15374A';green='#00746A'; grey='#486073'
palette=['#25558B','#BB4D1C','#008071','#783D82','#937000','#526575']
p=Canvas(str(D/'curves.pdf'),pagesize=A4,invariant=True)
def label(x,y,s,sz=10,b=False,c=ink,align='left'):
    p.setFillColor(HexColor(c));p.setFont('Helvetica-Bold' if b else 'Helvetica',sz)
    {'left':p.drawString,'right':p.drawRightString,'center':p.drawCentredString}[align](x,H-y,s)
def para(y,s):
    for ln in simpleSplit(s,'Helvetica',10.3,497):
        label(47,y,ln,10.3);y+=15
    return y+8
def line(x,y,u,v,c=ink,w=1):
    p.setStrokeColor(HexColor(c));p.setLineWidth(w);p.line(x,H-y,u,H-v)
def heading(page,name,kind):
    label(47,34,'ZHU AND CHEN    |    SHANGHAI TYPHOON RISK',8.5,True,grey)
    line(47,45,548,45,green,1.5)
    label(47,75,name,16,True);label(47,100,kind,11,True,green)
    label(545,810,str(page),9,False,grey,'right')
def axes(y,h,xs,ys,title,xlabel):
    left,right=81,537
    X=lambda x:left+(right-left)*x/xs[-1]
    Y=lambda z:y+h-z*h/ys[-1]
    label(left,y-16,title,10,True)
    for z in ys:
        line(left,Y(z),right,Y(z),'#D3DFE4',.6)
        label(left-9,Y(z)+3,str(z),9,False,grey,'right')
    for x in xs:
        line(X(x),y+h,X(x),y+h+4)
        label(X(x),y+h+16,str(x),9,False,grey,'center')
    line(left,y,left,y+h);line(left,y+h,right,y+h)
    label((left+right)/2,y+h+37,xlabel,10,True,ink,'center')
    return X,Y
def legend(x,y,i,t,dash=False):
    if dash:p.setDash(4,2)
    line(x,y-3,x+20,y-3,palette[i],2.2);p.setDash()
    label(x+27,y,t,9.7)
def curve(xy,i,dash=False,nodes=False):
    if dash:p.setDash(4,2)
    path=p.beginPath()
    for k,(x,y) in enumerate(xy):
        (path.lineTo if k else path.moveTo)(x,H-y)
        if nodes:
            p.setFillColor(HexColor(palette[i]));p.circle(x,H-y,2.45,stroke=0,fill=1)
    p.setStrokeColor(HexColor(palette[i]));p.setLineWidth(1.65);p.drawPath(path)
    p.setDash()
heading(86,'Figure S4. Wind damage by building class','Wind specification used in the revised analysis')
para(128,'The six curves use a common damage onset of 25.7 m/s. The half-damage speeds differ by height, age and use. The plotted fraction applies to total structural reconstruction value.')
X,Y=axes(204,267,list(range(0,181,20)),list(range(0,101,20)),'Structural damage (%)','Maximum sustained wind speed (m/s)')
line(X(25.7),204,X(25.7),471,'#8DA4B2',.85)
label(X(25.7)+6,222,'Onset 25.7 m/s',9,False,grey)
for i,v in enumerate(ns['WIND_HALF']):
    t=np.linspace(0,180,721);a=(np.maximum(0,t-25.7)/(v-25.7))**3
    curve([(X(u),Y(z)) for u,z in zip(t,100*a/(1+a))],i,i%2)
    p.setFillColor(HexColor(palette[i]));p.circle(X(v),H-Y(50),2.6,stroke=0,fill=1)
for i,t in enumerate(['A_old   1-6 floors, through 2001','A_new   1-6 floors, from 2002','B_old   7-30 floors, through 2001','B_new   7-30 floors, from 2002','C   Residential, 31 or more floors','D   Non-residential']):
    legend(67+i%2*246,544+22*(i//2),i,t,i%2)
line(47,613,548,613,'#CAD9DF')
y=para(641,'Dots mark 50% damage. The six class multipliers act on the regional reference speed of 112.8 m/s (Methods 1.3.1 and Table 7). The classification uses a remotely sensed age proxy. A missing height has a separate rule described in Table U20.')
para(y,'These are assumed damage functions. Agreement between the assigned classes and the stated year cut-offs does not establish local repair costs.')
p.showPage()
heading(87,'Figure S5. Earlier project flood curves','Historical sensitivity only    /    inherited multiplier 0.176')
para(128,'The earlier calculation interpolates class-specific damage fractions. This display shows the original 0-3 m range. The 0.176 multiplier was derived from assumed loss shares and an aggregate transfer (Table U9).')
X,Y=axes(207,251,[0,0.3,0.6,1.2,1.8,2.4,3],list(range(0,11,2)),'Damage to the exposed value used in the earlier model (%)','Water depth (m)')
for i,series in enumerate(ns['LEGACY_RATES']):
    curve([(X(x),Y(100*z)) for x,z in zip(ns['DEPTH_NODES'][:7],series[:7])],i,i%2,True)
    legend(67+i%2*246,535+22*(i//2),i,['Low-rise residential','Mid-rise residential','High-rise residential','Non-residential'][i],i%2)
line(47,595,548,595,'#CAD9DF')
label(47,624,'Interpretation',11,True,green)
y=para(650,'The points mark model nodes. No independent Shanghai repair dataset establishes the multiplier for reinforced-concrete buildings. The legacy classes and exposed-value fractions differ from those in the revised approach.')
para(y,'For the primary analysis see Figure S12 and Table 8. Those calculations use water depth, inundated floor area, local reconstruction costs and four occupancy-specific loss schedules.')
p.showPage()
heading(92,'Figure S12. Shanghai flood damage bands','Primary four-use model    /    Tu et al. (2023), Table 3')
para(128,'Each bar gives the damage fraction applied to the rebuilding value of inundated floors. Water depth determines both the damage band and, independently, the number of affected floors. Panel labels identify the four uses.')
for i,(name,series) in enumerate(zip(['Residential','Office','Retail','Industrial'],ns['LOCAL_RATES'][:4])):
    x=68+(i%2)*255;y=215+(i//2)*198
    label(x,y-12,'abcd'[i]+'   '+name,11,True)
    for val in [0,10,20,30]:
        yy=y+118-3.5*val
        line(x,yy,x+215,yy,'#DEEAED',.7)
        label(x-4,yy+3,str(val),8,False,grey,'right')
    for j,f in enumerate(series):
        xx=x+4+j*30.6
        p.setFillColor(HexColor(palette[i]));p.rect(xx,H-y-118,22,350*f,stroke=0,fill=1)
        label(xx+11,y+113-350*f,str(round(100*f)),8,True,ink,'center')
        label(xx+11,y+132,str(j+1),9,False,grey,'center')
    label(x+108,y+149,'Depth band',9,True,ink,'center')
label(47,176,'Damage to inundated floors (%)',10,True,grey)
line(47,584,548,584,'#CAD9DF')
label(47,610,'Depth bands in metres',11,True,green)
y=para(634,'1   [0.10, 0.50)           2   [0.50, 1.00)           3   [1.00, 1.50)           4   [1.50, 2.00)')
y=para(y,'5   [2.00, 2.50)           6   [2.50, 3.00]           7   Above 3.00')
para(y+8,'Below 0.10 m the primary model assigns zero water damage. Depths up to and including 3 m affect one floor. Greater depths affect at most two, limited by the available storeys. These rates use a different exposure basis from Figure S5. Methods 1.3.2 and Table 8 give the calculation and source.')
p.showPage();p.save()
