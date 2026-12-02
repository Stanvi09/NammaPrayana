"""The simulation's rules, shared by the live simulation (backend/live_sim.py) and the batch simulator that
makes the ML training data (model/simulator.py). One copy of each rule, so the model learns exactly what the
live simulation does.

Every number comes from params.P (tagged [DATA] / [DATA-est] / [ASSUMPTION] / [CHECK] there). Functions take
the parameter dict `p` so sensitivity runs can swap values.

    base_rate        people per minute arriving on a platform (real RTI ridership x day type x conditions)
    arrivals         people reaching a platform between two times, INCLUDING interchange waves
    alight_share     share of riders who get off at a station (day type, local event)
    dwell            door time, set by the busiest coach's doors
    run_minutes      running time of a leg (rain slows only the elevated part)
    draw_fault       random fault: type + realistic duration
"""
from __future__ import annotations

import math

import numpy as np

MAJESTIC = 8                    # fallback only: params.MAJESTIC_IDX is the real index on the simulated line


def day_of(p, day):
    return p["DEMAND_BY_DAY"].get(day) or p["DEMAND_BY_DAY"]["weekday"]


def headway(p, hour, day="weekday"):
    """Minutes between corridor trains at this hour (BMRCL timetable) [DATA]."""
    tph = p["TRAINS_PER_HOUR"].get(day, p["TRAINS_PER_HOUR"]["weekday"])
    n = tph.get(int(hour) % 24, 0)
    return 60.0 / n if n else 15.0


def headways(p, hours, day="weekday"):
    """Vectorised headway for a column of hours (pandas Series / array)."""
    return np.array([headway(p, h, day) for h in np.asarray(hours)], dtype=float)


def event_active(p, event, station, hour):
    ev = p["EVENTS"].get(event) if event else None
    return bool(ev and ev["station"] == station and ev["hours"][0] <= int(hour) % 24 < ev["hours"][1])


def base_rate(p, station, direction, hour, rain=0, festival=0, surge=1.0, day="weekday", event=None):
    """People per minute arriving on a platform, averaged over the hour (no waves)."""
    D = day_of(p, day)
    rate = D["RATE_BY_HOUR"].get(int(hour) % 24, p["RATE_DEFAULT"]) * D["STATION_W"][station][direction]
    rate *= p["RAIN_DEMAND"][int(rain)]
    if festival:
        rate *= p["FEST_DEMAND"] * (p["FEST_EVENING"] if hour >= 17 else 1.0)
        if station == p.get("MAJESTIC_IDX", MAJESTIC):
            rate *= p["FEST_MAJESTIC"]
    if event_active(p, event, station, hour):
        rate *= p["EVENTS"][event]["board_mult"]
    return rate * surge * p.get("DEMAND_SCALE", 1.0)


def _conn_period(p, station, hour, day):
    """Minutes between connecting-line trains arriving at this interchange (both directions together)."""
    tph = p["CONN_TRAINS_PER_HOUR"].get(station, {}).get(day) or p["CONN_TRAINS_PER_HOUR"].get(station, {}).get("weekday", {})
    n = tph.get(int(hour) % 24, 0) if tph else 0
    return 60.0 / n if n else None


def _wave(a, b, per, lag, spread, each):
    """People from periodic bursts: burst k (every `per` min, starting `lag` after the train) delivers `each`
    people evenly over `spread` minutes. Returns how many of them arrive in [a, b]."""
    if b <= a:
        return 0.0
    k0 = math.floor((a - lag - spread) / per)
    k1 = math.ceil((b - lag) / per)
    tot = 0.0
    for k in range(k0, k1 + 1):
        st = k * per + lag
        tot += max(0.0, min(b, st + spread) - max(a, st))
    return each * tot / spread


