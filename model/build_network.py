"""Whole Namma Metro network -> data/network.json (what the app downloads and keeps for offline use).

    python model/build_network.py

Reads
  * data/bmrcl-gtfs/bmrcl.zip      every line, station, timetable, fare, interchange walk, Kannada name
                                   (unofficial BMRCL GTFS, github.com/Vonter/bmrcl-gtfs, ODbL)
  * data/bmrcl-ridership-hourly    real hourly station entries (BMRCL RTI, ODbL)
  * models/demand_model.joblib     the crowd model trained on that ridership (model/train_demand.py)

Writes data/network.json:
  stations  id, English + Kannada name, position, lines, step-free flag, corridor index (Green Line demo stations)
  lines     colour and the timetable as "patterns": a stop list + minutes between stops, and the start time of
            every trip, per service (weekday / monday / sunday / holiday). Compact: the whole network is ~150 KB.
  service   which service runs on which date (calendar + exceptions such as festival holidays)
  transfers walking minutes when changing lines
  fares     token / QR fare between every pair of stations; smart-card discounts (peak / off-peak)
  crowd     typical crowding for every station, hour and day type (model forecast from real ridership)
"""
from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
GTFS = ROOT / "data" / "bmrcl-gtfs" / "bmrcl.zip"
OUT = ROOT / "data" / "network.json"
LINE_NAMES = {"GREEN": "Green Line", "PURPLE": "Purple Line", "YELLOW": "Yellow Line", "PINK": "Pink Line",
              "BLUE": "Blue Line"}


