"""NammaPrayana batch simulator (ML training data): Green Line, Banashankari -> Mantri Square Sampige Road.

N_TRAINS trains x N_CABINS coaches per session. Uses the SAME rules as the live simulation (model/rules.py):
real running times + dwell from the BMRCL timetable (GTFS), demand from real BMRCL ridership by day type,
interchange waves, busiest-door dwell, rain slowing only elevated track, typed faults with realistic durations.
Toggles: rain_level (0/1/2), festival (0/1), faults_enabled (0/1), start_hour, day (weekday/saturday/sunday),
event (None or a key of params.EVENTS).

How delay arises (nothing is a fixed "rain adds X minutes" rule):
  * Rain slows the running time of every leg and raises demand and fault chance.
  * Passengers queue on platforms in proportion to the time since the last train, so a late
    train finds a bigger queue, boards more people, dwells longer and gets later (bunching).
  * Crowding lengthens dwell; above 70% cabin load it gets worse.
  * Faults (door / signal) hit crowded junctions more often.
  * A train cannot leave a platform until the previous one has left + MIN_HEADWAY,
    which is how one train's delay passes to the next.

Usage
  python src/simulator.py                # writes data/sim_laps.csv (400 sessions)
  from simulator import simulate_session, build_rows
"""
import heapq
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from params import P as DEFAULT_PARAMS
import rules

CAUSES = ["rain", "crowding", "fault", "knock_on"]


# ------------------------------------------------------------------ helpers
def _station_at(trip, pos, n):
    return pos if trip % 2 == 0 else n - 1 - pos


def _sched_dwell(p, station, pos, n):
    if pos in (0, n - 1):
        return p["D_SCHED_TERM"]
    return p["D_SCHED_INT"] if station in p["INTERCHANGES"] else p["D_SCHED"]


def _leg(p, trip, pos, n):
    a, b = _station_at(trip, pos, n), _station_at(trip, pos + 1, n)
    return p["LEG_MIN"][min(a, b)]


def build_schedule(p, h0=8, day="weekday"):
    """Timetable if nothing goes wrong: (train, trip, pos) -> (sched_arrival, sched_departure).
    Trains are spaced by the real timetable headway at the session's start hour [DATA]."""
    n = len(p["STATIONS"])
    sched = {}
    hw = rules.headway(p, h0, day)
    for i in range(p["N_TRAINS"]):
        t = i * hw
        for trip in range(p["N_TRIPS"]):
            for pos in range(n):
                st = _station_at(trip, pos, n)
                d = _sched_dwell(p, st, pos, n)
                sched[(i, trip, pos)] = (t, t + d)
                t += d
                t += _leg(p, trip, pos, n) * (1 + p["PAD"]) if pos < n - 1 else p["TURN_SCHED"]
    return sched


def _demand_rate(p, station, direction, hour, rain, festival, day="weekday", event=None):
    return rules.base_rate(p, station, direction, hour, rain, festival, 1.0, day, event)


