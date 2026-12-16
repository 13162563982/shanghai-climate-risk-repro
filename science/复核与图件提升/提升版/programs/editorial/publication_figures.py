"""Rebuild the eight figures from the frozen R05 results and author inputs."""
from pathlib import Path
from zipfile import ZipFile
import os
import sys
import pickle
import json
import numpy as np
import pandas as pd
import matplotlib
os.environ.setdefault('MPLCONFIGDIR',str(Path(__file__).resolve().parents[2]/'work/editorial/mpl'))
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager, patheffects
from matplotlib.ticker import MultipleLocator, PercentFormatter
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.lines import Line2D
import geopandas as gpd

HERE=Path(__file__).resolve()
EDITION=HERE.parents[2]
R05=EDITION.parents[1]
RESULTS=R05/'results'
OUT=EDITION/'manuscript/figures'
STUDY=R05/'work/editorial/source/approved_study_map'
LEGACY=R05/'portable/legacy'
MAPS=LEGACY/'planner-executor-documentations/manifests/S6-direct-R01/tables'
A='#273946'; B='#627D8E'; C='#226395'; WIND='#B94724'; SEA='#226395'
PURPLE='#70577F'; PALE='#DCE5E8'; INK='#172832'; MUTED='#4F6370'
CAT=['native','hourly','expanded']; CATLABEL=['Native','Hourly','Perturbed']
COL=[A,B,WIND]; SCEN=['baseline','ssp245','ssp585']; SCNAME=['Reference','SSP2-4.5','SSP5-8.5']
SCOLOR=[A,SEA,WIND]; LS=['-',(0,(4,1.6)),(0,(1,1.2))]
FEET=[14.0,13.4,12.5]

def setup():
    font=Path(os.environ['WINDIR'])/'Fonts'
    for name in ('arial.ttf','arialbd.ttf','ariali.ttf'):
        font_manager.fontManager.addfont(font/name)
    matplotlib.rcParams.update({'font.family':'Arial','font.size':8,'text.color':INK,
        'axes.labelcolor':INK,'axes.edgecolor':A,'axes.linewidth':.55,
        'axes.spines.top':False,'axes.spines.right':False,
        'xtick.color':INK,'ytick.color':INK,'xtick.major.size':2.8,'ytick.major.size':2.8,
        'xtick.major.width':.55,'ytick.major.width':.55,'figure.facecolor':'white',
        'axes.unicode_minus':True,'legend.frameon':False,'pdf.fonttype':42,'ps.fonttype':42,
        'savefig.facecolor':'white','axes.axisbelow':True})

def read(name):
    return pd.read_csv(RESULTS/(name+'.csv'))

def figure(height):
    return plt.figure(figsize=(180/25.4,height/25.4))

def block(fig, rectangle, letter, title, grid='y'):
    ax=fig.add_axes(rectangle)
    ax.text(-.025,1.08,letter+')',transform=ax.transAxes,fontsize=10,fontweight='bold',ha='right')
    ax.text(.015,1.08,title,transform=ax.transAxes,fontsize=8.6,fontweight='bold',ha='left')
    if grid:
        ax.grid(axis=grid,color='#DDE5E8',linewidth=.55)
    return ax

def foot(fig,text,x=.113,y=.021):
    fig.text(x,y,text,fontsize=7.2,color=MUTED)

def save(fig,n):
    OUT.mkdir(exist_ok=True,parents=True)
    fig.savefig(OUT/f'Figure_{n}.pdf',metadata={'CreationDate':None,'ModDate':None})
    fig.savefig(OUT/f'Figure_{n}.png',dpi=600)
    plt.close(fig)

def gap(ax, y, x, lo, hi, color, marker='o'):
    ax.plot([lo,hi],[y,y],color=color,lw=1.2,zorder=3)
    ax.plot([lo,hi],[y,y],'|',color=color,ms=4,mew=.75,zorder=3)
    ax.plot(x,y,marker,color=color,mfc='white',mew=1.2,ms=4.6,zorder=5)

