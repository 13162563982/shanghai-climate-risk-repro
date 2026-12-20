"""Rebuild Figure 6 from R06 district-event losses and approved open display layers."""
from pathlib import Path
import os,json,hashlib
HERE=Path(__file__).resolve().parent
R06=HERE.parent
R05=R06
os.environ.setdefault("MPLCONFIGDIR",str(HERE/"mpl"))
os.environ['GDAL_PAM_ENABLED']='NO'
import matplotlib
matplotlib.use('Agg')
import pandas as pd,numpy as np,geopandas as gpd
from matplotlib import pyplot as plt
from matplotlib import font_manager,patheffects as pe
from matplotlib.ticker import FixedLocator
from PIL import Image
MAP=R05/'portable/legacy/planner-executor-documentations/manifests/S6-direct-R01/tables'
WORK=R06/'model_upgrade/run'
CAT=['native','hourly','expanded']
LAB=['Native','Hourly','Perturbed']
INK='#172832'
def sha(p):
 with open(p,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def get_data():
 files={}
 parts=[];sid0=None
 names=json.loads((MAP/'district_names.json').read_text('utf-8-sig'))
 for cat,source,scenario,seed,m in zip(CAT,['native','hourly','n10_s54'],['hist_replay','present_2023_baseline','present_2023_baseline'],[0,0,54],[0,0,10]):
  read=[]
  for prefix in ['district','event']:
   p=WORK/'loss'/f'{prefix}_{source}.parquet'
   files[str(p.relative_to(R06))]=sha(p)
   z=pd.read_parquet(p,filters=[('method','==','primary'),('scenario_id','==',scenario),('profile','==','full_defence'),('parent_year','>=',1945),('parent_year','<=',2023)])
   assert z.seed.eq(seed).all() and z.perturbed_members.eq(m).all() and z.catalogue.eq(cat).all()
   read.append(z)
  dz,ev=read
  assert len(dz)==102*(m+1)*16 and len(ev)==102*(m+1) and ev.event_key.is_unique
  assert dz.groupby('district').exposure.nunique().eq(1).all()
  assert dz.groupby('event_key').district.nunique().eq(16).all()
  assert dz.groupby(['district','parent_event_key']).member_id.nunique().eq(m+1).all()
  ids=set(dz.parent_event_key)
  if sid0 is None:sid0=ids
  assert len(ids)==102 and sid0==ids
  np.testing.assert_allclose(dz.wind+dz.base_surge+dz.interaction,dz.total,rtol=1e-10,atol=.001)
  np.testing.assert_allclose(dz.groupby('event_key').total.sum().sort_index(),ev.set_index('event_key').total.sort_index(),rtol=1e-10,atol=.001)
  per=dz.groupby(['district','parent_event_key']).total.mean().groupby('district').sum()/79
  val=dz.groupby('district').exposure.first()
  part=pd.DataFrame({'catalogue':cat,'annual_cny':per,'value_cny':val,'per_thousand':per/val*1000})
  assert part.index.isin(names).all()
  part=part.rename(index=names).reset_index()
  for col,key in [('annual_cny','absolute_rank'),('per_thousand','relative_rank')]:
   part[key]=part[col].rank(ascending=False,method='min').astype(int)
   assert set(part[key])==set(range(1,17))
  print(cat,part.annual_cny.sum(),part.value_cny.sum(),part.nsmallest(2,'absolute_rank').district.tolist(),part.nsmallest(2,'relative_rank').district.tolist())
  parts.append(part)
 rank=pd.concat(parts,ignore_index=True)
 assert rank.groupby('district').value_cny.nunique().eq(1).all()
 rank.to_csv(HERE/'Figure_6_table.csv',encoding='utf-8-sig',index=False)
 for name in ['districts_display.geojson','river_display.geojson','district_names.json']:files[name]=sha(MAP/name)
 (HERE/'Figure_6_manifest.json').write_text(json.dumps({'profile':'C','method':'primary','years':[1945,2023],'years_including_zero':79,'family_count':102,'perturbation_count':10,'seed':54,'inputs':files},indent=2,ensure_ascii=False),encoding='utf-8')
 return rank
def render():
 rank=get_data()
 for x in ('arial.ttf','arialbd.ttf'):font_manager.fontManager.addfont(Path(os.environ['WINDIR'])/'Fonts'/x)
 plt.rcParams.update({'font.family':'Arial','font.size':8,'text.color':INK,'axes.labelcolor':INK,'axes.edgecolor':'#273946','axes.linewidth':.8,'axes.spines.top':False,'axes.spines.right':False,'xtick.color':INK,'ytick.color':INK,'xtick.major.size':2.8,'ytick.major.size':2.8,'xtick.major.width':.8,'ytick.major.width':.8,'figure.facecolor':'white','legend.frameon':False,'pdf.fonttype':42,'ps.fonttype':42,'savefig.facecolor':'white','axes.axisbelow':True})
 shape=gpd.read_file(MAP/'districts_display.geojson').to_crs(32651)
 river=gpd.read_file(MAP/'river_display.geojson').query("role=='centreline'").to_crs(32651)
 assert len(shape)==16 and len(river)==1 and set(shape.district)==set(rank.district)
 fig=plt.figure(figsize=(180/25.4,145/25.4))
 data=rank[rank.catalogue=='expanded'].set_index('district')
 def title(col,level,key,text):
  x=.052+col*.487
  fig.text(x,level,key+')',fontsize=10.4,fontweight='bold',va='center')
  fig.text(x+.04,level,text,fontsize=8.9,fontweight='bold',va='center')
 for i,(v,n,cmap,div,caption) in enumerate([('annual_cny','Absolute annual loss','YlOrBr',1e6,'Million 2019 CNY per year'),('per_thousand','Exposure-relative annual loss','PuBu',1.,'Per 1,000 CNY of reconstruction value')]):
  left=.047+.487*i
  title(i,.963,'ab'[i],n)
  ax=fig.add_axes([left,.519,.41,.411])
  s=shape.copy();s['loss']=s.district.map(data[v])/div
  vmin,vmax=0,s.loss.max()
  assert np.isfinite(s.loss).all() and s.loss.min()>=0 and vmax>0
  s.plot(column='loss',cmap=cmap,vmin=vmin,vmax=vmax,ax=ax,edgecolor='white',linewidth=.52)
  s.dissolve().boundary.plot(ax=ax,color='#647680',lw=.32)
  river.plot(ax=ax,color='#4E697A',lw=.58)
  ax.set(xlim=(289000,410000),ylim=(3392000,3530000),aspect='equal');ax.set_axis_off()
  for name in data[v].nlargest(2).index:
   pt=s.loc[s.district==name].geometry.representative_point().iloc[0]
   shift={'Yangpu':(46,8),'Hongkou':(-48,15),'Pudong':(18,-11),'Minhang':(-25,-14),'Songjiang':(-28,-15),'Xuhui':(-28,-13)}
   ann=ax.annotate(name,(pt.x,pt.y),xytext=shift.get(name,(0,0)),textcoords='offset points',fontsize=7.4,ha='center',va='center',arrowprops=dict(arrowstyle='-',color=INK,linewidth=.7,shrinkB=0),path_effects=[pe.withStroke(linewidth=2.2,foreground='white')])
   ann.arrow_patch.set_path_effects([pe.withStroke(linewidth=1.6,foreground='white')])
   ax.plot(pt.x,pt.y,'o',ms=2.2,mec='white',mew=.35,mfc=INK,zorder=6)
  ax.plot([292000,312000],[3519600]*2,color=INK,lw=1)
  for xx in [292000,302000,312000]:ax.plot([xx,xx],[3519600,3520800],color=INK,lw=.75)
  ax.text(302000,3523400,'20 km',ha='center',fontsize=7)
  ax.annotate('',xy=(404000,3521100),xytext=(404000,3508200),arrowprops=dict(arrowstyle='-|>',lw=1,mutation_scale=9,color=INK))
  ax.text(404000,3522600,'N',fontsize=7,weight='bold',ha='center',color=INK)
  cax=fig.add_axes([left+.019,.492,.372,.014])
  cb=fig.colorbar(plt.cm.ScalarMappable(norm=plt.Normalize(vmin,vmax),cmap=cmap),cax=cax,orientation='horizontal')
  cb.ax.tick_params(labelsize=7.1,length=2.25,pad=2,width=.6)
  cb.ax.set_xlabel(caption,fontsize=7.45,labelpad=2)
  cb.solids.set_rasterized(False)
  cb.solids.set_edgecolor('face')
  cb.solids.set_linewidth(.68)
  cb.outline.set_linewidth(.5)
 colors={'Songjiang':'#007764','Jinshan':'#BD4C08','Yangpu':'#6553A0','Hongkou':'#1874A1','Pudong':'#7A537F','Minhang':'#1874A1','Xuhui':'#B07010'}
 for i,(key,n) in enumerate([('absolute_rank','Absolute loss rank'),('relative_rank','Exposure-relative rank')]):
  title(i,.394,'cd'[i],n)
  ax=fig.add_axes([.103+.487*i,.171,.318,.182])
  ax.grid(axis='y',color='#dce6ea',linewidth=.7)
  selected=rank.loc[rank[key]<=2,'district'].drop_duplicates().tolist()
  for j,name in enumerate(selected):
   t=rank.loc[rank.district==name].set_index('catalogue').loc[CAT,key]
   ax.plot(range(3),t,marker=['o','s','^','D','v','P'][j],color=colors.get(name,plt.get_cmap('Dark2')(j)),lw=1.28,ms=3.7,label=name)
  ax.set(ylim=(16.7,.2),yticks=[1,4,8,12,16],xticks=range(3),xticklabels=LAB,xlim=(-.13,2.13))
  ax.tick_params(labelsize=7.4)
  ax.legend(loc='upper center',bbox_to_anchor=(.5,-.233),fontsize=7.0,ncol=2,columnspacing=.85,handlelength=1.75,handletextpad=.45,borderaxespad=.45,labelspacing=.25)
 fig.text(.017,.018,'Districts via geoBoundaries (CHN-ADM3-62558664, 2017, Lee Beryman). Districts and river © OpenStreetMap contributors, ODbL 1.0.',fontsize=6.7,color=INK,url='https://www.openstreetmap.org/copyright')
 fig.text(.982,.018,'openstreetmap.org/copyright',fontsize=6.7,ha='right',color=INK,url='https://www.openstreetmap.org/copyright')
 fig.savefig(HERE/'Figure_6.pdf',dpi=600,metadata={'CreationDate':None,'ModDate':None})
 fig.savefig(HERE/'Figure_6.png',dpi=600)
 plt.close(fig)
 with Image.open(HERE/'Figure_6.png')as im:
  im.thumbnail((1400,1300));im.save(HERE/'preview_6.png')
if __name__=='__main__':render()
