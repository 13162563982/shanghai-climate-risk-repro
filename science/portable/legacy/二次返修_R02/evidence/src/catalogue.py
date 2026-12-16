"""Measure alternate operational-track coverage on the sealed IBTrACS release."""
import tempfile
import shutil
import numpy as np
import pandas as pd
from netCDF4 import Dataset, chartostring
from climada.hazard import TCTracks
from common import ROOT, STAGES, OUT, table, write_json, digest

SOURCE = ROOT / "data/Hazard_data/WP台风数据/IBTrACS.WP.v04r01_old_202510.nc"


def main():
    registry = pd.read_csv(STAGES / "S3-direct-R01/catalog/catalog_events.csv")
    hist = registry[registry.catalog == "hist"].set_index("event_key")
    years = range(1945, 2026)
    with Dataset("snapshot", memory=SOURCE.read_bytes()) as ds:
        ids = chartostring(ds["sid"][:])
        names = chartostring(ds["name"][:])
        season = ds["season"][:].filled(-1)
        points = {}
        for agency in ("usa", "cma", "consensus"):
            prefix = agency + "_" if agency != "consensus" else ""
            lat = ds[prefix + "lat"][:].astype(float).filled(np.nan)
            lon = ds[prefix + "lon"][:].astype(float).filled(np.nan)
            rr = np.hypot(lat - 31.23, lon - 121.47)
            m = np.min(np.where(np.isfinite(rr), rr, np.inf), axis=1)
            n = (rr < 3.).sum(axis=1)
            points[agency] = (np.where(np.isfinite(m), m, np.nan), n)
    operational = {}
    with tempfile.TemporaryDirectory() as tmp:
        p = shutil.copyfile(SOURCE, str(__import__("pathlib").Path(tmp) / "wp.nc"))
        for agency in ("usa", "cma"):
            tracks = TCTracks.from_ibtracs_netcdf(provider=agency, basin="WP", estimate_missing=True, correct_pres=True, file_name=p)
            kept = {}
            for t in tracks.data:
                d = np.hypot(np.asarray(t.lat)-31.23, np.asarray(t.lon)-121.47)
                if np.any(d < 3):
                    kept[str(t.attrs["sid"])] = float(np.nanmin(d))
            operational[agency] = kept
    assert set(hist.index) == set(operational["usa"]), (len(hist),len(operational["usa"]),set(hist.index)^set(operational["usa"]))
    data = []
    for i, (sid, yr) in enumerate(zip(ids,season)):
        if yr not in years: continue
        row = dict(sid=str(sid), season=int(yr), storm=str(names[i]), archived_sid=sid in hist.index)
        for a, (m,n) in points.items():
            row[a+"_raw_min_deg"]=m[i];row[a+"_raw_n_in_3deg"]=int(n[i])
        for a, sid_map in operational.items():
            row[a+"_operational"]=sid in sid_map
            row[a+"_operational_min_deg"]=sid_map.get(sid,np.nan)
        if row["archived_sid"] or row["cma_operational"] or any(row[k] for k in row if k.endswith("_n_in_3deg")):data.append(row)
    d=table("catalogue_agency_event_crosswalk.csv",data)
    bands={"1945–2025":d,"1995–2023":d[d.season.between(1995,2023)]}
    rows=[]
    for label,x in bands.items():
        duration=81 if label.startswith("1945") else 29
        for key, mask in (("USA",x.usa_operational),("CMA",x.cma_operational),("union",x.usa_operational | x.cma_operational),("CMA_only",~x.usa_operational & x.cma_operational),("USA_only",x.usa_operational & ~x.cma_operational)):
            n=int(mask.sum()); rows.append(dict(years=label,catalogue=key,parents=n,parent_year_frequency=n/duration,expected_11_member_sum=11*n/(11*duration)))
    table("catalogue_agency_frequencies.csv",rows)
    write_json(OUT/"catalogue_verification.json",dict(source=SOURCE.relative_to(ROOT).as_posix(),source_sha256=digest(SOURCE),check="USA SID set equal to all 107 frozen historical parents",seasons=[1945,2025],centre=[31.23,121.47],radius_deg=3,frequency_note="Fixed 81-year normalization applies to frozen branch; alternative rates also depend on agency coverage, observations and wind averaging conventions. Raw-coordinate comparisons include fixes discarded by the CLIMADA conversion. Union deduplicated by SID."))
    print(pd.DataFrame(rows).to_string(index=False))


if __name__=="__main__": main()
