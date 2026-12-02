"""Commuter-facing answers, built ONLY from the feed (works the same on simulated or real data).

    station_board(station)            next trains each way: predicted arrival, delay, cause, coach crowding
    coach_forecast(train, trip, st)   how full each coach will be when it reaches your station
    plan(origin, dest, arrive_by, walk)  Leave Now: when to leave, which train, which coach
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from config import (COACH_CAP, COACH_POSITION, DIRECTIONS, INTERCHANGES, N_COACHES, STATIONS, WOMEN_COACH,
                    clock)
from feed import FEED, _predict, band, stopped_cause
from params import P
import rules

HORIZON = 120          # minutes of timetable to look at
MIN_SHOWN = 0.75       # a predicted delay this big (min) is shown to commuters
SAFETY_BUFFER = 2.0    # minutes on the platform before the train


# ----------------------------------------------------------------- delay for any upcoming pass
_CACHE = {}


def _trip_forecast(train, trip):
    """Predicted delay at every station of (train, trip). Uses the live forecast when the train is
    already on that trip; otherwise projects one from the delay it is expected to carry into it."""
    p = FEED.preds.get(train)
    tr = FEED.trains.get(train, {})
    key = (train, trip, p["made_at"] if p else None, tr.get("time"), tuple(FEED.cond.values()),
           round(FEED.range_k, 2), id(FEED.timetable.get((train, trip))))
    hit = _CACHE.get((train, trip))
    if hit and hit[0] == key:
        out = hit[1]
    else:
        out = _trip_forecast_raw(train, trip)
        if len(_CACHE) > 500:
            _CACHE.clear()
        _CACHE[(train, trip)] = (key, out)
    return _apply_floor(train, trip, out)


def _live_floor(train, trip):
    """A train can't be less late than it already is: if it hasn't reached its next station and
    that station's scheduled time has passed, every later stop is at least that late (no recovery
    assumed). Catches a train stuck on a fault or at a signal before the model hears about it."""
    tr = FEED.trains.get(train)
    tt = FEED.timetable.get((train, trip))
    if not tr or not tt or tr.get("trip") != trip or tr.get("station") not in tt["order"]:
        return 0.0
    order = tt["order"]
    i = order.index(tr["station"])
    if tr["state"] == "running" and i + 1 < len(order):
        return max(0.0, FEED.now - tt["stops"][order[i + 1]][0])
    if tr["state"] == "at_station":
        return max(0.0, FEED.now - tt["stops"][tr["station"]][1])
    return 0.0


def _apply_floor(train, trip, fc):
    if not fc:
        return fc
    floor = _live_floor(train, trip)
    if fc["projected"]:
        floor = min(P["HEADWAY"], max(0.0, _live_floor(train, trip - 1) - (P["TURN_SCHED"] - P["TURN_MIN"])))
    if floor <= 0:
        return fc
    stops = {}
    for s, f in fc["stops"].items():
        g = dict(f)
        if g["delay"] < floor:
            g["delay"], g["low"], g["high"] = floor, max(g["low"], floor), max(g["high"], floor + 1.0)
        stops[s] = g
    return {**fc, "stops": stops, "fault_recent": fc["fault_recent"] or bool(FEED.trains.get(train, {}).get("fault"))}


def _trip_forecast_raw(train, trip):
    tt = FEED.timetable.get((train, trip))
    if not tt:
        return None
    p = FEED.preds.get(train)
    if p and p["trip"] == trip:
        out = {s: dict(f) for s, f in p["targets"].items()}
        tr = FEED.trains.get(train, {})
        if tr.get("trip") == trip and tr.get("station") is not None:
            out.setdefault(tr["station"], {"delay": max(0.0, tr["delay"]), "low": max(0.0, tr["delay"]),
                                           "high": max(0.0, tr["delay"]), "factor": "none", "impact": {}})
        return {"stops": out, "fault_recent": p["fault_recent"], "hour": p["hour"], "projected": False,
                "leader_delay": p.get("leader_delay", 0.0)}

    # trip not started yet: carry-over delay from the previous trip, minus the turnaround slack
    carry = 0.0
    prev = FEED.preds.get(train)
    if prev and prev["trip"] == trip - 1 and prev["targets"]:
        last = prev["targets"][max(prev["targets"], key=lambda s: prev["targets"][s]["sched_arr"])]
        carry = max(0.0, last["delay"] - (P["TURN_SCHED"] - P["TURN_MIN"]))
    elif FEED.trains.get(train, {}).get("trip") == trip - 1:
        carry = max(0.0, FEED.trains[train]["delay"] - (P["TURN_SCHED"] - P["TURN_MIN"]))
    if carry > P["HEADWAY"]:
        carry = 0.0          # it will be re-timetabled into a later slot (service regulation)
    order = tt["order"]
    start = order[0]
    hour = int(tt["stops"][start][1] // 60) % 24
    rows = [dict(current_station=start, target_station=s, stops_ahead=k, direction=tt["direction"],
                 target_is_interchange=int(s in INTERCHANGES), hour=hour,
                 rain_level=FEED.cond["rain_level"], festival=FEED.cond["festival"],
                 current_delay=carry, leader_delay=0.0,
                 gap_to_leader=rules.headway(P, hour, FEED.cond.get("day", "weekday")) + carry,
                 fault_now=0.0, recent_fault_min=0.0,
                 crowd_max=0.0, crowd_mean=0.0) for k, s in enumerate(order[1:], start=1)]
    mid, lo, hi, factor, impacts = _predict(pd.DataFrame(rows))
    stops = {start: {"delay": carry, "low": carry, "high": carry, "factor": "none", "impact": {}}}
    for k, s in enumerate(order[1:]):
        stops[s] = {"delay": float(mid[k]), "low": float(lo[k]), "high": float(hi[k]), "factor": str(factor[k]),
                    "impact": impacts[k]}
    k = FEED.range_k
    for f in stops.values():
        f["low"], f["high"] = max(0.0, f["delay"] - k * (f["delay"] - f["low"])), f["delay"] + k * (f["high"] - f["delay"])
    return {"stops": stops, "fault_recent": False, "hour": hour, "projected": True, "leader_delay": carry}


def _passed(train, trip, station):
    tr = FEED.trains.get(train)
    if not tr or tr.get("trip") is None:
        return False
    if tr["trip"] > trip:
        return True
    if tr["trip"] < trip:
        return False
    order = FEED.timetable[(train, trip)]["order"]
    cur = order.index(tr["station"]) if tr["station"] in order else -1
    tgt = order.index(station)
    return cur > tgt or (cur == tgt and tr["state"] == "running")


def upcoming(station, direction, horizon=HORIZON):
    """All scheduled passes of `station` in `direction` that have not happened yet."""
    out = []
    now = FEED.now
    for (train, trip), tt in FEED.timetable.items():
        if tt["direction"] != direction or station not in tt["stops"]:
            continue
        if tt["order"][-1] == station:         # trains terminate here: nobody boards in this direction
            continue
        sa, sd = tt["stops"][station]
        if sd > now + horizon or sd < now - 60 or _passed(train, trip, station):
            continue
        out.append((train, trip, sa, sd))
    return sorted(out, key=lambda x: x[2])


# ----------------------------------------------------------------- coach crowding forecast
def coach_forecast(train, trip, station):
    """Expected people per coach when the doors open at `station` (after people get off there).
    Starts from the model's estimate of each coach now, then rolls forward stop by stop with the
    expected alighting share and expected boarders. The demand numbers come from BMRCL's real
    ridership (params.py, calibrated by model/calibrate_demand.py)."""
    tt = FEED.timetable[(train, trip)]
    order = tt["order"]
    tr = FEED.trains.get(train, {})
    if tr.get("coaches_trip") == trip and tr.get("coaches") and tr.get("coaches_at") in order:
        load = np.array([c["estimated"] for c in tr["coaches"]], dtype=float)
        i0 = order.index(tr["coaches_at"]) + 1
    else:
        load, i0 = np.zeros(N_COACHES), 0
    i_tgt = order.index(station)
    d = tt["direction"]
    cond = FEED.cond
    for i in range(i0, i_tgt + 1):
        s = order[i]
        load *= 1 - rules.alight_share(P, s, d, cond.get("day", "weekday"), (cond.get("local_event") or {}).get("key"),
                                       int(tt["stops"][s][0] // 60) % 24)
        if i == i_tgt:
            break
        hour = int(tt["stops"][s][0] // 60) % 24
        ev = (cond.get("local_event") or {}).get("key")
        day = cond.get("day", "weekday")
        rate = rules.base_rate(P, s, d, hour, cond["rain_level"], cond["festival"], 1.0, day, ev)
        boarders = rate * rules.headway(P, hour, day)
        w = np.array(P["W_CABIN"]) * np.clip(1 - load / COACH_CAP, 0.05, 1)
        load = np.minimum(COACH_CAP, load + boarders * w / w.sum())
    coaches = [{"coach": c + 1, "position": COACH_POSITION[c], "people": int(round(load[c])),
                "pct": int(round(load[c] / COACH_CAP * 100)), "level": band(load[c] / COACH_CAP),
                "women_only": c + 1 == WOMEN_COACH}
               for c in range(N_COACHES)]
    return {**coach_advice(coaches), "coaches": coaches}


def coach_advice(coaches):
    """Best coach for everyone (never the women-only coach) and, separately, the best for women."""
    general = [c for c in coaches if not c.get("women_only")]
    best = min(general, key=lambda c: c["people"])
    worst = max(general, key=lambda c: c["people"])
    best_w = min(coaches, key=lambda c: c["people"])
    advice = None
    if worst["people"] - best["people"] >= 15 and worst["level"] != "low":
        advice = (f"Board coach {best['coach']} ({best['position']}): about "
                  f"{worst['people'] - best['people']} fewer people than coach {worst['coach']}.")
    level = max(coaches, key=lambda c: ["low", "medium", "high"].index(c["level"]))["level"]
    return {"best": best["coach"], "best_women": best_w["coach"], "women_coach": WOMEN_COACH,
            "advice": advice, "level": level}


def _pass_view(train, trip, station, sa, sd, fc=None):
    fc = fc or _trip_forecast(train, trip)
    f = fc["stops"].get(station, {"delay": 0.0, "low": 0.0, "high": 0.0, "factor": "none"}) if fc else \
        {"delay": 0.0, "low": 0.0, "high": 0.0, "factor": "none"}
    cause = FEED.explain(f["factor"], fc["fault_recent"] if fc else False, fc["hour"] if fc else None,
                         max(0.0, f["delay"]), fc.get("leader_delay", 0.0) if fc else 0.0, train=train)
    live = FEED.trains.get(train, {})
    if live.get("fault") and live.get("trip") in (trip, trip - 1):
        cause = stopped_cause(train)
    delay = max(0.0, f["delay"])
    if delay < MIN_SHOWN and cause["key"] != "fault":
        cause = FEED.explain("none")          # on time: no cause to show
    pred = sa + delay
    status = "on_time" if delay < MIN_SHOWN else "minor" if delay < 3 else "delayed"
    if live.get("fault") and live.get("trip") in (trip, trip - 1):
        status = "disrupted"
    return {"train": train, "trip": trip, "station": STATIONS[station],
            "scheduled": clock(sa), "expected": clock(pred), "expected_min": pred, "sched_min": sa,
            "eta_min": round(max(0.0, pred - FEED.now), 1), "delay": round(delay, 1),
            "range": [round(max(0.0, f["low"]), 1), round(max(0.0, f["high"]), 1)],
            "status": status, "cause": cause, "projected": bool(fc and fc["projected"]),
            "why": why(f.get("impact", {}), train) if delay >= MIN_SHOWN else [],
            "connection": connection(station, sa, pred),
            "crowd": coach_forecast(train, trip, station)}


WHY = {"rain": ("🌧️", "Rain"), "festival": ("🎉", "Festival crowds"), "crowding": ("👥", "Crowding"),
       "fault": ("⚠️", "Technical fault"), "knock_on": ("🚇", "Train ahead")}


def why(impact, train=None):
    """The model's what-if breakdown in words: how many minutes each cause adds (largest first)."""
    out = []
    for k, v in sorted((impact or {}).items(), key=lambda kv: -kv[1]):
        if v >= 0.2:
            icon, text = WHY[k]
            if k == "fault" and train and FEED.trains.get(train, {}).get("fault_kind"):
                from feed import fault_label
                icon, text = fault_label(FEED.trains[train]["fault_kind"])
            if k == "festival" and FEED.cond.get("event_name"):
                text = f"{FEED.cond['event_name']} crowds"
            out.append({"key": k, "icon": icon, "text": text, "minutes": round(v, 1)})
    return out


