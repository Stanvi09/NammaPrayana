"""Tests for the shared simulation rules (model/rules.py), the real-data inputs and the live-sim boarding API."""
import os
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "model"))
import rules  # noqa: E402
from params import P  # noqa: E402

ST = P["STATIONS"].index
MAJ, RV = ST("Majestic"), ST("RV Road")
JAY, SEC = ST("Jayanagar"), ST("South End Circle")            # two ordinary stations


def test_real_line_is_loaded():
    assert P["LINE_SOURCE"].startswith("Unofficial BMRCL GTFS")
    assert P["STATION_LEVEL"].count("underground") == 3                 # KR Market, Chickpete, Majestic
    assert [P["STATION_LEVEL"][ST(n)] for n in ("KR Market", "Chickpete", "Majestic")] == ["underground"] * 3
    assert len(P["STATIONS"]) == 32 and P["STATIONS"][0] == "Silk Institute" and P["STATIONS"][-1] == "Madavara"
    run = sum(P["LEG_MIN"]) * (1 + P["PAD"])
    stops = len(P["STATIONS"]) - 2
    assert abs(run + stops * 0.45 - P["GTFS_CORRIDOR_TRIP_MIN"]) < 3.0   # timetable trip ~60 min end to end


def test_timetable_headway_peak_vs_offpeak_vs_sunday():
    assert rules.headway(P, 9) < rules.headway(P, 13)                  # more trains at the morning peak
    assert rules.headway(P, 9, "sunday") > rules.headway(P, 9)         # fewer on a Sunday morning


def test_dwell_is_set_by_the_busiest_door():
    even = rules.dwell(P, [25, 25, 25, 25], [0, 0, 0, 0], [100] * 4)[0]
    packed = rules.dwell(P, [0, 100, 0, 0], [0, 0, 0, 0], [0, 200, 0, 0])
    assert packed[0] > even and packed[1] == 1                         # same 100 people, one coach holds the doors


def test_rain_slows_only_elevated_track():
    under = [k for k, e in enumerate(P["ELEVATED_SHARE"]) if e == 0.0]
    elev = [k for k, e in enumerate(P["ELEVATED_SHARE"]) if e == 1.0]
    assert under and elev
    for k in under:
        assert rules.run_minutes(P, k, 2)[0] == pytest.approx(rules.run_minutes(P, k, 0)[0])
    for k in elev:
        assert rules.run_minutes(P, k, 2)[0] > rules.run_minutes(P, k, 0)[0] * 1.15


def test_interchange_waves_keep_the_hourly_total_but_come_in_bursts():
    rate = rules.base_rate(P, MAJ, 1, 13)
    total = rules.arrivals(P, MAJ, 1, 13 * 60, 14 * 60)
    assert total == pytest.approx(rate * 60, rel=0.05)
    per_min = [rules.arrivals(P, MAJ, 1, 13 * 60 + m, 13 * 60 + m + 1) for m in range(30)]
    assert max(per_min) > 2.5 * min(per_min)                            # bursts after each Purple Line train
    flat = [rules.arrivals(P, SEC, 0, 13 * 60 + m, 13 * 60 + m + 1) for m in range(30)]
    assert max(flat) == pytest.approx(min(flat), rel=1e-6)              # ordinary station: steady


def test_connecting_line_stop_holds_people_back_then_releases_them():
    t0 = 13 * 60
    normal = rules.arrivals(P, MAJ, 1, t0 + 2, t0 + 10)
    held = rules.arrivals(P, MAJ, 1, t0 + 2, t0 + 10, line_delay=10, hold_since=t0)
    assert held < 0.4 * normal                                          # nobody comes off the stopped Purple Line
    c = P["CONNECTIONS"][MAJ]
    after = rules.arrivals(P, MAJ, 1, t0 + 10 + c["walk"], t0 + 10 + c["walk"] + 4, line_delay=10, hold_since=t0)
    usual = rules.arrivals(P, MAJ, 1, t0 + 10 + c["walk"], t0 + 10 + c["walk"] + 4)
    assert after > 1.8 * usual                                          # ...then they all arrive together