def read(z, name):
    if name not in z.namelist():
        return []
    return list(csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig")))


def _ink(hex_color):
    """Readable text colour on a line's colour (black on yellow, white on green / purple)."""
    h = (hex_color or "888888").lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return "000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.6 else "FFFFFF"


def mins(hms):
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 60 + m + s / 60


def build_timetable(z):
    stops = read(z, "stops.txt")
    parents = {r["stop_id"]: r for r in stops if r["location_type"] == "1"}
    plat_parent = {r["stop_id"]: r["parent_station"] for r in stops if r["location_type"] in ("", "0") and r["parent_station"]}
    # entrances (gates), with the walk from each gate to the platforms (GTFS pathways) and any landmark
    # notes you have surveyed (data/station_notes.json)
    walk = defaultdict(list)
    for r in read(z, "pathways.txt"):
        if r.get("traversal_time"):
            walk[r["from_stop_id"]].append(int(r["traversal_time"]))
    notes_file = ROOT / "data" / "station_notes.json"
    notes = json.loads(notes_file.read_text(encoding="utf-8")).get("gates", {}) if notes_file.exists() else {}
    entrances = defaultdict(list)
    for r in stops:
        if r["location_type"] == "2" and r["parent_station"]:
            label = r["stop_name"].split("–")[-1].strip() if "–" in r["stop_name"] else r["stop_name"]
            gate = r["stop_id"].split("_")[-1] if "_" in r["stop_id"] else ""
            e = {"name": label, "gate": gate, "lat": float(r["stop_lat"]), "lon": float(r["stop_lon"])}
            if walk.get(r["stop_id"]):
                e["mins"] = round(sum(walk[r["stop_id"]]) / len(walk[r["stop_id"]]) / 60, 1)
            note = notes.get(r["parent_station"], {}).get(gate)
            if note:
                e["note"] = note
            entrances[r["parent_station"]].append(e)
    kn = {}
    for r in read(z, "translations.txt"):
        if r["table_name"] == "stops" and r["language"] == "kn" and r["record_id"] in parents:
            kn[r["record_id"]] = r["translation"]

    routes = {r["route_id"]: r for r in read(z, "routes.txt")}
    trips = {r["trip_id"]: r for r in read(z, "trips.txt")}
    seq = defaultdict(list)
    for r in read(z, "stop_times.txt"):
        seq[r["trip_id"]].append((int(r["stop_sequence"]), r["stop_id"], mins(r["arrival_time"]), mins(r["departure_time"])))

    # group trips that share a stop list and running times into one "pattern"
    patterns = {}
    station_lines = defaultdict(set)
    for tid, rows in seq.items():
        rows.sort()
        tr = trips[tid]
        sids = [plat_parent.get(s, s) for _, s, _, _ in rows]
        t0 = rows[0][3]
        offs = tuple((round(a - t0, 2), round(d - t0, 2)) for _, _, a, d in rows)
        key = (tr["route_id"], int(tr["direction_id"] or 0), tuple(sids), offs)
        p = patterns.setdefault(key, {"line": tr["route_id"], "dir": int(tr["direction_id"] or 0),
                                      "headsign": tr["trip_headsign"], "stops": list(sids),
                                      "times": [list(x) for x in offs], "starts": defaultdict(list)})
        p["starts"][tr["service_id"]].append(round(t0, 2))
        for s in sids:
            station_lines[s].add(tr["route_id"])
    lines = {}
    for p in patterns.values():
        p["starts"] = {k: sorted(v) for k, v in p["starts"].items()}
        r = routes[p["line"]]
        L = lines.setdefault(p["line"], {"id": p["line"], "name": LINE_NAMES.get(p["line"], r["route_short_name"] + " Line"),
                                         "long_name": r["route_long_name"], "color": "#" + (r["route_color"] or "888888"),
                                         "text": "#" + (r["route_text_color"] or _ink(r["route_color"])), "patterns": []})
        L["patterns"].append({k: p[k] for k in ("dir", "headsign", "stops", "times", "starts")})
    for L in lines.values():
        L["patterns"].sort(key=lambda p: (p["dir"], -sum(len(v) for v in p["starts"].values())))

    transfers = defaultdict(lambda: 2.0)
    for r in read(z, "transfers.txt"):
        st = plat_parent.get(r["from_stop_id"], r["from_stop_id"])
        if r.get("min_transfer_time"):
            transfers[st] = max(1.0, round(int(r["min_transfer_time"]) / 60, 1))

    stations = []
    for sid, r in sorted(parents.items(), key=lambda kv: kv[1]["stop_name"]):
        if sid not in station_lines:
            continue
        stations.append({"id": sid, "name": r["stop_name"], "kn": kn.get(sid, ""),
                         "lat": round(float(r["stop_lat"]), 6), "lon": round(float(r["stop_lon"]), 6),
                         "lines": sorted(station_lines[sid], key=lambda l: list(lines).index(l)),
                         "step_free": r.get("wheelchair_boarding") == "1",
                         "entrances": sorted(entrances.get(sid, []), key=lambda e: e["name"])[:8]})
    xfer = {s["id"]: transfers[s["id"]] for s in stations if len(s["lines"]) > 1}

    cal = [{"service": r["service_id"], "days": [int(r[d]) for d in ("monday", "tuesday", "wednesday", "thursday",
                                                                        "friday", "saturday", "sunday")],
            "start": r["start_date"], "end": r["end_date"]} for r in read(z, "calendar.txt")]
    exc = defaultdict(dict)
    for r in read(z, "calendar_dates.txt"):
        exc[r["date"]][r["service_id"]] = int(r["exception_type"])          # 1 = runs, 2 = removed
    return stations, lines, xfer, {"calendar": cal, "exceptions": dict(exc)}


def build_fares(z, ids):
    """Token / QR fare for each station pair (a digit string per origin: fare / 10), smart-card discounts."""
    prod = {r["fare_product_id"]: float(r["amount"]) for r in read(z, "fare_products.txt")}
    tok = {}
    for r in read(z, "fare_leg_rules.txt"):
        if r["fare_product_id"].endswith("_token"):
            tok[(r["from_area_id"], r["to_area_id"])] = prod[r["fare_product_id"]]
    matrix = {}
    for a in ids:
        row = []
        for b in ids:
            f = 0 if a == b else tok.get((a, b), tok.get((b, a)))
            row.append("0" if f is None else str(int(round(f / 10))))
        matrix[a] = "".join(row)
    frames = [{"group": r["timeframe_group_id"], "start": r["start_time"][:5], "end": r["end_time"][:5],
               "service": r["service_id"]} for r in read(z, "timeframes.txt")]
    return {"order": ids, "token": matrix, "smartcard": {"peak": 0.95, "offpeak": 0.90}, "peak_times": frames,
            "note": "Token and QR fares are the same; smart cards get 5% off at peak and 10% off off-peak."}


def build_crowd(ids, names):
    """Typical crowding per station, hour and day type: the crowd model's forecast from real ridership."""
    import joblib
    import pandas as pd
    from train_demand import frame
    B = joblib.load(ROOT / "models" / "demand_model.joblib")
    df, stations, _hol = frame()
    yel = df[df.yellow_open == 1]
    usual = yel.groupby(["station", "daytype", "hour"]).riders.mean()
    day_dow = {"weekday": (2, 0), "saturday": (5, 0), "sunday": (6, 0), "holiday": (2, 1)}
    out = {}
    for sid, name in zip(ids, names):
        if name not in stations:
            continue
        sd = df[(df.station == name) & df.hour.between(6, 22)].riders
        p50, p85 = float(np.percentile(sd, 50)), float(np.percentile(sd, 85))
        rec = {}
        for dt, (dow, hol) in day_dow.items():
            u = lambda h: float(usual.get((name, dt, h % 24), usual.get((name, "weekday", h % 24), 0.0)))
            rows = [{"station_id": stations.index(name), "hour": h, "dow": dow, "holiday": hol, "lag1": u(h - 1),
                     "lag_week": u(h), "usual": u(h), "yellow_open": 1} for h in range(24)]
            pred = np.maximum(0, B["model"].predict(pd.DataFrame(rows)[B["features"]].astype(float)))
            pred[[h for h in range(24) if u(h) == 0]] = 0                 # closed hours stay at zero
            rec[dt] = {"entries": [int(round(x)) for x in pred],
                       "level": "".join("l" if x < p50 else "m" if x < p85 else "h" for x in pred)}
        out[sid] = rec
    return {"stations": out, "levels": {"l": "low", "m": "medium", "h": "high"},
            "what": "Typical entries per hour at each station, forecast by our crowd model from real BMRCL ridership "
                    "(RTI, Aug-Sep 2025). Low / medium / high is against the station's own quiet and busy hours.",
            "test_error_pct": B["eval"]["all_stations"]["model"]["wape_pct"]}


def main():
    with zipfile.ZipFile(GTFS) as z:
        stations, lines, xfer, service = build_timetable(z)
        ids = [s["id"] for s in stations]
        fares = build_fares(z, ids)
        info = (read(z, "feed_info.txt") or [{}])[0]
    corridor = json.loads((ROOT / "data" / "green_line.json").read_text())["corridor"]["stations"]
    cnames = [c.get("gtfs_name") or c["name"] for c in corridor]
    for s in stations:
        s["corridor"] = cnames.index(s["name"]) if s["name"] in cnames else None
    crowd = build_crowd(ids, [s["name"] for s in stations])
    out = {"version": info.get("feed_version", ""), "valid": [info.get("feed_start_date"), info.get("feed_end_date")],
           "source": "Unofficial BMRCL GTFS (github.com/Vonter/bmrcl-gtfs, ODbL): BMRCL timetable + OpenStreetMap. "
                     "Crowding: BMRCL hourly ridership (RTI), github.com/Vonter/bmrcl-ridership-hourly (ODbL).",
           "stations": stations, "lines": list(lines.values()), "transfers": xfer, "service": service,
           "fares": fares, "crowd": crowd}
    OUT.write_text(json.dumps(out, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    n_trips = sum(len(v) for L in lines.values() for p in L["patterns"] for v in p["starts"].values())
    print(f"{len(stations)} stations, {len(lines)} lines, {sum(len(L['patterns']) for L in lines.values())} patterns, "
          f"{n_trips} trips, {sum(1 for s in stations if s['corridor'] is not None)} corridor stations matched, "
          f"{len(crowd['stations'])} with crowding -> {OUT.relative_to(ROOT)} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