def fig2():
    tracks_file=LEGACY/'output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/tc_tracks_shanghai.pkl'
    from climada.hazard import TCTracks
    with tracks_file.open('rb') as source:
        native=pickle.load(source)
    tracks=TCTracks([track.copy(deep=True) for track in native.data])
    tracks.equal_timestep()
    tracks.calc_perturbed_trajectories(nb_synth_tracks=10,seed=54)
    top=['1956207N13145','1953219N08155','1977243N05156']
    names=['Wanda (1956)','Nina (1953)','Babe (1977)']
    member_share=read('physical/catalogue_leave_one_out').query(
        "profile=='A' and catalogue=='expanded' and start_year==1945 and scenario=='present_2023_baseline'").set_index('omitted_family')
    part=read('physical/expanded_catalogue_city').query("profile=='A' and start_year==1945")
    land=gpd.read_file(R05/'environment/resources/.local/share/cartopy/shapefiles/natural_earth/physical/ne_10m_land.shp',
                      bbox=(115,26,129,36)).clip((116,27,128,35))
    fig=figure(118)
    for i,(sid,name) in enumerate(zip(top,names)):
        ax=block(fig,[.075+i*.307,.555,.279,.337],chr(97+i),name,None)
        ax.set_facecolor('#EDF5F7')
        land.plot(ax=ax,color='#F4F2EA',edgecolor='#98A7AC',linewidth=.42)
        selected=[t for t in tracks.data if str(t.sid).startswith(sid)]
        assert len(selected)==11, (sid,len(selected))
        for t in selected:
            line,=ax.plot(t.lon,t.lat,color=INK if t.orig_event_flag else WIND,
                          lw=1.35 if t.orig_event_flag else .69,alpha=1 if t.orig_event_flag else .52,
                          zorder=5 if t.orig_event_flag else 3)
            if t.orig_event_flag:
                line.set_path_effects([patheffects.withStroke(linewidth=2.4,foreground='white')])
        ax.plot(121.47,31.23,'o',color=SEA,ms=4.1,mec='white',mew=.7,zorder=6)
        ax.set(xlim=(117,127),ylim=(27,35),xticks=[118,122,126],yticks=[28,31,34],
               xticklabels=['118° E','122° E','126° E'],yticklabels=['28° N','31° N','34° N'] if i==0 else [])
        ax.set_aspect('auto')
        ax.text(.045,.05,f"{member_share.at[sid,'fraction_total_removed']:.1%} of annual loss",transform=ax.transAxes,
                fontsize=7.4,fontweight='bold',bbox=dict(facecolor='white',edgecolor='none',pad=2))
    ax=block(fig,[.112,.13,.824,.302],'d','Expected annual loss by ensemble size')
    for seed,data in part.groupby('seed'):
        ref=seed==54
        data=data.sort_values('perturbed_members')
        ax.plot(data.perturbed_members,data.total/1e9,'-o',color=WIND if ref else '#8399A7',
                alpha=1 if ref else .78,lw=1.8 if ref else .93,ms=3.4 if ref else 2.6)
    ax.set(xlim=(7,53),xticks=[10,30,50],xlabel='Perturbed tracks per storm family',
           ylabel='Annual loss (bn 2019 CNY)',ylim=(0,None))
    ax.text(.02,.93,'Orange: seed 54     Grey: four other seeds',transform=ax.transAxes,
            fontsize=7.6,color=MUTED,va='top')
    foot(fig,'Dark line, hourly parent     Orange lines, perturbations     Blue dot, Shanghai',.08,.493)
    save(fig,2)

