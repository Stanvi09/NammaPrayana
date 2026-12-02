"""Shared pieces for train.py, evaluate.py and predict.py."""
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor as HGB

# Inputs the app can know at the moment a train leaves a station.
# (faults_enabled is a simulator switch, NOT an input: the app only sees faults that have happened.)
FEATURES = ["current_station", "target_station", "stops_ahead", "direction", "target_is_interchange",
            "hour", "rain_level", "festival",
            "current_delay", "leader_delay", "gap_to_leader",
            "fault_now", "recent_fault_min",
            "crowd_max", "crowd_mean"]

GROUPS = {   # used for ablations
    "weather + festival flags": ["rain_level", "festival"],
    "fault information": ["fault_now", "recent_fault_min"],
    "coach crowding": ["crowd_max", "crowd_mean"],
    "train ahead (leader)": ["leader_delay", "gap_to_leader"],
}

TARGET = "delay_target"
BASE = "current_delay"


def is_test(session_id):
    """The locked test set is a RULE, not a file: every 5th session. Nothing trains on it."""
    return (np.asarray(session_id) % 5) == 0


def toggles_on(df):
    """Rows from sessions where at least one disruption toggle was on."""
    return ((df.rain_level > 0) | (df.festival == 1) | (df.faults_enabled == 1)).to_numpy()


def fit(X, resid, loss="absolute_error", q=None):
    kw = dict(loss=loss, max_iter=200, learning_rate=0.08, max_leaf_nodes=24,
              min_samples_leaf=40, random_state=0)
    if loss == "quantile":
        kw["quantile"] = q
    return HGB(**kw).fit(X, resid)


def fit_bundle(df, features=FEATURES):
    r = df[TARGET] - df[BASE]
    X = df[features]
    return {"median": fit(X, r), "low": fit(X, r, "quantile", 0.1),
            "high": fit(X, r, "quantile", 0.9), "features": features}


def predict_bundle(bundle, df):
    X, base = df[bundle["features"]], df[BASE].to_numpy()
    mid = np.maximum(0.0, base + bundle["median"].predict(X))
    lo = np.minimum(mid, np.maximum(0.0, base + bundle["low"].predict(X)))
    hi = np.maximum(mid, base + bundle["high"].predict(X))
    return mid, lo, hi


def score(y, pred, lo=None, hi=None, mask=None):
    y, pred = np.asarray(y), np.asarray(pred)
    if mask is not None:
        y, pred = y[mask], pred[mask]
        lo = None if lo is None else np.asarray(lo)[mask]
        hi = None if hi is None else np.asarray(hi)[mask]
    err = np.abs(y - pred)
    out = {"mae_min": float(err.mean()), "within_1_min": float((err <= 1).mean()), "n": int(len(y))}
    if lo is not None:
        out["range_coverage"] = float(((y >= lo) & (y <= hi)).mean())
        out["range_width"] = float((hi - lo).mean())
    return out
