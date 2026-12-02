"""One call for the frontend.

    from app_api import run_scenario
    out = run_scenario(dict(rain_level=2, festival=1, faults_enabled=1, start_hour=18), seed=7)
    out["events"]     one row per train stop: arrival/departure, true delay, cabin loads (true + sensor)
    out["forecasts"]  one row per (train, departure, target station ahead): predicted delay, range,
                      probable factor, and the TRUE delay that later happened (for predicted-vs-true views)
    out["stations"]   station names, interchanges marked

The simulator runs the whole session at once; the dashboard can replay it in time order using
events.arr / events.dep (minutes since session start).
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from params import P
from predict import predict_df
from simulator import build_rows, simulate_session


def run_scenario(cfg, seed=0, params=None):
    events = simulate_session(cfg, params, seed)
    rows = build_rows(events)
    pred = predict_df(rows)
    forecasts = pd.concat([rows[["train", "trip", "current_station", "target_station", "stops_ahead",
                                 "current_delay", "delay_target", "true_cause"]], pred], axis=1)
    forecasts = forecasts.rename(columns={"delay_target": "true_delay"})
    stations = [{"id": i, "name": n, "interchange": P["INTERCHANGES"].get(i)}
                for i, n in enumerate(P["STATIONS"])]
    return {"events": events, "forecasts": forecasts, "stations": stations}


if __name__ == "__main__":
    out = run_scenario(dict(rain_level=2, festival=1, faults_enabled=1, start_hour=18), seed=7)
    f = out["forecasts"]
    f = f[(f.target_station == P["MAJESTIC_IDX"]) & (f.current_station == P["STATIONS"].index("KR Market"))]
    print(f.round(2).head(12).to_string(index=False))
