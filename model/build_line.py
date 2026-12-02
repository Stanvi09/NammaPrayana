"""Build data/green_line.json from REAL open data: the Green Line's stations, alignment, running times and
timetable, for the simulator (params.py) and the 3D page (/api/sim/layout).

Sources (both ODbL, keep the credit):
  * data/bmrcl-gtfs/bmrcl.zip          Unofficial BMRCL GTFS, github.com/Vonter/bmrcl-gtfs
        Timetable = BMRCL's published timetable. Caveat from its author: BMRCL only publishes times at the
        ends of the line; times at intermediate stations are estimated from stop spacing, average dwell and
        average speed (expect a minute or two of difference on the ground).
        Stations + route shape come from OpenStreetMap.
  * data/bmrcl-gtfs/osm-export.geojson  OpenStreetMap export shipped with the GTFS repo (station level tags).

Usage:  python model/build_line.py
"""
import io
import json
import math
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
GTFS = ROOT / "data" / "bmrcl-gtfs" / "bmrcl.zip"
OSM = ROOT / "data" / "bmrcl-gtfs" / "osm-export.geojson"
OUT = ROOT / "data" / "green_line.json"

# The simulated corridor: the WHOLE Green Line, Silk Institute (south) -> Madavara (north), all 32 stations,
# in the order of the longest timetabled trip. App names: the short names riders use for the long official ones.
APP_NAME = {"Rashtreeya Vidyalaya Road": "RV Road", "Krishna Rajendra Market": "KR Market",
            "Nadaprabhu Kempegowda Station, Majestic": "Majestic", "Mantri Square Sampige Road": "Mantri Sq Sampige Rd",
            "Mahakavi Kuvempu Road": "Kuvempu Road", "Jaya Prakash Nagar": "JP Nagar"}
CORRIDOR = []        # [(app name, GTFS name)], filled from the timetable in main()
MID = "Jayanagar"     # timetable headways are counted here (a station every corridor train passes)


def load(zf, name):
    return pd.read_csv(io.BytesIO(zf.read(name)), dtype={"stop_id": str, "trip_id": str, "shape_id": str})


def hms(s):
    h, m, sec = (int(x) for x in str(s).split(":"))
    return h * 60 + m + sec / 60