# ----------------------------------------------------------------- connecting lines
def _next_regular(station, t):
    """Next timetabled train of the connecting line at `station` at or after t."""
    c = P["CONNECTIONS"][station]
    return c["offset"] + np.ceil((t - c["offset"]) / c["headway"]) * c["headway"]


def _next_departure(station, t):
    """When you will actually leave on the connecting line if you reach its platform at t:
    the next timetabled train, plus however late that line is running right now."""
    return _next_regular(station, t) + FEED.cond["line_delay"].get(station, 0.0)


def connection(station, sched_arr, pred_arr):
    """At an interchange: the connecting train you planned on (Green on time, other line on time)
    versus the one you will really leave on (Green Line forecast + the other line's delay)."""
    if station not in P["CONNECTIONS"]:
        return None
    c = P["CONNECTIONS"][station]
    planned = _next_regular(station, sched_arr + c["walk"])
    catch = _next_departure(station, pred_arr + c["walk"])
    extra = catch - planned
    line_late = FEED.cond["line_delay"].get(station, 0.0)
    missed = _next_regular(station, pred_arr + c["walk"]) > planned + 0.01
    if missed:
        text = f"Misses the {clock(planned)} {c['line']} train; next one {clock(catch)} (+{extra:.0f} min)"
    elif extra >= 0.5:
        text = f"{c['line']} running {line_late:.0f} min late: you leave {clock(catch)} instead of {clock(planned)}"
    else:
        text = f"Catches the {clock(catch)} {c['line']} train as planned"
    return {"line": c["line"], "color": c["color"], "walk": c["walk"], "headway": c["headway"],
            "line_delay": round(line_late, 1), "planned": clock(planned), "catch": clock(catch),
            "missed": bool(missed), "late": bool(extra >= 0.5), "extra_wait": round(max(0.0, extra), 1), "text": text}


