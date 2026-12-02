import numpy as np
import pandas as pd
import pytest

from params import P
from simulator import simulate_session, build_rows, generate_dataset
from model_utils import fit_bundle, FEATURES, is_test
from predict import predict_df

CALM = dict(rain_level=0, festival=0, faults_enabled=0, start_hour=13)
WORST = dict(rain_level=2, festival=1, faults_enabled=1, start_hour=18)


def test_same_seed_same_result():
    a, b = simulate_session(WORST, seed=3), simulate_session(WORST, seed=3)
    pd.testing.assert_frame_equal(a, b)


def test_one_session_shape():
    ev = simulate_session(CALM, seed=0)
    assert len(ev) == P["N_TRAINS"] * P["N_TRIPS"] * len(P["STATIONS"])
    assert ev.station.between(0, len(P["STATIONS"]) - 1).all()


def test_physical_rules_hold():
    ev = simulate_session(WORST, seed=1)
    assert (ev.delay_dep >= -1e-9).all()                       # never leaves before the timetable
    for c in range(1, P["N_CABINS"] + 1):
        assert ev[f"cabin{c}_true"].max() <= 1.0 + 1e-9        # never above capacity
    for _, g in ev.groupby(["station", "direction"]):          # one train ahead -> minimum headway
        dep = g.sort_values("arr").dep.to_numpy()
        assert (np.diff(dep) >= P["MIN_HEADWAY"] - 1e-6).all()


def test_calm_day_is_on_time():
    d = np.mean([simulate_session(CALM, seed=s).delay_arr.clip(lower=0).mean() for s in range(10)])
    assert d < 0.2


def test_each_toggle_raises_delay():
    def avg(cfg):
        return np.mean([simulate_session({**CALM, "start_hour": 18, **cfg}, seed=s).delay_arr.clip(lower=0).mean()
                        for s in range(25)])
    base = avg({})
    assert avg(dict(rain_level=2)) > base
    assert avg(dict(festival=1)) > base
    assert avg(dict(faults_enabled=1)) > base
    assert avg(WORST) > avg(dict(rain_level=2))


def test_one_trains_delay_reaches_the_next():
    # find a session with a fault and check a follower is held by MIN_HEADWAY at least once
    held = 0
    for s in range(30):
        ev = simulate_session(WORST, seed=s)
        held += (ev.leader_delay > 1.0).sum()
    assert held > 0


def test_rows_are_clean():
    rows = build_rows(simulate_session(WORST, seed=2))
    assert not rows[FEATURES].isna().any().any()
    assert (rows.delay_target >= 0).all() and (rows.stops_ahead >= 1).all()
    assert set(rows.true_cause) <= {"none", "rain", "crowding", "fault", "knock_on"}


def test_prediction_is_ordered():
    df = generate_dataset(n_sessions=40, seed=5)
    b = fit_bundle(df[~is_test(df.session_id)])
    import joblib, tempfile, os
    path = os.path.join(tempfile.mkdtemp(), "m.joblib"); joblib.dump(b, path)
    out = predict_df(df.head(200), model_path=path)
    assert (out.range_low <= out.delay_min + 1e-9).all() and (out.delay_min <= out.range_high + 1e-9).all()
    assert (out.delay_min >= 0).all()


def test_test_split_is_a_fixed_rule():
    assert is_test(np.array([0, 5, 10])).all() and not is_test(np.array([1, 2, 3, 4])).any()


def test_service_regulation_stops_delays_snowballing():
    """A train more than REGULATE_AFTER late at the end of the line starts its next trip on a fresh timetable
    (as in the live simulation), so a bad day doesn't add up trip after trip on the 60-minute Green Line."""
    ev = simulate_session(dict(rain_level=2, festival=1, faults_enabled=1, start_hour=17), seed=3)
    starts = ev[(ev.pos == 0) & (ev.trip > 0)]
    assert (starts.delay_arr <= P["REGULATE_AFTER"] + 1e-6).all() or starts.empty
    by_trip = ev.groupby("trip").delay_arr.mean()
    assert by_trip.iloc[-1] < by_trip.iloc[0] + P["REGULATE_AFTER"]
