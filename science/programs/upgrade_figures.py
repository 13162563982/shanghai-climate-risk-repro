"""Render the eight numbered figures from the upgraded calculations."""
from argparse import ArgumentParser
from pathlib import Path
import sys
import shutil

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from physical import REVISION

ROOT=REVISION/"model_upgrade"
EDITOR=REVISION/"复核与图件提升/提升版/programs/editorial"
sys.path.insert(0,str(EDITOR))
import publication_figures as original
from publication_figures import A, B, WIND, SEA, PALE, INK, MUTED, SCOLOR, COL, figure, block, foot, gap


def plot_districts(work,out):
    import geopandas as gpd
    rank=pd.read_csv(work/"tables/district.csv").query(
        "method=='primary' and start_year==1945 and profile=='C' and ((catalogue!='expanded') or (seed==54 and perturbed_members==10)) and scenario in ['hist_replay','present_2023_baseline']")
    data=rank.query("catalogue=='expanded'").set_index("district")
    shape=gpd.read_file(original.MAPS/"districts_display.geojson").to_crs(32651)
    river=gpd.read_file(original.MAPS/"river_display.geojson").query("role=='centreline'").to_crs(32651)
    fig=figure(140)
    for i,(key,title,cmap,scaling,axis_label) in enumerate([
        ("total","Absolute annual loss","YlOrBr",1e6,"Million 2019 CNY per year"),
        ("loss_per_thousand","Exposure-relative annual loss","PuBu",1.,"Per 1,000 CNY of reconstruction value")]):
        x=.05+.49*i
        ax=block(fig,[x,.46,.40,.42],chr(97+i),title,None)
        z=shape.copy()
        z["loss"]=z.district.map(data[key])/scaling
        lo,hi=0.,z.loss.max()
        z.plot(column="loss",cmap=cmap,vmin=lo,vmax=hi,ax=ax,edgecolor="white",linewidth=.6)
        river.plot(ax=ax,color="#4E697A",lw=.55)
        ax.set(xlim=(290000,407000),ylim=(3395000,3530000),aspect="equal")
        ax.set_axis_off()
        for name in data[key].nlargest(2).index:
            mark=z[z.district==name].geometry.representative_point().iloc[0]
            shift={"Yangpu":(29,15),"Hongkou":(-27,15),"Pudong":(9,-10),"Minhang":(-15,-10)}
            ax.annotate(name,(mark.x,mark.y),xytext=shift.get(name,(0,0)),textcoords="offset points",
                        fontsize=7,ha="center",va="center",
                        arrowprops={"arrowstyle":"-","color":INK,"linewidth":.55},
                        path_effects=[original.patheffects.withStroke(linewidth=2.6,foreground="white")])
        ax.plot([292000,312000],[3520000]*2,color=INK,lw=1.)
        ax.text(302000,3522500,"20 km",ha="center",fontsize=7.0)
        cax=fig.add_axes([x+.012,.435,.37,.014])
        cb=fig.colorbar(plt.cm.ScalarMappable(norm=plt.Normalize(lo,hi),cmap=cmap),cax=cax,orientation="horizontal")
        cb.ax.tick_params(labelsize=6.8)
        cb.ax.set_xlabel(axis_label,fontsize=7.1)
    for i,(key,title) in enumerate([("absolute_rank","Absolute loss rank"),("relative_rank","Exposure-relative rank")]):
        ax=block(fig,[.11+.48*i,.103,.325,.19],chr(99+i),title)
        selected=rank.loc[rank[key].le(2),"district"].unique().tolist()
        palette=plt.get_cmap("Dark2")
        for j,name in enumerate(selected):
            t=rank.loc[rank.district.eq(name)].set_index("catalogue").loc[original.CAT,key]
            color=palette(j)
            ax.plot(range(3),t,"-o",color=color,lw=1.3,ms=3,label=name)
        ax.set(ylim=(16.7,.2),yticks=[1,4,8,12,16],xticks=range(3),xticklabels=original.CATLABEL)
        ax.legend(loc="upper center",bbox_to_anchor=(.5,-.24),fontsize=6.8,ncol=2,columnspacing=.5)
    original.save(fig,6)


