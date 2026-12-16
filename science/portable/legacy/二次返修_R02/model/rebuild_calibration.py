"""Refit the S3 training calculation and re-score the historic annual and named-event records."""
import json
import shutil
import sys
from pathlib import Path
import pandas as pd
from replay_stage import MF,MODEL,module,digest
from physical_sweep import utc,save


def main():
    start=utc()
    original=MF/"S3-direct-R01"
    out=MODEL/"results/cold/S3"
    for folder in ("calibration","annual","impact"):
        (out/folder).mkdir(parents=True,exist_ok=True)
    shutil.copyfile(original/"protocol.json",out/"protocol.json")
    train=module("s3_train",original/"calibration/model_response.py")
    train.HERE=out/"calibration"
    train.main()
    freeze=module("s3_freeze",original/"calibration/freeze.py")
    freeze.S=out;freeze.OUT=out/"calibration"
    freeze.main()
    new=json.loads((out/"parameter_decision.json").read_text(encoding="utf8"))
    old=json.loads((original/"parameter_decision.json").read_text(encoding="utf8"))
    assert {k:v for k,v in new.items() if k!="frozen_at_utc"}=={k:v for k,v in old.items() if k!="frozen_at_utc"}
    score=module("s3_score",original/"annual/score.py")
    score.HERE=out/"annual";score.DECISION=out/"parameter_decision.json"
    sys.modules["observations"].HERE=score.HERE
    score.main()
    impact=module("s3_impact",original/"impact/build_impact.py")
    impact.HERE=out/"impact"
    impact.main()
    tested=[]
    for p in sorted(out.rglob("*.csv")):
        ref=original/p.relative_to(out)
        a=pd.read_csv(p);b=pd.read_csv(ref)
        for col in list(a):
            if "sha" in col.lower() or "hash" in col.lower():
                a=a.drop(columns=col);b=b.drop(columns=col)
        pd.testing.assert_frame_equal(a,b,check_exact=True)
        tested.append(dict(file=p.relative_to(out).as_posix(),sha256=digest(p),reference=digest(ref),values_equal=True))
    save(out/"r02_receipt.json",dict(start=start,end=utc(),files=tested,parameters=new["selected_parameters"],
        strict_training_blocks=new["strict_training_blocks"],comparison="Scientific fields compared; a new dated freeze changes the decision hash."))


if __name__=="__main__":main()