def fig3():
    with ZipFile(R05/'submission/R05_reviewer_reproduction.zip') as z:
        annual=pd.read_csv(z.open('input/annual_diagnostic.csv'))
        event=pd.read_csv(z.open('input/event_city.csv'))
    named=pd.read_csv(MAPS/'named.csv').query("defence=='A'")
    named=named.set_index('storm').loc[['YAGI','LEKIMA','IN-FA','MUIFA']].reset_index()
    event=event.query("catalogue=='native' and profile=='A'").set_index('event_key').loc[named.event_key]
    annual=annual.pivot(index='year',columns='profile',values='surge')
    obs=read('indices/annual_bulletin').dropna(subset=['surge_observation_cny2019'])
    wind=read('closure/observed/noaa_closure_cluster_metrics').query("catalogue=='all'")
    surge=read('closure/observed/dong_r05_hourly')
    fig=figure(131)
    ax=block(fig,[.11,.629,.515,.266],'a','Annual surge losses')
    ax.axvspan(2014.5,2023.5,color='#EDF2F5',zorder=0)
    for key,label,color,style in zip(['nodef','coastal_crest_only','full_defence'],
                                     ['A','B','C'],[A,'#5C91AA',PURPLE],LS):
        ax.plot(annual.index,annual[key]/1e9,color=color,lw=1.3,linestyle=style,label=label)
    ax.scatter(obs.year,obs.surge_observation_cny2019/1e9,c=WIND,s=15,edgecolors='white',lw=.45,zorder=6,label='Bulletin')
    ax.set(ylabel='Loss (bn 2019 CNY)',xlim=(1994,2024),ylim=(-.17,5),xticks=[1995,2000,2005,2010,2015,2020])
    ax.legend(loc='upper left',ncol=2,fontsize=7.2,handlelength=1.5,columnspacing=.75)
    ax.text(2019,4.78,'Later period',ha='center',va='top',fontsize=7,color=MUTED)
    ax=block(fig,[.735,.629,.23,.266],'b','Four later storms')
    for i,(a,b) in enumerate(zip((event.base_surge+event.interaction)/1e6,named.bulletin_event_cny2019/1e6)):
        ax.plot([a,b],[i,i],color='#AAB8BF',lw=1.15)
        ax.plot(a,i,'s',color=A,ms=4)
        ax.plot(b,i,'o',color=WIND,ms=4)
    ax.set_xscale('symlog',linthresh=.1)
    ax.set(xlim=(-.012,2800),ylim=(3.55,-.55),yticks=range(4),yticklabels=['Yagi','Lekima','In-fa','Muifa'],
           xticks=[0,1,10,100,1000],xticklabels=['0','1','10','100','1,000'],xlabel='Loss (million 2019 CNY)')
    ax=block(fig,[.117,.138,.37,.315],'c','Station wind bias')
    sites=['Hongqiao','Pudong','Shanghai 583620']
    ax.axvline(0,color=MUTED,ls='--',lw=.75)
    for i,airport in enumerate(sites):
        for off,scope,col,m in [(-.135,'72h',A,'o'),(.135,'eye_300km',WIND,'s')]:
            row=wind.query('airport==@airport and scope==@scope').iloc[0]
            gap(ax,i+off,row.bias,row.bias_p025,row.bias_p975,col,m)
    ax.set(xlim=(-6,17),ylim=(2.85,-.53),yticks=[0,1,2],yticklabels=['Hongqiao','Pudong','Shanghai\n(ISD 583620)'],
           xticks=[-5,0,5,10,15],xlabel='Model minus observed wind (m/s)')
    ax.legend(handles=[Line2D([],[],marker='o',color=A,label='72 h',mfc='white'),
                       Line2D([],[],marker='s',color=WIND,label='Centre within 300 km',mfc='white')],
              loc='lower left',fontsize=7.0,handlelength=1.3,frameon=True,
              facecolor='white',edgecolor='none',framealpha=1)
    ax=block(fig,[.618,.138,.347,.315],'d','Offshore surge during Winnie')
    series=surge.query("event_year==1997 and station=='Tanxu' and nominal_station and clock_assumption=='Asia/Shanghai'").sort_values('excel_row')
    hours=series.excel_row-series.excel_row.min()
    ax.plot(hours,series.value_observed_surge_m,color=SEA,lw=1.5,label='Tanxu observation')
    ax.plot(hours,series.value_regional_hydrodynamic_model_m,color=PURPLE,lw=1.05,ls='--',label='Dong et al. model')
    ax.plot(hours,series.r05_meteorological_m,color=WIND,lw=1.25,label='This study')
    ax.axhline(0,color=MUTED,lw=.55)
    ax.set(xlim=(0,96),xticks=[0,24,48,72,96],xlabel='Hours from start of station record',ylabel='Surge residual (m)')
    ax.legend(loc='upper right',fontsize=7.0,handlelength=1.55)
    foot(fig,'Bulletin amounts cover multiple sectors. Modelled losses cover the fixed building inventory.')
    save(fig,3)

