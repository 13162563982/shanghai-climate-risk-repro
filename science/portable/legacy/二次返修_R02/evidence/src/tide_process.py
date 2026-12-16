"""Extract the observable de-tided traces; time-match a diagnostic regional model extension."""
import importlib.util
from pathlib import Path
import pickle
from types import SimpleNamespace
import numpy as np
import pandas as pd
from PIL import Image
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from common import ROOT, STAGES, OUT, table, write_json, digest


def rgb_read(a, column, top, bottom, y0, pixels_per_m):
    vals=[]
    for col in range(column-1,column+2):
        pix=a[top:bottom+1,col].astype(float)
        r,g,b=pix.T
        hits=np.flatnonzero((b>1.2*r)&(b>1.2*g)&(r<190))+top
        if len(hits) and np.ptp(hits)<=8:
            vals.extend(hits)
            if col==column:center=float((y0-np.median(hits))/pixels_per_m)
    if not vals or "center" not in locals():return None
    return center,(y0-max(vals)-1)/pixels_per_m,(y0-min(vals)+1)/pixels_per_m


def main():
    S1=STAGES/"S1-direct-R01"; A08=STAGES/"S1-T01-T03-A08"
    f=A08/"subtasks/T03/tested_code/climate_functions.py"
    spec=importlib.util.spec_from_file_location("sealed_s1_functions",f);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    cfg=A08/"candidate_code/Climate/00_config.py"
    spec=importlib.util.spec_from_file_location("sealed_s1_config",cfg);c=importlib.util.module_from_spec(spec);spec.loader.exec_module(c)
    pars=[c.RMAX_DEFAULT_KM,c.HOLLAND_B_DEFAULT,c.RHO_WATER,c.G,c.CD_MAX,c.FETCH_RMAX_FACTOR,c.RHO_AIR,c.L_SHELF_M,c.H_SHELF_M]
    tfile=ROOT/"output_archive/boundary_official_A_20261016_230820/Climate/output/intermediate/tc_tracks_shanghai.pkl"
    with tfile.open("rb") as h:tracks={t.sid:t for t in pickle.load(h).data}
    water=pd.read_csv(A08/"subtasks/T03/normalized_event_twl_hist.csv").query("scenario_id=='baseline_physical' and SLA_policy=='outside_zero'").set_index("event_key")
    figs=[(2021,7,"芦潮港","Luchaogang","2021197N17135",247,587,879,26.5,838,900,"2021-07-24"),(2022,17,"黄浦公园","Huangpu Park","2022247N26147",222,615,750,37.,676,774,"2022-09-13")]
    fig,axes=plt.subplots(2,1,figsize=(8.1,6.2))
    allrows=[];summary=[]
    old=pd.read_csv(S1/"T07/same_hour_chart_readings.csv").set_index("event_key")
    for ax,(year,num,station,en,sid,x0,x1,y0,pix,top,btm,start) in zip(axes,figs):
        source=S1/"T07/sources"/f"{year}_fig{num}_preview.png"
        a=np.asarray(Image.open(source).convert("RGB"));assert a.shape[:2]==(1100,806)
        tr=tracks[sid]; start=pd.Timestamp(start,tz="Asia/Shanghai")
        records=[];keep_model=[]
        times=pd.DatetimeIndex(tr.time.values,tz="UTC")
        # Each track slice is evaluated at the same regional coordinate and physical constants;
        # compare the original closest instant exactly to the sealed event result.
        for i,u in enumerate(times):
            hour=(u.tz_convert("Asia/Shanghai")-start).total_seconds()/3600
            if hour<0 or hour>72:continue
            take=tr.isel(time=slice(i,i+1))
            z=mod.compute_surge_for_tracks(SimpleNamespace(data=[take]),31.23,121.47,*pars)
            val=z.iloc[0];keep_model.append(dict(hour=hour,weather_m=float(val["S_IB_m"]+val["S_wind_m"]),plus_sla_m=float(val["S_IB_m"]+val["S_wind_m"]+water.loc[sid,"SLA_used_m"])))
        model=pd.DataFrame(keep_model).set_index("hour")
        ih=float(old.loc[sid,"hour_from_axis_origin"])
        assert abs(model.loc[ih,"plus_sla_m"]-water.loc[sid,"TWL_m"])<1e-7,(sid,model.loc[ih,"plus_sla_m"],water.loc[sid,"TWL_m"])
        for hour in range(73):
            col=int(round(x0+(x1-x0)*hour/72))
            observed=rgb_read(a,col,top,btm,y0,pix)
            t=start+pd.Timedelta(hours=hour)
            r=dict(year=year,sid=sid,station=station,plot_local_hour=hour,local_time=t,utc=t.tz_convert("UTC"),digitized_station_detided_m=observed[0] if observed else np.nan,
                   digitization_low_m=observed[1] if observed else np.nan,digitization_high_m=observed[2] if observed else np.nan,regional_meteorological_m=np.nan,regional_plus_monthly_sla_m=np.nan,
                   digitization_source=source.relative_to(ROOT).as_posix())
            if hour in model.index:r.update(regional_meteorological_m=model.loc[hour,"weather_m"],regional_plus_monthly_sla_m=model.loc[hour,"plus_sla_m"])
            records.append(r)
        d=pd.DataFrame(records);cmp=d.dropna(subset=["regional_plus_monthly_sla_m","digitized_station_detided_m"])
        assert abs(d.loc[d.plot_local_hour==ih,"digitized_station_detided_m"].iat[0]-old.loc[sid,"matched_observed_m"])<1e-8
        diff=cmp.regional_plus_monthly_sla_m-cmp.digitized_station_detided_m
        summary.append(dict(event=sid,station=station,hourly_chart_values=d.digitized_station_detided_m.count(),model_matched_n=len(diff),closest_hour=ih,
                            digitised_model_original_at_closest_m=water.loc[sid,"TWL_m"],mean_difference_m=diff.mean(),MAE_m=diff.abs().mean(),RMSE_m=np.sqrt((diff**2).mean()),source_sha256=digest(source),
                            scope="regional weather+monthly SLA at same UTC as de-tided station curve, native track time only; station-to-region support and residual monthly background differ; not a formal gauge-accuracy score"))
        ax.plot(d.plot_local_hour,d.digitized_station_detided_m,color="#1e5485",label="Station de-tided trace")
        ax.fill_between(d.plot_local_hour,d.digitization_low_m,d.digitization_high_m,color="#1e5485",alpha=.15)
        ax.plot(model.index,model.plus_sla_m,"o-",ms=3,color="#bd5725",label="Regional model at track times")
        ax.axvline(ih,color=".45",ls=":",label="Original closest approach")
        ax.set(title=f"{year} {en}",ylabel="m",xlabel=f"Hours from {start.date()} 00:00 (UTC+8)",xlim=(0,72))
        allrows.extend(records)
    axes[0].legend(fontsize=8);fig.tight_layout();fig.savefig(OUT/"de_tided_surge_process.png",dpi=180);plt.close(fig)
    table("de_tided_surge_hourly_trace.csv",allrows);table("de_tided_surge_process_diagnostics.csv",summary)
    write_json(OUT/"surge_process_method.json",dict(algorithm="Trace the purple de-tided curve in the 2021/2022 Ministry of Natural Resources bulletin. Record integer chart hours with identifiable line centre, pixel-line bounds and one pixel y uncertainty. Domain-limited hourly reads are diagnostics. Independently evaluate locked S1 IB and wind setup formulas at every original IBTrACS track time at Shanghai's frozen representative location; include the sealed event monthly SLA. No model interpolation; original nearest-instant estimates and the existing digitized readings checked exactly.",function_sha256=digest(f),config_sha256=digest(cfg),observed_peak_note="The chart is rasterized and reported at hourly points; authoritative peak values remain the report tables.",not_used_to_fit=True))
    print(pd.DataFrame(summary)[["station","hourly_chart_values","model_matched_n","MAE_m","RMSE_m"]].to_string(index=False))

if __name__=="__main__":main()
