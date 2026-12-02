"""Calibrate passenger demand on REAL BMRCL ridership (instead of invented numbers).

Source: BMRCL hourly ridership released under RTI, published at github.com/Vonter/bmrcl-ridership-hourly
(ODbL licence: keep the credit).
  * stationpair-hourly   origin -> destination per hour, 1-18 Aug 2025
  * station-hourly       entries per station per hour, 1-18 Aug + 1-30 Sep 2025 (48 days, 14 weekend days)
  * station-hourly-exits exits per station per hour, same days

The Yellow Line opened on 11 Aug 2025 (RV Road entries jump that day in the data). Everything about the
corridor's flows is therefore taken from 11 Aug onwards, so it describes today's network.

How a trip anywhere on Namma Metro is put onto our 10-station corridor (Banashankari -> Sampige Rd):
    Green Line south of Banashankari     -> already on board when the train reaches Banashankari
    Green Line north of Sampige Road     -> already on board when the train reaches Sampige Road
    Purple Line stations                 -> join / leave the corridor at Majestic (interchange)
    Yellow Line stations                 -> join / leave the corridor at RV Road (interchange)

Outputs data/bmrcl_calibration.json with, for each day type (weekday / saturday / sunday):
    RATE_BY_HOUR    people per minute arriving on an average corridor platform, by hour
    STATION_W       how busy each platform is, per direction [northbound, southbound]
    ALIGHT          share of people on board who get off at each station, per direction
    TRANSFER_SHARE  share of the people boarding at RV Road / Majestic who come off the Yellow / Purple Line
plus every one of the 32 Green Line stations' real daily entries and hourly profile (for the report,
the demand model and the 3D page). The top-level RATE_BY_HOUR / STATION_W / ALIGHT are the weekday ones.

Usage:  python model/calibrate_demand.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RTI = ROOT / "data" / "bmrcl-ridership-hourly" / "data"
OUT = ROOT / "data" / "bmrcl_calibration.json"
LINE = ROOT / "data" / "green_line.json"

# The simulated corridor (GTFS names, south -> north) comes from data/green_line.json (model/build_line.py): now the
# whole Green Line. Green stations outside it (none when the whole line is simulated) are lumped onto its two ends.
_line = json.loads(LINE.read_text()) if LINE.exists() else None
CORRIDOR = [s["gtfs_name"] for s in _line["corridor"]["stations"]] if _line else []
_full = [s["name"] for s in _line["full_line"]["stations"]] if _line else []
GREEN_SOUTH = _full[:_full.index(CORRIDOR[0])][::-1] if CORRIDOR and CORRIDOR[0] in _full else []
GREEN_NORTH = _full[_full.index(CORRIDOR[-1]) + 1:] if CORRIDOR and CORRIDOR[-1] in _full else []
RVR = CORRIDOR.index("Rashtreeya Vidyalaya Road") if "Rashtreeya Vidyalaya Road" in CORRIDOR else None
MAJ = CORRIDOR.index("Nadaprabhu Kempegowda Station, Majestic") if "Nadaprabhu Kempegowda Station, Majestic" in CORRIDOR else None
YELLOW = ["Ragigudda", "Jayadeva Hospital", "BTM Layout", "Central Silk Board", "Bommanahalli",
          "Hongasandra", "Kudlu Gate", "Singasandra", "Hosa Road", "Beratena Agrahara", "Electronic City",
          "Infosys Foundation Konappana Agrahara", "Huskur Road", "Biocon Hebbagodi",
          "Delta Electronics Bommasandra"]
# Everything else is the Purple Line.
N = len(CORRIDOR)
BEYOND_S, BEYOND_N = -1, N
YELLOW_OPEN = "2025-08-11"
HOLIDAYS = set()      # found in the data: weekdays with < 80% of a normal weekday's entries (see find_holidays)
HOURS = list(range(5, 24))
DAY_TYPES = ("weekday", "saturday", "sunday")


def find_holidays(ent):
    """Weekdays whose total entries are below 88% of the median weekday of the same period (before / after
    the Yellow Line opened): holidays, found from the data rather than typed in."""
    tot = ent.groupby("date").riders.sum()
    d = pd.to_datetime(tot.index)
    wk = tot[d.dayofweek < 5]
    out = set()
    for part in (wk[wk.index < YELLOW_OPEN], wk[wk.index >= YELLOW_OPEN]):
        out |= {str(x) for x in part[part < 0.88 * part.median()].index}
    return out


def day_type(dates):
    d = pd.to_datetime(dates)
    hol = d.dt.strftime("%Y-%m-%d").isin(HOLIDAYS)
    return np.where(hol, "holiday", np.where(d.dt.dayofweek == 5, "saturday",
                                             np.where(d.dt.dayofweek == 6, "sunday", "weekday")))


def project(name):
    if name in CORRIDOR:
        return CORRIDOR.index(name)
    if name in GREEN_SOUTH:
        return BEYOND_S
    if name in GREEN_NORTH:
        return BEYOND_N
    if name in YELLOW:
        return RVR          # riders from the Yellow Line join the Green Line at RV Road
    return MAJ              # ... and from the Purple Line at Majestic


def corridor_flows(od):
    """board[s, d, h] per day, alight share[s, d], transfer share at the two interchanges."""
    days = od.date.nunique()
    od = od.copy()
    od["o"], od["d"] = od.origin.map(project), od.dest.map(project)
    od = od[od.o != od.d]
    lo, hi = od[["o", "d"]].min(axis=1), od[["o", "d"]].max(axis=1)
    od = od[(hi >= 1) & (lo <= N - 2) & ~((lo == BEYOND_S) & (hi == BEYOND_S)) & ~((lo == BEYOND_N) & (hi == BEYOND_N))]
    od["dir"] = np.where(od.d > od.o, 0, 1)
    od["board"], od["alight"] = od.o.clip(0, N - 1), od.d.clip(0, N - 1)
    board = np.zeros((N, 2, 24))
    for (s, d, h), v in od.groupby(["board", "dir", "hour"]).riders.sum().items():
        board[int(s), int(d), int(h)] += v / days
    alight = np.zeros((N, 2))
    for d in (0, 1):
        g = od[od.dir == d]
        offs = g.groupby("alight").riders.sum().reindex(range(N), fill_value=0).to_numpy()
        ons = g.groupby("board").riders.sum().reindex(range(N), fill_value=0).to_numpy()
        onboard = 0.0
        for s in (range(N) if d == 0 else range(N - 1, -1, -1)):
            if onboard > 0:
                alight[s, d] = offs[s] / onboard
            onboard = onboard - offs[s] + ons[s]
    # transfers: boarders at RV Road from Yellow stations, at Majestic from Purple stations
    transfer = np.zeros((N, 2))
    for s, members in ((RVR, set(YELLOW)), (MAJ, None)):
        for d in (0, 1):
            g = od[(od.board == s) & (od.dir == d)]
            tot = g.riders.sum()
            frm = g[g.origin.isin(members)].riders.sum() if members else \
                g[~g.origin.isin(set(CORRIDOR) | set(GREEN_SOUTH) | set(GREEN_NORTH) | set(YELLOW))].riders.sum()
            transfer[s, d] = frm / tot if tot else 0.0
    return board, np.clip(alight, 0, 1), transfer, int(round(od.riders.sum() / days)), days


def pack(board, alight, transfer):
    per_min = board / 60.0
    hourly = per_min.mean(axis=(0, 1))
    station_w = per_min[:, :, HOURS].sum(axis=2) / per_min[:, :, HOURS].sum(axis=2).mean()
    station_w[N - 1, 0] = 0.0
    station_w[0, 1] = 0.0
    return {"RATE_BY_HOUR": {str(h): round(float(hourly[h]), 3) for h in HOURS},
            "STATION_W": [[round(float(x), 3) for x in row] for row in station_w],
            "ALIGHT": [[round(float(x), 3) for x in row] for row in alight],
            "TRANSFER_SHARE": [[round(float(x), 3) for x in row] for row in transfer],
            "platform_boardings_per_day": [[int(round(board[s, d].sum())) for d in (0, 1)] for s in range(N)],
            "platform_boardings_by_hour": [[[round(float(board[s, d, h]), 1) for h in range(24)] for d in (0, 1)]
                                           for s in range(N)]}


def main():
    for f in ("stationpair-hourly.csv.zip", "station-hourly.csv.zip", "station-hourly-exits.csv.zip"):
        if not (RTI / f).exists():
            sys.exit(f"Missing {RTI / f}\nDownload it from https://github.com/Vonter/bmrcl-ridership-hourly (data/)")
    ent = pd.read_csv(RTI / "station-hourly.csv.zip", sep=";")
    ent.columns = ["date", "hour", "station", "riders"]
    HOLIDAYS.update(find_holidays(ent))
    print("holidays found in the data (excluded):", sorted(HOLIDAYS))
    od = pd.read_csv(RTI / "stationpair-hourly.csv.zip", sep=";")
    od.columns = ["date", "hour", "origin", "dest", "riders"]
    od = od[(od.riders > 0) & (od.date >= YELLOW_OPEN)]
    od["dt"] = day_type(od.date)
    ex = pd.read_csv(RTI / "station-hourly-exits.csv.zip", sep=";")
    ex.columns = ["date", "hour", "station", "riders"]
    for df in (ent, ex):
        df["dt"] = day_type(df.date)

    # ---- weekday corridor flows straight from origin -> destination pairs
    wk = od[od.dt == "weekday"]
    board_wk, alight, transfer, trips, ndays = corridor_flows(wk)
    out_days = {"weekday": {**pack(board_wk, alight, transfer), "od_days_used": ndays,
                            "trips_on_corridor_per_day": trips, "method": "origin-destination pairs"}}

    # ---- Saturday / Sunday: weekday flows x each station's real weekend/weekday entry ratio and hourly
    #      profile (station-hourly, Yellow-era days: 11 Aug - 30 Sep 2025). Alight + transfer shares as weekday.
    e = ent[ent.date >= YELLOW_OPEN]

    def daily(names, dt):
        g = e[(e.station.isin(names)) & (e.dt == dt)]
        return g.groupby("date").riders.sum().mean() if len(g) else np.nan

    def profile(names, dt):
        g = e[(e.station.isin(names)) & (e.dt == dt)].groupby("hour").riders.sum().reindex(range(24), fill_value=0)
        return (g / g.sum()).to_numpy()

    def group(s, d):         # whose entries make up this platform's boarders
        if s == 0 and d == 0:
            return [CORRIDOR[0]] + GREEN_SOUTH
        if s == N - 1 and d == 1:
            return [CORRIDOR[-1]] + GREEN_NORTH
        return [CORRIDOR[s]]

    ratios = {}
    for dt in ("saturday", "sunday"):
        b = np.zeros_like(board_wk)
        for s in range(N):
            for d in (0, 1):
                names = group(s, d)
                r = daily(names, dt) / daily(names, "weekday")
                ratios.setdefault(dt, {})[CORRIDOR[s]] = round(float(daily([CORRIDOR[s]], dt) / daily([CORRIDOR[s]], "weekday")), 3)
                b[s, d] = board_wk[s, d].sum() * r * profile(names, dt)
        out_days[dt] = {**pack(b, alight, transfer), "method": "weekday OD x station weekend ratio + weekend hourly profile",
                        "days_used": int(e[e.dt == dt].date.nunique())}

    # ---- the whole Green Line: real entries/exits per station, per day type (report, demand model, 3D)
    full = json.loads(LINE.read_text())["full_line"]["stations"] if LINE.exists() else []
    full_line = {}
    for st in [s["name"] for s in full]:
        rec = {}
        for dt in DAY_TYPES:
            g = ent[(ent.station == st) & (ent.dt == dt)]
            x = ex[(ex.station == st) & (ex.dt == dt)]
            rec[dt] = {"entries": int(round(g.groupby("date").riders.sum().mean())) if len(g) else None,
                       "exits": int(round(x.groupby("date").riders.sum().mean())) if len(x) else None}
        g = ent[(ent.station == st) & (ent.dt == "weekday")].groupby("hour").riders.mean().reindex(range(24), fill_value=0)
        rec["weekday_hourly_entries"] = [int(round(v)) for v in g]
        full_line[st] = rec

    wkd = out_days["weekday"]
    out = {
        "source": "BMRCL hourly ridership (RTI), Aug-Sep 2025, github.com/Vonter/bmrcl-ridership-hourly (ODbL). "
                  f"Corridor flows from {YELLOW_OPEN} on (Yellow Line open).",
        "yellow_line_open": YELLOW_OPEN,
        "holidays_excluded": sorted(HOLIDAYS),
        "RATE_BY_HOUR": wkd["RATE_BY_HOUR"], "STATION_W": wkd["STATION_W"], "ALIGHT": wkd["ALIGHT"],
        "TRANSFER_SHARE": wkd["TRANSFER_SHARE"],
        "day_types": out_days,
        "weekend_entry_ratio": ratios,
        "full_line": full_line,
        "boardings_per_weekday_by_station": {CORRIDOR[s]: int(round(board_wk[s].sum())) for s in range(N)},
    }
    OUT.write_text(json.dumps(out))
    print("weekday OD days used:", ndays, " corridor trips/weekday:", trips)
    for dt in DAY_TYPES:
        r = out_days[dt]["RATE_BY_HOUR"]
        print(f"{dt:9s} people/min on an average platform: 8h {r['8']}, 9h {r['9']}, 13h {r['13']}, 18h {r['18']}, 19h {r['19']}")
    print("transfer share  RV Road (Yellow):", wkd["TRANSFER_SHARE"][RVR], " Majestic (Purple):", wkd["TRANSFER_SHARE"][MAJ])
    print("alight share at Majestic northbound:", wkd["ALIGHT"][MAJ][0])
    print("weekend/weekday entries:", {k: {s[:12]: v for s, v in list(r.items())[:4]} for k, r in ratios.items()})
    print("Wrote", OUT)


if __name__ == "__main__":
    main()