def main():
    zf = zipfile.ZipFile(GTFS)
    routes, trips, st, stops, shapes = (load(zf, f) for f in
                                        ("routes.txt", "trips.txt", "stop_times.txt", "stops.txt", "shapes.txt"))
    green = trips[trips.route_id == "GREEN"]
    st = st[st.trip_id.isin(green.trip_id)].merge(stops[["stop_id", "stop_name", "stop_lat", "stop_lon"]], on="stop_id")
    st["t"] = st.arrival_time.map(hms)
    st["td"] = st.departure_time.map(hms)
    st = st.merge(green[["trip_id", "service_id", "direction_id", "shape_id"]], on="trip_id")

    # ---- full-line station order from the longest trip
    longest = st.groupby("trip_id").size().idxmax()
    full = st[st.trip_id == longest].sort_values("stop_sequence")
    if full.stop_name.iloc[0] != "Silk Institute":
        full = full.iloc[::-1]
    full_names = full.stop_name.tolist()
    CORRIDOR[:] = [(APP_NAME.get(n, n), n) for n in full_names]
    lat0, lon0 = full.stop_lat.mean(), full.stop_lon.mean()
    kx = 111.32 * math.cos(math.radians(lat0))

    def xy(lat, lon):          # local km: x = north, z = east
        return [round((lat - lat0) * 111.32, 4), round((lon - lon0) * kx, 4)]

    gname = {g: a for a, g in CORRIDOR}
    corridor_g = [g for _, g in CORRIDOR]
    i0, i1 = full_names.index(corridor_g[0]), full_names.index(corridor_g[-1])

    # ---- station level (elevated / underground) from OSM tags
    osm = json.loads(OSM.read_text())
    level = {}
    for f in osm["features"]:
        p = f["properties"]
        if f["geometry"]["type"] != "Point" or p.get("public_transport") != "station":
            continue
        n = p.get("name", "")
        if n in full_names:
            lv = str(p.get("level", ""))
            if str(p.get("layer")) == "1":
                level[n] = ("elevated", "DATA", "OSM layer=1")
            elif lv.startswith("-"):
                level[n] = ("underground", "DATA", f"OSM level={lv}")
    # Not tagged in OSM. The Green Line has 26 elevated and 3 underground stations (Wikipedia, "Green Line
    # (Namma Metro)"); OSM marks Majestic underground, so the other two are KR Market and Chickpete, and
    # Sampige Road is elevated.
    for n, kind in [("Krishna Rajendra Market", "underground"), ("Chickpete", "underground"),
                    ("Mantri Square Sampige Road", "elevated")]:
        level.setdefault(n, (kind, "DATA", "Wikipedia: 3 underground Green Line stations"))

    # ---- shape: the corridor slice of a full-length Green Line shape
    sid = full.shape_id.iloc[0]
    sh = shapes[shapes.shape_id == sid].sort_values("shape_pt_sequence")
    pts = sh[["shape_pt_lat", "shape_pt_lon"]].to_numpy()
    if np.hypot(*(pts[0] - full[["stop_lat", "stop_lon"]].iloc[0].to_numpy())) > \
       np.hypot(*(pts[-1] - full[["stop_lat", "stop_lon"]].iloc[0].to_numpy())):
        pts = pts[::-1]

    def nearest(lat, lon):
        return int(np.argmin((pts[:, 0] - lat) ** 2 + (pts[:, 1] - lon) ** 2))

    stations, legs = [], []
    for k, g in enumerate(corridor_g):
        row = full[full.stop_name == g].iloc[0]
        lv = level.get(g, ("elevated", "CHECK", "unknown"))
        stations.append({"id": k, "name": gname[g], "gtfs_name": g, "lat": round(row.stop_lat, 6),
                         "lon": round(row.stop_lon, 6), "xy": xy(row.stop_lat, row.stop_lon),
                         "level": lv[0], "level_tag": lv[1], "level_source": lv[2],
                         "shape_i": nearest(row.stop_lat, row.stop_lon)})
    a, b = stations[0]["shape_i"], stations[-1]["shape_i"]
    shape_corr = [xy(*p) for p in pts[min(a, b):max(a, b) + 1]]
    for s in stations:
        s["shape_i"] -= min(a, b)
    shape_full = [xy(*p) for p in pts]

    def km(p, q):
        return math.hypot(p[0] - q[0], p[1] - q[1])

    def path_km(i, j):
        seg = shape_corr[min(i, j):max(i, j) + 1]
        return sum(km(seg[k], seg[k + 1]) for k in range(len(seg) - 1))

    # ---- running times between corridor stations (northbound + southbound, weekday service)
    wk = st[st.service_id == "weekday"]
    times, runs, dwells = {}, {}, {n: [] for n in corridor_g}
    for d in (0, 1):
        diffs = {k: [] for k in range(len(CORRIDOR) - 1)}
        run = {k: [] for k in range(len(CORRIDOR) - 1)}
        for _, g in wk[wk.direction_id == d].groupby("trip_id"):
            g = g.set_index("stop_name")
            if not all(n in g.index for n in corridor_g):
                continue
            for n in corridor_g:
                dwells[n].append(g.loc[n, "td"] - g.loc[n, "t"])
            for k in range(len(CORRIDOR) - 1):
                diffs[k].append(abs(g.loc[corridor_g[k + 1], "t"] - g.loc[corridor_g[k], "t"]))
                a_, b_ = (corridor_g[k], corridor_g[k + 1])
                if g.loc[a_, "t"] > g.loc[b_, "t"]:
                    a_, b_ = b_, a_
                run[k].append(g.loc[b_, "t"] - g.loc[a_, "td"])
        times[d] = {k: float(np.median(v)) for k, v in diffs.items() if v}
        runs[d] = {k: float(np.median(v)) for k, v in run.items() if v}
    for stn in stations:
        stn["gtfs_dwell_min"] = round(float(np.median(dwells[stn["gtfs_name"]])), 3)
    for k in range(len(CORRIDOR) - 1):
        lv = [stations[k]["level"], stations[k + 1]["level"]]
        elev = 1.0 if lv == ["elevated", "elevated"] else 0.0 if lv == ["underground", "underground"] else 0.5
        legs.append({"from": k, "to": k + 1, "km": round(path_km(stations[k]["shape_i"], stations[k + 1]["shape_i"]), 3),
                     "gtfs_min": round(float(np.mean([times[d][k] for d in (0, 1) if k in times[d]])), 3),
                     "gtfs_run_min": round(float(np.mean([runs[d][k] for d in (0, 1) if k in runs[d]])), 3),
                     "elevated_share": elev,
                     # a leg between an elevated and an underground station has a tunnel portal: where exactly is [CHECK]
                     "elevated_tag": "DATA" if elev in (0.0, 1.0) else "CHECK"})

    # ---- corridor trip time, first/last train, trains per hour at MID, by service day and direction
    services = {}
    for svc in ("weekday", "monday", "sunday", "holiday"):
        s = st[st.service_id == svc]
        out = {}
        for d in (0, 1):
            sd = s[s.direction_id == d]
            mid = sd[sd.stop_name == dict(CORRIDOR)[MID]]
            th = (mid.t // 60).astype(int).value_counts().sort_index()
            trip_times = []
            for _, g in sd.groupby("trip_id"):
                g = g.set_index("stop_name")
                if corridor_g[0] in g.index and corridor_g[-1] in g.index:
                    trip_times.append(abs(g.loc[corridor_g[-1], "t"] - g.loc[corridor_g[0], "t"]))
            out[d] = {"trains_per_hour": {int(h): int(n) for h, n in th.items()},
                      "first": round(float(mid.t.min()), 1), "last": round(float(mid.t.max()), 1),
                      "corridor_trip_min": round(float(np.median(trip_times)), 2) if trip_times else None,
                      "trains_per_day": int(len(mid))}
        services[svc] = out

    # ---- connecting lines near the interchanges (for drawing only)
    def stub(route, near_name, radius_km=2.5):
        tr = trips[trips.route_id == route]
        sids = tr.shape_id.value_counts().index.tolist()
        if not sids:
            return []
        s = shapes[shapes.shape_id == sids[0]].sort_values("shape_pt_sequence")
        c = full[full.stop_name == near_name].iloc[0]
        p = [xy(r.shape_pt_lat, r.shape_pt_lon) for r in s.itertuples()]
        cxy = xy(c.stop_lat, c.stop_lon)
        return [q for q in p if km(q, cxy) <= radius_km]

    # ---- connecting lines: trains per hour (both directions together) at the interchange, by service day
    st_all = load(zf, "stop_times.txt").merge(stops[["stop_id", "stop_name"]], on="stop_id").merge(
        trips[["trip_id", "route_id", "service_id"]], on="trip_id")
    st_all["t"] = st_all.arrival_time.map(hms)
    conn_tt = {}
    for route, at in (("PURPLE", "Nadaprabhu Kempegowda Station, Majestic"), ("YELLOW", "Rashtreeya Vidyalaya Road")):
        rec = {}
        for svc in ("weekday", "monday", "sunday", "holiday"):
            g = st_all[(st_all.route_id == route) & (st_all.stop_name == at) & (st_all.service_id == svc)]
            th = (g.t // 60).astype(int).value_counts().sort_index()
            rec[svc] = {int(h): int(n) for h, n in th.items()}
        conn_tt[route.title() + " Line"] = {"station": at, "trains_per_hour_both_directions": rec}

    out = {
        "connections_timetable": conn_tt,
        "source": "Unofficial BMRCL GTFS (github.com/Vonter/bmrcl-gtfs, ODbL): BMRCL published timetable + "
                  "OpenStreetMap stations/shape. Intermediate-station times are estimated by the GTFS author.",
        "gtfs_version": open(GTFS, "rb") and zf.read("feed_info.txt").decode().splitlines()[1].split(",")[5],
        "origin_latlon": [round(lat0, 6), round(lon0, 6)],
        "corridor": {"stations": stations, "legs": legs, "shape": shape_corr},
        "full_line": {"stations": [{"name": n, "xy": xy(*full[full.stop_name == n][["stop_lat", "stop_lon"]].iloc[0])}
                                   for n in full_names], "shape": shape_full,
                      "corridor_range": [i0, i1], "corridor_shape_range": [int(min(a, b)), int(max(a, b))]},
        "connections": {"Purple Line": stub("PURPLE", "Nadaprabhu Kempegowda Station, Majestic"),
                        "Yellow Line": stub("YELLOW", "Rashtreeya Vidyalaya Road")},
        "services": services,
    }
    OUT.write_text(json.dumps(out))
    print("Corridor legs (km, GTFS min, elevated share):")
    for l in legs:
        print(f"  {stations[l['from']]['name']:>22} -> {stations[l['to']]['name']:<22} {l['km']:.2f} km  "
              f"{l['gtfs_min']:.2f} min (run {l['gtfs_run_min']:.2f})  elev={l['elevated_share']} [{l['elevated_tag']}]")
    print("GTFS dwell (min):", {x["name"]: x["gtfs_dwell_min"] for x in stations})
    for svc, v in services.items():
        print(svc, {d: (v[d]["corridor_trip_min"], v[d]["trains_per_day"]) for d in v})
    print("trains/hour northbound at", MID, "weekday:", services["weekday"][0]["trains_per_hour"])
    for k, v in conn_tt.items():
        print(k, "weekday trains/hour (both dirs):", v["trains_per_hour_both_directions"]["weekday"])
    print("Wrote", OUT, f"({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
