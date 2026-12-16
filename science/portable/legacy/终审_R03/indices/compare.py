"""Compare independently produced scientific fields, including every published index endpoint."""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from model_io import HERE,OUT,digest,store_csv,write_json


def compare(ref,other,out):
    files=[p.relative_to(ref) for p in ref.glob("cases/*/*/endpoints.csv")]
    for name in ["monthly_quantiles.csv","historical_indices.csv","observed_association.csv","conditional_parameters.csv"]:
        files.extend(p.relative_to(ref) for p in ref.glob("cases/*/central/"+name))
    for name in ["housing_rolling_scores.csv","housing_fixed_18.csv","cri_hindcast_folds.csv","cri_hindcast_origins.csv","cri_hindcast_scores.csv",
                 "regional_river_index_endpoints.csv","nbs_price_release_dates.csv","population_vintage_contrast.csv","table9_summary.csv",
                 "sweep_endpoints.csv","paired_seed_stability.csv","asof_ssp585_contrasts.csv","saturation.csv",
                 "track_vintage_by_parent.csv","track_vintage_event_wind.csv","pandemic_parameter_control.csv",
                 "dependence_window_controls.csv","index_isolation_checks.csv","dated_NBS_housing_scores.csv","dated_NBS_origins.csv"]:
        files.append(Path(name))
    comparisons=[]
    for rel in sorted(files):
        a,b=ref/rel,other/rel
        left=pd.read_csv(a,float_precision="round_trip");right=pd.read_csv(b,float_precision="round_trip")
        if left.shape!=right.shape or list(left)!=list(right):raise ValueError(f"Schema mismatch {rel}")
        largest=0.
        for c in left:
            x,y=left[c],right[c]
            if x.dtype.kind in "fiu" and y.dtype.kind in "fiu":
                if x.dtype.kind in "iu" and y.dtype.kind in "iu":np.testing.assert_array_equal(x,y)
                else:
                    limit=0.001 if ("EAL_" in c or "eal_2050" in c) else 1e-8
                    np.testing.assert_allclose(x,y,rtol=1e-12,atol=limit,equal_nan=True,err_msg=f"{rel}:{c}")
                delta=abs(x-y).max()
                if pd.notna(delta):largest=max(largest,float(delta))
            else:pd.testing.assert_series_equal(x,y,check_dtype=False)
        comparisons.append(dict(file=rel.as_posix(),rows=len(left),byte_equal=digest(a)==digest(b),max_abs_delta_across_mixed_units=largest,
                                verified_fields=len(left.columns),reference_sha256=digest(a),independent_sha256=digest(b)))
    frame=pd.DataFrame(comparisons)
    store_csv(frame,out/"independent_scientific_match.csv")
    write_json(out/"independent_scientific_match.json",dict(files_checked=len(frame),rows_checked=int(frame.rows.sum()),
        exact_bytes=int(frame.byte_equal.sum()),status="PASS",
        comparison="All discrete fields exact. Numerical fields reltol=1e-12; abstol=1e-8 in native units except EAL: 0.001 CNY.",
        excluded="Receipts include runtime metadata and runtime-dependent signatures; raw rows of the licensed listing series remain private."))


if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--reference",type=Path,default=OUT);ap.add_argument("--other",type=Path,required=True)
    ap.add_argument("--out",type=Path,default=HERE/"verification")
    args=ap.parse_args();compare(args.reference,args.other,args.out)
