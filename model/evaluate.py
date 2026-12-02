"""Harder tests than cross-validation. Run after train.py.

  1. Locked test sessions (every 5th session; never used for training or tuning).
  2. Unseen combination: train WITHOUT any session that has rain + festival + faults together,
     then test on exactly those sessions.
  3. Sensitivity: the model is trained on the default assumptions. Re-generate data with the key
     assumptions made weaker or stronger (the 'what if our assumptions are wrong?' question) and
     check the model still beats "stays as late as now".
  4. Probable-factor check: does the what-if factor match the simulator's recorded true cause?

Usage: python src/evaluate.py
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import params as PR
from model_utils import FEATURES, TARGET, BASE, fit_bundle, predict_bundle, score, is_test, toggles_on
from predict import predict_df
from simulator import generate_dataset

ROOT = Path(__file__).resolve().parent.parent


def compare(df, bundle):
    mid, lo, hi = predict_bundle(bundle, df)
    y, on = df[TARGET].to_numpy(), toggles_on(df)
    base = score(y, df[BASE].to_numpy(), mask=on)
    mod = score(y, mid, lo, hi, mask=on)
    return {"baseline_mae": base["mae_min"], "model_mae": mod["mae_min"],
            "model_vs_baseline_pct": 100 * (base["mae_min"] - mod["mae_min"]) / base["mae_min"],
            "model_within_1_min": mod["within_1_min"], "range_coverage": mod["range_coverage"], "n": mod["n"]}


def scaled(factor):
    """Scale how strongly each disruption acts (1.0 = default assumptions)."""
    f = factor
    return {
        "RAIN_RUN": [1 + (x - 1) * f for x in PR.RAIN_RUN],
        "RAIN_DEMAND": [1 + (x - 1) * f for x in PR.RAIN_DEMAND],
    }


def demand_scaled(f):
    return {d: {**v, "RATE_BY_HOUR": {h: x * f for h, x in v["RATE_BY_HOUR"].items()}} for d, v in PR.DEMAND_BY_DAY.items()}


def faults_scaled(f):
    return {k: {**v, "median": v["median"] * f, "max": v["max"] * f} for k, v in PR.FAULT_TYPES.items()}


def main():
    df = pd.read_csv(ROOT / "data" / "sim_laps.csv")
    bundle = joblib.load(ROOT / "models" / "delay_model.joblib")
    res = {}

    # 1. locked test
    test = df[is_test(df.session_id)].reset_index(drop=True)
    res["locked_test"] = compare(test, bundle)

    # 2. unseen combination
    combo = (df.rain_level >= 1) & (df.festival == 1) & (df.faults_enabled == 1)
    dev = df[~is_test(df.session_id)]
    seen = dev[~combo.loc[dev.index]]
    seen = seen.sample(min(len(seen), 900_000), random_state=0)         # a long line has plenty of rows
    b2 = fit_bundle(seen.reset_index(drop=True), FEATURES)
    unseen = dev[combo.loc[dev.index]].reset_index(drop=True)
    res["unseen_combination"] = compare(unseen, b2)
    res["unseen_combination"]["sessions"] = int(unseen.session_id.nunique())

    # 3. sensitivity (data re-generated under different assumptions; model NOT retrained)
    if "--quick" in sys.argv and (ROOT / "results" / "evaluation.json").exists():
        settings_cached = json.loads((ROOT / "results" / "evaluation.json").read_text()).get("sensitivity")
    else:
        settings_cached = None
    sens = {}
    settings = {
        "default assumptions": {},
        "rain effect x0.5": scaled(0.5), "rain effect x1.5": scaled(1.5),
        "passenger dwell cost x0.6": {"K_COACH": PR.K_COACH * 0.6},
        "passenger dwell cost x1.5": {"K_COACH": PR.K_COACH * 1.5},
        "demand x0.7": {"DEMAND_BY_DAY": demand_scaled(0.7)},
        "demand x1.3": {"DEMAND_BY_DAY": demand_scaled(1.3)},
        "faults last x0.5": {"FAULT_TYPES": faults_scaled(0.5)},
        "faults last x2": {"FAULT_TYPES": faults_scaled(2.0)},
    }
    for i, (name, over) in enumerate(settings.items()):
        if settings_cached and name in settings_cached:
            sens[name] = settings_cached[name]
            continue
        # ~100 sessions on the 10-station pilot; a longer line gives more forecasts per session, so fewer are needed
        d = generate_dataset(n_sessions=max(30, round(100 * 10 / len(PR.STATIONS))), params=over, seed=9000 + i)
        sens[name] = compare(d, bundle)
    res["sensitivity"] = sens

    # 4. probable-factor check
    t = test[(test[TARGET] >= 1.0) & toggles_on(test)].sample(min(4000, len(test)), random_state=0)
    pf = predict_df(t, factors=True)
    t = t.assign(predicted=pf.probable_factor.to_numpy())
    # What the app shows: delay from a fault the train REPORTED is always named as the fault's (backend/feed.py);
    # the model's what-if names the rest. (The what-if alone explains only delay still to come, so it can never
    # name a fault that already happened.)
    reported = (t.fault_blame if "fault_blame" in t else t.fault_now + t.recent_fault_min) >= 0.3
    t = t.assign(shown=np.where(reported, "fault", t.predicted))
    res["factor_check"] = {
        "rows": int(len(t)),
        "accuracy": float((t.shown == t.true_cause).mean()),
        "accuracy_model_whatif_only": float((t.predicted == t.true_cause).mean()),
        "confusion": pd.crosstab(t.true_cause, t.shown).to_dict(),
        "note": "accuracy = cause as the app shows it (reported fault + model what-if); "
                "accuracy_model_whatif_only = the what-if test alone",
    }

    json.dump(res, open(ROOT / "results" / "evaluation.json", "w"), indent=2)

    def line(name, r):
        return (f"{name:30s} baseline {r['baseline_mae']:.3f}  model {r['model_mae']:.3f}  "
                f"({r['model_vs_baseline_pct']:+.0f}%)  within1 {100 * r['model_within_1_min']:.0f}%  "
                f"range cov {100 * r['range_coverage']:.0f}%")

    print("Rows where at least one toggle is on. MAE in minutes; (%) = improvement over 'same delay as now'.\n")
    print(line("locked test sessions", res["locked_test"]))
    print(line("unseen rain+festival+faults", res["unseen_combination"]))
    print("\nSensitivity (model trained on default assumptions)")
    for k, v in sens.items():
        print(line("  " + k, v))
    fc = res["factor_check"]
    print(f"\nCause shown in the app, on delayed rows: {100 * fc['accuracy']:.0f}% correct "
          f"(what-if alone {100 * fc['accuracy_model_whatif_only']:.0f}%; {fc['rows']} rows)")
    print(pd.crosstab(t.true_cause, t.shown).to_string())


if __name__ == "__main__":
    main()
