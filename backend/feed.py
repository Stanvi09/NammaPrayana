"""The data feed: the ONLY thing the app and the models read from.

Anything can write into it through the same five ingest calls:

    set_timetable(train, trip, direction, stops)      scheduled arrival/departure per station
    arrival(train, trip, station, t)                  train reached a station
    departure(train, trip, station, t, sensor_counts) doors closed; raw people count per coach
    fault(train, t, active, station=None)             hardware fault started / cleared
    conditions(rain_level, festival, event_name)      weather + calendar

Today the built-in simulator calls them. Tomorrow BMRCL / your hardware calls them over HTTP
(POST /api/feed/...), and nothing else changes. Times are minutes since midnight (service day).
"""
from __future__ import annotations

import threading
from collections import deque

import joblib
import numpy as np
import pandas as pd

from config import (COACH_CAP, DELAY_MODEL_PATH, DIRECTIONS, INTERCHANGES, N_COACHES, N_STATIONS,
                    OCC_MODEL_PATH, RUSH_HOURS, STATIONS, clock)
from params import P
import rules

LOCK = threading.RLock()

# ----------------------------------------------------------------------------- models
_delay_bundle = joblib.load(DELAY_MODEL_PATH)
_occ = joblib.load(OCC_MODEL_PATH)

from model_utils import predict_bundle  # noqa: E402

FACTOR_THRESHOLD = 0.3   # minutes a factor must add before it is named (same as model/predict.py)


IMPACTS = ("rain", "festival", "crowding", "fault", "knock_on")

# What train / signalling systems report when they raise a fault. The TYPE comes from the report;
# how many minutes it adds comes from the delay model's what-if test.
FAULT_KINDS = {
    "software": ("💻", "Train software fault"),
    "signal": ("🚦", "Signal failure"),
    "door": ("🚪", "Door fault"),
    "power": ("⚡", "Power supply fault"),
    "track": ("🛤️", "Track / point failure"),
    "medical": ("🚑", "Passenger medical emergency"),
    # holds while the simulation runs on the real clock: the minutes count as delay like any other stop
    "hold": ("⏸️", "Held by control room"),
    "boarding": ("🧍", "Held at platform for boarding"),
    "generic": ("⚠️", "Technical fault"),
}


def fault_label(kind):
    return FAULT_KINDS.get(kind or "generic", FAULT_KINDS["generic"])


def _predict(df: pd.DataFrame):
    """Delay forecast + how much each cause adds. The what-if versions (rain off, festival off,
    crowding normal, no fault, train ahead on time) are stacked into ONE batch so the model runs once.
    Returns mid, low, high, the main factor, and a per-row dict {cause: minutes it adds}."""
    n = len(df)
    variants = [df,
                df.assign(rain_level=0),
                df.assign(festival=0),
                df.assign(crowd_max=np.minimum(df.crowd_max, 0.3), crowd_mean=np.minimum(df.crowd_mean, 0.3)),
                df.assign(fault_now=0.0, recent_fault_min=0.0),
                df.assign(leader_delay=0.0, gap_to_leader=rules.headways(P, df.hour, FEED.cond.get("day", "weekday")) + df.current_delay)]
    big = pd.concat(variants, ignore_index=True)
    mid_all, lo_all, hi_all = predict_bundle(_delay_bundle, big)
    mid, lo, hi = mid_all[:n], lo_all[:n], hi_all[:n]
    S = pd.DataFrame({k: np.maximum(0.0, mid - mid_all[(i + 1) * n:(i + 2) * n]) for i, k in enumerate(IMPACTS)})
    # festival and crowding both mean "crowds": the app names the festival when one is on
    factor = np.where(S.max(axis=1) >= FACTOR_THRESHOLD, S.idxmax(axis=1), "none")
    factor = np.where(factor == "festival", "crowding", factor)
    impacts = [{k: round(float(S[k].iloc[i]), 2) for k in IMPACTS} for i in range(n)]
    return mid, lo, hi, factor, impacts