def connections_board():
    """For each interchange: the connecting line's state and every tracked train due there."""
    out = []
    for s, c in P["CONNECTIONS"].items():
        arrivals = []
        for d in (0, 1):
            for train, trip, sa, sd in upcoming(s, d, horizon=90)[:2]:
                fc = _trip_forecast(train, trip)
                f = fc["stops"].get(s, {"delay": 0.0}) if fc else {"delay": 0.0}
                pred = sa + max(0.0, f["delay"])
                arrivals.append({"train": train, "direction": DIRECTIONS[d], "scheduled": clock(sa),
                                 "expected": clock(pred), "delay": round(max(0.0, f["delay"]), 1),
                                 "eta_min": round(max(0.0, pred - FEED.now), 1),
                                 "connection": connection(s, sa, pred)})
        arrivals.sort(key=lambda a: a["eta_min"])
        nxt = _next_departure(s, FEED.now)
        out.append({"station": STATIONS[s], "station_id": s, "line": c["line"], "color": c["color"],
                    "headway": c["headway"], "line_delay": round(FEED.cond["line_delay"].get(s, 0.0), 1),
                    "next_departure": clock(nxt), "arrivals": arrivals})
    return out


def station_board(station, limit=3):
    out = {"station": STATIONS[station], "now": clock(FEED.now), "directions": []}
    for d in (0, 1):
        passes = upcoming(station, d)[:limit]
        out["directions"].append({"direction": d, "label": DIRECTIONS[d],
                                  "trains": [_pass_view(tr, k, station, sa, sd) for tr, k, sa, sd in passes]})
    return out


