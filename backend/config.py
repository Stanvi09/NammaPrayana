"""Shared configuration: line layout, paths, mode."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "model"
sys.path.insert(0, str(MODEL_DIR))

from params import P  # noqa: E402  (the simulator's single source of assumptions)

# "sim"  = the built-in simulator feeds the app (default)
# "live" = no simulator; real sensors / BMRCL systems POST to /api/feed/*
MODE = os.getenv("NAMMA_MODE", "sim").strip().lower()


def _flag(name):
    return os.getenv(name, "").strip().lower() in ("1", "true", "yes", "on")


# PROD = the public, internet-facing app (python run.py --prod, or NAMMA_PROD=1 on the server).
#   * the simulator is off (real data only), demo login (OTP 123456) is off
#   * /api/feed/* only accepts posts carrying the secret NAMMA_FEED_KEY
#   * /docs is hidden, staff tools are off until the BMRCL pilot adds a proper staff login
# DEV  = auto-reload while you edit (python run.py --dev). Never on in PROD.
PROD = _flag("NAMMA_PROD")
DEV = _flag("NAMMA_DEV") and not PROD
if PROD:
    MODE = "live"
FEED_KEY = os.getenv("NAMMA_FEED_KEY", "").strip()
DEMO_LOGIN = not PROD
# Private preview: set NAMMA_ACCESS_PASSWORD and every page and API call asks for it (user name
# is anything, e.g. "preview"). Leave it empty on launch day to open the app to everyone.
ACCESS_PASSWORD = os.getenv("NAMMA_ACCESS_PASSWORD", "").strip()
STAFF_ENABLED = not PROD

STATIONS = list(P["STATIONS"])
N_STATIONS = len(STATIONS)
INTERCHANGES = dict(P["INTERCHANGES"])
N_COACHES = P["N_CABINS"]
COACH_CAP = P["CAP"]
LINE_NAME = "Green Line"
DIRECTIONS = {0: f"towards {STATIONS[-1]}", 1: f"towards {STATIONS[0]}"}
# where each coach stops on the platform: first coach = front, last = rear, the rest = middle
COACH_POSITION = {c: "front" if c == 0 else "rear" if c == N_COACHES - 1 else "middle" for c in range(N_COACHES)}
WOMEN_COACH = P["WOMEN_COACH"]          # coach number reserved for women (1 = front)

DELAY_MODEL_PATH = ROOT / "models" / "delay_model.joblib"
OCC_MODEL_PATH = ROOT / "models" / "occupancy_model.joblib"

RUSH_HOURS = set(range(8, 11)) | set(range(17, 21))


def station_index(value):
    """Accept an index or a station name (case-insensitive)."""
    if isinstance(value, int):
        if 0 <= value < N_STATIONS:
            return value
        raise ValueError(f"station index must be 0-{N_STATIONS - 1}")
    s = str(value).strip().lower()
    if s.isdigit():
        return station_index(int(s))
    for i, name in enumerate(STATIONS):
        if name.lower() == s:
            return i
    raise ValueError(f"unknown station: {value}")


def clock(minutes):
    """Minutes since midnight -> 'HH:MM'."""
    m = int(minutes + 1e-6) % (24 * 60)      # round down, like a real clock
    return f"{m // 60:02d}:{m % 60:02d}"


def parse_clock(text):
    h, m = str(text).split(":")[:2]
    return int(h) * 60 + int(m)
