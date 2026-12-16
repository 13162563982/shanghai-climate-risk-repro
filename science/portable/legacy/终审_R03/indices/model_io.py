"""Path, serialization, input vintage and date utilities for the index experiments."""
import hashlib
import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("SHANGHAI_PROJECT_ROOT", HERE.parents[1])).resolve()
OUT = HERE / "results"
STAGE = ROOT / "planner-executor-documentations/manifests/S5-direct-R01"
R02 = ROOT / "二次返修_R02"
MONTHLY = Path(os.environ.get("SHANGHAI_CRI_MONTHLY", str(STAGE/"cri/monthly_components.csv"))).resolve()
ISR = STAGE / "cri/isr_district.csv"
LAND = R02 / "independent/land_cover/built_area_comparison.csv"
NBS = R02 / "independent/housing/housing_fullseries.csv"
PRICE = ROOT / "data/Exposure_data/房屋/2011-2025年上海逐月二手房房价数据/excel格式的数据/上海全市二手房价.xlsx"
EVENT_DEFAULT = R02 / "model/results/physical"
SCENARIOS = {"baseline":"present_2023_baseline","ssp245":"ssp245_ar6_primary","ssp585":"ssp585_ar6_primary"}


def load_housing():
    sys.path.insert(0, str(STAGE / "hsi"))
    os.environ.setdefault("S5_OUT", str(HERE/"internal"/"imports"))
    import housing_model
    return housing_model


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".partial")
    tmp.write_text(json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False),encoding="utf-8")
    os.replace(tmp,path)


def project_path(path):
    path = Path(path).resolve()
    return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name


def store_csv(frame, path):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp = path.with_suffix(".partial")
    frame.to_csv(tmp,index=False,float_format="%.15g",lineterminator="\n")
    os.replace(tmp,path)


def point_metrics(data):
    error = data.predicted.to_numpy() - data.observed.to_numpy()
    inside = data.observed.between(data.lower80,data.upper80)
    return dict(n=len(data),rmse=float(np.sqrt(np.mean(error**2))),
                mae=float(np.mean(np.abs(error))),bias=float(error.mean()),
                covered80=int(inside.sum()),coverage80=float(inside.mean()))
