from pathlib import Path
import sys,shutil,os
D=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(D/'programs'))
W=D/'model_upgrade/run';T=D/'edition';MS=T/'manuscript'

import inspect
import upgrade_figures as f
import numpy as np,pandas as pd
o=f.original
o.OUT=MS/'figures';o.setup()
def revised_extended(fig):
 # Retain exact physical size of the first four panels, add two rows of measurements.
 oldh=fig.get_figheight()
 fig.set_size_inches(180/25.4,153/25.4)
 sf=oldh/fig.get_figheight()
 for ax in fig.axes:
  a,b,w,h=ax.get_position().bounds;ax.set_position([a,b*sf+1-sf,w,h*sf])
 c=pd.read_csv(D/'indices/recomputed/catalogue_indices.csv')
 group=c.query("seed==42 and n==500 and housing=='pure' and scenario=='ssp585' and pairing=='held' and profile=='C'").set_index("case")
 a=pd.read_csv(D/'indices/recomputed/annual_and_cap.csv').query("seed==42 and n==500 and scenario=='ssp585'").set_index("case")
 fig.text(.084,.284,'e)',fontsize=10,fontweight='bold')
 fig.text(.118,.284,'SSP5-8.5 with common storm draws and fixed price assignments',fontsize=8.6,fontweight='bold')
 for j,(key,label,lo,hi,ts) in enumerate([('EAL','Annual loss (bn CNY)',0,5.9,[0,2,4]),('CRI','Median CRI',2665,2723,[2670,2690,2710]),('CCHI','Median CCHI',933,961,[935,945,955])]):
  ax=fig.add_axes([.158+j*.28,.103,.224,.128])
  for k,n in enumerate(['native','hourly','perturbed']):
   val=a.loc[n,'EAL']/1e9 if j==0 else group.loc[n,key+'50']
   ax.plot([lo,val],[k,k],lw=1,c='#BCCDD5')
   ax.scatter([val],[k],s=25,marker=['o','s','D'][k],facecolor='white',edgecolor=o.COL[k],linewidth=1.3,zorder=3)
   ax.text(val+.045*(hi-lo),k,f'{val:.3f}' if j==0 else f'{val:.2f}',va='center',fontsize=7.2,color=o.COL[k])
  ax.set(xlim=(lo,hi),ylim=(2.55,-.55),xticks=ts,yticks=range(3),yticklabels=o.CATLABEL if j==0 else ['']*3,xlabel=label)
  ax.tick_params(axis='y',length=0);ax.spines['left'].set_visible(False)
o.revised_extended=revised_extended
exec(inspect.getsource(o.fig8).replace('    save(fig,8)','    revised_extended(fig)\n    save(fig,8)'),o.__dict__)
f.render(W,T)
for i in [1,6]:
 for ext in ['png','pdf']:
  fn=f'Figure_{i}.'+ext
  if (D/'sources'/fn).exists():shutil.copyfile(D/'sources'/fn,o.OUT/fn)