def _worst_ahead(train):
    p = FEED.preds.get(train)
    tr = FEED.trains.get(train, {})
    if not p or p["trip"] != tr.get("trip") or not p["targets"]:
        return 0.0
    return max(f["delay"] for f in p["targets"].values())


def line_status():
    """One line per train in service + overall status for the home screen."""
    trains = []
    for tid, tr in sorted(FEED.trains.items()):
        if tr.get("trip") is None or (tid, tr["trip"]) not in FEED.timetable:
            continue
        p = FEED.preds.get(tid)
        factor, fr, hour = "none", False, None
        if p and p["trip"] == tr["trip"] and p["targets"]:
            first = p["targets"][min(p["targets"], key=lambda s: p["targets"][s]["sched_arr"])]
            factor, fr, hour = first["factor"], p["fault_recent"], p["hour"]
        live_delay = max(0.0, tr["delay"], _live_floor(tid, tr["trip"]))
        cause = FEED.explain(factor, fr or bool(tr.get("fault_delay")), hour, live_delay,
                             p.get("leader_delay", 0.0) if p else 0.0, train=tid)
        if tr.get("fault"):
            cause = stopped_cause(tid)
        ahead, why_list = 0.0, []
        if p and p["trip"] == tr["trip"] and p["targets"]:
            last = max(p["targets"], key=lambda s: p["targets"][s]["sched_arr"])
            ahead = p["targets"][last]["delay"]
            why_list = why(p["targets"][last].get("impact"), tid)
            end = STATIONS[last]
        else:
            end = None
        trains.append({"train": tid, "direction": DIRECTIONS[tr["direction"]], "at": STATIONS[tr["station"]],
                       "state": tr["state"], "delay": round(live_delay, 1), "cause": cause,
                       "fault": tr.get("fault", False), "fault_kind": tr.get("fault_kind"),
                       "station_id": tr["station"], "direction_id": tr["direction"],
                       "range": ([round(max(0.0, p["targets"][last]["low"]), 1), round(p["targets"][last]["high"], 1)]
                                 if p and p["trip"] == tr["trip"] and p["targets"] else None), "predicted_end": round(max(ahead, live_delay), 1),
                       "end_station": end, "why": why_list,
                       "coaches": tr.get("coaches"), "sensors_at": STATIONS[tr["coaches_at"]] if tr.get("coaches_at") is not None and tr.get("coaches_trip") == tr["trip"] else None,
                       "advice": coach_advice([{**c, "people": c["estimated"], "position": COACH_POSITION[c["coach"] - 1],
                                                "women_only": c["coach"] == WOMEN_COACH} for c in tr["coaches"]])
                                 if tr.get("coaches") and tr.get("coaches_trip") == tr["trip"] else None})
    worst = max([t["delay"] for t in trains] + [_worst_ahead(t["train"]) for t in trains], default=0)
    faults = [t for t in trains if t["fault"]]
    if faults:
        level, text = "disrupted", f"Disruption: technical fault on {', '.join(t['train'] for t in faults)}"
    elif worst >= 3:
        level, text = "delayed", f"Delays of up to {worst:.0f} min"
    elif worst >= MIN_SHOWN:
        level, text = "minor", "Minor delays"
    else:
        level, text = "good", "Good service"
    c = FEED.cond
    conditions = []
    if c["rain_level"]:
        conditions.append({"icon": "🌧️", "text": "Heavy rain" if c["rain_level"] == 2 else "Rain"})
    if c["festival"]:
        conditions.append({"icon": "🎉", "text": c["event_name"] or "Festival / holiday"})
    if c.get("local_event"):
        ev = c["local_event"]
        conditions.append({"icon": "🎉", "text": f"{ev['name']} at {STATIONS[ev['station']]}"})
    hour = int(FEED.now // 60) % 24
    from config import RUSH_HOURS
    if hour in RUSH_HOURS:
        conditions.append({"icon": "👥", "text": "Rush hour"})
    for s, late in c["line_delay"].items():
        if late >= 1:
            conditions.append({"icon": "🔁", "text": f"{P['CONNECTIONS'][s]['line']} +{late:.0f} min"})
    return {"line": "Green Line", "now": clock(FEED.now), "level": level, "text": text,
            "conditions": conditions, "trains": trains, "alerts": list(FEED.alerts)[:5]}


# ----------------------------------------------------------------- Leave Now
def plan(origin, dest, arrive_by, walk_min=10, avoid_crowds=True):
    if origin == dest:
        raise ValueError("Pick two different stations.")
    d = 0 if dest > origin else 1
    now = FEED.now
    options = []
    for train, trip, sa, sd in upcoming(origin, d, horizon=180):
        tt = FEED.timetable[(train, trip)]
        if dest not in tt["stops"]:
            continue
        fc = _trip_forecast(train, trip)
        o = fc["stops"].get(origin, {"delay": 0, "low": 0, "high": 0, "factor": "none"})
        t = fc["stops"].get(dest, {"delay": 0, "low": 0, "high": 0, "factor": "none"})
        dep = sa + max(0.0, o["delay"])                      # predicted arrival at your platform
        dep_early = sa + max(0.0, o["low"])                  # it could come this early
        arr = tt["stops"][dest][0] + max(0.0, t["delay"])
        arr_worst = tt["stops"][dest][0] + max(0.0, t["high"])
        leave = dep_early - walk_min - SAFETY_BUFFER
        if leave < now - 0.5:
            continue
        view = _pass_view(train, trip, origin, sa, sd, fc)
        options.append({"train": train, "leave_at": clock(leave), "leave_min": leave,
                        "leave_in": round(max(0.0, leave - now), 1),
                        "board_at": clock(dep), "arrive": clock(arr), "arrive_worst": clock(arr_worst),
                        "arrive_min": arr, "arrive_worst_min": arr_worst,
                        "ride_min": round(arr - dep, 1), "delay_origin": round(max(0, o["delay"]), 1),
                        "delay_dest": round(max(0, t["delay"]), 1),
                        # times are shown to the minute (rounded down), so arriving within the minute you asked for is on time
                        "on_time": arr_worst < arrive_by + 1, "likely_on_time": arr < arrive_by + 1,
                        "cause": view["cause"], "crowd": view["crowd"], "projected": view["projected"],
                        "direction": DIRECTIONS[d]})
    options.sort(key=lambda o: o["leave_min"])
    safe = [o for o in options if o["on_time"]]
    result = {"origin": STATIONS[origin], "dest": STATIONS[dest], "arrive_by": clock(arrive_by),
              "walk_min": walk_min, "now": clock(now), "direction": DIRECTIONS[d]}
    if not safe:
        best = next((o for o in options if o["likely_on_time"]), options[0] if options else None)
        result.update(status="late" if best else "none", recommended=best,
                      message=("You can't be sure to make it by " + clock(arrive_by) +
                               (f". Best option: leave now and you should arrive around {best['arrive']}." if best else ".")),
                      alternatives=[o for o in options if o is not best][:2])
        return result
    rec = safe[-1]                                          # leave as late as safely possible
    comfort = None
    if avoid_crowds and rec["crowd"]["level"] == "high":
        calmer = [o for o in safe if o["crowd"]["level"] != "high" and o is not rec]
        if calmer:
            comfort = calmer[-1]
    slack = arrive_by - rec["arrive_worst_min"]
    result.update(status="ok", recommended=rec, comfort=comfort,
                  message=f"Leave at {rec['leave_at']} and take train {rec['train']} at {rec['board_at']}.",
                  slack_min=round(slack, 1),
                  alternatives=[o for o in safe if o is not rec and o is not comfort][-2:][::-1])
    return result
