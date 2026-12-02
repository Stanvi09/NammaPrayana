"""NammaPrayana API + web app.

    /            landing page
    /app         commuter app (open this on a phone)
    /sim         the 3D simulation (drives the app through the data feed)
    /docs        API reference

API groups
    /api/app/*   what the commuter app reads       (works on simulated OR real data)
    /api/feed/*  where real sensors / BMRCL post   (enabled when NAMMA_MODE=live)
    /api/sim/*   simulator controls                (enabled when NAMMA_MODE=sim, the default)
"""
from __future__ import annotations

import json
import sys
import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Union

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from config import (ACCESS_PASSWORD, COACH_CAP, DEMO_LOGIN, DEV, DIRECTIONS, FEED_KEY, INTERCHANGES, MODE, N_COACHES, PROD, ROOT,
                    STAFF_ENABLED, STATIONS, clock, parse_clock, station_index)
import devtools
from feed import FAULT_KINDS, FEED, LOCK
from params import P
import demand
import demo_store
import ops
import planner

SIM = None
if MODE == "sim":
    from live_sim import LiveSim
    SIM = LiveSim()

WEB = ROOT / "web"


def _loop():
    """Advance the simulator in small slices, releasing the lock between them so the app's
    requests are never starved. If the computer can't keep up, the sim simply runs a bit slower
    than requested instead of falling further and further behind."""
    last = time.monotonic()
    while True:
        time.sleep(0.05)
        now = time.monotonic()
        todo = min(now - last, 0.25)
        last = now
        while todo > 1e-6:
            chunk = min(todo, 0.05)
            with LOCK:
                SIM.advance(chunk)
            todo -= chunk
            time.sleep(0)


@asynccontextmanager
async def lifespan(app):
    if SIM:
        threading.Thread(target=_loop, daemon=True).start()
    yield


# In production the API reference (/docs) is hidden: it would show strangers every endpoint.
_docs = {} if not PROD else {"docs_url": None, "redoc_url": None, "openapi_url": None}
app = FastAPI(title="NammaPrayana", version="3.0", lifespan=lifespan, **_docs)
app.mount("/static", StaticFiles(directory=WEB), name="static")
from fastapi.middleware.gzip import GZipMiddleware                       # noqa: E402
app.add_middleware(GZipMiddleware, minimum_size=1000)                    # the timetable shrinks ~5x on the wire
NETWORK = ROOT / "data" / "network.json"


def _access_ok(request: Request) -> bool:
    """Private preview lock (NAMMA_ACCESS_PASSWORD). Browsers show their own password box."""
    import base64
    import hmac
    if not ACCESS_PASSWORD:
        return True
    if request.url.path.startswith("/api/feed/"):      # BMRCL's systems use their own feed key
        return True
    h = request.headers.get("authorization", "")
    if not h.lower().startswith("basic "):
        return False
    try:
        _user, _, pw = base64.b64decode(h[6:]).decode("utf-8").partition(":")
    except Exception:
        return False
    return hmac.compare_digest(pw.encode(), ACCESS_PASSWORD.encode())


@app.middleware("http")
async def headers(request: Request, call_next):
    if not _access_ok(request):
        return Response("NammaPrayana is in private preview.", status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="NammaPrayana private preview"',
                                 "Cache-Control": "no-store"})
    resp = await call_next(request)
    if ACCESS_PASSWORD:
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"      # keep it out of Google before launch
    if DEV:
        # dev: never cache, so a browser refresh always shows your latest edit
        resp.headers["Cache-Control"] = "no-store"
    if PROD:
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


def page(path):
    """Serve an HTML page; in dev mode add the auto-refresh script."""
    if DEV:
        return HTMLResponse(devtools.inject(path.read_text(encoding="utf-8")))
    return FileResponse(path)


if DEV:
    app.include_router(devtools.router)


@app.get("/", include_in_schema=False)
def landing():
    if PROD:                                  # the public site opens straight into the app
        return RedirectResponse("/app")
    return page(WEB / "index.html")


