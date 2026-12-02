"""Live, controllable simulation of the whole Green Line (Silk Institute <-> Madavara, 32 stations).

Kept deliberately simple so it is easy to follow on a projector:
  * Enough trains for about one every 12 minutes each way, 4 coaches each. G1 starts at the south end going
    north, G2 at the north end going south; the others leave the two ends later (until then they are in the depot).
    They stop at every station, turn round at the ends and keep going.
  * It runs slowly (default: 1 metro minute every 4 real seconds) so you can watch the whole journey.
  * Passenger demand at each platform comes from REAL BMRCL ridership (params.py, calibrated by
    model/calibrate_demand.py): each stop sees the people one train of a 6-minute service would.

What you can do while it runs (see main.py /api/sim/*):
  pause / play / speed / restart      rain (off / rain / heavy)      festival / holiday
  delay a train (hold it N minutes) or stop it until you resume it     add people to a platform
  board people coach by coach when a train stops (sensors count them, the model estimates the truth)
  delay the connecting Purple / Yellow Line at Majestic / RV Road

What it tells the app: ONLY what a real line would send (timetable, arrival, departure with raw
coach-sensor counts, fault, conditions) through the feed. True passenger numbers stay in here and are
shown only in the simulation view, so you can compare them with what the sensors and the model see.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import numpy as np

from config import INTERCHANGES, N_COACHES, N_STATIONS, ROOT, STATIONS, WOMEN_COACH, clock
from feed import FEED, band, estimate_coaches
from params import P
import rules

CAP = P["CAP"]
HEADWAY = P["HEADWAY"]
SUB_STEP = 0.05                       # metro minutes per internal step
REGULATE_AFTER = P["REGULATE_AFTER"]  # a train this late at a terminal is re-timetabled (service regulation)
SPEEDS = {"slow": 0.12, "normal": 0.25, "fast": 0.6, "faster": 1.5}   # metro minutes per real second
IST = timezone(timedelta(hours=5, minutes=30))   # India has no daylight saving: a fixed offset works on every OS
CATCH_UP = SPEEDS["fast"]                        # live mode: how fast the sim catches up after a pause


def ist_now():
    """Real time in India now: (minutes since midnight, day type for the BMRCL timetable)."""
    n = datetime.now(IST)
    day = "sunday" if n.weekday() == 6 else "saturday" if n.weekday() == 5 else "weekday"
    return n.hour * 60 + n.minute + n.second / 60, day


def _leg_between(a, b):
    return P["LEG_MIN"][min(a, b)]


def _dwell_sched(station, pos):
    if pos in (0, N_STATIONS - 1):
        return P["D_SCHED_TERM"]
    return P["D_SCHED_INT"] if station in INTERCHANGES else P["D_SCHED"]


def _offsets(direction):
    """One-way trip timetable: (arrive, depart) offsets for each stop, and the trip length."""
    order = list(range(N_STATIONS)) if direction == 0 else list(range(N_STATIONS - 1, -1, -1))
    t, out = 0.0, []
    for pos, st in enumerate(order):
        d = _dwell_sched(st, pos)
        out.append((t, t + d))
        t += d
        if pos < N_STATIONS - 1:
            t += _leg_between(st, order[pos + 1]) * (1 + P["PAD"])
    return order, out, t


OFF = {d: _offsets(d) for d in (0, 1)}
TRIP_PERIOD = OFF[0][2] + P["TURN_SCHED"]        # one-way trip + turnaround
TARGET_GAP = 12.0                                # minutes between simulated trains each way (BMRCL runs ~5: kept light for speed)
PER_END = max(1, round(2 * TRIP_PERIOD / TARGET_GAP / 2))       # trains starting from each end
N_TRAINS = 2 * PER_END


def demand_rate(station, direction, hour, rain, festival, surge=1.0, day="weekday", event=None):
    """People per minute arriving on a platform (real BMRCL ridership x today's conditions). Shared rule."""
    return rules.base_rate(P, station, direction, hour, rain, festival, surge, day, event)


class Train:
    def __init__(self, idx, direction0):
        self.idx = idx
        self.id = f"G{idx + 1}"
        self.dir0 = direction0
        self.trip = 0
        self.pos = 0
        self.state = "dwell"            # dwell | run | turn
        self.progress = 0.0
        self.load = np.zeros(N_COACHES)
        self.sensor = np.zeros(N_COACHES)
        self.arr_time = 0.0
        self.dep_ready = 0.0
        self.turn_until = 0.0
        self.noise = 0.0                # this leg's random running-time variation
        self.fault_until = None         # None = running normally; math.inf = stopped until resumed
        self.held = False               # waiting for you to board people
        self.boarded_here = False
        self.last_move = None
        self.base = 0.0
        self.custom = False             # current stop uses your numbers
        self.door_coach = None          # coach holding the doors (busiest) at the current stop
        self.doors_open = False         # at a platform, doors open, people moving
        self.cur_plan = None            # (board, alight) per coach that will be applied when the doors close
        self.custom_next = None         # your numbers for the next stop: {"station", "trip", "board", "alight"}

    @property
    def direction(self):
        return (self.dir0 + self.trip) % 2

    @property
    def order(self):
        return OFF[self.direction][0]

    @property
    def station(self):
        return self.order[self.pos]

    @property
    def next_station(self):
        return self.order[self.pos + 1] if self.pos < N_STATIONS - 1 else None

    @property
    def faulted(self):
        return self.fault_until is not None

    def sched(self, trip, pos):
        d = (self.dir0 + trip) % 2
        start = self.base + trip * TRIP_PERIOD
        a, b = OFF[d][1][pos]
        return start + a, start + b


class LiveSim:
    def __init__(self):
        self.speed = SPEEDS["normal"]
        self.live = False
        self.go_live()          # start on the real IST clock (or at the first train if the metro is closed)

    # ------------------------------------------------------------------ setup
    def go_live(self):
        """Run on the real clock: restart at the present IST time and day, then keep pace with it.
        Outside metro hours (no trains in the BMRCL timetable) it starts at the first train instead."""
        m, day = ist_now()
        self.day = day
        hour = int(m // 60)
        if P["TRAINS_PER_HOUR"].get(day, P["TRAINS_PER_HOUR"]["weekday"]).get(hour, 0) <= 0:
            first = min(h for h, n in P["TRAINS_PER_HOUR"].get(day, P["TRAINS_PER_HOUR"]["weekday"]).items() if n > 0)
            self.live = False
            self.reset(start_hour=first)
            self._note(f"Metro is closed at {clock(m)} IST: starting at the first train ({first:02d}:00) instead", "info")
            return {"live": False, "closed": True, "start": f"{first:02d}:00"}
        self.reset(start_minute=m)
        self.live = True
        self._note(f"Live: running on the real clock ({clock(m)} IST, {day})", "info")
        return {"live": True, "closed": False, "start": clock(m)}

    def _live_target(self):
        """Real IST time on the sim's own scale (keeps counting past midnight instead of wrapping)."""
        m, _ = ist_now()
        while m < self.t - 12 * 60:
            m += 24 * 60
        return m

    def leave_live(self):
        """Switching from the real clock to a fast-forward speed: live-only holds become a normal pause."""
        self.hold_line(False)
        if self.waiting_resume:
            self.release()
        if self.pending:
            self.paused = True
        self.live = False

    def reset(self, start_hour=None, seed=None, start_minute=None):
        self.live = False
        if start_minute is not None:
            start_hour = int(start_minute // 60)
        if start_hour is not None:
            self.start_hour = int(start_hour)
        self.rng = np.random.default_rng(seed if seed is not None else 2026)
        self.t = float(start_minute) if start_minute is not None else self.start_hour * 60.0
        self.rain, self.festival, self.event_name, self.surge = 0, 0, "", 1.0
        self.day = getattr(self, "day", "weekday")
        self.event = None                # local event key (params.EVENTS) or None
        self.line_delay = {s: 0.0 for s in P["CONNECTIONS"]}
        self.line_hold = {s: None for s in P["CONNECTIONS"]}     # when the connecting line stopped
        self.manual_every = False        # pause at every stop for boarding
        self.board_next = set()          # trains to pause at their NEXT stop only
        self.pending = None
        self.paused = False
        self.line_held = set()           # live mode: trains you stopped with ⏸ (the clock keeps running)
        self.waiting_resume = None       # live mode: train that boarded and waits for Resume
        self.log = []
        FEED.reset()
        FEED.tick(self.t)
        self.extra = {(s, d): 0 for s in range(N_STATIONS) for d in (0, 1)}   # people you added
        self.last_visit = {(s, d): self.t - HEADWAY for s in range(N_STATIONS) for d in (0, 1)}
        # G1 / G2 start now from the two ends; the others leave the ends later, evenly spaced
        gap = 2 * TRIP_PERIOD / PER_END
        self.trains = []
        for k in range(PER_END):
            for d in (0, 1):
                tr = Train(2 * k + d, d)
                tr.base = self.t + k * gap
                self.trains.append(tr)
        for tr in self.trains:
            self._publish(tr, 0)
            self._publish(tr, 1)
            if tr.base <= self.t:
                self._arrive(tr, first=True)
            else:
                tr.state = "depot"               # not on the line yet: comes out shortly before its first departure
        self._push_conditions()
        self._note(f"Simulation started at {clock(self.t)}: G1 at {STATIONS[0]}, G2 at {STATIONS[-1]}", "info")

    def _publish(self, tr, trip):
        d = (tr.dir0 + trip) % 2
        stops = [(OFF[d][0][p], *tr.sched(trip, p)) for p in range(N_STATIONS)]
        FEED.set_timetable(tr.id, trip, d, stops)

    def _push_conditions(self):
        ev = P["EVENTS"].get(self.event) if self.event else None
        FEED.conditions(self.rain, self.festival, self.event_name, line_delay=dict(self.line_delay),
                        local_event=({"key": self.event, "name": ev["name"], "station": ev["station"],
                                      "icon": ev["icon"]} if ev else False), day=self.day)

    def _arrivals(self, s, d, a, b):
        return rules.arrivals(P, s, d, a, b, self.rain, self.festival, self.surge, self.day, self.event,
                              self.line_delay.get(s, 0.0), self.line_hold.get(s))

    def _window(self, s, d):
        """People waiting on a platform now: what arrived since the last train (at most one timetable headway)."""
        hw = rules.headway(P, self.hour, self.day)
        return self._arrivals(s, d, max(self.last_visit[(s, d)], self.t - hw), self.t) + self.extra[(s, d)]

    def _read_sensors(self, load):
        """What the coach sensors report: they miss people when a coach is packed."""
        frac = load / CAP
        miss = P["SENSOR_MISS_BASE"] + P["SENSOR_MISS_CROWD"] * np.clip(frac - 0.5, 0, None)
        meas = np.clip(frac * (1 - miss) + self.rng.normal(0, 0.015, len(frac)), 0, 1.2)
        return np.round(meas * CAP)

    def _note(self, text, kind="info"):
        self.log.insert(0, {"at": clock(self.t), "text": text, "kind": kind})
        del self.log[40:]

    @property
    def hour(self):
        return int(self.t // 60) % 24

    # ------------------------------------------------------------------ running
    def advance(self, real_seconds):
        if self.paused:
            return
        if self.live:
            # keep pace with the real clock; after a pause (boarding, ⏸) catch up at "fast" speed
            remaining = min(max(0.0, self._live_target() - self.t), real_seconds * CATCH_UP)
        else:
            remaining = real_seconds * self.speed
        while remaining > 1e-9 and not self.paused:
            h = min(SUB_STEP, remaining)
            remaining -= h
            self.t += h
            self._step(h)
        FEED.tick(self.t)
        # while a train is held, keep its forecast growing with the hold (every half metro-minute)
        if any(tr.faulted or tr.held for tr in self.trains) and self.t - getattr(self, "_last_refc", 0) >= 0.5:
            self._last_refc = self.t
            FEED.reforecast()

    def _step(self, h):
        for tr in self.trains:
            if self.paused:
                return
            if tr.faulted and self.t >= tr.fault_until:
                tr.fault_until = None
                FEED.fault(tr.id, self.t, False)
                self._note(f"{tr.id} is moving again", "clear")
            if tr.faulted:
                continue
            if tr.state == "depot":
                if self.t >= tr.sched(0, 0)[0] - P["D_SCHED_TERM"]:
                    self._arrive(tr, first=True)
                continue
            if tr.state == "run":
                tr.progress += h / rules.run_minutes(P, min(tr.station, tr.next_station), self.rain, tr.noise)[0]
                if tr.progress >= 1.0:
                    tr.pos += 1
                    tr.progress = 0.0
                    self._arrive(tr)
            elif tr.state == "dwell":
                if not tr.held and self.t >= tr.dep_ready:
                    if tr.doors_open:
                        self._close_doors(tr, *tr.cur_plan)
                    self._depart(tr)
            elif tr.state == "turn" and self.t >= tr.turn_until:
                tr.trip += 1
                tr.pos = 0
                late = self.t - tr.sched(tr.trip, 0)[0]
                if late > REGULATE_AFTER:
                    tr.base += late
                    self._publish(tr, tr.trip)
                    self._note(f"{tr.id} re-timetabled at {STATIONS[tr.station]} (+{late:.0f} min)", "info")
                self._publish(tr, tr.trip + 1)
                self._arrive(tr)

    def _expected_moves(self, tr, station=None, pos=None, noise=True):
        """What would happen at this stop with nobody intervening: (board, alight) per coach.
        station/pos default to where the train is; noise=False gives a calm preview (no random draw)."""
        s = tr.station if station is None else station
        pos = tr.pos if pos is None else pos
        d = tr.direction
        last = pos == N_STATIONS - 1
        if last:
            return np.zeros(N_COACHES), tr.load.copy()
        jitter = np.clip(1 + self.rng.normal(0, 0.08, N_COACHES), 0.5, 1.5) if noise else 1.0
        alight = np.minimum(tr.load, tr.load * rules.alight_share(P, s, d, self.day, self.event, self.hour) * jitter)
        # people on the platform: what built up since the last train (at most one timetable headway)
        crowd = self._window(s, d)
        free = np.clip(1 - (tr.load - alight) / CAP, 0.05, 1.0)
        w = np.array(P["W_CABIN"]) * free
        board = np.minimum(CAP - (tr.load - alight), crowd * w / w.sum())
        return np.round(board), np.round(alight)

    def _arrive(self, tr, first=False):
        s = tr.station
        tr.state = "dwell"
        tr.arr_time = self.t
        tr.last_move = None
        FEED.arrival(tr.id, tr.trip, s, self.t)
        board, alight = self._expected_moves(tr)
        if tr.pos < N_STATIONS - 1 and (self.manual_every or tr.id in self.board_next) \
                and not (self.live and (self.pending or self.waiting_resume)):
            self.board_next.discard(tr.id)
            tr.held = True
            if self.live:
                # real clock: time keeps running while you set the numbers, so this stop makes the train late
                FEED.fault(tr.id, self.t, True, station=s, kind="boarding")
            else:
                self.paused = True
            self.pending = {"train": tr.id, "station": STATIONS[s], "station_id": s, "direction": tr.direction,
                            "load": [int(x) for x in tr.load], "suggest_board": [int(x) for x in board],
                            "suggest_alight": [int(x) for x in alight], "cap": int(CAP),
                            "women_coach": WOMEN_COACH,
                            "waiting": int(board.sum() + max(0, self.extra[(s, tr.direction)] - board.sum()))}
            self._note(f"{tr.id} stopped at {STATIONS[s]}: add passengers coach by coach", "manual")
            return
        cn = tr.custom_next
        if cn and cn["station"] == s and cn["trip"] == tr.trip:      # your numbers for this stop
            board, alight = np.array(cn["board"], dtype=float), np.array(cn["alight"], dtype=float)
            tr.custom = True
        else:
            tr.custom = False
        tr.custom_next = None
        tr.cur_plan = (board, alight)
        tr.doors_open = True
        self._set_dwell(tr, board, alight, start=self.t)
        if first:
            tr.dep_ready = max(tr.dep_ready, tr.sched(tr.trip, 0)[1])

    def _clip_moves(self, tr, board, alight):
        alight = np.minimum(tr.load, np.maximum(0, np.asarray(alight, dtype=float)))
        # a coach takes at most its crush capacity (the same limit the training simulator uses), so the
        # percentage you set here is the one the sensors + occupancy model can report back to the app
        board = np.minimum(np.maximum(0, np.asarray(board, dtype=float)), np.maximum(0, CAP - (tr.load - alight)))
        return board, alight

    def _dwell_for(self, tr, board, alight):
        board, alight = self._clip_moves(tr, board, alight)
        dwell, tr.door_coach = rules.dwell(P, board, alight, tr.load - alight + board, self.festival,
                                           tr.station in INTERCHANGES, tr.pos == N_STATIONS - 1)
        return dwell

    def _set_dwell(self, tr, board, alight, start):
        dwell = self._dwell_for(tr, board, alight)
        _, sd = tr.sched(tr.trip, tr.pos)
        ready = start + dwell if tr.pos == N_STATIONS - 1 else max(start + dwell, sd)
        tr.dep_ready = max(ready, self.t)

    def _close_doors(self, tr, board, alight):
        """Doors close: people are on board, the coach sensors count them, the feed hears about it."""
        s, d = tr.station, tr.direction
        board, alight = self._clip_moves(tr, board, alight)
        tr.load = tr.load - alight + board
        self.extra[(s, d)] = max(0, self.extra[(s, d)] - int(board.sum()))
        self.last_visit[(s, d)] = self.t
        tr.sensor = self._read_sensors(tr.load)
        if tr.pos < N_STATIONS - 1:
            FEED.doors_closed(tr.id, tr.trip, s, self.t, tr.sensor.tolist())
        tr.last_move = {"t": self.t, "station": STATIONS[s], "station_id": s, "custom": bool(getattr(tr, "custom", False)),
                        "board": [int(x) for x in board], "alight": [int(x) for x in alight],
                        "sensor": [int(x) for x in tr.sensor], "true": [int(x) for x in tr.load]}
        if tr.pos < N_STATIONS - 1:
            est = estimate_coaches(tr.sensor.tolist())
            tr.last_move.update(model=[c["estimated"] for c in est], app_pct=[c["pct"] for c in est],
                                true_pct=[int(round(x / CAP * 100)) for x in tr.load])
        tr.doors_open = False
        tr.cur_plan = None

    def _board(self, tr, board, alight):
        """'Train waits for me' mode: apply your numbers now; the doors close when the dwell is over."""
        self._set_dwell(tr, board, alight, start=self.t)
        tr.custom = True
        self._close_doors(tr, board, alight)
        tr.held = False

    def _depart(self, tr):
        FEED.departure(tr.id, tr.trip, tr.station, self.t, tr.sensor.tolist())
        if tr.pos == N_STATIONS - 1:
            tr.state = "turn"
            tr.load[:] = 0
            tr.sensor[:] = 0
            nxt = tr.sched(tr.trip + 1, 0)[0]
            tr.turn_until = max(self.t + P["TURN_MIN"], min(nxt, self.t + P["TURN_SCHED"]))
            self._note(f"{tr.id} reached {STATIONS[tr.station]} and is turning round", "info")
            return
        tr.state = "run"
        tr.progress = 0.0
        tr.noise = max(-0.2, rules.run_noise(P, self.rng, self.rain, min(tr.station, tr.next_station)))

    # ------------------------------------------------------------------ controls
    def _find(self, train_id):
        for tr in self.trains:
            if tr.id == train_id:
                return tr
        raise KeyError(f"no train {train_id}")

    def hold_train(self, train_id, minutes=None, kind="generic", typical=False):
        """Delay a train by holding it where it is (a fault: software, signal, door...). None = until resumed.
        typical=True: a realistic duration for this fault type (params.FAULT_TYPES)."""
        from feed import fault_label
        tr = self._find(train_id)
        if typical:
            minutes = round(rules.fault_minutes(P, kind, self.rng), 1)
        label = fault_label(kind)[1]
        if tr.faulted:
            tr.fault_until = math.inf if minutes is None else max(self.t, tr.fault_until if tr.fault_until != math.inf else self.t) + minutes
            FEED.fault(tr.id, self.t, True, expected_min=None if minutes is None else tr.fault_until - self.t, kind=kind)
            self._note(f"{tr.id}: {label.lower()}, hold extended", "fault")
        else:
            tr.fault_until = math.inf if minutes is None else self.t + float(minutes)
            where = STATIONS[tr.station] if tr.state != "run" else \
                f"between {STATIONS[tr.station]} and {STATIONS[tr.next_station]}"
            FEED.fault(tr.id, self.t, True, station=tr.station if tr.state != "run" else None, expected_min=minutes,
                       kind=kind)
            self._note(f"{label} on {tr.id} {where} ({'until resumed' if minutes is None else f'{minutes:.0f} min'})", "fault")

    def resume_train(self, train_id):
        tr = self._find(train_id)
        if tr.faulted:
            tr.fault_until = self.t

    def set_conditions(self, rain=None, festival=None, event_name=None, surge=None, line_delay=None, day=None, event=None):
        if rain is not None and int(rain) != self.rain:
            self.rain = int(rain)
            self._note(["Rain stopped", "Rain started", "Heavy rain started"][self.rain], "weather")
        if festival is not None and int(festival) != self.festival:
            self.festival = int(festival)
            self._note(f"{self.event_name or 'Festival'} crowds ON" if self.festival else "Festival OFF", "festival")
        if event_name is not None:
            self.event_name = event_name
        if surge is not None:
            self.surge = float(surge)
        if day is not None and day in P["DAY_TYPES"] and day != self.day:
            self.day = day
            self._note(f"Day type: {day} (real ridership + timetable for a {day})", "info")
        if event is not None:
            ev = event or None
            if ev != self.event and (ev is None or ev in P["EVENTS"]):
                if ev:
                    e = P["EVENTS"][ev]
                    self._note(f"{e['name']}: extra crowds at {STATIONS[e['station']]} "
                               f"({e['hours'][0]:02d}:00-{e['hours'][1]:02d}:00)", "festival")
                else:
                    self._note(f"{P['EVENTS'][self.event]['name']} over", "festival")
                self.event = ev
        if line_delay:
            for s, v in line_delay.items():
                s = int(s)
                if s in self.line_delay and float(v) != self.line_delay[s]:
                    self.line_delay[s] = float(v)
                    self.line_hold[s] = self.t if float(v) > 0 else None
                    self._note(f"{P['CONNECTIONS'][s]['line']} at {STATIONS[s]}: "
                               + (f"+{v:.0f} min delay" if v else "back on time"), "weather")
        self._push_conditions()           # the feed re-runs the model at once

    def add_passengers(self, station, direction, count):
        key = (int(station), int(direction))
        self.extra[key] += int(count)
        self._note(f"+{int(count)} people on the {'northbound' if key[1] == 0 else 'southbound'} "
                   f"platform at {STATIONS[key[0]]}", "crowd")

    def set_manual(self, every=None, next_train=None):
        if every is not None:
            self.manual_every = bool(every)
            self._note(f"Stop for boarding at every station: {'ON' if every else 'OFF'}", "manual")
        if next_train:
            self._find(next_train)
            self.board_next.add(next_train)
            self._note(f"{next_train} will wait for you at its next stop", "manual")

    def set_plan(self, train_id, board, alight):
        """'Keep running' mode: your numbers for the followed train. Applied when its doors close, at the
        stop it is standing at (doors open) or else at its next stop. The simulation never pauses."""
        tr = self._find(train_id)
        board = np.array(board, dtype=float)
        alight = np.array(alight, dtype=float)
        if tr.state == "dwell" and tr.doors_open and not tr.held and tr.pos < N_STATIONS - 1:
            tr.cur_plan = (board, alight)
            tr.custom = True
            self._set_dwell(tr, board, alight, start=tr.arr_time)
            where = tr.station
        elif tr.state == "run" and tr.pos + 1 < N_STATIONS - 1:
            where = tr.next_station
            tr.custom_next = {"station": where, "trip": tr.trip, "board": board.tolist(), "alight": alight.tolist()}
        else:
            raise ValueError(f"{tr.id} is not at or approaching a stop where people can board")
        self._note(f"{tr.id} at {STATIONS[where]}: your numbers ({int(board.sum())} on, {int(alight.sum())} off) "
                   "go in when the doors close", "manual")
        return {"train": tr.id, "station": STATIONS[where], "station_id": where}

    def _demand_levels(self):
        """Next-hour demand level per station (ML on real ridership), for the platform colour in /sim.
        Re-run at most once per simulated minute or when conditions change."""
        import demand
        key = (int(self.t), self.day, self.rain, self.festival, self.surge, self.event)
        if getattr(self, "_dkey", None) != key:
            self._dkey = key
            f = demand.forecast(self.t, self.day, {"rain": self.rain, "festival": self.festival,
                                                   "surge": self.surge, "event": self.event})
            self._dcache = [{"id": s["id"], "level": s["level"], "next_hour": s["entries_next_hour"],
                             "vs_usual_pct": s["vs_usual_pct"]} for s in f["stations"]] if f else []
        return self._dcache

    def _plan_view(self, tr):
        """The stop where people can board this train now or next, with suggested (or your) numbers."""
        if tr.faulted or tr.state == "turn":
            return None
        if tr.state == "dwell" and tr.held and self.pending and self.pending["train"] == tr.id:
            p = self.pending
            return {"station_id": p["station_id"], "station": p["station"], "phase": "waiting",
                    "board": p["suggest_board"], "alight": p["suggest_alight"], "load": p["load"], "custom": False}
        if tr.state == "dwell" and tr.doors_open and tr.pos < N_STATIONS - 1:
            b, a = tr.cur_plan
            return {"station_id": tr.station, "station": STATIONS[tr.station], "phase": "doors_open",
                    "closes_in": round(max(0.0, tr.dep_ready - self.t), 2), "custom": bool(tr.custom),
                    "door_coach": None if tr.door_coach is None else tr.door_coach + 1,
                    "board": [int(round(x)) for x in b], "alight": [int(round(x)) for x in a],
                    "load": [int(x) for x in tr.load]}
        if tr.state == "run" and tr.pos + 1 < N_STATIONS - 1:
            s = tr.next_station
            cn = tr.custom_next
            if cn and cn["station"] == s and cn["trip"] == tr.trip:
                b, a, custom = cn["board"], cn["alight"], True
            else:
                b, a = self._expected_moves(tr, station=s, pos=tr.pos + 1, noise=False)
                custom = False
            return {"station_id": s, "station": STATIONS[s], "phase": "approaching",
                    "progress": round(min(1.0, tr.progress), 3), "custom": custom,
                    "board": [int(round(x)) for x in b], "alight": [int(round(x)) for x in a],
                    "load": [int(x) for x in tr.load]}
        return None

    def submit_boarding(self, board, alight):
        """Apply your numbers, read the sensors, and return what the sensors and the model saw.
        The simulation stays paused so the screen can show the sensors and the model at work;
        the page resumes it afterwards."""
        if not self.pending:
            raise ValueError("no train is waiting for boarding")
        tr = self._find(self.pending["train"])
        before = [int(x) for x in tr.load]
        self._board(tr, np.array(board, dtype=float), np.array(alight, dtype=float))
        if self.live:
            tr.held = True                   # doors closed; it leaves when you press Resume
            self.waiting_resume = tr.id
        est = estimate_coaches(tr.sensor.tolist())
        self._note(f"{tr.id} at {STATIONS[tr.station]}: {sum(board)} boarded, {sum(alight)} got off", "manual")
        self.pending = None
        return {"train": tr.id, "station": STATIONS[tr.station], "before": before,
                "true": [int(x) for x in tr.load], "sensor": [int(x) for x in tr.sensor], "model": est,
                **self._app_view(tr)}

    def release(self):
        """Resume after boarding. Live mode: the held train may leave (the minutes it waited are its delay).
        Otherwise: un-pause the simulation."""
        if self.live:
            if self.waiting_resume:
                tr = self._find(self.waiting_resume)
                tr.held = False
                tr.dep_ready = max(tr.dep_ready, self.t)
                FEED.fault(tr.id, self.t, False)
                late = self._delay_now(tr)
                self._note(f"{tr.id} leaving {STATIONS[tr.station]}" + (f", {late:.1f} min late" if late >= 0.5 else ""), "manual")
                self.waiting_resume = None
        elif not self.pending:
            self.paused = False

    def hold_line(self, on):
        """Live mode ⏸ / ▶: stop every train where it is while the real clock keeps running, so the
        stop shows up as delay in the app and the forecast. ▶ lets them go again."""
        if on:
            for tr in self.trains:
                if not tr.faulted and not tr.held and tr.state not in ("turn", "depot"):
                    self.hold_train(tr.id, None, kind="hold")
                    self.line_held.add(tr.id)
            if self.line_held:
                self._note(f"⏸ Trains held at {clock(self.t)}: the clock keeps running, delay is counting", "fault")
        else:
            for tid in sorted(self.line_held):
                self.resume_train(tid)
            if self.line_held:
                self._note("▶ Trains moving again", "clear")
            self.line_held = set()

    def _app_view(self, tr):
        """What the app shows for this train right after the doors close: the counted-now percentage per
        coach, and the staff Coaches forecast for the next stop (people there get off first)."""
        out = {"next_station": None, "next_pct": None}
        if tr.pos < N_STATIONS - 1:
            import planner
            nxt = tr.order[tr.pos + 1]
            try:
                fc = planner.coach_forecast(tr.id, tr.trip, nxt)
                out = {"next_station": STATIONS[nxt], "next_pct": [c["pct"] for c in fc["coaches"]]}
            except KeyError:
                pass
        return out

    # ------------------------------------------------------------------ view
    def layout(self):
        """Where to draw the line in 3D. From the real alignment (data/green_line.json: OpenStreetMap via the
        unofficial BMRCL GTFS) when available: stations, track shape, elevated / underground, the rest of the
        Green Line and the connecting lines. Coordinates in km: x = north, z = east."""
        base = {"coaches": N_COACHES, "women_coach": WOMEN_COACH, "cap": int(CAP)}
        path = ROOT / "data" / "green_line.json"
        if path.exists():
            import json
            g = json.loads(path.read_text())
            c = g["corridor"]
            st = [{"id": s["id"], "name": STATIONS[s["id"]], "x": s["xy"][0], "z": s["xy"][1], "level": s["level"],
                   "shape_i": s["shape_i"], "interchange": INTERCHANGES.get(s["id"]),
                   "color": P["CONNECTIONS"].get(s["id"], {}).get("color")} for s in c["stations"]]
            fl = g["full_line"]
            a, b = fl["corridor_range"]
            names = [s["name"] for s in fl["stations"]]
            return {**base, "real": True, "stations": st, "shape": c["shape"],
                    "legs": [{"from": l["from"], "to": l["to"], "km": l["km"], "elevated_share": l["elevated_share"]} for l in c["legs"]],
                    "beyond": {"south": {"to": names[0], "shape": fl["shape"][:fl["corridor_shape_range"][0] + 1][::-1]},
                               "north": {"to": names[-1], "shape": fl["shape"][fl["corridor_shape_range"][1]:]}},
                    "connections": [{"line": k, "station": (ix := P["MAJESTIC_IDX"] if "Purple" in k else P["RV_ROAD"]),
                                     "color": P["CONNECTIONS"][ix]["color"], "shape": v}
                                    for k, v in g["connections"].items()],
                    "source": g["source"]}
        pts, x = [], 0.0
        for i in range(N_STATIONS):
            pts.append({"id": i, "name": STATIONS[i], "x": round(x, 3), "z": round(0.1 * math.sin(x), 3),
                        "level": "elevated", "interchange": INTERCHANGES.get(i),
                        "color": P["CONNECTIONS"].get(i, {}).get("color")})
            if i < N_STATIONS - 1:
                x += _leg_between(i, i + 1) * 0.6
        return {**base, "real": False, "stations": pts, "shape": None,
                "legs": [{"from": i, "to": i + 1, "elevated_share": 1.0} for i in range(N_STATIONS - 1)],
                "beyond": None, "connections": [], "source": "schematic (data/green_line.json not found)"}

    def _x(self, tr):
        if tr.state != "run":
            return float(tr.station)
        return tr.station + (tr.next_station - tr.station) * min(1.0, tr.progress)

    def _delay_now(self, tr):
        if tr.state == "run":
            return max(0.0, self.t - tr.sched(tr.trip, tr.pos + 1)[0], FEED.trains.get(tr.id, {}).get("delay", 0.0))
        if tr.state == "dwell":
            sa, sd = tr.sched(tr.trip, tr.pos)
            return max(0.0, self.t - sd, tr.arr_time - sa)
        return max(0.0, self.t - tr.sched(tr.trip + 1, 0)[1])

    def snapshot(self):
        trains = []
        for tr in self.trains:
            if tr.state == "depot":
                continue
            fv = FEED.trains.get(tr.id, {})
            fresh = fv.get("coaches_trip") == tr.trip and fv.get("coaches_at") == tr.station and tr.state != "turn" \
                and not tr.held
            est = (fv.get("coaches") or []) if fresh else []
            coaches = [{"coach": c + 1, "true": int(tr.load[c]), "sensor": int(tr.sensor[c]),
                        "estimated": est[c]["estimated"] if est else None,
                        "level": est[c]["level"] if est else band(tr.load[c] / CAP),
                        "women_only": c + 1 == WOMEN_COACH} for c in range(N_COACHES)]
            p = FEED.preds.get(tr.id)
            pred_end, why, end = None, [], None
            if p and p["trip"] == tr.trip and p["targets"]:
                last = max(p["targets"], key=lambda s: p["targets"][s]["sched_arr"])
                pred_end, end = round(p["targets"][last]["delay"], 1), STATIONS[last]
                from planner import why as _why
                why = _why(p["targets"][last].get("impact"), tr.id)
            state = "stopped" if tr.faulted else ("boarding" if tr.held else
                    {"dwell": "at_platform", "run": "running", "turn": "turning"}[tr.state])
            trains.append({
                "id": tr.id, "trip": tr.trip, "direction": tr.direction,
                "heading": STATIONS[tr.order[-1]], "x": round(self._x(tr), 4), "state": state,
                "station": STATIONS[tr.station], "station_id": tr.station,
                "next": STATIONS[tr.next_station] if tr.next_station is not None and tr.state == "run" else None,
                "delay": round(self._delay_now(tr), 1), "predicted_end": pred_end, "end_station": end, "why": why,
                "coaches": coaches, "fault": tr.faulted, "fault_kind": FEED.trains.get(tr.id, {}).get("fault_kind"),
                "fault_left": None if not tr.faulted else (None if tr.fault_until == math.inf else round(tr.fault_until - self.t, 1)),
                "last_move": tr.last_move,
                "plan": self._plan_view(tr),
                "board_next": tr.id in self.board_next,
            })
        platforms = []
        for (s, d) in self.extra:
            n = self._window(s, d)
            if (d == 0 and s == N_STATIONS - 1) or (d == 1 and s == 0):
                n = 0
            platforms.append({"station": s, "direction": d, "waiting": int(n)})
        speed_name = "live" if self.live else min(SPEEDS, key=lambda k: abs(SPEEDS[k] - self.speed))
        behind = round(max(0.0, self._live_target() - self.t), 1) if self.live else 0.0
        return {"t": self.t, "clock": clock(self.t), "speed": speed_name, "paused": self.paused,
                "live": self.live, "behind": behind, "ist": clock(ist_now()[0]),
                "line_held": bool(self.line_held), "waiting_resume": self.waiting_resume,
                "rain": self.rain, "festival": self.festival, "event_name": self.event_name, "surge": self.surge,
                "line_delay": {str(k): v for k, v in self.line_delay.items()}, "start_hour": self.start_hour,
                "manual_every": self.manual_every, "pending": self.pending, "trains": trains,
                "demand": self._demand_levels(),
                "day": self.day, "event": self.event, "headway": round(rules.headway(P, self.hour, self.day), 1),
                "events": [{"key": k, "name": e["name"], "station": STATIONS[e["station"]], "station_id": e["station"],
                            "hours": e["hours"], "icon": e["icon"]} for k, e in P["EVENTS"].items()],
                "platforms": platforms, "log": self.log[:14],
                "stations": [{"id": i, "name": n, "interchange": INTERCHANGES.get(i),
                              "color": P["CONNECTIONS"].get(i, {}).get("color")} for i, n in enumerate(STATIONS)]}