def fig4():
    city=read('physical/catalogue_city_wide').query("profile=='A'").set_index('start_year')
    boot=read('physical/catalogue_bootstrap').query(
        "profile=='A' and scheme=='five_year_blocks' and metric=='wind_share' and district=='City' "
        "and scenario in ['hist_replay','present_2023_baseline']")
    no_wanda=read('physical/catalogue_leave_one_out').query(
        "start_year==1945 and profile=='A' and catalogue=='native' and omitted_family=='1956207N13145'").iloc[0].remaining_wind_share
    raw=read('physical/surge_scale').query(
        "start_year==1945 and profile=='A' and catalogue=='native' and surge_scale==1").iloc[0].wind_share
    seeds=read('physical/perturbation_member_count_city').query("profile=='A' and perturbed_members==10")
    fig=figure(112)
    ax=block(fig,[.192,.545,.749,.340],'a','Wind share across three historical windows')
    ax.axvspan(0,50,color='#ECF3F8',zorder=0)
    ax.axvspan(50,100,color='#FAEFE7',zorder=0)
    ax.axvline(50,color=MUTED,ls='--',lw=.75)
    ax.text(.095,.98,'Surge majority',transform=ax.transAxes,va='top',color=SEA,fontsize=7.2)
    ax.text(.60,.98,'Wind majority',transform=ax.transAxes,va='top',color=WIND,fontsize=7.2)
    for i,start in enumerate([1945,1980,1995]):
        for j,(cat,color,m) in enumerate(zip(CAT,COL,['o','s','D'])):
            b=boot.query('catalogue==@cat and start_year==@start').iloc[0]
            y=i+(j-1)*.215
            point=city.at[start,cat+'_wind_share']*100
            gap(ax,y,point,b.p025*100,b.p975*100,color,m)
    ax.set(xlim=(-1,101),ylim=(2.52,-.79),yticks=[0,1,2],yticklabels=['1945–2023','1980–2023','1995–2023'],
           xticks=np.arange(0,101,20))
    ax.legend(handles=[Line2D([],[],marker=m,color=c,label=l,mfc='white',lw=.9)
                     for m,c,l in zip(['o','s','D'],COL,CATLABEL)],loc='lower center',
              bbox_to_anchor=(.5,-.315),ncol=3,fontsize=7.4,handlelength=1.4)
    ax=block(fig,[.192,.126,.749,.190],'b','Sensitivity to one storm, surge scaling and perturbation seed')
    ax.axvline(50,color=MUTED,ls='--',lw=.75)
    for i,(label,v) in enumerate([('Native, omit Wanda',no_wanda),('Native, no surge scaling',raw)]):
        ax.plot(v*100,i,'o',mfc='white',mec=A,ms=5.1,mew=1.2)
        ax.annotate(f'{v:.1%}',(v*100,i),xytext=(7,0),textcoords='offset points',va='center')
    v=seeds.query("start_year==1995").wind_share.to_numpy()*100
    ax.plot([v.min(),v.max()],[2,2],color=WIND,lw=1.05)
    ax.plot(v,[2]*len(v),'D',mfc='white',mec=WIND,ms=4.3,mew=.95)
    ax.text(v.max()+2.5,2,f'{v.min():.1f}–{v.max():.1f}%',va='center',fontsize=7.35)
    ax.set(xlim=(-1,101),ylim=(2.53,-.53),yticks=[0,1,2],yticklabels=['Omit Wanda','No surge scaling','Five seeds, 1995–2023'],
           xticks=np.arange(0,101,20),xlabel='Wind share (%)')
    save(fig,4)