@app.get("/app", include_in_schema=False)
def commuter():
    return page(WEB / "app" / "index.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    """The offline helper. Served from the site root so it can look after every page; never cached
    by the browser itself, so a new version is picked up on the next visit."""
    return FileResponse(WEB / "app" / "sw.js", media_type="application/javascript",
                        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"})


@app.get("/staff", include_in_schema=False)
def staff_entry():
    return RedirectResponse("/app#staff")


@app.get("/sim", include_in_schema=False)
def sim_page():
    if not SIM:
        return RedirectResponse("/app")
    return page(WEB / "sim" / "index.html")


@app.get("/control", include_in_schema=False)
def control():
    return RedirectResponse("/sim")


def _st(v):
    try:
        return station_index(v)
    except ValueError as e:
        raise HTTPException(422, str(e))


# =============================================================== who may use what
def staff_on():
    """Staff tools are off in production until the BMRCL pilot adds a server-checked staff login."""
    if not STAFF_ENABLED:
        raise HTTPException(404, "Not found")


def demo_on():
    """The demo login (any number, OTP 123456) never runs in production."""
    if not DEMO_LOGIN:
        raise HTTPException(404, "Not found")


def feed_key(x_feed_key: Optional[str] = Header(None, description="the secret NAMMA_FEED_KEY")):
    """Only BMRCL's systems (holding the secret key) may post train data."""
    import hmac
    if PROD and not FEED_KEY:
        raise HTTPException(503, "Data feed is switched off: set NAMMA_FEED_KEY on the server.")
    if FEED_KEY and not hmac.compare_digest((x_feed_key or "").encode(), FEED_KEY.encode()):
        raise HTTPException(401, "Missing or wrong X-Feed-Key header.")


# =============================================================== commuter app
@app.get("/api/meta")
def meta():
    from config import WOMEN_COACH
    return {"mode": MODE, "prod": PROD, "dev": DEV, "staff": STAFF_ENABLED, "network": NETWORK.exists(), "demo_login": DEMO_LOGIN, "line": "Green Line", "coaches": N_COACHES, "coach_capacity": COACH_CAP, "women_coach": WOMEN_COACH,
            "stations": [{"id": i, "name": n, "interchange": INTERCHANGES.get(i)} for i, n in enumerate(STATIONS)],
            "directions": DIRECTIONS, "now": clock(FEED.now), "now_min": FEED.now,
            "connections": {str(k): v for k, v in P["CONNECTIONS"].items()},
            "fault_kinds": {k: {"icon": v[0], "label": v[1]} for k, v in FAULT_KINDS.items()},
            "helpline": {"phone": "1800-425-12345", "whatsapp": "+91 81055 56677"}}


@app.get("/api/net/timetable")
def net_timetable():
    """The whole network for the app: stations, timetable, fares, interchanges, typical crowding.
    Built by model/build_network.py. The app plans trips itself from this, so it works offline."""
    if not NETWORK.exists():
        raise HTTPException(503, "Run python model/build_network.py first.")
    return FileResponse(NETWORK, media_type="application/json", headers={"Cache-Control": "private, max-age=3600"})   # private: a CDN must never serve it past the preview lock


@app.get("/api/app/version")
def app_version():
    """Cheap change counter: bumps whenever forecasts, coach counts, faults or conditions change.
    The app checks it every second and reloads /api/app/status only when it moves."""
    return {"version": FEED.version, "alerts": len(FEED.alerts), "now": FEED.now}


@app.get("/api/app/status")
def app_status():
    with LOCK:
        return {**planner.line_status(), "live": bool(SIM and SIM.live)}


@app.get("/api/app/demand")
def app_demand():
    """Next-hour entries forecast for each station (ML trained on real BMRCL ridership), with a low/medium/high level
    against the station's own quiet and busy hours. In /sim it reacts to the simulation's conditions."""
    if not demand.available():
        raise HTTPException(503, "demand model not trained: run python model/train_demand.py")
    with LOCK:
        if SIM:
            return demand.forecast(SIM.t, SIM.day, {"rain": SIM.rain, "festival": SIM.festival, "surge": SIM.surge,
                                                    "event": SIM.event})
        return demand.forecast(FEED.now, FEED.cond.get("day", "weekday"))


@app.get("/api/app/station/{station}")
def app_station(station: str):
    s = _st(station)
    with LOCK:
        return planner.station_board(s)


class PlanIn(BaseModel):
    origin: Union[int, str]
    dest: Union[int, str]
    arrive_by: str = Field(description="HH:MM")
    walk_min: float = Field(10, ge=0, le=120)
    avoid_crowds: bool = True


@app.post("/api/app/plan")
def app_plan(body: PlanIn):
    o, d = _st(body.origin), _st(body.dest)
    try:
        by = parse_clock(body.arrive_by)
    except Exception:
        raise HTTPException(422, "arrive_by must be HH:MM")
    with LOCK:
        if by < FEED.now - 12 * 60:          # past midnight
            by += 24 * 60
        try:
            return planner.plan(o, d, by, body.walk_min, body.avoid_crowds)
        except ValueError as e:
            raise HTTPException(422, str(e))


@app.get("/api/app/train/{train}")
def app_train(train: str):
    with LOCK:
        tr = FEED.trains.get(train)
        if not tr:
            raise HTTPException(404, "unknown train")
        p = FEED.preds.get(train)
        stops = []
        if p and p["trip"] == tr["trip"]:
            for s, f in sorted(p["targets"].items(), key=lambda kv: kv[1]["sched_arr"]):
                stops.append({"station": STATIONS[s], "scheduled": clock(f["sched_arr"]),
                              "expected": clock(f["pred_arr"]), "delay": round(max(0, f["delay"]), 1),
                              "range": [round(f["low"], 1), round(f["high"], 1)],
                              "cause": FEED.explain(f["factor"], p["fault_recent"], p["hour"], max(0, f["delay"]),
                                                    p.get("leader_delay", 0.0), train=train),
                              "why": planner.why(f.get("impact"), train), "connection": planner.connection(s, f["sched_arr"], f["pred_arr"])})
        return {"train": train, "direction": DIRECTIONS.get(tr["direction"]), "at": STATIONS[tr["station"]],
                "state": tr["state"], "delay": round(max(0, tr["delay"]), 1), "fault": tr["fault"],
                "coaches": tr.get("coaches"), "stops": stops}


@app.get("/api/app/connections")
def app_connections():
    with LOCK:
        return planner.connections_board()


@app.get("/api/model/accuracy")
def model_accuracy():
    with LOCK:
        live = FEED.accuracy()
        recent = list(FEED.recent)[-12:][::-1]
    offline = {}
    for name in ("evaluation.json", "occupancy_eval.json"):
        p = ROOT / "results" / name
        if p.exists():
            offline[name.replace(".json", "")] = json.loads(p.read_text())
    return {"live": live, "recent": recent, "offline": offline}


# =============================================================== stations, staff
@app.get("/api/app/equipment")
def app_equipment(station: Optional[str] = None):
    s = None if station is None else _st(station)
    return ops.equipment(s)


class EquipIn(BaseModel):
    id: str
    working: bool
    note: str = ""
    by: str = ""


@app.post("/api/staff/equipment", dependencies=[Depends(staff_on)])
def staff_equipment(b: EquipIn):
    try:
        return ops.set_equipment(b.id, b.working, b.note, b.by)
    except KeyError:
        raise HTTPException(404, "unknown equipment id")


@app.get("/api/staff/coaches/{station}", dependencies=[Depends(staff_on)])
def staff_coaches(station: str):
    s = _st(station)
    with LOCK:
        return ops.staff_coaches(s)


@app.get("/api/staff/summary", dependencies=[Depends(staff_on)])
def staff_summary():
    with LOCK:
        return ops.summary()


# =============================================================== demo stand-in for Firebase
# Used only while web/app/firebase-config.js is empty. Not secured: for demos on your own network.
COLS = {"complaints", "announcements"}


class VerifyIn(BaseModel):
    phone: str
    code: str


@app.post("/api/demo/verify", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_verify(b: VerifyIn):
    try:
        return demo_store.verify(b.phone, b.code)
    except ValueError as e:
        raise HTTPException(401, str(e))


@app.get("/api/demo/users/{uid}", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_user(uid: str):
    return demo_store.get_user(uid) or {}


@app.put("/api/demo/users/{uid}", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_put_user(uid: str, body: dict):
    return demo_store.put_user(uid, body)


@app.post("/api/demo/{col}", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_add(col: str, body: dict):
    if col not in COLS:
        raise HTTPException(404)
    return demo_store.add(col, body)


@app.get("/api/demo/{col}", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_list(col: str, uid: Optional[str] = None, station: Optional[List[str]] = Query(None)):
    if col not in COLS:
        raise HTTPException(404)
    return demo_store.query(col, uid=uid, stations=station)


@app.patch("/api/demo/{col}/{i}", include_in_schema=False, dependencies=[Depends(demo_on)])
def demo_patch(col: str, i: str, body: dict):
    if col not in COLS:
        raise HTTPException(404)
    try:
        return demo_store.update(col, i, body)
    except KeyError:
        raise HTTPException(404)


# =============================================================== real-data ingest
class TimeIn(BaseModel):
    time: Union[float, str, None] = Field(None, description="ISO timestamp, 'HH:MM', or minutes since midnight. Default: now")


def _t(v):
    if v is None:
        return FEED.now if MODE == "sim" else _wall_now()
    if isinstance(v, (int, float)):
        return float(v)
    v = str(v)
    if len(v) <= 5 and ":" in v:
        return float(parse_clock(v))
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt.hour * 60 + dt.minute + dt.second / 60


def _wall_now():
    n = datetime.now()
    return n.hour * 60 + n.minute + n.second / 60


def _live_only():
    if MODE != "live":
        raise HTTPException(409, "The simulator is feeding the app. Start with NAMMA_MODE=live to post real data.")


class StopIn(BaseModel):
    station: Union[int, str]
    scheduled_arrival: Union[float, str]
    scheduled_departure: Union[float, str]


class TimetableIn(BaseModel):
    train: str
    trip: int
    direction: int = Field(ge=0, le=1, description=f"0 = {DIRECTIONS[0]}, 1 = {DIRECTIONS[1]}")
    stops: List[StopIn]


class ArrivalIn(TimeIn):
    train: str
    trip: int
    station: Union[int, str]


class DepartureIn(ArrivalIn):
    coach_counts: List[float] = Field(description="raw people count from each coach's sensor, front to rear")


class FaultIn(TimeIn):
    train: str
    active: bool
    kind: Optional[str] = Field(None, description=f"one of {list(FAULT_KINDS)}")
    station: Union[int, str, None] = None


class ConditionsIn(BaseModel):
    rain_level: Optional[int] = Field(None, ge=0, le=2)
    festival: Optional[bool] = None
    event_name: Optional[str] = None
    line_delay: Optional[dict] = Field(None, description='connecting-line delay in minutes by interchange station index, e.g. {"8": 5}')


@app.post("/api/feed/timetable", dependencies=[Depends(feed_key)])
def feed_timetable(items: List[TimetableIn]):
    _live_only()
    with LOCK:
        for it in items:
            FEED.set_timetable(it.train, it.trip, it.direction,
                               [(_st(s.station), _t(s.scheduled_arrival), _t(s.scheduled_departure)) for s in it.stops])
    return {"accepted": len(items)}


@app.post("/api/feed/arrival", dependencies=[Depends(feed_key)])
def feed_arrival(e: ArrivalIn):
    _live_only()
    with LOCK:
        FEED.arrival(e.train, e.trip, _st(e.station), _t(e.time))
    return {"accepted": True}


@app.post("/api/feed/departure", dependencies=[Depends(feed_key)])
def feed_departure(e: DepartureIn):
    _live_only()
    if len(e.coach_counts) != N_COACHES:
        raise HTTPException(422, f"coach_counts needs {N_COACHES} values")
    with LOCK:
        if (e.train, e.trip) not in FEED.timetable:
            raise HTTPException(422, "post the timetable for this train/trip first")
        FEED.departure(e.train, e.trip, _st(e.station), _t(e.time), e.coach_counts)
        p = FEED.preds.get(e.train)
        return {"accepted": True, "coaches": FEED.trains[e.train]["coaches"],
                "forecast": [{"station": STATIONS[s], "delay": round(f["delay"], 1),
                              "range": [round(f["low"], 1), round(f["high"], 1)], "factor": f["factor"]}
                             for s, f in (p["targets"].items() if p else [])]}


@app.post("/api/feed/fault", dependencies=[Depends(feed_key)])
def feed_fault(e: FaultIn):
    _live_only()
    with LOCK:
        FEED.fault(e.train, _t(e.time), e.active, None if e.station is None else _st(e.station), kind=e.kind)
    return {"accepted": True}


@app.post("/api/feed/conditions", dependencies=[Depends(feed_key)])
def feed_conditions(c: ConditionsIn):
    _live_only()
    with LOCK:
        FEED.conditions(c.rain_level, c.festival, c.event_name, c.line_delay)
    return {"accepted": True, "conditions": FEED.cond}


# =============================================================== simulator controls
def _sim():
    if not SIM:
        raise HTTPException(409, "Simulator is off (NAMMA_MODE=live).")
    return SIM


@app.get("/api/sim/layout")
def sim_layout():
    with LOCK:
        return _sim().layout()


@app.get("/api/sim/state")
def sim_state():
    with LOCK:
        snap = _sim().snapshot()
        snap["connections"] = planner.connections_board()
        snap["accuracy"] = FEED.accuracy()
        return snap


class SpeedIn(BaseModel):
    speed: Optional[str] = Field(None, description="live (real IST clock) | slow | normal | fast | faster")
    paused: Optional[bool] = None


@app.post("/api/sim/speed")
def sim_speed(b: SpeedIn):
    from live_sim import SPEEDS
    with LOCK:
        s = _sim()
        if b.speed == "live":
            return {"paused": s.paused, **s.go_live()}
        if b.speed is not None:
            if b.speed not in SPEEDS:
                raise HTTPException(422, f"speed must be one of {list(SPEEDS) + ['live']}")
            s.speed = SPEEDS[b.speed]
            if s.live:
                s.leave_live()
        if b.paused is not None:
            if s.live:
                s.hold_line(b.paused)      # real clock: trains stop, time doesn't, the stop becomes delay
            elif not s.pending:
                s.paused = b.paused
        return {"paused": s.paused, "line_held": bool(s.line_held)}


class ResetIn(BaseModel):
    start_hour: int = Field(8, ge=5, le=22)


@app.post("/api/sim/reset")
def sim_reset(b: ResetIn):
    with LOCK:
        _sim().reset(b.start_hour)
    return {"ok": True}


class CondIn(BaseModel):
    rain: Optional[int] = Field(None, ge=0, le=2)
    festival: Optional[bool] = None
    event_name: Optional[str] = None
    surge: Optional[float] = Field(None, ge=0.5, le=4)
    line_delay: Optional[dict] = Field(None, description='connecting-line delay in minutes, e.g. {"8": 5}')
    day: Optional[str] = Field(None, description="weekday | saturday | sunday (real ridership + timetable)")
    event: Optional[str] = Field(None, description=f"local event: one of {list(P['EVENTS'])}, or '' to end it")


@app.post("/api/sim/conditions")
def sim_conditions(b: CondIn):
    if b.day is not None and b.day not in P["DAY_TYPES"]:
        raise HTTPException(422, f"day must be one of {P['DAY_TYPES']}")
    if b.event and b.event not in P["EVENTS"]:
        raise HTTPException(422, f"event must be one of {list(P['EVENTS'])}")
    with LOCK:
        _sim().set_conditions(b.rain, None if b.festival is None else int(b.festival), b.event_name,
                              b.surge, b.line_delay, b.day, b.event)
    return {"ok": True}


class HoldIn(BaseModel):
    train: str
    kind: str = Field("generic", description=f"fault type: one of {list(FAULT_KINDS)}")
    minutes: Optional[float] = Field(None, gt=0, le=60, description="empty = stop until resumed")
    typical: bool = Field(False, description="a realistic duration for this fault type (params.FAULT_TYPES)")
    resume: bool = False


@app.post("/api/sim/hold")
def sim_hold(b: HoldIn):
    with LOCK:
        try:
            if b.resume:
                _sim().resume_train(b.train)
            else:
                _sim().hold_train(b.train, b.minutes, b.kind if b.kind in FAULT_KINDS else "generic", b.typical)
        except KeyError as e:
            raise HTTPException(404, str(e))
    return {"ok": True}


class PaxIn(BaseModel):
    station: Union[int, str]
    direction: int = Field(ge=0, le=1)
    count: int = Field(gt=0, le=3000)


@app.post("/api/sim/passengers")
def sim_passengers(b: PaxIn):
    with LOCK:
        _sim().add_passengers(_st(b.station), b.direction, b.count)
    return {"ok": True}


class ManualIn(BaseModel):
    every: Optional[bool] = None
    next_train: Optional[str] = None


@app.post("/api/sim/manual")
def sim_manual(b: ManualIn):
    with LOCK:
        try:
            _sim().set_manual(b.every, b.next_train)
        except KeyError as e:
            raise HTTPException(404, str(e))
    return {"ok": True}


class BoardIn(BaseModel):
    board: List[int]
    alight: List[int]


@app.post("/api/sim/board")
def sim_board(b: BoardIn):
    if len(b.board) != N_COACHES or len(b.alight) != N_COACHES:
        raise HTTPException(422, f"need {N_COACHES} numbers each")
    with LOCK:
        try:
            return _sim().submit_boarding(b.board, b.alight)
        except ValueError as e:
            raise HTTPException(409, str(e))


class PlanBoardIn(BaseModel):
    train: str
    board: List[int]
    alight: List[int]


@app.post("/api/sim/plan")
def sim_plan(b: PlanBoardIn):
    """'Keep running' boarding: your numbers per coach for this train's current stop (doors open) or its
    next stop. Applied when the doors close; the simulation never pauses."""
    if len(b.board) != N_COACHES or len(b.alight) != N_COACHES:
        raise HTTPException(422, f"need {N_COACHES} numbers each")
    if min(b.board + b.alight) < 0:
        raise HTTPException(422, "numbers must be 0 or more")
    with LOCK:
        try:
            return _sim().set_plan(b.train, b.board, b.alight)
        except KeyError as e:
            raise HTTPException(404, str(e))
        except ValueError as e:
            raise HTTPException(409, str(e))


@app.post("/api/sim/resume")
def sim_resume():
    with LOCK:
        _sim().release()
    return {"ok": True}
