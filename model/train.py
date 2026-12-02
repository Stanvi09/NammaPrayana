"""Train the delay model on simulator data.

Usage (from the project root):
    python src/simulator.py          # makes data/sim_laps.csv
    python src/train.py              # CV, ablations, saves models/delay_model.joblib

The locked test sessions (every 5th session) are never used here. They are only touched by evaluate.py.
The model predicts the INCREASE over the train's current delay, so it starts from the strongest
simple baseline ("it stays as late as it is now") and learns only what the toggles add.
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

sys.path.insert(0, str(Path(__file__).parent))
from model_utils import FEATURES, GROUPS, TARGET, BASE, fit_bundle, predict_bundle, score, is_test, toggles_on

ROOT = Path(__file__).resolve().parent.parent


def cv_predict(dev, features, n_splits=5):
    mid, lo, hi = (np.zeros(len(dev)) for _ in range(3))
    for tr, te in GroupKFold(n_splits).split(dev, groups=dev.session_id):
        b = fit_bundle(dev.iloc[tr], features)
        mid[te], lo[te], hi[te] = predict_bundle(b, dev.iloc[te])
    return mid, lo, hi


def main(csv=None):
    csv = csv or ROOT / "data" / "sim_laps.csv"
    df = pd.read_csv(csv)
    dev = df[~is_test(df.session_id)].reset_index(drop=True)
    print(f"{len(dev):,} dev rows from {dev.session_id.nunique()} sessions; "
          f"{df.session_id[is_test(df.session_id)].nunique()} sessions locked as test.\n")
    full_dev = dev
    # The whole Green Line gives ~12x more forecast rows than the 10-station pilot. Cross-validation and the
    # "without X" checks (26 model fits) use a random share of the rows; the final model uses all of them.
    cv_rows = int(dict(a.split("=") for a in sys.argv[2:] if "=" in a).get("cv_rows", 400_000))
    if len(dev) > cv_rows:
        dev = dev.sample(cv_rows, random_state=0).reset_index(drop=True)
        print(f"cross-validation on a random {cv_rows:,} of {len(full_dev):,} rows")
    y, on = dev[TARGET].to_numpy(), toggles_on(dev)

    res = {"no_delay": {}, "same_delay_as_now": {}, "model": {}, "ablations": {}, "rows": {"dev": len(full_dev), "cv": len(dev)}}
    for name, pred in [("no_delay", np.zeros(len(dev))), ("same_delay_as_now", dev[BASE].to_numpy())]:
        res[name] = {"all": score(y, pred), "toggles_on": score(y, pred, mask=on)}

    mid, lo, hi = cv_predict(dev, FEATURES)
    res["model"] = {"all": score(y, mid, lo, hi), "toggles_on": score(y, mid, lo, hi, mask=on)}

    for gname, cols in GROUPS.items():
        feats = [f for f in FEATURES if f not in cols]
        m, _, _ = cv_predict(dev, feats)
        res["ablations"][f"without {gname}"] = {"all": score(y, m), "toggles_on": score(y, m, mask=on)}

    print(f"{'':34s}{'MAE all':>9s}{'MAE toggles on':>16s}{'within 1 min (on)':>19s}")
    rows = [("no delay", res["no_delay"]), ("same delay as now", res["same_delay_as_now"]), ("MODEL", res["model"])]
    rows += list(res["ablations"].items())
    for name, r in rows:
        print(f"{name:34s}{r['all']['mae_min']:9.3f}{r['toggles_on']['mae_min']:16.3f}"
              f"{100 * r['toggles_on']['within_1_min']:18.1f}%")
    m = res["model"]
    print(f"\n80% range coverage: {100 * m['all']['range_coverage']:.0f}% overall, "
          f"{100 * m['toggles_on']['range_coverage']:.0f}% with toggles on "
          f"(mean width {m['toggles_on']['range_width']:.2f} min)")

    final = fit_bundle(full_dev, FEATURES)
    (ROOT / "models").mkdir(exist_ok=True)
    joblib.dump(final, ROOT / "models" / "delay_model.joblib")
    (ROOT / "results").mkdir(exist_ok=True)
    json.dump(res, open(ROOT / "results" / "cv_results.json", "w"), indent=2)
    print("\nSaved models/delay_model.joblib and results/cv_results.json")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else None)
