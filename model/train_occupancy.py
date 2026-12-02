"""Train the coach-occupancy model: raw sensor reading -> estimated people -> Low / Medium / High.

Why a model at all: door / overhead sensors under-count when a coach is packed (people block each
other), so the raw count is too low exactly when it matters. The model learns the correction from
pairs of (what the sensor saw, how many people were really there).

Today those pairs come from the simulator (params.SENSOR_MISS_*). When you have a hardware
experiment or BMRCL ground truth, replace `make_pairs()` with your measured pairs and re-run:

    python model/train_occupancy.py      ->  models/occupancy_model.joblib, results/occupancy_eval.json
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor as HGB

sys.path.insert(0, str(Path(__file__).parent))
from params import P
from simulator import simulate_session

ROOT = Path(__file__).resolve().parent.parent
CAP = P["CAP"]
# Comfort bands as a share of crush capacity [ASSUMPTION]: tune with commuter surveys.
LOW_MAX, MED_MAX = 0.30, 0.60
# Each coach is judged on its OWN sensor reading. (An earlier version also used the train's average,
# which pulled a single packed coach down towards its emptier neighbours: wrong in exactly the case
# the app must catch.)
FEATURES = ["sensor_frac"]


def band(frac):
    frac = np.asarray(frac)
    return np.where(frac < LOW_MAX, "low", np.where(frac < MED_MAX, "medium", "high"))


def make_pairs(n_sessions=160, seed=11):
    """(sensor reading, true load) pairs for every coach at every departure, across busy and calm
    scenarios. Extra sessions at peak + festival so the crowded end is well covered."""
    rng = np.random.default_rng(seed)
    rows = []
    for sid in range(n_sessions):
        cfg = dict(rain_level=int(rng.choice([0, 1, 2])), festival=int(rng.random() < 0.5),
                   faults_enabled=int(rng.random() < 0.5),
                   start_hour=int(rng.choice([8, 9, 13, 17, 18, 19, 21])))
        # scale demand so the data also contains packed coaches (the case sensors get wrong)
        surge = float(rng.choice([1.0, 1.0, 1.6, 2.4, 3.2]))
        params = {"DEMAND_SCALE": P["DEMAND_SCALE"] * surge}
        ev = simulate_session(cfg, params=params, seed=seed * 1000 + sid)
        nc = P["N_CABINS"]
        meas = ev[[f"cabin{c}_meas" for c in range(1, nc + 1)]].to_numpy()
        true = ev[[f"cabin{c}_true" for c in range(1, nc + 1)]].to_numpy()
        for c in range(nc):
            rows.append(pd.DataFrame({
                "session": sid, "sensor_frac": meas[:, c],
                "sensor_frac_train_max": meas.max(axis=1), "sensor_frac_train_mean": meas.mean(axis=1),
                "true_frac": true[:, c]}))
    return pd.concat(rows, ignore_index=True)


def make_sweep(n=40000, seed=7):
    """Calibration sweep: every load from an empty coach to a full one (crush capacity, the most any coach holds),
    read through the same sensor rule. Simulated sessions alone rarely contain nearly-empty or over-full
    coaches, so without this the model sent any reading under ~30 people to 0."""
    rng = np.random.default_rng(seed)
    true = rng.uniform(0, 1.0, n)
    miss = P["SENSOR_MISS_BASE"] + P["SENSOR_MISS_CROWD"] * np.clip(true - 0.5, 0, None)
    meas = np.clip(true * (1 - miss) + rng.normal(0, 0.02, n), 0, 1.2)
    return pd.DataFrame({"session": -1, "sensor_frac": meas, "true_frac": true})


def new_model():
    # monotonic: a higher sensor count can never mean fewer people
    return HGB(loss="absolute_error", max_iter=250, learning_rate=0.08, max_leaf_nodes=24,
               min_samples_leaf=40, monotonic_cst=[1], random_state=0)


def main():
    df = make_pairs()
    sweep = make_sweep()
    test = (df.session % 5) == 0
    tr, te = pd.concat([df[~test], sweep], ignore_index=True), df[test]
    model = new_model().fit(tr[FEATURES], tr.true_frac)
    pred = np.clip(model.predict(te[FEATURES]), 0, 1.2)
    raw = te.sensor_frac.to_numpy()
    y = te.true_frac.to_numpy()

    def stats(p):
        err_people = np.abs(p - y) * CAP
        return {"mae_people": round(float(err_people.mean()), 1),
                "band_accuracy_pct": round(float((band(p) == band(y)).mean() * 100), 1),
                "high_recall_pct": round(float((band(p)[band(y) == "high"] == "high").mean() * 100), 1)}

    crowded = y >= MED_MAX
    report = {
        "test_rows": int(len(te)),
        "raw_sensor": stats(raw), "model": stats(pred),
        "crowded_coaches_only": {
            "raw_sensor_mae_people": round(float(np.abs(raw - y)[crowded].mean() * CAP), 1),
            "model_mae_people": round(float(np.abs(pred - y)[crowded].mean() * CAP), 1),
            "n": int(crowded.sum())},
        "bands": {"low": f"< {int(LOW_MAX * 100)}% of {int(CAP)}",
                  "medium": f"{int(LOW_MAX * 100)}-{int(MED_MAX * 100)}%",
                  "high": f">= {int(MED_MAX * 100)}%"},
        "note": "Trained on SIMULATED sensor pairs. Replace make_pairs() with hardware/BMRCL ground truth.",
    }
    model = new_model().fit(pd.concat([df, sweep], ignore_index=True)[FEATURES],
                            pd.concat([df, sweep], ignore_index=True).true_frac)   # final model on everything
    joblib.dump({"model": model, "features": FEATURES, "cap": CAP,
                 "low_max": LOW_MAX, "med_max": MED_MAX}, ROOT / "models" / "occupancy_model.joblib")
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "occupancy_eval.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
