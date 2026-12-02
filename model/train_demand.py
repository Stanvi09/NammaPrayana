"""Demand forecast trained on REAL BMRCL ridership: how many people will enter a station in the next hour.

Data: BMRCL station-hourly entries (RTI), 1-18 Aug + 1-30 Sep 2025, all 83 stations
      (github.com/Vonter/bmrcl-ridership-hourly, ODbL). The data is hourly, so "15-60 min ahead" = the next hour.
Inputs (all known one hour ahead): station, hour, day of week, holiday (found in the data), entries in the hour just
      finished, entries in the same hour one week earlier, the station's usual level for that hour/day.
Target: entries in the next hour.
Test:  a TIME split. Train on 1 Aug - 14 Sep, test on 15-30 Sep (never seen in training).
Baselines: (a) seasonal naive = same station, same hour, one week earlier;  (b) the station's usual for that hour
      and day type (mean over the training weeks).
How the live system uses it: the hour just finished comes from the gate counts (in /sim: the simulated station,
      which is calibrated on the same RTI data); "one week earlier" and "usual" come from the stored history.

Usage:  python model/train_demand.py   -> models/demand_model.joblib, results/demand_eval.json
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor as HGB

sys.path.insert(0, str(Path(__file__).parent))
from calibrate_demand import CORRIDOR, YELLOW_OPEN, find_holidays

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "bmrcl-ridership-hourly" / "data" / "station-hourly.csv.zip"
SPLIT = "2025-09-15"
FEATURES = ["station_id", "hour", "dow", "holiday", "lag1", "lag_week", "usual", "yellow_open"]
HOURS = list(range(6, 23))


def frame():
    e = pd.read_csv(SRC, sep=";")
    e.columns = ["date", "hour", "station", "riders"]
    hol = find_holidays(e)
    full = e.pivot_table(index=["station", "date"], columns="hour", values="riders", fill_value=0)
    full = full.reindex(columns=range(24), fill_value=0).stack().rename("riders").reset_index()
    full["dt"] = pd.to_datetime(full.date)
    full["ts"] = full.dt + pd.to_timedelta(full.hour, unit="h")
    full = full.sort_values(["station", "ts"]).reset_index(drop=True)
    g = full.groupby("station").riders
    full["lag1"] = g.shift(1)                                   # the hour just finished
    full["lag_week"] = g.shift(24 * 7)                          # same hour, one week earlier (rows are hourly, gap-free per block)
    # gaps (19-31 Aug are missing): a shift across the gap is not "one week earlier" -> drop those
    gap_ok = full.groupby("station").ts.shift(24 * 7) == full.ts - pd.Timedelta(days=7)
    full.loc[~gap_ok, "lag_week"] = np.nan
    lag_ok = full.groupby("station").ts.shift(1) == full.ts - pd.Timedelta(hours=1)
    full.loc[~lag_ok, "lag1"] = np.nan
    full["dow"] = full.dt.dt.dayofweek
    full["holiday"] = full.date.isin(hol).astype(int)
    full["daytype"] = np.where(full.holiday == 1, "holiday",
                               np.where(full.dow == 5, "saturday", np.where(full.dow == 6, "sunday", "weekday")))
    full["yellow_open"] = (full.date >= YELLOW_OPEN).astype(int)
    stations = sorted(full.station.unique())
    full["station_id"] = full.station.map({s: i for i, s in enumerate(stations)})
    return full, stations, sorted(hol)


def main():
    df, stations, hol = frame()
    train = df[df.date < SPLIT]
    # "usual": mean of the same station / hour / day type over the TRAINING period only (Yellow-era days)
    usual = (train[train.yellow_open == 1].groupby(["station", "daytype", "hour"]).riders.mean().rename("usual"))
    df = df.join(usual, on=["station", "daytype", "hour"])
    df = df[df.hour.isin(HOURS)].dropna(subset=["lag1", "usual"])
    tr, te = df[df.date < SPLIT], df[(df.date >= SPLIT)]
    tr = tr[tr.lag_week.notna() | (tr.yellow_open == 0) | True]
    X = lambda d: d[FEATURES].astype(float)
    model = HGB(loss="poisson", max_iter=400, learning_rate=0.06, max_leaf_nodes=48, min_samples_leaf=30,
                random_state=0, categorical_features=[0]).fit(X(tr), tr.riders)
    te = te.assign(pred=model.predict(X(te)))

    def score(d, col):
        ok = d[col].notna()
        err = (d.loc[ok, col] - d.loc[ok, "riders"]).abs()
        return {"mae": round(float(err.mean()), 1),
                "wape_pct": round(float(err.sum() / d.loc[ok, "riders"].sum() * 100), 1), "n": int(ok.sum())}

    tw = te[te.lag_week.notna()]                       # rows where all three can be compared
    green = tw[tw.station.isin(CORRIDOR)]
    res = {
        "data": "BMRCL station-hourly entries (RTI), github.com/Vonter/bmrcl-ridership-hourly (ODbL)",
        "train": "2025-08-01 .. 2025-09-14", "test": "2025-09-15 .. 2025-09-30 (time split, never trained on)",
        "holidays_found": hol, "horizon": "next hour (the data is hourly)",
        "all_stations": {"model": score(tw, "pred"), "same_hour_last_week": score(tw, "lag_week"),
                         "usual_for_hour_and_day": score(tw, "usual")},
        "corridor_stations": {"model": score(green, "pred"), "same_hour_last_week": score(green, "lag_week"),
                              "usual_for_hour_and_day": score(green, "usual")},
        "by_corridor_station": {s: {"model_wape": score(g, "pred")["wape_pct"],
                                    "last_week_wape": score(g, "lag_week")["wape_pct"]}
                                for s, g in green.groupby("station")},
    }
    m, b = res["all_stations"]["model"]["wape_pct"], res["all_stations"]["same_hour_last_week"]["wape_pct"]
    res["improvement_vs_last_week_pct"] = round((b - m) / b * 100, 1)

    # what the live system needs at run time: history ("usual" + "one week earlier") per station/day type/hour,
    # and comfort bands per station (its own quiet / busy hours), all from the data
    full_usual = df[df.yellow_open == 1].groupby(["station", "daytype", "hour"]).riders.mean()
    hist = {s: {dt: {int(h): round(float(v), 1) for h, v in full_usual.loc[s, dt].items()}
                for dt in full_usual.loc[s].index.get_level_values(0).unique()} for s in CORRIDOR}
    bands = {s: [round(float(np.percentile(df[df.station == s].riders, q)), 1) for q in (50, 85)] for s in CORRIDOR}
    cal = json.loads((ROOT / "data" / "bmrcl_calibration.json").read_text())
    pb = cal["day_types"]["weekday"]["platform_boardings_per_day"]
    dir_share = [[round(pb[i][d] / max(1, sum(pb[i])), 3) for d in (0, 1)] for i in range(len(CORRIDOR))]
    joblib.dump({"model": model, "features": FEATURES, "stations": stations, "corridor": CORRIDOR,
                 "history": hist, "bands": bands, "dir_share": dir_share, "eval": res}, ROOT / "models" / "demand_model.joblib")
    (ROOT / "results" / "demand_eval.json").write_text(json.dumps(res, indent=1))
    print(json.dumps({k: res[k] for k in ("all_stations", "corridor_stations", "improvement_vs_last_week_pct")}, indent=1))
    print("by corridor station (WAPE % model / last week):",
          {k[:12]: (v["model_wape"], v["last_week_wape"]) for k, v in res["by_corridor_station"].items()})


if __name__ == "__main__":
    main()
