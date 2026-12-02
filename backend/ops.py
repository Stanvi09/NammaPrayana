"""Station operations for the staff portal: lifts / escalators, coach recommendations, daily summary.

Coach recommendations are shown to STAFF only, never to passengers: if every passenger got the same
"board coach 3" tip, coach 3 would fill up. Staff see the whole picture and spread people out.
"""
from __future__ import annotations

import json
import threading
import time

from config import COACH_CAP, DIRECTIONS, N_COACHES, ROOT, STATIONS, WOMEN_COACH, clock
from feed import FEED
from params import P
import planner

LAYOUT = P["PLATFORM_LAYOUT"]
_EQ_FILE = ROOT / "data" / "equipment_status.json"
_EQ_LOCK = threading.Lock()


def _where(pos):
    return "south end" if pos < 0.33 else "north end" if pos > 0.67 else "middle"


def _items():
    out = []
    for s, lay in LAYOUT.items():
        for i, pos in enumerate(lay.get("lifts", [])):
            out.append({"id": f"{s}-lift-{i}", "station_id": s, "type": "lift", "pos": pos,
                        "label": f"Lift ({_where(pos)})"})
        for i, pos in enumerate(lay.get("escalators", [])):
            out.append({"id": f"{s}-esc-{i}", "station_id": s, "type": "escalator", "pos": pos,
                        "label": f"Escalator ({_where(pos)})"})
        if lay.get("transfer"):
            t = lay["transfer"]
            out.append({"id": f"{s}-transfer", "station_id": s, "type": "transfer", "pos": t["pos"],
                        "line": t["line"], "label": f"Escalator to {t['line']} ({_where(t['pos'])})"})
    return out


def _load_status():
    try:
        return json.loads(_EQ_FILE.read_text())
    except Exception:
        return {}


_STATUS = _load_status()


def equipment(station=None):
    out = []
    for it in _items():
        if station is not None and it["station_id"] != station:
            continue
        st = _STATUS.get(it["id"], {})
        out.append({**it, "station": STATIONS[it["station_id"]], "working": st.get("working", True),
                    "note": st.get("note", ""), "updated_by": st.get("by"), "updated_at": st.get("at")})
    return out


def set_equipment(eid, working, note="", by=""):
    if eid not in {i["id"] for i in _items()}:
        raise KeyError(eid)
    with _EQ_LOCK:
        _STATUS[eid] = {"working": bool(working), "note": note, "by": by,
                        "at": time.strftime("%Y-%m-%d %H:%M")}
        _EQ_FILE.write_text(json.dumps(_STATUS, indent=1))
    return equipment()


def _working(station, kind):
    return [i for i in equipment(station) if i["type"] == kind and i["working"]]


# ------------------------------------------------------------------ coach positions
def coach_pos(coach, direction):
    """Where coach `coach` (1 = front) stops along the platform, 0 = south end, 1 = north end."""
    f = (coach - 0.5) / N_COACHES
    return 1 - f if direction == 0 else f


def _nearest(pos, direction, coaches, avoid_high=True):
    """Coach closest to a point on the platform; skips packed coaches when a neighbour has room."""
    ranked = sorted(coaches, key=lambda c: abs(coach_pos(c["coach"], direction) - pos))
    if avoid_high:
        for c in ranked[:2]:
            if c["level"] != "high":
                return c, c is not ranked[0]
    return ranked[0], False