# --------------------------------------------------------------- simulation
def simulate_session(cfg, params=None, seed=0):
    """Run one session. cfg = dict(rain_level, festival, faults_enabled, start_hour).
    Returns a DataFrame with one row per train stop (arrival + departure facts)."""
    p = {**DEFAULT_PARAMS, **(params or {})}
    rng = np.random.default_rng(seed)
    n, nc = len(p["STATIONS"]), p["N_CABINS"]
    rain, fest = int(cfg.get("rain_level", 0)), int(cfg.get("festival", 0))
    faults_on, h0 = int(cfg.get("faults_enabled", 0)), int(cfg.get("start_hour", 8))
    day, event = cfg.get("day", "weekday"), cfg.get("event")
    # session start in minutes since midnight; start_min shifts it inside the hour (interchange waves have a phase)
    T0 = h0 * 60.0 + float(cfg.get("start_min", 0.0))
    sched = build_schedule(p, h0, day)

    waiting, last_upd, last_dep = {}, {}, {}
    load = {i: np.zeros(nc) for i in range(p["N_TRAINS"])}
    budget = {i: np.zeros(len(CAUSES)) for i in range(p["N_TRAINS"])}   # delay causes since last on-time
    recent_fault = {i: [] for i in range(p["N_TRAINS"])}
    state = {i: (0, 0) for i in range(p["N_TRAINS"])}
    heap = [(sched[(i, 0, 0)][0], i, 0.0) for i in range(p["N_TRAINS"])]
    heapq.heapify(heap)
    events = []

    while heap:
        t_arr, i, rain_in = heapq.heappop(heap)
        trip, pos = state[i]
        s, d = _station_at(trip, pos, n), trip % 2
        key = (s, d)
        hour = int(min(23, (T0 + t_arr) // 60))

        # Platform queue. The 3 simulated trains stand for a busy service in which other trains
        # (not simulated, assumed on time) run one HEADWAY apart. So the queue has built up since the
        # later of: the last simulated visit, or one headway before this train's scheduled slot.
        # A late train therefore finds a bigger queue (bunching), an on-time one finds one headway's worth.
        sa, sd = sched[(i, trip, pos)]
        # service regulation, as in the live simulation: a train this late at the end of the line starts its
        # next trip on a fresh timetable (control re-times it), so delays don't snowball trip after trip
        if pos == 0 and trip > 0 and t_arr - sa > p["REGULATE_AFTER"]:
            late = t_arr - sa
            for tr2 in range(trip, p["N_TRIPS"]):
                for ps in range(n):
                    a_, b_ = sched[(i, tr2, ps)]
                    sched[(i, tr2, ps)] = (a_ + late, b_ + late)
            sa, sd = sched[(i, trip, pos)]
            budget[i] = np.zeros(len(CAUSES))
        hw_now = rules.headway(p, hour, day)
        # at the first stop of a trip the train waits for its departure time with doors open: people keep boarding
        until = max(t_arr, sd) if pos == 0 else t_arr
        since = max(last_upd.get(key, -1e9), (until if pos == 0 else sa) - hw_now)
        waiting[key] = waiting.get(key, 0.0) + rules.arrivals(p, s, d, T0 + since, T0 + max(since, until),
                                                              rain, fest, 1.0, day, event)
        last_upd[key] = until

        # alight, then board
        ld = load[i].copy()
        if pos == n - 1:
            alight = ld.copy()
        else:
            frac = rules.alight_share(p, s, d, day, event, hour)
            alight = np.minimum(ld, ld * frac * np.clip(1 + rng.normal(0, 0.08, nc), 0.5, 1.5))
        ld -= alight
        board = np.zeros(nc)
        if pos < n - 1:
            w = np.array(p["W_CABIN"]) * np.clip(1 - ld / p["CAP"], 0.05, 1.0)
            board = np.minimum(p["CAP"] - ld, waiting[key] * w / w.sum())
            waiting[key] -= board.sum()
            ld += board
        crowd_max = float((ld / p["CAP"]).max())
        dwell, _ = rules.dwell(p, board, alight, ld, fest, s in p["INTERCHANGES"], pos == n - 1)

        # hardware fault: a type with a realistic duration
        fault, fault_kind = 0.0, ""
        if faults_on and rng.random() < rules.fault_chance(p, crowd_max, s in p["INTERCHANGES"], rain):
            fault_kind, fault = rules.draw_fault(p, rng)

        # departure: not before timetable, and not before the train ahead has left + MIN_HEADWAY
        ready = t_arr + dwell + fault
        base_dep = max(ready, sd)
        lead = last_dep.get(key)
        lead_con = lead[0] + p["MIN_HEADWAY"] if lead else -1e9
        dep = max(base_dep, lead_con)
        knock = max(0.0, lead_con - base_dep)
        # time since the train ahead left; a virtual on-time background train caps it at HEADWAY + own delay
        hw = rules.headway(p, hour, day)
        gap = min(dep - lead[0], hw + (dep - sd)) if lead else hw + (dep - sd)
        lead_delay = lead[1] if lead else 0.0
        last_dep[key] = (dep, dep - sd)

        # cause accounting: what has accumulated since this train was last on time
        crowd_extra = max(0.0, dwell - (sd - sa))
        cb_arr = budget[i] + np.array([rain_in, 0.0, 0.0, 0.0])
        cb_dep = cb_arr + np.array([0.0, crowd_extra, fault, knock])
        budget[i] = np.zeros(len(CAUSES)) if dep - sd < 1e-9 else cb_dep
        recent_fault[i] = (recent_fault[i] + [fault])[-3:]

        meas_miss = p["SENSOR_MISS_BASE"] + p["SENSOR_MISS_CROWD"] * np.clip(ld / p["CAP"] - 0.5, 0, None)
        meas = np.clip((ld / p["CAP"]) * (1 - meas_miss) + rng.normal(0, 0.02, nc), 0, 1.2)

        ev = dict(train=i, trip=trip, pos=pos, station=s, direction=d, hour=hour,
                  sched_arr=sa, sched_dep=sd, arr=t_arr, dep=dep,
                  delay_arr=t_arr - sa, delay_dep=dep - sd, dwell=dwell,
                  boarded=board.sum(), alighted=alight.sum(), left_behind=waiting[key],
                  fault_min=fault, fault_kind=fault_kind, recent_fault_min=sum(recent_fault[i]),
                  leader_delay=lead_delay, gap_to_leader=gap,
                  rain_level=rain, festival=fest, faults_enabled=faults_on, day=day, event=event or "",
                  crowd_max_true=crowd_max)
        for c in range(nc):
            ev[f"cabin{c + 1}_true"] = ld[c] / p["CAP"]
            ev[f"cabin{c + 1}_meas"] = meas[c]
        for k, name in enumerate(CAUSES):
            ev[f"cb_arr_{name}"] = cb_arr[k]
        events.append(ev)

        load[i] = ld
        if pos < n - 1:
            k = min(s, _station_at(trip, pos + 1, n))           # leg index
            leg = p["LEG_MIN"][k]
            run, rain_extra = rules.run_minutes(p, k, rain, rules.run_noise(p, rng, rain, k))
            run = max(0.7 * leg, run)
            state[i] = (trip, pos + 1)
            heapq.heappush(heap, (dep + run, i, rain_extra))
        elif trip < p["N_TRIPS"] - 1:
            state[i] = (trip + 1, 0)
            heapq.heappush(heap, (dep + p["TURN_MIN"], i, 0.0))

    return pd.DataFrame(events)


# ------------------------------------------------------------ training rows
def build_rows(ev, session_id=0):
    """One row per (departure, target station ahead on the same trip).
    Features use only what is known at the moment the train leaves a station."""
    cab = [c for c in ev.columns if c.startswith("cabin") and c.endswith("_meas")]
    out = []
    for (train, trip), g in ev.groupby(["train", "trip"]):
        g = g.sort_values("pos").reset_index(drop=True)
        d_arr = g.delay_arr.to_numpy()
        for pos in range(len(g) - 1):
            cur = g.iloc[pos]
            for t in range(pos + 1, len(g)):
                tgt = g.iloc[t]
                cb = np.array([tgt[f"cb_arr_{c}"] for c in CAUSES])
                target = max(0.0, d_arr[t])
                label = "none" if target < 0.5 or cb.max() < 0.2 else CAUSES[int(cb.argmax())]
                out.append(dict(
                    session_id=session_id, train=train, trip=trip,
                    current_station=int(cur.station), target_station=int(tgt.station),
                    stops_ahead=t - pos, direction=int(cur.direction),
                    target_is_interchange=int(tgt.station in DEFAULT_PARAMS["INTERCHANGES"]),
                    hour=int(cur.hour), rain_level=int(cur.rain_level), festival=int(cur.festival),
                    faults_enabled=int(cur.faults_enabled),
                    current_delay=float(cur.delay_dep), leader_delay=float(cur.leader_delay),
                    gap_to_leader=float(cur.gap_to_leader),
                    fault_now=float(cur.fault_min), recent_fault_min=float(cur.recent_fault_min),
                    crowd_max=float(cur[cab].max()),
                    crowd_mean=float(cur[cab].mean()),
                    delay_target=target, true_cause=label,
                    # not a model input: fault minutes since this train was last on time, i.e. what the app
                    # blames on a REPORTED fault (backend/feed.py keeps the blame until the train recovers)
                    fault_blame=float(cur.cb_arr_fault + cur.fault_min),
                ))
    return pd.DataFrame(out)


def random_cfg(rng):
    cfg = dict(rain_level=int(rng.choice([0, 1, 2], p=[0.55, 0.30, 0.15])),
               festival=int(rng.random() < 0.25),
               faults_enabled=int(rng.random() < 0.5),
               start_hour=int(rng.choice([7, 8, 9, 10, 12, 13, 15, 17, 18, 19, 21])))
    cfg["day"] = str(rng.choice(["weekday", "saturday", "sunday"], p=[0.6, 0.2, 0.2]))
    cfg["event"] = str(rng.choice(list(DEFAULT_PARAMS["EVENTS"]))) if rng.random() < 0.08 else None
    return cfg


def generate_dataset(n_sessions=400, params=None, seed=2026):
    rng = np.random.default_rng(seed)
    frames = []
    for sid in range(n_sessions):
        cfg = random_cfg(rng)
        ev = simulate_session(cfg, params, seed=seed * 1000 + sid)
        frames.append(build_rows(ev, session_id=sid))
    return pd.concat(frames, ignore_index=True)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    df = generate_dataset()
    df.to_csv(root / "data" / "sim_laps.csv", index=False)
    print(df.shape, "->", root / "data" / "sim_laps.csv")
    print(df.groupby(["rain_level", "festival"]).delay_target.mean().round(2).unstack())