def render(work,edition):
    original.OUT=edition/"manuscript/figures"
    original.OUT.mkdir(parents=True,exist_ok=True)
    original.setup()
    rawsave=original.save
    def save(fig,n):
        for ax in fig.axes:
            for spine in ax.spines.values():spine.set_linewidth(1.)
            for x in ax.lines:
                if x.get_linewidth()<1:x.set_linewidth(1.)
            for x in (*ax.xaxis.get_gridlines(),*ax.yaxis.get_gridlines()):
                x.set_linewidth(1.)
                x.set_color("#EAF0F2")
            ax.tick_params(width=1.)
        rawsave(fig,n)
    FIGURE1_SOURCE=ROOT/"finalization/maps/figure1_open_terrain"
    for extension,source in (("png","Shanghai_coastal_atlas.png"),("pdf","Shanghai_coastal_atlas.pdf")):
        shutil.copyfile(FIGURE1_SOURCE/source,original.OUT/f"Figure_1.{extension}")
    city=pd.read_csv(work/"tables/city.csv")
    boot=pd.read_csv(work/"tables/bootstrap.csv")
    family=pd.read_csv(work/"tables/family_leave_one.csv")
    rank=pd.read_csv(work/"tables/district.csv")
    def reference(d):
        return d.query("((catalogue!='expanded') or (seed==54 and perturbed_members==10)) and scenario in ['hist_replay','present_2023_baseline']")
    mapping={
        "physical/catalogue_leave_one_out":reference(family),
        "physical/expanded_catalogue_city":city.query("method=='primary' and catalogue=='expanded' and scenario=='present_2023_baseline'"),
        "physical/catalogue_district":reference(rank.query("method=='primary'")),
    }
    old_reader=original.read
    def read(name):
        if name in mapping:
            return mapping[name].copy()
        if name.startswith("indices/"):
            return pd.read_csv(work/(name+".csv"))
        return old_reader(name)
    original.read=read
    # Keep the ensemble-size legend outside the data in every seed combination.
    def export(fig,n):
        if n==2:
            ax=fig.axes[-1]
            for label in list(ax.texts):
                if "seed 54" in label.get_text():
                    label.set_position((.98,.10))
                    label.set_ha("right")
                    label.set_text("Seed 54 in orange, other seeds in grey")
        save(fig,n)
    original.save=export
    # Load the frozen simulated tracks directly. The old seed-dependent call is unnecessary.
    import inspect
    source=inspect.getsource(original.fig2)
    replacement="""def fig2():
    with (WIND_STORE/'n10_s54/tracks.pkl').open('rb') as stream:
        tracks=pickle.load(stream)
    """
    original.WIND_STORE=work/'winds'
    exec(replacement+source[source.index('top='):],original.__dict__)
    original.fig2()
    # Station evidence and matched river inundation. Plot distinct units in each panel.
    wind=pd.read_csv(ROOT/"wind/wind_scores.csv").query("stage=='new_geography' and factor==1")
    water=pd.read_csv(ROOT/"water/site_residual_scores.csv")
    two_d=pd.read_csv(ROOT/"water/pudong_river_only_90m_cells.csv")
    fig=figure(160)
    ax=block(fig,[.14,.72,.31,.18],"a","Wind-field errors on newer stations")
    candidates=["USA_H10_pressure_vmax","USA_H10_reported_vmax","USA_H08"]
    s=wind.set_index("candidate").loc[candidates]
    for shift,k,colour,label in [(-.16,"peak_mae_ms",WIND,"Peak MAE"),(.16,"rmse_in_range_ms",SEA,"In-range RMSE")]:
        ax.bar(np.arange(3)+shift,s[k],width=.30,color=colour,label=label)
    ax.set(ylabel="Wind error (m/s)",xticks=range(3),xticklabels=["H10\npressure","H10\nreported","H08"],ylim=(0,13))
    ax.legend(loc="upper center",ncol=2,fontsize=7,handlelength=1,columnspacing=.9)
    ax=block(fig,[.59,.72,.34,.18],"b","Yagi airport peak reports")
    ax.bar([-.17,.83],[10,13],width=.31,color=SEA,label="Sustained wind")
    ax.bar([.17,1.17],[16,18],width=.31,color=WIND,label="Gust")
    ax.axhline(25.7,color=A,ls="--",lw=.8)
    ax.annotate("25.7 m/s onset",(1.40,25.7),xytext=(0,3),textcoords="offset points",ha="right",fontsize=7)
    ax.set(xlim=(-.45,1.45),ylim=(0,31),ylabel="Peak wind (m/s)",xticks=[0,1],xticklabels=["Hongqiao","Pudong"])
    ax.legend(loc="upper left",bbox_to_anchor=(-.02,.79),fontsize=6.6,ncol=2,handlelength=.85,columnspacing=.7)
    ax=block(fig,[.14,.42,.31,.18],"c","Error against de-tided records")
    for shift,key,colour,label in [(-.22,"regional_meteorological_m",SEA,"Regional"),
                                  (0,"scalar_stage_m",B,"Site scalar"),(.22,"meteorological_m",WIND,"Site directional")]:
        points=water[water.comparison.eq(key)].sort_values("sid")
        ax.bar(np.arange(len(points))+shift,points.rmse_m,width=.2,color=colour,label=label)
    ax.set(ylim=(0,.86),yticks=[0,.2,.4,.6,.8],xticks=[0,1],xticklabels=["In-fa","Muifa"],ylabel="Water-level RMSE (m)")
    ax.legend(fontsize=6.8)
    ax=block(fig,[.59,.42,.34,.18],"d","Common river-inlet stress test")

    connected="connected_hydrostatic_peak_depth_m"
    anuga="routed_peak_depth_m"
    ax.scatter(two_d[connected],two_d[anuga],color=SEA,alpha=.38,s=7,lw=0)
    m=max(two_d[[connected,anuga]].max())+.10
    ax.plot([0,m],[0,m],color=A,ls="--",lw=.8)
    ax.set(xlim=(-.02,m),ylim=(-.02,m),xlabel="Connected peak depth (m)",ylabel="ANUGA peak depth (m)")
    ax=block(fig,[.14,.12,.80,.18],"e","Reported and modelled annual surge loss")
    status=pd.read_csv(REVISION/"results/closure/damage/annual_observation_status.csv").set_index("year")
    model=(pd.read_parquet(work/"loss/event_native.parquet")
           .query("method=='primary' and scenario_id=='hist_replay' and profile=='nodef'")
           .assign(surge=lambda d:d.base_surge+d.interaction)
           .groupby("year").surge.sum().reindex(range(1995,2024),fill_value=0.))
    years=np.arange(1995,2024)
    observed=status.reindex(years).reported_surge_2019_CNY
    ax.axvspan(2014.5,2023.5,color="#EDF2F5",zorder=0)
    ax.plot(years,model/1e6,color=A,lw=1.2,marker="o",markersize=2.5,
            label="Four-use model, open profile",zorder=3)
    positive=observed.gt(0)
    zero=observed.eq(0)
    ax.scatter(years[positive],observed[positive]/1e6,s=19,marker="D",color=WIND,
               edgecolors="white",linewidths=.35,label="Positive bulletin amount",zorder=5)
    ax.scatter(years[zero],np.zeros(int(zero.sum())),s=21,marker="s",facecolors="white",
               edgecolors=WIND,linewidths=.9,label="Bulletin zero",zorder=6)
    ax.set_yscale("symlog",linthresh=.1,linscale=.8)
    ax.set(xlim=(1994.5,2023.5),ylim=(-.16,3600),xticks=[1995,2000,2005,2010,2015,2020],
           ylabel="Million 2019 CNY",xlabel="Year",
           yticks=[0,.1,1,10,100,1000],yticklabels=["0","0.1","1","10","100","1,000"])
    handles,labels=ax.get_legend_handles_labels()
    fig.legend(handles,labels,loc="lower center",bbox_to_anchor=(.53,.009),ncol=3,
               fontsize=7,frameon=False,handlelength=1.5,columnspacing=1.4)
    fig.text(.936,.326,f"{int(observed.isna().sum())} years without an amount",
             ha="right",va="top",fontsize=7,color=MUTED)
    save(fig,3)

    fig=figure(114)
    ax=block(fig,[.25,.59,.63,.26],"a","Catalogue and historical window","x")
    sel=reference(boot).query("profile=='A' and scheme=='five_year_blocks' and metric=='wind_share'")
    for i,start in enumerate((1945,1980,1995)):
        for j,cat in enumerate(original.CAT):
            point=sel.query("start_year==@start and catalogue==@cat").iloc[0]
            avg=reference(city).query("method=='primary' and start_year==@start and catalogue==@cat and profile=='A'").iloc[0].wind_share
            gap(ax,i+(.18*(j-1)),100*avg,100*point.p025,100*point.p975,COL[j],["o","s","D"][j])
    ax.axvline(50,color=A,lw=.7,ls="--")
    ax.set(xlim=(0,100),ylim=(2.49,-.45),yticks=range(3),yticklabels=["1945–2023","1980–2023","1995–2023"],xlabel="Wind share of modelled total loss (%)")
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([0],[0],marker=m,color=c,mfc="white",label=l) for m,c,l in zip(["o","s","D"],COL,original.CATLABEL)],
              loc="upper center",bbox_to_anchor=(.51,1.56),ncol=3,fontsize=7)
    ax=block(fig,[.25,.12,.63,.29],"b","Model sensitivity for 1980–2023","x")
    # The legacy curves in tables/city.csv also activate runoff and coupling.
    # Table 9 instead compares the curves with both adjustments switched off.
    condition=[("connected",25.7,"Tu","Shanghai, connected"),
               ("connected",28.5,"Tu","Higher wind onset"),
               ("connected",25.7,"legacy_scaled","Legacy 0.176, connected"),
               ("connected",25.7,"legacy_unscaled","Legacy unscaled, connected"),
               ("legacy",25.7,"Tu","Shanghai, legacy inundation"),
               (None,None,None,"Site setup and paired tide")]
    factorial=pd.read_csv(work/"factorial/city.csv").query("start_year==1980")
    tide=reference(city).query("profile=='A' and start_year==1980 and method=='paired_offshore_tide'")
    for i,(propagation,onset,curve,label) in enumerate(condition):
        rows=tide if propagation is None else factorial.loc[
            (factorial.propagation==propagation)&(factorial.onset==onset)&(factorial.curve==curve)]
        t=rows.set_index("catalogue",verify_integrity=True).loc[["native","expanded"]]
        x=t.wind_share.to_numpy()*100
        np.testing.assert_allclose(x,100*t.wind/t.total,rtol=1e-9)
        ax.plot(x,[i,i],color=B,lw=1)
        for value,color,marker in zip(x,(COL[0],COL[2]),("o","D")):
            ax.scatter(value,i,edgecolors=color,facecolors="white",marker=marker,s=16,linewidths=1,zorder=3)
    ax.axvline(50,color=A,lw=.7,ls="--")
    ax.set(xlim=(0,100),ylim=(len(condition)-.5,-.5),yticks=np.arange(len(condition)),
           yticklabels=[x[-1] for x in condition],xlabel="Wind share (%)")
    save(fig,4)

    fig=figure(85)
    data=reference(city).query("catalogue=='expanded' and start_year==1945")
    ax=block(fig,[.13,.25,.31,.55],"a","Reference annual loss")
    profile=data.query("method=='primary'").set_index("profile").loc[list("ABC")]
    ax.bar(list("ABC"),profile.wind/1e9,color=WIND,label="Wind")
    ax.bar(list("ABC"),profile.surge/1e9,bottom=profile.wind/1e9,color=SEA,label="Attributed surge")
    ax.set(ylabel="Annual loss (bn 2019 CNY)",xlabel="Defence profile")
    ax.legend(loc="upper center",ncol=2,fontsize=7,handlelength=.95)
    ax.set_ylim(0,1.25*profile.total.max()/1e9)
    ax=block(fig,[.59,.25,.34,.55],"b","Residual surge under stage offsets")
    keys=["stage_lower_1m","primary","stage_higher_0p5m","stage_higher_1m"]
    for i,p in enumerate("ABC"):
        z=data.query("profile==@p").set_index("method").loc[keys]
        ax.plot([-1,0,.5,1],z.surge/1e6,"-o",linewidth=1.3,markersize=3,color=SCOLOR[i],label=p)
    ax.set(xlabel="Imposed water-level offset (m)",ylabel="Annual surge loss (million 2019 CNY)",xticks=[-1,0,.5,1])
    ax.legend(loc="upper left",ncol=3,fontsize=7)
    save(fig,5)
    # Reuse the validated district geometry with dynamic class boundaries.
    # District panels are produced by the R06 map workflow.
    # The previous climate figure hard-coded the older observed-loss correlation.
    # Plot all diagnostic values from the recomputed tables here.
    h=read("indices/history_shapley_monthly").query("branch=='dynamic_ev'")
    an=read("indices/annual_bulletin").dropna(subset=["surge_observation_cny2019"])
    scores=read("indices/cri_retrospective_scores").iloc[0]
    assoc=read("indices/historical_association").query("source=='listing' and segment=='all' and block_months==12")
    fig=figure(110)
    ax=block(fig,[.116,.61,.35,.26],"a","Historical index contributions")
    for key,label,color in zip("VEHD",["Impervious cover","Population","Hazard","Damage feedback"],[WIND,SEA,A,"#735781"]):
        ax.plot(pd.to_datetime(h.date),h[key],lw=1.2,label=label,color=color)
    ax.legend(loc="upper left",fontsize=7)
    ax.set(ylabel="Change from June 1993 (points)")
    ax=block(fig,[.62,.61,.31,.26],"b","Bulletin loss versus index")
    ax.scatter(an.dynamic_ev_CRI_mean,an.surge_observation_cny2019/1e6,color=SEA,s=12)
    ax.set_yscale("symlog",linthresh=1.)
    ax.set(xlabel="Annual mean climate risk index",ylabel="Loss (million 2019 CNY)")
    rho=an.dynamic_ev_CRI_mean.corr(an.surge_observation_cny2019,method="spearman")
    ax.text(.96,.92,f"ρ = {rho:.3f}\nn = {len(an)} years",transform=ax.transAxes,ha="right",va="top",fontsize=7)
    ax=block(fig,[.21,.14,.34,.26],"c","Climate and housing stress association","x")
    for i,t in enumerate(("level","monthly_log_change","detrended")):
        for off,k,color,marker in [(-.14,"pure",SEA,"o"),(.14,"dynamic",WIND,"s")]:
            r=assoc.query("transform==@t and variant==@k").iloc[0]
            gap(ax,i+off,r.rho,r.ci025,r.ci975,color,marker)
    ax.axvline(0,color=A,lw=.7,ls="--")
    ax.set(ylim=(2.5,-.5),yticks=range(3),yticklabels=["Levels","Log changes","Detrended"],
           xlabel="Spearman rank correlation",xlim=(-.8,1.0))
    ax.legend(handles=[Line2D([0],[0],marker="o",color=SEA,mfc="white",label="Price only"),
                       Line2D([0],[0],marker="s",color=WIND,mfc="white",label="Dynamic loss tail")],
              loc="upper center",bbox_to_anchor=(.48,-.35),ncol=2,fontsize=6.8)
    ax=block(fig,[.72,.14,.21,.26],"d","Rolling index evaluation")
    bars=ax.bar([0,1],[scores.rmse,scores.persistence_rmse],width=.55,color=[SEA,B])
    ax.bar_label(bars,fmt="%.1f",fontsize=7,padding=3)
    ax.set(ylim=(0,1.20*max(scores.rmse,scores.persistence_rmse)),ylabel="RMSE (index points)",xticks=[0,1],
           xticklabels=["Model","Seasonal\npersistence"])
    save(fig,7)
    original.fig8()


if __name__=="__main__":
    p=ArgumentParser()
    p.add_argument("--work",type=Path,default=ROOT/"run")
    p.add_argument("--edition",type=Path,default=ROOT/"edition")
    args=p.parse_args()
    render(args.work,args.edition)