def fig5():
    city=read('physical/catalogue_city_wide').query("start_year==1945").set_index('profile')
    d=read('physical/defence_experiments_city').query("catalogue=='synth' and scenario=='present_2023_baseline'")
    fig=figure(79)
    ax=block(fig,[.115,.20,.377,.65],'a','Coastal and river contributions')
    for i,cat in enumerate(CAT):
        colors=[SEA,'#75A7BA']
        totals=city[cat+'_total']/1e6
        coast=totals.A-totals.B
        river=totals.B-totals.C
        ax.barh(i,coast,height=.50,color=colors[0],label='Coastal crest' if i==0 else None)
        ax.barh(i,river,left=coast,height=.50,color=colors[1],label='Additional river protection' if i==0 else None)
        ax.text(coast+river+4,i,f'{1-totals.C/totals.A:.1%}',va='center',fontsize=8,weight='bold')
    ax.set(ylim=(2.65,-.5),yticks=range(3),yticklabels=CATLABEL,xlim=(0,268),
           xticks=[0,50,100,150,200,250],xlabel='Avoided loss (million 2019 CNY/yr)')
    ax.grid(axis='x',color='#DDE5E8',linewidth=.55)
    ax.legend(loc='upper left',bbox_to_anchor=(-.015,-.24),ncol=2,fontsize=7.1,
              handlelength=1.15,columnspacing=.75,borderpad=0)
    ax=block(fig,[.625,.20,.34,.65],'b','Loss under imposed water levels')
    ds=d[d.design.str.startswith('water_') | d.design.eq('reference')]
    for profile,color,marker,label,style in zip('ABC',[A,SEA,PURPLE],['o','s','D'],
                     ['A  Open','B  Coast only','C  Coast and river'],LS):
        t=ds.query('profile==@profile').sort_values('imposed_level_offset_m')
        ax.plot(t.imposed_level_offset_m,t.total/1e9,color=color,marker=marker,ms=4,lw=1.25,
                ls=style,label=label,mfc='white',mew=1)
    ax.set(xlabel='Uniform water-level offset (m)',ylabel='Annual loss (bn 2019 CNY)',
           xticks=[-1,-.5,0,.5,1],ylim=(3.0,6.25))
    ax.legend(loc='upper left',fontsize=7.3,handlelength=1.8)
    save(fig,5)

def fig6():
    ranks=read('physical/catalogue_district').query(
        "profile=='C' and start_year==1945 and scenario in ['hist_replay','present_2023_baseline']")
    table=ranks.query("catalogue=='expanded'").set_index('district')
    districts=gpd.read_file(MAPS/'districts_display.geojson').to_crs(32651)
    assert set(districts.district)==set(table.index)
    river=gpd.read_file(MAPS/'river_display.geojson').query("role=='centreline'").to_crs(32651)
    palette=[['#F3E9DA','#F1C891','#DC9655','#B65831','#81362B'],
             ['#E9F0F6','#C6DCE8','#89B5CF','#4D88A8','#1C536F']]
    fig=figure(139)
    for i,(field,title,edges,labels) in enumerate([
        ('total','Absolute loss',[0,50,100,200,400,1000],['<50','50–100','100–200','200–400','≥400']),
        ('loss_per_thousand','Loss relative to exposure',[0,.17,.21,.24,.27,.31],['<0.17','0.17–0.21','0.21–0.24','0.24–0.27','≥0.27'])
    ]):
        x=.075+i*.463
        ax=block(fig,[x,.45,.394,.442],chr(97+i),title,None)
        values=districts.district.map(table[field])/(1e6 if i==0 else 1)
        indices=np.digitize(values,edges[1:-1])
        districts.plot(ax=ax,color=np.array(palette[i])[indices],edgecolor='white',linewidth=.65)
        river.plot(ax=ax,color='#648699',linewidth=.6)
        ax.set(xlim=(290000,406000),ylim=(3395000,3530000),aspect='equal')
        ax.set_axis_off()
        labels_here=[('Jinshan',321,3413,314,3403),('Pudong',378,3443,383,3429),
            ('Yangpu',359.8,3462,381,3488),('Hongkou',354,3463,328,3485),
            ('Songjiang',328,3435,313,3449),('Chongming',361,3507,380,3519)]
        for idx,(name,sx,sy,tx,ty) in enumerate(labels_here):
            ax.annotate(name,(sx*1000,sy*1000),(tx*1000,ty*1000),fontsize=7.2,ha='center',
                va='center',arrowprops={'arrowstyle':'-','color':MUTED,'lw':.48},
                path_effects=[patheffects.withStroke(linewidth=2.3,foreground='white')])
        ax.plot([292000,312000],[3520000]*2,color=INK,lw=1.15)
        ax.text(302000,3522500,'20 km',ha='center',fontsize=7.1)
        lx=fig.add_axes([x,.424,.387,.014])
        for j,color in enumerate(palette[i]):
            lx.barh(0,1,left=j,color=color,height=1)
        lx.set(ylim=(-.5,.5),xlim=(0,5),yticks=[],xticks=np.arange(5)+.5,xticklabels=labels)
        lx.tick_params(axis='x',length=0,labelsize=6.8,pad=2)
        lx.spines[['left','bottom']].set_visible(False)
        fig.text(x,.374,'Million 2019 CNY per year' if i==0 else 'Annual loss per 1,000 CNY of reconstruction value',fontsize=7.2,color=MUTED)
    for i,(field,title) in enumerate([('absolute_rank','Absolute loss rank'),('relative_rank','Exposure-relative loss rank')]):
        ax=block(fig,[.112+i*.46,.104,.34,.198],chr(99+i),title)
        selected=ranks.loc[ranks[field].le(2)].district.unique().tolist()
        colors=dict(Jinshan='#B94724',Pudong='#226395',Songjiang='#70577F',Yangpu='#2A7869',
                    Hongkou='#94671E',Minhang='#536776')
        for name in selected:
            t=ranks.query('district==@name').set_index('catalogue').loc[CAT,field]
            color=colors[name]
            ax.plot(range(3),t,'-o',color=color,ms=2.9,lw=1.1,alpha=.98)
            ax.annotate(name,(2,t.iloc[-1]),xytext=(4,2 if name in ['Yangpu','Pudong','Songjiang'] else -2 if name in ['Hongkou','Minhang','Jinshan'] else 0),textcoords='offset points',
                        color=color,va='center',fontsize=7.2,clip_on=False)
        ax.set(xlim=(-.12,2.04),ylim=(16.7,.2),yticks=[1,4,8,12,16],xticks=range(3),xticklabels=CATLABEL)
    save(fig,6)

