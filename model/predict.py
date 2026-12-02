"""What the app calls.

    from predict import predict_delay
    predict_delay(dict(current_station=3, target_station=8, stops_ahead=5, direction=0,
                       target_is_interchange=1, hour=18, rain_level=2, festival=1,
                       current_delay=2.0, leader_delay=1.0, gap_to_leader=7.0,
                       fault_now=0.0, recent_fault_min=0.0,
                       crowd_max=0.7, crowd_mean=0.65))
    -> {'delay_min': 4.1, 'range_min': (3.2, 6.0), 'probable_factor': 'crowding'}

probable_factor is a what-if: switch one group of inputs back to "normal" and see how much the
prediction drops. It is a hint, never a claim of cause.
"""
import sys
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from model_utils import predict_bundle
from params import P
import rules

ROOT = Path(__file__).resolve().parent.parent
FACTOR_THRESHOLD = 0.3     # minutes the prediction must drop for a factor to be named


@lru_cache(maxsize=1)
def _bundle(path=str(ROOT / "models" / "delay_model.joblib")):
    return joblib.load(path)


def _counterfactuals(df):
    rain = df.assign(rain_level=0)
    crowd = df.assign(festival=0, crowd_max=0.3, crowd_mean=0.3)
    fault = df.assign(fault_now=0.0, recent_fault_min=0.0)
    knock = df.assign(leader_delay=0.0, gap_to_leader=rules.headways(P, df.hour) + df.current_delay)
    return {"rain": rain, "crowding": crowd, "fault": fault, "knock_on": knock}


def predict_df(df, factors=True, model_path=None):
    b = _bundle() if model_path is None else joblib.load(model_path)
    mid, lo, hi = predict_bundle(b, df)
    out = pd.DataFrame({"delay_min": mid.round(2), "range_low": lo.round(2), "range_high": hi.round(2)},
                       index=df.index)
    if factors:
        shifts = {k: mid - predict_bundle(b, cf)[0] for k, cf in _counterfactuals(df).items()}
        S = pd.DataFrame(shifts, index=df.index)
        best = S.idxmax(axis=1)
        out["probable_factor"] = np.where(S.max(axis=1) >= FACTOR_THRESHOLD, best, "none")
    return out


def predict_delay(row: dict):
    r = predict_df(pd.DataFrame([row])).iloc[0]
    return {"delay_min": round(float(r.delay_min), 1),
            "range_min": (round(float(r.range_low), 1), round(float(r.range_high), 1)),
            "probable_factor": r.probable_factor}
