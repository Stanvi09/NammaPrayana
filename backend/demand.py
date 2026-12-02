"""Next-hour demand forecast for each corridor station (model/train_demand.py, trained on REAL BMRCL RTI ridership).

Inputs at run time
  * the hour just finished: real gate counts when they are posted (live mode); in /sim, the station's usual entries for
    that hour x what today's conditions do to demand in the simulation (rain, festival, local event, crowd level, day)
  * the same hour one week earlier and the usual for this hour/day: stored history from the RTI data
Output per station: people expected to enter in the next hour, split by platform (direction share from the RTI
origin-destination data), and a level (low / medium / high) against the station's own quiet and busy hours.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import ROOT, STATIONS, clock
from params import P
import rules

_PATH = ROOT / "models" / "demand_model.joblib"
_B = None
if _PATH.exists():
    import joblib
    _B = joblib.load(_PATH)

DOW = {"weekday": 2, "saturday": 5, "sunday": 6}       # a typical Wednesday stands for "weekday"


def available():
    return _B is not None


def _usual(s, day, hour):
    h = _B["history"][_B["corridor"][s]]
    return float((h.get(day) or h["weekday"]).get(int(hour) % 24, 0.0))


def forecast(now_min, day="weekday", conditions=None):
    """conditions: dict(rain, festival, surge, event) from the simulation, or None (live: history only)."""
    if _B is None:
        return None
    h_now, h_next = int(now_min // 60) % 24, (int(now_min // 60) + 1) % 24
    c = conditions or {}
    rows = []
    for s in range(len(STATIONS)):
        mult = 1.0
        if conditions is not None:
            base = sum(rules.base_rate(P, s, d, h_now, 0, 0, 1.0, day, None) for d in (0, 1))
            now = sum(rules.base_rate(P, s, d, h_now, c.get("rain", 0), c.get("festival", 0), c.get("surge", 1.0),
                                      day, c.get("event")) for d in (0, 1))
            mult = now / base if base > 0 else 1.0
        rows.append({"station_id": _B["stations"].index(_B["corridor"][s]), "hour": h_next, "dow": DOW.get(day, 2),
                     "holiday": 0, "lag1": _usual(s, day, h_now) * mult, "lag_week": _usual(s, day, h_next),
                     "usual": _usual(s, day, h_next), "yellow_open": 1, "_mult": mult})
    X = pd.DataFrame(rows)
    pred = np.maximum(0.0, _B["model"].predict(X[_B["features"]].astype(float)))
    out = []
    for s, (r, n) in enumerate(zip(rows, pred)):
        p50, p85 = _B["bands"][_B["corridor"][s]]
        level = "low" if n < p50 else "medium" if n < p85 else "high"
        share = _B["dir_share"][s]
        out.append({"id": s, "name": STATIONS[s], "entries_next_hour": int(round(n)), "usual": int(round(r["usual"])),
                    "vs_usual_pct": int(round((n / r["usual"] - 1) * 100)) if r["usual"] else 0,
                    "platforms": {"northbound": int(round(n * share[0])), "southbound": int(round(n * share[1]))},
                    "level": level})
    ev = _B["eval"]
    return {"hour": f"{clock(h_next * 60)}-{clock(h_next * 60 + 60)}", "day": day, "stations": out,
            "model": {"what": "next-hour station entries, gradient boosting on BMRCL RTI ridership",
                      "test_error_pct": ev["corridor_stations"]["model"]["wape_pct"],
                      "baseline_same_hour_last_week_pct": ev["corridor_stations"]["same_hour_last_week"]["wape_pct"],
                      "test_period": ev["test"]}}