def fig7():
    h=read('indices/history_shapley_monthly').query("branch=='dynamic_ev'")
    assoc=read('indices/historical_association').query("source=='listing' and segment=='all' and block_months==12")
    ann=read('indices/annual_bulletin').dropna(subset=['surge_observation_cny2019'])
    roll=read('indices/cri_retrospective_scores').iloc[0]
    fig=figure(108)
    ax=block(fig,[.104,.589,.396,.294],'a','Contributions to the climate index')
    for key,label,col in zip('VEHD',['Impervious cover','Population','Hazard','Damage feedback'],[WIND,SEA,A,PURPLE]):
        ax.plot(pd.to_datetime(h.date),h[key],lw=1.32,label=label,color=col)
    ax.set(ylabel='Change since June 1993 (points)',xticks=pd.to_datetime(['1995','2005','2015','2023']),
           xticklabels=['1995','2005','2015','2023'])
    ax.legend(loc='upper left',fontsize=7.1,handlelength=1.35)
    ax=block(fig,[.638,.589,.322,.294],'b','Climate index and bulletin losses')
    ax.scatter(ann.dynamic_ev_CRI_mean,ann.surge_observation_cny2019/1e6,s=22,
               color=SEA,edgecolors='white',lw=.6,zorder=4)
    ax.set_yscale('symlog',linthresh=1)
    ax.set(ylim=(-.12,4500),yticks=[0,1,10,100,1000],yticklabels=['0','1','10','100','1,000'],
           xlabel='Annual mean climate risk index',ylabel='Loss (million 2019 CNY)')
    ax.text(.94,.92,'ρ = −0.574\nn = 18 years',ha='right',va='top',transform=ax.transAxes,fontsize=7.7)
    ax=block(fig,[.165,.134,.495,.278],'c','Association of climate and housing indices')
    ax.axvline(0,color=MUTED,ls='--',lw=.65)
    for i,t in enumerate(['level','monthly_log_change','detrended']):
        for offset,key,col,m in [(-.135,'pure',SEA,'o'),(.135,'dynamic',WIND,'s')]:
            r=assoc.query('transform==@t and variant==@key').iloc[0]
            gap(ax,i+offset,r.rho,r.ci025,r.ci975,col,m)
    ax.set(xlim=(-.6,.94),ylim=(2.53,-.52),yticks=range(3),yticklabels=['Levels','Monthly log changes','Detrended'],
           xlabel='Spearman rank correlation',xticks=[-.5,0,.5,.9])
    ax.legend(handles=[Line2D([],[],color=SEA,marker='o',mfc='white',label='Price only'),
                       Line2D([],[],color=WIND,marker='s',mfc='white',label='With loss tail')],
              loc='upper center',bbox_to_anchor=(.52,-.29),ncol=2,fontsize=7.2,handlelength=1.4)
    ax=block(fig,[.766,.134,.191,.278],'d','Climate index backtest')
    ax.bar([0,1],[roll.rmse,roll.persistence_rmse],width=.57,color=[SEA,'#9BB0BB'])
    for i,v in enumerate([roll.rmse,roll.persistence_rmse]):
        ax.text(i,v+3.2,f'{v:.0f}',ha='center',fontsize=7.4)
    ax.set(ylim=(0,160),yticks=[0,50,100,150],ylabel='RMSE (index points)',xticks=[0,1],
           xticklabels=['Model','Seasonal\nbaseline'])
    save(fig,7)

