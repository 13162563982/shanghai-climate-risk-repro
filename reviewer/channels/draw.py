"""Figure S33. After verification run with ReportLab and Arial (or ARIAL_DIR)."""
from pathlib import Path
import csv,os
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor as C
D=Path(__file__).absolute().parent.parent/'recomputed'
for k,f in [('A','arial.ttf'),('B','arialbd.ttf')]:fm.registerFont(TTFont(k,str(Path(os.getenv('ARIAL_DIR',Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'))/f)))
read=lambda n:list(csv.DictReader(open(D/('channel_'+n+'.csv'),encoding='utf8')))
c=Canvas(str(D/'S33.pdf'),pagesize=(842,595),invariant=True)
ink='#14384c';teal='#007974';blue='#366596';red='#BC5324';light='#cfdbde'
def txt(x,y,a,size=10,b=0,col=ink,align='l'):
 f='B' if b else 'A';w=fm.stringWidth(a,f,size)
 x-=w*{'c':.5,'r':1,'l':0}[align]
 assert 20<x and x+w<821,(a,x,w)
 c.setFillColor(C(col));c.setFont(f,size);c.drawString(x,595-y,a)
def line(x,y,x1,y1,col=light,w=.7):
 c.setStrokeColor(C(col));c.setLineWidth(w);c.line(x,595-y,x1,595-y1)
def pt(x,y,col,mark=0):
 c.setFillColor(C(col))
 if mark:c.rect(x-3,592-y,6,6,fill=1,stroke=0)
 else:c.circle(x,595-y,3.4,stroke=0,fill=1)
txt(43,28,'ZHU AND CHEN   |   SHANGHAI TYPHOON RISK',9,1,teal)
txt(43,61,'Figure S33. How physical losses enter joint stress',19,1)
for xx,y,label,name in [(43,96,'a','Inputs to projected housing stress'),(435,96,'b','Holding price assignments fixed'),(43,301,'c','Five-year rank correlation with CRI'),(435,301,'d','Price-only contrasts across runs')]:
 txt(xx,y,label,16,1);txt(xx+23,y,name,12,1)
def node(x,y,w,name,col):
 c.setFillColor(C(col));c.roundRect(x,595-y-23,w,23,4,stroke=0,fill=1)
 txt(x+w/2,y+15,name,10,1,'#ffffff','c')
def arrow(x,y,u,v,col):
 line(x,y,u,v,col,1.25)
 for i in (-1,1):line(u-5,v+i*3,u,v,col,1.25)
for j,title in enumerate(('Submitted','Revised primary')):
 y=113+82*j;txt(44,y,title,10,1,red if j==0 else teal)
 node(44,y+8,87,'CRI',blue);node(44,y+37,87,'Prices',teal)
 node(233,y+37,65,'HSI',teal);node(339,y+22,57,'CCHI',ink)
 line(131,y+19,322,y+19,blue,1.3);line(322,y+19,322,y+28,blue,1.3);arrow(322,y+28,339,y+28,blue)
 arrow(131,y+48,233,y+48,teal);line(298,y+48,322,y+48,teal,1.3);line(322,y+48,322,y+39,teal,1.3);arrow(322,y+39,339,y+39,teal)
 if j==0:
  line(146,y+19,146,y+32,red,1.4);line(146,y+32,233,y+32,red,1.3)
  node(158,y+21,63,'Tail',red);line(233,y+32,242,y+32,red,1.3);line(242,y+32,242,y+37,red,1.3);line(239,y+34,242,y+37,red,1.1);line(245,y+34,242,y+37,red,1.1)
 else:txt(174,y+35,'No tail',9,1,teal,'c')
matrix=read('matrix')
for x,lab,col,mark in [(523,'Feedback on',blue,0),(657,'Feedback off',red,1)]:
 pt(x,115,col,mark);txt(x+9,118,lab,9.6,col=col)
for z in range(0,71,10):
 x=528+z*3.35;line(x,129,x,237);txt(x,251,str(z),9,align='c')
for i,(v,label) in enumerate([('pure','Price only'),('fixed','Fixed tail'),('dynamic','Dynamic tail')]):
 y=146+i*37;txt(435,y+3,label,10)
 for d,col,mark in [(1,blue,0),(0,red,1)]:
  row=next(r for r in matrix if (r['seed'],r['n'],r['rule'],r['source'],r['assignment'],r['housing'],int(r['feedback']))==('42','500','history','listing','separate',v,d))
  val=float(row['gap']);x=528+val*3.35;yy=y+mark*14-7
  line(528,yy,x,yy,col,1.6);pt(x,yy,col,mark);txt(x+9,yy+3,f'{val:.2f}',9.5,1,col)
txt(643,267,'CCHI median contrast (%)',9.8,align='c')
for z in (-.5,0,.5,1):
 y=408-75*z;line(75,y,391,y,light if z else ink);txt(66,y+3,f'{z:g}',9,align='r')
for label,x,col,mode in [('Price-only HSI',79,teal,'price'),('HSI with tail',202,red,'tail')]:
 line(x,318,x+17,318,col,1.9);txt(x+23,321,label,9.6,col=col)
 rr=[r for r in read('rolling') if r['series']==mode and r['n']=='60']
 for i,r in enumerate(rr):
  x=75+316*i/85;y=408-75*float(r['rho'])
  if i:line(px,py,x,y,col,1.8)
  if r['end'].endswith('-12'):txt(x,463,r['end'][:4],9,align='c')
  px,py=x,y
txt(229,478,'Window end',9.8,align='c')
for z in [13.5,14,14.5,15,15.5,16]:
 x=548+93*(z-13.5);line(x,330,x,447);txt(x,462,f'{z:g}',9,align='c')
for x,lab,col,mark in [(541,'By scenario',blue,0),(657,'Common',teal,1)]:
 pt(x,318,col,mark);txt(x+9,321,lab,9.6,col=col)
for i,(rule,lab) in enumerate([('history','Historical'),('low','Lower limit'),('high','Upper limit'),('zero','Zero target'),('random','Random')]):
 y=341+i*24;txt(435,y+3,lab,10)
 for j,(mode,col) in enumerate([('separate',blue),('common',teal)]):
  gaps=[float(r['gap']) for r in matrix if (r['source'],r['assignment'],r['housing'],r['feedback'],r['rule'])==('listing',mode,'pure','1',rule)]
  assert len(gaps)==10
  x=lambda v:548+93*(v-13.5)
  yy=y-4+8*j;line(x(min(gaps)),yy,x(max(gaps)),yy,col,1.65);pt(x(sorted(gaps)[4]/2+sorted(gaps)[5]/2),yy,col,j)
txt(664,478,'CCHI median contrast (%)',9.8,align='c')
for i,t in enumerate(['a, The submitted projection scaled the housing tail by median CRI. The primary revision uses price gaps and volatility. b, Seed 42, 500 pairs.',
 'The two colours switch CRI damage feedback at fixed assignments. c, Each point uses 60 successive months. Windows overlap. d, Lines span',
 'five seeds and two nested sizes. Symbols show the median of ten contrasts. Common assignment retains reference matches. Panels b and d',
 'compare December 2050 under SSP5-8.5 with the same-year reference using listing prices. See Tables U64–U68 for restrictions.']):
 txt(43,500+14*i,t,10)
line(43,554,799,554)
txt(43,574,'R06   |   Shanghai typhoon risk',9,1,teal);txt(798,574,'190',10,1,ink,'r')
c.showPage();c.save()
