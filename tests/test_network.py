"""The whole-network data the app plans trips from (data/network.json, built by model/build_network.py)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NET = json.loads((ROOT / "data" / "network.json").read_text(encoding="utf-8"))


def test_every_station_and_line_is_there():
    assert len(NET["stations"]) == 83
    assert {l["id"] for l in NET["lines"]} >= {"GREEN", "PURPLE", "YELLOW"}
    ids = {s["id"] for s in NET["stations"]}
    for L in NET["lines"]:
        for p in L["patterns"]:
            assert set(p["stops"]) <= ids
            assert len(p["times"]) == len(p["stops"])
            # running times only go forwards
            flat = [t for pair in p["times"] for t in pair]
            assert flat == sorted(flat)


def test_green_line_demo_stations_are_linked():
    corr = sorted(s["corridor"] for s in NET["stations"] if s["corridor"] is not None)
    assert corr == list(range(32))                   # the whole Green Line is simulated (model/build_line.py)


def test_interchanges_and_kannada_names():
    by = {s["id"]: s for s in NET["stations"]}
    assert set(by["KGWA"]["lines"]) == {"GREEN", "PURPLE"}            # Majestic
    assert set(by["RVR"]["lines"]) == {"GREEN", "YELLOW"}             # RV Road
    assert sum(1 for s in NET["stations"] if s["kn"]) >= 80


def test_fares_cover_every_pair():
    F = NET["fares"]
    n = len(F["order"])
    for a in F["order"]:
        row = F["token"][a]
        assert len(row) == n
        for j, b in enumerate(F["order"]):
            assert (row[j] == "0") == (a == b), (a, b)             # a fare for every real trip
    assert 1 <= int(max("".join(F["token"].values()))) <= 9        # Rs 10 .. Rs 90


def test_crowding_for_every_station():
    C = NET["crowd"]["stations"]
    assert len(C) == 83
    for sid, rec in C.items():
        for day in ("weekday", "saturday", "sunday", "holiday"):
            assert len(rec[day]["entries"]) == 24 and len(rec[day]["level"]) == 24


def test_timetable_endpoint_serves_it():
    import sys
    sys.path.insert(0, str(ROOT / "backend"))
    from fastapi.testclient import TestClient
    import main
    r = TestClient(main.app).get("/api/net/timetable", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.json()["version"] == NET["version"]