def arrivals(p, station, direction, a, b, rain=0, festival=0, surge=1.0, day="weekday", event=None,
             line_delay=0.0, hold_since=None):
    """People reaching platform (station, direction) between minutes a and b (minutes since midnight).

    At the interchanges most boarders come off the Purple / Yellow Line (TRANSFER_SHARE, [DATA]). They come in
    a burst after each connecting train (timetable [DATA]) plus the walk, not evenly. If the connecting line
    was stopped `line_delay` minutes from `hold_since`, nobody transfers during the stop and they all arrive
    together afterwards."""
    if b <= a:
        return 0.0
    mid_h = int(((a + b) / 2) // 60)
    r = base_rate(p, station, direction, mid_h, rain, festival, surge, day, event)
    ts = p["TRANSFER_SHARE"][station][direction] if station in p["CONN_TRAINS_PER_HOUR"] else 0.0
    per = _conn_period(p, station, mid_h, day) if ts else None
    if not per:
        return r * (b - a)
    steady = r * (1 - ts) * (b - a)
    c = p["CONNECTIONS"][station]
    lag, spread, each = c["offset"] + c["walk"], p["WAVE_SPREAD"], r * ts * per
    if not line_delay or hold_since is None:
        return steady + _wave(a, b, per, lag, spread, each)
    h0, h1 = hold_since, hold_since + line_delay
    # normal bursts outside the stop + everyone held back, arriving together after it
    normal = _wave(a, min(b, h0), per, lag, spread, each) + _wave(max(a, h1 + c["walk"]), b, per, lag, spread, each)
    held = r * ts * (min(h1, h0 + 120) - h0)                     # people who would have transferred meanwhile
    s0, s1 = h1 + c["walk"], h1 + c["walk"] + 2 * spread
    surge_part = held * max(0.0, min(b, s1) - max(a, s0)) / (s1 - s0)
    return steady + normal + surge_part


def alight_share(p, station, direction, day="weekday", event=None, hour=12):
    a = day_of(p, day)["ALIGHT"][station][direction]
    if event_active(p, event, station, hour):
        a = a + p["EVENTS"][event]["alight_add"] * (1 - a)
    return a


def dwell(p, board, alight, load_after, festival=0, interchange=False, last_stop=False):
    """Door time. The train leaves when its BUSIEST coach is done, so one packed coach holds everyone.
    Returns (minutes, index of the coach holding the doors)."""
    moves = np.asarray(board, dtype=float) + np.asarray(alight, dtype=float)
    c = int(np.argmax(moves)) if len(moves) else 0
    crowd = float(np.asarray(load_after, dtype=float)[c] / p["CAP"]) if len(moves) else 0.0
    d = p["DWELL_BASE"] + p["K_COACH"] * float(moves[c] if len(moves) else 0) * (1 + p["CROWD_FRICTION"] * max(0.0, crowd - 0.7))
    d = min(p["DWELL_MAX"], d)
    if festival and not last_stop:
        d += p["FEST_DWELL"] * (2.0 if interchange else 1.0)
    return d, c


def run_minutes(p, leg, rain=0, noise=0.0):
    """Running time of leg `leg` (station leg <-> leg+1). Rain slows only the elevated share of it
    (speed restrictions on open track); tunnels run normally."""
    base = p["LEG_MIN"][leg]
    mult = 1 + (p["RAIN_RUN"][int(rain)] - 1) * p["ELEVATED_SHARE"][leg]
    return base * mult * (1 + noise), base * (mult - 1)


def run_noise(p, rng, rain=0, leg=None):
    """Random variation in running time; wet rails add more, but only on the elevated share."""
    e = p["ELEVATED_SHARE"][leg] if leg is not None else 1.0
    sd = p["RAIN_RUN_NOISE"][0] + (p["RAIN_RUN_NOISE"][int(rain)] - p["RAIN_RUN_NOISE"][0]) * e
    return float(rng.normal(0, sd))


def fault_minutes(p, kind, rng):
    """Realistic duration for a fault of this type (lognormal around the median, capped)."""
    f = p["FAULT_TYPES"].get(kind) or p["FAULT_TYPES"]["door"]
    return float(np.clip(rng.lognormal(math.log(f["median"]), p["FAULT_SIGMA"]), 0.5, f["max"]))


def draw_fault(p, rng):
    kinds = list(p["FAULT_TYPES"])
    w = np.array([p["FAULT_TYPES"][k]["share"] for k in kinds], dtype=float)
    kind = kinds[int(rng.choice(len(kinds), p=w / w.sum()))]
    return kind, fault_minutes(p, kind, rng)


def fault_chance(p, crowd_max, interchange, rain):
    return (p["FAULT_BASE"] * (1 + p["FAULT_CROWD"] * crowd_max)
            * (p["FAULT_INTERCHANGE"] if interchange else 1.0) * p["RAIN_FAULT"][int(rain)])