def estimate_coaches(sensor_counts):
    """Raw sensor people counts -> model-estimated people + Low/Medium/High per coach."""
    frac = np.clip(np.asarray(sensor_counts, dtype=float) / COACH_CAP, 0, 1.2)
    X = pd.DataFrame({"sensor_frac": frac})
    est = np.clip(_occ["model"].predict(X[_occ["features"]]), 0, 1.2)
    return [{"coach": i + 1, "sensor_count": int(round(sensor_counts[i])),
             "estimated": int(round(est[i] * COACH_CAP)), "pct": round(float(est[i]) * 100),
             "level": band(est[i])} for i in range(len(frac))]


def band(frac):
    return "low" if frac < _occ["low_max"] else "medium" if frac < _occ["med_max"] else "high"


# ----------------------------------------------------------------------------- the store
class Feed:
    def __init__(self):
        self.reset()

    def reset(self):
        self.now = 0.0
        self.timetable = {}        # (train, trip) -> {"direction", "order": [st...], "stops": {st: (sa, sd)}}
        self.trains = {}           # train -> live view (what an app could know)
        self.last_dep = {}         # (station, direction) -> (time, delay)
        self.fault_since_dep = {}  # train -> fault minutes since last departure
        self.fault_hist = {}       # train -> deque of fault minutes at last 3 stops
        self.fault_open = {}       # train -> start time of an active fault
        self.cond = {"rain_level": 0, "festival": 0, "event_name": "",
                     "line_delay": {s: 0.0 for s in P["CONNECTIONS"]},   # connecting-line delays (min)
                     "local_event": None,                                # {"name", "station", "icon"} or None
                     "day": "weekday"}                                   # weekday / saturday / sunday
        self.preds = {}            # train -> latest forecast for the rest of its trip
        self.pending = {}          # (train, trip, target) -> list of forecasts awaiting the truth
        self.scored = deque(maxlen=5000)
        self.recent = deque(maxlen=40)
        self.alerts = deque(maxlen=30)
        self.range_k = 1.0         # live self-calibration of the 80% range (see _score)
        self.last_counts = {}      # train -> raw sensor counts at its last departure
        self.fault_expect = {}     # train -> time a running fault / hold is expected to clear
        self.inputs = {}           # train -> what the last forecast was made from (for instant re-forecasts)
        self.version = 0           # bumps whenever forecasts change (the app can show "updated")

    # -------------------------------------------------------------- ingest
    def tick(self, t):
        self.now = max(self.now, t)

    def set_timetable(self, train, trip, direction, stops):
        self.timetable[(train, trip)] = {
            "direction": int(direction), "order": [int(s) for s, _, _ in stops],
            "stops": {int(s): (float(a), float(d)) for s, a, d in stops}}

    def conditions(self, rain_level=None, festival=None, event_name=None, line_delay=None, local_event=None, day=None):
        if line_delay:
            for s, v in line_delay.items():
                if int(s) in self.cond["line_delay"]:
                    self.cond["line_delay"][int(s)] = max(0.0, float(v))
        if rain_level is not None:
            self.cond["rain_level"] = int(rain_level)
        if festival is not None:
            self.cond["festival"] = int(bool(festival))
        if event_name is not None:
            self.cond["event_name"] = str(event_name)
        if local_event is not None:                 # False / {} clears it
            self.cond["local_event"] = dict(local_event) if local_event else None
        if day is not None:
            self.cond["day"] = str(day)
        self.version += 1
        self.reforecast()

    def _train(self, train):
        return self.trains.setdefault(train, {
            "train": train, "trip": None, "station": None, "state": "unknown", "delay": 0.0,
            "time": None, "coaches": None, "direction": None, "fault": False})

    def arrival(self, train, trip, station, t):
        self.tick(t)
        tt = self.timetable.get((train, trip))
        tr = self._train(train)
        sa = tt["stops"][station][0] if tt and station in tt["stops"] else t
        delay = t - sa
        tr.update(trip=trip, station=station, state="at_station", time=t, delay=delay,
                  direction=tt["direction"] if tt else tr["direction"])
        # score every forecast that was waiting for this arrival
        for f in self.pending.pop((train, trip, station), []):
            actual = max(0.0, delay)
            rec = {"train": train, "target": STATIONS[station], "from": STATIONS[f["from"]],
                   "stops_ahead": f["stops_ahead"], "predicted": round(f["mid"], 2),
                   "baseline": round(f["base"], 2), "actual": round(actual, 2),
                   "low": round(f["lo"], 2), "high": round(f["hi"], 2), "at": clock(t)}
            self.scored.append(rec)
            if f["stops_ahead"] >= 2:
                self.recent.append(rec)
            # adaptive range: widen after a miss, shrink slowly after a hit -> settles near 80% coverage
            inside = f["lo"] - 0.05 <= actual <= f["hi"] + 0.05
            self.range_k = float(np.clip(self.range_k * (0.995 if inside else 1.02), 1.0, 3.0))

    def departure(self, train, trip, station, t, sensor_counts):
        self.tick(t)
        tt = self.timetable.get((train, trip))
        if not tt or station not in tt["stops"]:
            return
        d = tt["direction"]
        sd = tt["stops"][station][1]
        delay = t - sd
        lead = self.last_dep.get((station, d))
        hw = rules.headway(P, int(t // 60) % 24, self.cond.get("day", "weekday"))   # timetable headway now [DATA]
        if lead:
            gap = min(t - lead[0], hw + delay)
            lead_delay = lead[1]
        else:
            gap, lead_delay = hw + delay, 0.0
        self.last_dep[(station, d)] = (t, delay)
        fault_now = self.fault_since_dep.pop(train, 0.0)
        hist = self.fault_hist.setdefault(train, deque(maxlen=3))
        hist.append(fault_now)
        coaches = estimate_coaches(sensor_counts)
        self.last_counts[train] = list(sensor_counts)
        tr = self._train(train)
        if delay < 1.0:
            tr["fault_delay"] = False
            if not tr.get("fault"):
                tr.pop("fault_kind", None)
        tr.update(trip=trip, station=station, state="running", time=t, delay=delay, direction=d,
                  coaches=coaches, coaches_at=station, coaches_trip=trip)
        self._forecast(train, trip, station, t, delay, lead_delay, gap, fault_now, sum(hist), sensor_counts)

    def doors_closed(self, train, trip, station, t, sensor_counts):
        """Coach sensors report as soon as the doors close: the model's estimate goes to the app at once
        (the departure call that follows adds the delay forecast)."""
        self.tick(t)
        tr = self._train(train)
        tr.update(coaches=estimate_coaches(sensor_counts), coaches_at=station, coaches_trip=trip)
        self.version += 1

    def fault(self, train, t, active, station=None, expected_min=None, kind=None):
        """expected_min: how long the control room expects the fault / hold to last (None = unknown).
        kind: what the train / signalling system reported (see FAULT_KINDS)."""
        self.tick(t)
        tr = self._train(train)
        if active and kind:
            tr["fault_kind"] = kind if kind in FAULT_KINDS else "generic"
        self.version += 1
        if active and train in self.fault_open:
            if expected_min is not None:          # the hold was extended
                self.fault_expect[train] = t + expected_min
                self.reforecast()
            return
        if active and train not in self.fault_open:
            self.fault_open[train] = t
            self.fault_expect[train] = None if expected_min is None else t + expected_min
            tr["fault"] = True
            tr.setdefault("fault_kind", "generic")
            tr["fault_delay"] = True        # the delay it causes is blamed on the fault until recovered
            where = STATIONS[station] if station is not None else "between stations"
            icon, label = fault_label(tr["fault_kind"])
            self.alerts.appendleft({"at": clock(t), "kind": "fault", "fault_kind": tr["fault_kind"],
                                    "text": f"{label} on train {train} ({where})"})
            self.reforecast()
        elif not active and train in self.fault_open:
            start = self.fault_open.pop(train)
            self.fault_expect.pop(train, None)
            self.fault_since_dep[train] = self.fault_since_dep.get(train, 0.0) + (t - start)
            tr["fault"] = False
            icon, label = fault_label(tr.get("fault_kind"))
            self.alerts.appendleft({"at": clock(t), "kind": "clear",
                                    "text": f"Train {train}: {label.lower()} cleared after {t - start:.0f} min"})

    # -------------------------------------------------------------- forecasting
    def reforecast(self, score=False):
        """Re-run the model for every train right now, from where each one last left, with today's
        conditions. Called when rain / festival / a fault changes, so the app reacts instantly
        instead of waiting for the next departure. (Not scored: only departure forecasts are checked.)"""
        for train, inp in list(self.inputs.items()):
            tr = self.trains.get(train, {})
            if tr.get("trip") != inp[1]:
                continue
            self._forecast(*inp, score=score)

    def _forecast(self, train, trip, station, t, delay, lead_delay, gap, fault_now, recent_fault, counts, score=True):
        self.inputs[train] = (train, trip, station, t, delay, lead_delay, gap, fault_now, recent_fault, counts)
        self.version += 1
        tt = self.timetable[(train, trip)]
        order = tt["order"]
        pos = order.index(station)
        targets = order[pos + 1:]
        if not targets:
            self.preds.pop(train, None)
            return
        frac = np.asarray(counts, dtype=float) / COACH_CAP
        hour = int(t // 60) % 24
        rows = [dict(current_station=station, target_station=s, stops_ahead=k + 1, direction=tt["direction"],
                     target_is_interchange=int(s in INTERCHANGES), hour=hour,
                     rain_level=self.cond["rain_level"], festival=self.cond["festival"],
                     current_delay=delay, leader_delay=lead_delay, gap_to_leader=gap,
                     fault_now=fault_now, recent_fault_min=recent_fault,
                     crowd_max=frac.max(), crowd_mean=frac.mean()) for k, s in enumerate(targets)]
        held = 0.0
        if self.fault_open.get(train) is not None:
            # A train held by a fault right now will leave at least this much later: what has passed
            # plus what the control room expects. The model sees it the way it saw faults in training
            # (inside the current delay and as fault minutes at this stop).
            exp = self.fault_expect.get(train)
            held = (self.now - self.fault_open[train]) + (max(0.0, exp - self.now) if exp else 0.0)
            for r in rows:
                r["fault_now"] = max(r["fault_now"], held)
                r["current_delay"] = r["current_delay"] + held
        mid, lo, hi, factor, impacts = _predict(pd.DataFrame(rows))
        blame = max(held, delay if self.trains.get(train, {}).get("fault_delay") else 0.0)
        if blame > 0:       # delay from a reported fault is shown as the fault's, not guessed
            for im in impacts:
                im["fault"] = round(max(im["fault"], blame), 2)
            factor = np.where(np.array([im["fault"] for im in impacts]) >= FACTOR_THRESHOLD, "fault", factor)
        k = self.range_k
        lo, hi = mid - k * (mid - lo), mid + k * (hi - mid)
        lo = np.maximum(lo, 0.0)
        out = {}
        for k, s in enumerate(targets):
            sa = tt["stops"][s][0]
            f = {"station": s, "delay": float(mid[k]), "low": float(lo[k]), "high": float(hi[k]),
                 "factor": str(factor[k]), "impact": impacts[k], "sched_arr": sa, "pred_arr": sa + float(mid[k])}
            out[s] = f
            if not score:
                continue
            self.pending.setdefault((train, trip, s), []).append(
                {"mid": f["delay"], "lo": f["low"], "hi": f["high"], "base": max(0.0, delay),
                 "from": station, "stops_ahead": k + 1})
        self.preds[train] = {"trip": trip, "from": station, "made_at": self.now, "targets": out,
                             "fault_recent": recent_fault > 0 or bool(self.trains[train].get("fault_delay")),
                             "hour": hour, "leader_delay": lead_delay}

    # -------------------------------------------------------------- explanations
    def explain(self, factor, fault_recent=False, hour=None, delay=0.0, leader_delay=0.0, train=None):
        """Turn the model's factor into words a commuter understands.

        The model's what-if test explains delay that is still AHEAD. Delay a train has already
        built up is explained from what the feed has observed (reported fault, weather, calendar,
        rush hour, train ahead). Both are hints ("likely cause"), never a diagnosis."""
        kind = self.trains.get(train, {}).get("fault_kind") if train else None
        if fault_recent:
            icon, label = fault_label(kind)
            return {"key": "fault", "fault_kind": kind or "generic", "text": f"{label} (reported)", "icon": icon}
        if factor == "none" and delay >= 1.0:
            c = self.cond
            if leader_delay >= 3.0:
                factor = "knock_on"
            elif c["festival"]:
                factor = "crowding"
            elif c["rain_level"]:
                factor = "rain"
            elif hour in RUSH_HOURS:
                factor = "crowding"
            elif leader_delay >= 1.0:
                factor = "knock_on"
            else:
                return {"key": "busy", "text": "Longer stops at stations", "icon": "⏱️"}
        if factor == "rain":
            return {"key": "rain", "text": "Rain: trains running slower", "icon": "🌧️"}
        if factor == "crowding":
            if self.cond["festival"]:
                name = self.cond["event_name"] or "Festival / holiday"
                return {"key": "festival", "text": f"{name} crowds", "icon": "🎉"}
            if hour in RUSH_HOURS:
                return {"key": "rush", "text": "Rush-hour crowds", "icon": "👥"}
            return {"key": "crowding", "text": "Heavy crowding at stations", "icon": "👥"}
        if factor == "fault":
            icon, label = fault_label(kind)
            return {"key": "fault", "fault_kind": kind or "generic", "text": label, "icon": icon}
        if factor == "knock_on":
            return {"key": "knock_on", "text": "Delay from the train ahead", "icon": "🚇"}
        return {"key": "none", "text": "No disruption", "icon": "✅"}

    def accuracy(self):
        s = [r for r in self.scored if r["stops_ahead"] >= 1]
        if not s:
            return {"n": 0}
        a = np.array([[r["predicted"], r["baseline"], r["actual"], r["low"], r["high"]] for r in s])
        em, eb = np.abs(a[:, 0] - a[:, 2]), np.abs(a[:, 1] - a[:, 2])
        disrupted = a[:, 2] >= 0.5
        return {"n": len(s),
                "model_mae": round(float(em.mean()), 2), "baseline_mae": round(float(eb.mean()), 2),
                "model_within_1": round(float((em <= 1).mean() * 100), 1),
                "range_coverage": round(float(((a[:, 2] >= a[:, 3] - 0.05) & (a[:, 2] <= a[:, 4] + 0.05)).mean() * 100), 1),
                "disrupted_n": int(disrupted.sum()),
                "disrupted_model_mae": round(float(em[disrupted].mean()), 2) if disrupted.any() else None,
                "disrupted_baseline_mae": round(float(eb[disrupted].mean()), 2) if disrupted.any() else None}


FEED = Feed()
def stopped_cause(train):
    """Cause shown while a train is standing still because of a reported fault."""
    icon, label = fault_label(FEED.trains.get(train, {}).get("fault_kind"))
    return {"key": "fault", "fault_kind": FEED.trains.get(train, {}).get("fault_kind", "generic"),
            "text": f"{label}: train stopped", "icon": icon}


__all__ = ["FEED", "LOCK", "stopped_cause", "fault_label", "FAULT_KINDS", "estimate_coaches", "band", "DIRECTIONS", "N_COACHES", "N_STATIONS"]