def fig8():
    month=read('indices/monthly_quantiles').query("branch=='dynamic_ev' and variant=='pure' and n_paths==500 and seed==42")
    e=read('indices/endpoints').query("n_paths==500 and seed==42")
    fig=figure(107)
    for i,(index,title) in enumerate(zip(['CRI','HSI','CCHI'],
        ['Climate risk','Price-only housing stress','Joint climate and housing stress'])):
        x=.113+.46*(i%2)
        y=.57-.438*(i//2)
        ax=block(fig,[x,y,.37,.295],chr(97+i),title)
        for j,(scenario,scname,col,style) in enumerate(zip(SCEN,SCNAME,SCOLOR,LS)):
            if i==1 and j>0: continue
            t=month.query("index==@index and scenario==@scenario")
            xdate=pd.to_datetime(t.date)
            ax.fill_between(xdate,t.p10,t.p90,color=col,alpha=.12 if i!=1 else .19,lw=0)
            ax.plot(xdate,t.p50,color=col,lw=1.45,ls=style,label='Common to all scenarios' if i==1 else scname)
        ax.set(ylabel='Index points',xticks=pd.to_datetime(['2025','2035','2045','2050']),
               xticklabels=['2025','2035','2045','2050'])
        if i<2:
            ax.legend(loc='upper left',fontsize=7.0,handlelength=1.45)
    ax=block(fig,[.71,.132,.25,.295],'d','Same-year SSP5-8.5 joint contrast','x')
    choices=[('dynamic_ev','pure','Price only'),('persistent_surface_cover','pure','Fixed cover'),
             ('neutral_hazard_drift','pure','Reference drift'),('dynamic_ev','fixed','Fixed loss tail'),
             ('dynamic_ev','dynamic','Dynamic loss tail')]
    for i,(branch,variant,label) in enumerate(choices):
        value=e.query("branch==@branch and variant==@variant and scenario=='ssp585'").iloc[0].CCHI_from_sameyear_pct
        ax.barh(i,value,height=.5,color=SEA if i<3 else WIND)
        ax.text(value+1.8,i,f'{value:.1f}',va='center',fontsize=7.25)
    ax.set(ylim=(4.63,-.63),xlim=(0,77),yticks=range(5),yticklabels=[r[2] for r in choices],
           xticks=[0,20,40,60],xlabel='Above 2050 reference (%)')
    ax.tick_params(axis='y',length=0,labelsize=7.0)
    save(fig,8)

def main():
    import argparse
    import shutil
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('figures',type=int,nargs='*')
    args=p.parse_args()
    setup()
    OUT.mkdir(exist_ok=True,parents=True)
    if not args.figures or 1 in args.figures:
        for extension in ('png', 'pdf'):
            shutil.copyfile(STUDY / f'Figure_1.{extension}', OUT / f'Figure_1.{extension}')
    for number,draw in enumerate([fig2,fig3,fig4,fig5,fig6,fig7,fig8],2):
        if not args.figures or number in args.figures:
            draw()
            print('Rendered main figure',number,flush=True)

if __name__=='__main__':
    main()

