"""Reconstruct H10 fields and the synthetic families from the locked native IBTrACS snapshot."""
import json
import pickle
from pathlib import Path
import shutil
import tempfile
import numpy as np
from climada.hazard import TCTracks, Centroids, Hazard
from climada.hazard.trop_cyclone import TropCyclone
from replay_stage import ROOT, MF, MODEL, module, digest
from physical_sweep import save, utc


def run():
    start=utc()
    out=MODEL/"results/cold/wind";out.mkdir(parents=True,exist_ok=True)
    cfg=module("legacy_wind_config",ROOT/"Climate/00_config.py")
    records={Path(r["path"]).name:ROOT/r["path"] for r in json.loads((MF/"S1-direct-R01/archive_batch_inputs.json").read_text(encoding="utf8"))}
    source=next((ROOT/"data/Hazard_data").rglob("IBTrACS.WP.v04r01_old_202510.nc"))
    assert digest(source).upper()=="DA05013357E6ADFC11DAE72C5830BED602A6C2AAFC3F3C228653850BA8DEF91D"
    with tempfile.TemporaryDirectory(prefix="r02_wind_") as temp:
        path=Path(temp)/"wp.nc";shutil.copyfile(source,path)
        tracks=TCTracks.from_ibtracs_netcdf(provider="usa",basin="WP",estimate_missing=True,correct_pres=True,file_name=str(path))
    hist=TCTracks([t for t in tracks.data if np.nanmin(np.hypot(t.lat.values-cfg.SHANGHAI_CENTER_LAT,
                       t.lon.values-cfg.SHANGHAI_CENTER_LON))<cfg.TC_FILTER_RADIUS_DEG])
    assert hist.size==107
    x0,y0,x1,y1=cfg.SHANGHAI_BBOX
    step=cfg.MODEL_RESOLUTION_DEG
    lon,lat=np.meshgrid(np.arange(x0,x1+step/2,step),np.arange(y0,y1+step/2,step))
    grid=Centroids(lat=lat.ravel(),lon=lon.ravel())
    checks=[]
    for code in ("hist","synth"):
        if code=="hist":
            use=hist;name="tc_tracks_shanghai.pkl"
        else:
            use=TCTracks([x.copy(deep=True) for x in hist.data])
            use.equal_timestep()
            np.random.seed(cfg.RANDOM_SEED)
            use.calc_perturbed_trajectories(nb_synth_tracks=cfg.NB_SYNTH_TRACKS)
            name="tc_tracks_all.pkl"
        print(code,"track count",use.size,flush=True)
        with (out/name).open("wb") as f:pickle.dump(use,f)
        with records[name].open("rb") as f:originals=pickle.load(f)
        assert len(originals.data)==len(use.data)
        for a,b in zip(use.data,originals.data):
            assert a.attrs["sid"]==b.attrs["sid"]
            for field in ("time","lat","lon","max_sustained_wind","central_pressure","radius_max_wind"):
                if field=="time": np.testing.assert_array_equal(a[field].values,b[field].values)
                else: np.testing.assert_allclose(a[field].values,b[field].values,rtol=0,atol=1e-10,equal_nan=True)
        hz=TropCyclone.from_tracks(use,centroids=grid,model=cfg.TC_WIND_MODEL,max_memory_gb=cfg.MAX_MEMORY_GB)
        path=out/f"haz_TC_{code}.hdf5"
        hz.write_hdf5(str(path))
        ref=Hazard.from_hdf5(str(records[path.name]))
        assert hz.event_name==ref.event_name and ref.intensity.shape==hz.intensity.shape
        np.testing.assert_array_equal(hz.frequency,ref.frequency)
        diff=hz.intensity-ref.intensity
        maxerr=abs(diff).max()
        assert maxerr<1e-9,(code,maxerr)
        checks.append(dict(catalog=code,n=use.size,field_shape=hz.intensity.shape,sha256=digest(path),
                      reference_sha256=digest(records[path.name]),track_fields_matched=6,track_sha256=digest(out/name),
                      frequency_sum=float(hz.frequency.sum()),max_abs_wind_error_m_s=float(maxerr)))
        print(code,"reconciled",checks[-1],flush=True)
    save(out/"r02_receipt.json",dict(start=start,end=utc(),input_sha256=digest(source),seed=cfg.RANDOM_SEED,
         perturbations_per_parent=cfg.NB_SYNTH_TRACKS,model="CLIMADA H10",files=checks))


if __name__=="__main__":
    run()
