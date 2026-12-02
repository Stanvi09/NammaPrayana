"""Calibration check: does the simulator behave like the real Green Line?

  1. Trip times   simulated running vs BMRCL's timetable (unofficial GTFS), per leg and end to end, by hour
  2. Entries      simulated boardings per platform per hour vs BMRCL's RTI ridership (weekday)

Writes results/calibration.json and results/calibration.md (the README quotes them).
Usage:  python model/calibration_check.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import rules
from params import P
from simulator import simulate_session

ROOT = Path(__file__).resolve().parent.parent
LINE = json.loads((ROOT / "data" / "green_line.json").read_text())
CAL = json.loads((ROOT / "data" / "bmrcl_calibration.json").read_text())
ST = P["STATIONS"]
N = len(ST)

# The old, invented timetable (before this change), for the before/after line in the report
OLD_LEG = [2.4, 2.0, 1.8, 1.6, 1.9, 1.7, 1.8, 2.2, 2.0]
OLD_TRIP = sum(OLD_LEG) * 1.04 + 6 * 0.75 + 2 * 1.0


def trip_times(seeds=8):
    legs = LINE["corridor"]["legs"]
    stations = LINE["corridor"]["stations"]
    # timetable: departure at the first station -> arrival at the last (running + intermediate dwell)
    gtfs_trip = sum(l["gtfs_run_min"] for l in legs) + sum(s["gtfs_dwell_min"] for s in stations[1:-1])
    rows, leg_rows = [], []
    for h in range(6, 23):
        for seed in range(seeds):
            ev = simulate_session(dict(rain_level=0, festival=0, faults_enabled=0, start_hour=h, day="weekday"),
                                  seed=seed)
            for (tr, trip), g in ev.groupby(["train", "trip"]):
                g = g.sort_values("pos")
                if len(g) < N:
                    continue
                rows.append({"hour": h, "trip_min": g.arr.iloc[-1] - g.dep.iloc[0],
                             "dwell_mean": g.dwell.iloc[1:-1].mean()})
                if trip == 0:
                    a = g.arr.to_numpy(); d = g.dep.to_numpy(); s = g.station.to_numpy()
                    for k in range(N - 1):
                        leg_rows.append({"leg": int(min(s[k], s[k + 1])), "run": a[k + 1] - d[k]})
    t = pd.DataFrame(rows)
    dwell_13 = pd.concat([simulate_session(dict(rain_level=0, festival=0, faults_enabled=0, start_hour=13), seed=k)
                          for k in range(6)]).groupby("station").dwell.mean()
    lg = pd.DataFrame(leg_rows).groupby("leg").run.mean()
    by_hour = t.groupby("hour").agg(trip=("trip_min", "mean"), dwell=("dwell_mean", "mean")).round(2)
    per_leg = [{"leg": f"{ST[k]} - {ST[k + 1]}", "km": legs[k]["km"], "timetable_run_min": legs[k]["gtfs_run_min"],
                "sim_run_min": round(float(lg[k]), 2), "diff_s": round(float(lg[k] - legs[k]["gtfs_run_min"]) * 60, 1)}
               for k in range(N - 1)]
    offpeak = t[t.hour.isin([11, 12, 13, 14, 15])].trip_min.mean()
    peak = t[t.hour.isin([8, 9, 18, 19])].trip_min.mean()
    return {
        "timetable_trip_min": round(gtfs_trip, 2),
        "timetable_trip_arrival_to_arrival_min": LINE["services"]["weekday"]["0"]["corridor_trip_min"],
        "sim_trip_min_all_day": round(float(t.trip_min.mean()), 2),
        "sim_trip_min_offpeak_11_16": round(float(offpeak), 2),
        "sim_trip_min_peak_8_9_18_19": round(float(peak), 2),
        "old_invented_timetable_trip_min": round(OLD_TRIP, 2),
        "leg_mean_abs_diff_s": round(float(np.mean([abs(r["diff_s"]) for r in per_leg])), 1),
        "per_leg": per_leg,
        "by_hour": {int(h): {"trip_min": float(r.trip), "mean_dwell_min": float(r.dwell)} for h, r in by_hour.iterrows()},
        "timetable_dwell_min": stations[2]["gtfs_dwell_min"],
        # every intermediate stop: ordinary dwell, or the longer interchange dwell at RV Road / Majestic
        "sim_scheduled_trip_min": round(sum(P["LEG_MIN"]) * (1 + P["PAD"]) + (N - 2 - len(P["INTERCHANGES"])) * P["D_SCHED"]
                                        + len(P["INTERCHANGES"]) * P["D_SCHED_INT"], 2),
        "sim_dwell_by_station_13h": {ST[int(k)]: round(float(v), 2) for k, v in dwell_13.items()},
    }


def entries(seeds=12):
    """Boardings per platform per hour. The simulator runs 3 trains a few minutes apart; each visit boards what
    reached the platform since the last train (up to one timetable headway), so people per hour on the platform
    = mean boarded per visit x trains per hour in the timetable."""
    rti = np.array(CAL["day_types"]["weekday"]["platform_boardings_by_hour"])   # [s][d][h]
    recs = []
    for h in range(6, 23):
        tph = P["TRAINS_PER_HOUR"]["weekday"].get(h, 0)
        for seed in range(seeds):
            ev = simulate_session(dict(rain_level=0, festival=0, faults_enabled=0, start_hour=h, day="weekday",
                                       start_min=float(np.random.default_rng(seed * 31 + h).uniform(0, 30))),
                                  seed=100 + seed)
            ev = ev[ev.hour == h]
            for (s, d), g in ev.groupby(["station", "direction"]):
                if (d == 0 and s == N - 1) or (d == 1 and s == 0):
                    continue
                recs.append({"hour": h, "station": int(s), "direction": int(d),
                             # a simulated N_CABINS-coach train carries DEMAND_SCALE of the real ridership
                             "sim": g.boarded.mean() * tph / P["DEMAND_SCALE"], "left_behind": g.left_behind.mean()})
    sim = pd.DataFrame(recs).groupby(["hour", "station", "direction"]).mean().reset_index()
    sim["rti"] = [rti[r.station, r.direction, r.hour] for r in sim.itertuples()]
    ok = sim[sim.rti > 50]
    ape = (ok.sim - ok.rti).abs() / ok.rti
    by_station = sim.groupby("station")[["sim", "rti"]].sum()
    by_hour = sim.groupby("hour")[["sim", "rti"]].sum()
    return {
        "platform_hours_compared": int(len(ok)),
        "median_abs_pct_error": round(float(ape.median() * 100), 1),
        "mean_abs_pct_error": round(float(ape.mean() * 100), 1),
        "correlation": round(float(np.corrcoef(ok.sim, ok.rti)[0, 1]), 3),
        "daily_total_sim_vs_rti_pct": round(float((sim.sim.sum() / sim.rti.sum() - 1) * 100), 1),
        "by_station": {ST[int(s)]: {"sim": int(r.sim), "rti": int(r.rti)} for s, r in by_station.iterrows()},
        "by_hour": {int(h): {"sim": int(r.sim), "rti": int(r.rti)} for h, r in by_hour.iterrows()},
        "peak_left_behind_mean": round(float(sim[sim.hour.isin([9, 19])].left_behind.mean()), 1),
    }


def main():
    tt = trip_times()
    en = entries()
    out = {"trip_times": tt, "entries": en,
           "sources": {"timetable": LINE["source"], "ridership": CAL["source"]}}
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "calibration.json").write_text(json.dumps(out, indent=1))
    md = [
        "# Calibration check (python model/calibration_check.py)", "",
        f"## Trip time, {ST[0]} -> {ST[-1]} (weekday, no disruption)", "",
        "| | minutes |", "|---|---|",
        f"| BMRCL timetable (GTFS, departure -> arrival) | **{tt['timetable_trip_min']}** |",
        f"| Simulator, off-peak (11-16 h) | {tt['sim_trip_min_offpeak_11_16']} |",
        f"| Simulator, peak (8-9 h, 18-19 h) | {tt['sim_trip_min_peak_8_9_18_19']} |",
        f"| Old simulator (invented running times) | {tt['old_invented_timetable_trip_min']} |",
        f"| Our timetable (GTFS running + dwell, 1-min stops at the two interchanges) | {tt['sim_scheduled_trip_min']} |", "",
        "Dwell: the GTFS gives a flat estimated dwell (" + f"{tt['timetable_dwell_min'] * 60:.0f} s) at every station. Simulated at 13 h: "
        + ", ".join(f"{k} {v * 60:.0f} s" for k, v in tt["sim_dwell_by_station_13h"].items())
        + ". Majestic and RV Road are longer because about half the train changes there.", "",
        f"Running time per leg: simulator vs timetable differ by {tt['leg_mean_abs_diff_s']} s on average.", "",
        "| Leg | km | timetable run (min) | simulated (min) |", "|---|---|---|---|",
        *[f"| {r['leg']} | {r['km']} | {r['timetable_run_min']} | {r['sim_run_min']} |" for r in tt["per_leg"]], "",
        "## Entries: people boarding per platform per hour (weekday) vs BMRCL RTI ridership", "",
        f"* {en['platform_hours_compared']} platform-hours compared; median error {en['median_abs_pct_error']}%, "
        f"correlation {en['correlation']}; whole-day total {en['daily_total_sim_vs_rti_pct']:+}%.",
        f"* People left behind on a platform at the 9 h / 19 h peaks: {en['peak_left_behind_mean']} on average.", "",
        "| Station | simulated / day | RTI / day |", "|---|---|---|",
        *[f"| {k} | {v['sim']:,} | {v['rti']:,} |" for k, v in en["by_station"].items()], "",
        "Timetable: " + LINE["source"], "", "Ridership: " + CAL["source"],
    ]
    (ROOT / "results" / "calibration.md").write_text("\n".join(md))
    print("\n".join(md[:14]))
    print(f"\nentries: median error {en['median_abs_pct_error']}%, r={en['correlation']}, total {en['daily_total_sim_vs_rti_pct']:+}%, "
          f"peak left behind {en['peak_left_behind_mean']}")
    print("by hour:", {h: (v["sim"], v["rti"]) for h, v in en["by_hour"].items()})


if __name__ == "__main__":
    main()