def _recommend(station, direction, coaches, train):
    recs = []
    general = [c for c in coaches if not c["women_only"]]
    room = sorted([c for c in general if c["level"] != "high"], key=lambda c: c["people"])
    if room:
        cap60 = 0.6 * COACH_CAP
        spaces = sum(max(0, int(cap60 - c["people"])) for c in room)
        names = " and ".join(f"coach {c['coach']} ({_where(coach_pos(c['coach'], direction))})" for c in room[:2])
        recs.append({"key": "general", "icon": "🧍", "title": "General boarding",
                     "coach": room[0]["coach"],
                     "text": f"Spread people towards {names}: room for about {spaces} more "
                             "before they get crowded."})
    else:
        best = min(general, key=lambda c: c["people"])
        recs.append({"key": "general", "icon": "🧍", "title": "General boarding", "coach": best["coach"],
                     "text": f"All coaches are crowded. Coach {best['coach']} has the most room; "
                             "consider holding people for the next train."})
    wc = next(c for c in coaches if c["women_only"])
    recs.append({"key": "women", "icon": "♀️", "title": "Women passengers", "coach": wc["coach"],
                 "text": f"Coach {wc['coach']} is women-only: {wc['level']} ({wc['pct']}%)."
                         + ("" if wc["level"] != "high" else
                            f" It is full; coach {min(general, key=lambda c: c['people'])['coach']} is the next best.")})
    # people changing lines further along this trip
    order = list(range(len(STATIONS))) if direction == 0 else list(range(len(STATIONS) - 1, -1, -1))
    ahead = order[order.index(station) + 1:]
    for s in ahead:
        lay = LAYOUT.get(s, {})
        if not lay.get("transfer"):
            continue
        t = lay["transfer"]
        working = [i for i in equipment(s) if i["type"] == "transfer"]
        if working and not working[0]["working"]:
            lifts = _working(s, "lift")
            if lifts:
                c, moved = _nearest(lifts[0]["pos"], direction, general)
                recs.append({"key": "transfer", "icon": "🔁", "title": f"Changing to {t['line']} at {STATIONS[s]}",
                             "coach": c["coach"], "line": t["line"], "warning": True,
                             "text": f"The escalator to the {t['line']} is out of service. Coach {c['coach']} "
                                     f"stops nearest the lift ({c['level']} crowd)."})
            continue
        c, moved = _nearest(t["pos"], direction, general)
        recs.append({"key": "transfer", "icon": "🔁", "title": f"Changing to {t['line']} at {STATIONS[s]}",
                     "coach": c["coach"], "line": t["line"],
                     "text": f"Coach {c['coach']} stops {'near' if moved else 'at'} the escalator to the {t['line']} "
                             f"({c['level']} crowd, {c['pct']}%)"
                             + (". The nearest coach is packed, so this is the next one along." if moved else ".")})
    lifts = _working(station, "lift")
    if lifts:
        c, moved = _nearest(lifts[0]["pos"], direction, coaches, avoid_high=False)
        recs.append({"key": "lift", "icon": "♿", "title": "Lift / wheelchair users", "coach": c["coach"],
                     "text": f"Coach {c['coach']} stops nearest the lift at {STATIONS[station]}"
                             + (" (women-only coach: for women and their companions)." if c["women_only"] else ".")})
    else:
        recs.append({"key": "lift", "icon": "♿", "title": "Lift / wheelchair users", "coach": None, "warning": True,
                     "text": f"No working lift at {STATIONS[station]}. Assist wheelchair users in person."})
    return recs


def staff_coaches(station):
    out = {"station": STATIONS[station], "station_id": station, "now": clock(FEED.now), "directions": []}
    for d in (0, 1):
        trains = []
        for train, trip, sa, sd in planner.upcoming(station, d)[:2]:
            view = planner._pass_view(train, trip, station, sa, sd)
            coaches = view["crowd"]["coaches"]
            for c in coaches:
                c["stop_pos"] = round(coach_pos(c["coach"], d), 3)
            live = FEED.trains.get(train, {})
            sensors = None
            if live.get("coaches") and live.get("coaches_trip") == trip and live.get("coaches_at") is not None:
                sensors = {"at": STATIONS[live["coaches_at"]],
                           "coaches": [{"coach": c["coach"], "sensor": c["sensor_count"], "model": c["estimated"],
                                        "pct": c["pct"], "level": c["level"]} for c in live["coaches"]]}
            trains.append({"train": train, "expected": view["expected"], "eta_min": view["eta_min"],
                           "delay": view["delay"], "status": view["status"], "cause": view["cause"],
                           "coaches": coaches, "sensors": sensors, "projected": view["projected"],
                           "recommendations": _recommend(station, d, coaches, train)})
        out["directions"].append({"direction": d, "label": DIRECTIONS[d], "trains": trains,
                                  "layout": equipment(station)})
    out["live"] = live_counts()
    return out


def live_counts():
    """Every train's latest coach count (sensor -> model), whatever station / platform is selected:
    the numbers that match the simulation right after the doors close."""
    out = []
    for train in sorted(FEED.trains):
        tr = FEED.trains[train]
        trip, at = tr.get("coaches_trip"), tr.get("coaches_at")
        if not tr.get("coaches") or trip is None or at is None or tr.get("trip") != trip:
            continue
        tt = FEED.timetable.get((train, trip))
        if not tt or at not in tt["order"]:
            continue
        order = tt["order"]
        i = order.index(at)
        nxt = order[i + 1] if i + 1 < len(order) - 1 else None    # no boarding at the last stop
        out.append({"train": train, "at": STATIONS[at], "direction": tt["direction"],
                    "next_id": nxt, "next": STATIONS[nxt] if nxt is not None else None,
                    "coaches": [{"coach": c["coach"], "pct": c["pct"], "people": c["estimated"],
                                 "level": c["level"]} for c in tr["coaches"]]})
    return out


def summary():
    st = planner.line_status()
    hours = sorted(P["RATE_BY_HOUR"].items(), key=lambda kv: -kv[1])[:3]
    eq = equipment()
    return {"now": clock(FEED.now), "level": st["level"], "text": st["text"], "conditions": st["conditions"],
            "worst_delay": max([t["predicted_end"] for t in st["trains"]] + [0]),
            "trains": [{"train": t["train"], "delay": t["delay"], "cause": t["cause"], "fault": t["fault"]}
                       for t in st["trains"]],
            "accuracy": FEED.accuracy(), "alerts": st["alerts"],
            "peak_hours": [{"hour": f"{h:02d}:00", "rate": round(r, 1)} for h, r in sorted(hours)],
            "equipment_out": [i for i in eq if not i["working"]], "equipment_total": len(eq)}