def test_local_event_only_at_its_station_and_hours():
    ev = "flower_show"
    s = P["EVENTS"][ev]["station"]
    assert rules.base_rate(P, s, 0, 12, event=ev) > 2 * rules.base_rate(P, s, 0, 12)
    assert rules.base_rate(P, s, 0, 7, event=ev) == pytest.approx(rules.base_rate(P, s, 0, 7))    # before it opens
    assert rules.base_rate(P, JAY, 0, 12, event=ev) == pytest.approx(rules.base_rate(P, JAY, 0, 12))  # other station
    assert rules.alight_share(P, s, 0, event=ev, hour=12) > rules.alight_share(P, s, 0, hour=12)


def test_weekend_demand_comes_from_real_data_and_differs():
    wk, sun = (rules.base_rate(P, JAY, 0, 9, day=d) for d in ("weekday", "sunday"))
    assert sun < 0.8 * wk                                               # Sunday morning is quieter (RTI data)
    assert set(P["DEMAND_BY_DAY"]) >= {"weekday", "saturday", "sunday"}


def test_fault_durations_depend_on_type():
    rng = np.random.default_rng(0)
    med = {k: np.median([rules.fault_minutes(P, k, rng) for _ in range(400)]) for k in P["FAULT_TYPES"]}
    assert med["door"] < med["signal"] < med["track"]
    for k, v in P["FAULT_TYPES"].items():
        assert max(rules.fault_minutes(P, k, rng) for _ in range(200)) <= v["max"]


def test_demand_scale_follows_coach_count():
    assert P["DEMAND_SCALE"] == pytest.approx(P["N_CABINS"] / P["REAL_CABINS"])
    full = rules.base_rate({**P, "DEMAND_SCALE": 1.0}, JAY, 0, 9)
    assert rules.base_rate(P, JAY, 0, 9) == pytest.approx(full * P["DEMAND_SCALE"])


# ------------------------------------------------------------------ live simulation shares the rules
@pytest.fixture(scope="module")
def client():
    os.environ["NAMMA_MODE"] = "sim"
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient
    import main
    return TestClient(main.app), main


def test_live_sim_uses_the_shared_rules(client):
    _, main = client
    import live_sim
    assert live_sim.rules is rules
    assert live_sim.demand_rate(SEC, 0, 9, 1, 1) == pytest.approx(rules.base_rate(P, SEC, 0, 9, 1, 1))


def test_keep_running_boarding_is_applied_when_the_doors_close(client):
    c, main = client
    c.post("/api/sim/reset", json={"start_hour": 8})
    sim = main.SIM
    for _ in range(400):                         # run until G1 is between stations
        sim.advance(0.5)
        g1 = sim._find("G1")
        if g1.state == "run" and g1.pos + 1 < len(P["STATIONS"]) - 1:
            break
    stop = g1.next_station
    r = c.post("/api/sim/plan", json={"train": "G1", "board": [0, 100, 0, 0], "alight": [0, 0, 0, 0]})
    assert r.status_code == 200 and r.json()["station_id"] == stop
    assert not sim.paused                        # the simulation never pauses in this mode
    for _ in range(400):
        sim.advance(0.5)
        if g1.last_move and g1.last_move["station_id"] == stop:
            break
    assert g1.last_move["custom"] and g1.last_move["board"][1] >= 95
    assert c.get("/api/app/status").status_code == 200


def test_events_day_and_typical_faults_reach_the_app(client):
    c, main = client
    c.post("/api/sim/reset", json={"start_hour": 10})
    assert c.post("/api/sim/conditions", json={"event": "kadlekai", "day": "sunday"}).status_code == 200
    assert c.post("/api/sim/conditions", json={"event": "nope"}).status_code == 422
    conds = [x["text"] for x in c.get("/api/app/status").json()["conditions"]]
    assert any("Kadlekai Parishe" in t for t in conds)
    c.post("/api/sim/hold", json={"train": "G1", "kind": "power", "typical": True})
    st = c.get("/api/sim/state").json()
    g1 = next(t for t in st["trains"] if t["id"] == "G1")
    assert g1["fault"] and g1["fault_left"] and g1["fault_left"] > 0.5
    d = c.get("/api/app/demand").json()
    assert len(d["stations"]) == len(P["STATIONS"]) and d["model"]["test_error_pct"] < d["model"]["baseline_same_hour_last_week_pct"]
