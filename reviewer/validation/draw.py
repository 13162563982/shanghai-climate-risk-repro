"""Figure S32. After verification run with ReportLab and Arial (or ARIAL_DIR)."""
from pathlib import Path
import csv,os
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics as fm
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.colors import HexColor as C
D=Path(__file__).absolute().parent.parent/'recomputed'
for k,f in [('A','arial.ttf'),('B','arialbd.ttf')]:fm.registerFont(TTFont(k,str(Path(os.getenv('ARIAL_DIR',Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'))/f)))
read=lambda n:list(csv.DictReader(open(D/('valid_'+n+'.csv'),encoding='utf8')))
q={(r['series'],int(r['window']),r['measure']):float(r['rho']) for r in read('association') if r['mode']=='year' and r['rho']}
s={r['rule']:float(r['RMSE']) for r in read('scores')}
c=Canvas(str(D/'S32.pdf'),pagesize=(842,595),invariant=True)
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
txt(43,61,'Figure S32. Which index features track recorded impacts?',19,1)
for x,y,k,t in [(43,96,'a','Annual surge losses, 18 years'),(432,96,'b','Annual averages after smoothing'),(43,303,'c','Reported impact by outcome'),(432,303,'d','Rolling CRI errors in index points')]:
 txt(x,y,k,16,1);txt(x+23,y,t,12,1)
for top in [111,316]:
 for z in [-.6,-.3,0,.3,.6,.9]:
  x=261+z*147;line(x,top,x,top+128,ink if z==0 else light)
  txt(x,top+143,f'{z:g}',9,align='c')
 txt(281,top+158,'Spearman correlation',9,align='c')
for i,(label,k,w) in enumerate([('Cyclone activity','TC',1),('With population and cover','TC_EV',1),('With feedback as well','TC_EVD',1),('After 12-month mean','TC_EVD',12),('Broad CRI','broad_EVD',12)]):
 y=125+i*25;v=q[k,w,'marine'];x=261+v*147
 txt(43,y+3,label,9.4);line(261,y,x,y,teal if i<4 else red,2);pt(x,y,teal if i<4 else red)
 txt(x+(8 if v>=0 else -8),y+3,f'{v:.3f}',9,1,ink,'l' if v>=0 else 'r')
for i in [-.6,-.3,0,.3,.6]:
 y=180-i*87;line(481,y,783,y,light if i else ink);txt(470,y+3,f'{i:g}',9,align='r')
for i,(key,col,label) in enumerate([('TC',teal,'Activity'),('TC_EVD',blue,'Activity × EVD'),('broad_EVD',red,'Broad CRI inputs')]):
 prev=None
 for w in [1,3,6,12,18,24]:
  x=481+12.95*(w-1);y=180-q[key,w,'marine']*87
  if prev:line(*prev,x,y,col,1.5)
  pt(x,y,col,i==2);prev=(x,y)
  if i==0:txt(x,249,str(w),9,align='c')
 txt([482,570,685][i],112,label,9,1,col)
txt(630,269,'Trailing window (months)',9,align='c')
for i,(label,k) in enumerate([('Surge, positive (12)','positive'),('Direct losses (14)','amount'),('People affected (12)','affected'),('Cropland (14)','crop')]):
 y=347+i*29;txt(43,y+3,label,9.5)
 l=261+147*q['broad_EVD',12,k];r=261+147*q['TC',1,k]
 line(l,y,r,y,light,1.6);pt(l,y,red,1);pt(r,y,teal)
pt(194,324,teal);txt(203,327,'Activity',9,1,teal);pt(319,324,red,1);txt(328,327,'Broad CRI',9,1,red)
for z in (0,50,100,150):
 x=579+1.26*z;line(x,320,x,445);txt(x,459,str(z),9,align='c')
for i,(label,k) in enumerate([('Model, fixed cover','0'),('Seasonal, fixed cover','seasonal_H'),('Model, cover trend','cover_trend'),('Seasonal, cover trend','season_trend')]):
 y=338+i*29;txt(435,y+3,label,9.5);v=s[k];x=579+1.26*v
 line(579,y,x,y,blue if i%2 else teal,6);txt(x+6,y+3,f'{v:.2f}',9,1)
txt(672,474,'RMSE over 156 months',9,align='c')
for i,t in enumerate(['a,b, Activity combines normalised monthly cyclone counts and peak regional track winds. E, V and D denote population, cover and damage.',
 'A one-month window retains the original signal. The annual mean of trailing values mixes years. c, Numbers in parentheses count eligible',
 'years. The lower three outcomes use CFDID (ref. 15). d, Both methods use the same cover rule within each comparison. The trend was',
 'tested after inspecting errors. No comparison establishes out-of-sample skill for monetary loss. See Tables U58–U63.']):
 txt(43,497+14*i,t,10)
line(43,554,799,554)
txt(43,574,'R06   |   Shanghai typhoon risk',9,1,teal);txt(798,574,'184',10,1,ink,'r')
c.showPage();c.save()
