"""Every simulator assumption lives here, so each one can be sourced, changed or stress-tested.

Tags
  [DATA]        calibrated on real BMRCL ridership (see model/calibrate_demand.py)
  [ASSUMPTION]  invented; replace with a source or survey result before you defend it
  [CHECK]       plausible, but verify against BMRCL / news reports
  [HARDWARE]    replace with the number measured on your sensor experiment

All times are in metro minutes.
"""

# --- Line layout: the Green Line, south -> north. With data/green_line.json (python model/build_line.py) this is the
# WHOLE line, Silk Institute -> Madavara (32 stations). The list below is only the fallback (the old 10-station pilot).
STATIONS = [
    "Banashankari",       # 0  terminal (south end of this segment)
    "RV Road",            # 1  interchange with Yellow Line  [CHECK: Yellow Line operating status]
    "Jayanagar",          # 2
    "South End Circle",   # 3
    "Lalbagh",            # 4
    "National College",   # 5
    "KR Market",          # 6
    "Chickpete",          # 7
    "Majestic",           # 8  interchange with Purple Line
    "Mantri Sq Sampige Rd",  # 9  terminal (north end of this segment)
]
import json as _json
from pathlib import Path as _Path
_line_path = _Path(__file__).resolve().parent.parent / "data" / "green_line.json"
if _line_path.exists():
    STATIONS = [s["name"] for s in _json.loads(_line_path.read_text())["corridor"]["stations"]]


def _ix(name):
    return STATIONS.index(name) if name in STATIONS else None


RV_ROAD, MAJESTIC_IDX = _ix("RV Road"), _ix("Majestic")
INTERCHANGES = {RV_ROAD: "Yellow Line", MAJESTIC_IDX: "Purple Line"}

# --- Trains
N_TRAINS = 3                       # trains in each batch-simulator session (the live sim runs 10)
N_CABINS = 4                       # simplified for the demo (real Green Line trains have 6: set 6 here and retrain)
REAL_CABINS = 6                    # all Green Line trains run with six coaches [DATA: Wikipedia, "Green Line (Namma Metro)"]
# Each simulated coach stands for one real coach, so a 4-coach train carries the share of the real ridership that 4 of
# the 6 real coaches would. With N_CABINS = 6 this is 1 (the full ridership).
DEMAND_SCALE = N_CABINS / REAL_CABINS
WOMEN_COACH = 1                    # coach 1 (front, in the direction of travel) is reserved for women
N_TRIPS = 4                        # one-way trips per train per session (N, S, N, S)
HEADWAY = 6.0                      # scheduled gap between trains   [ASSUMPTION]
MIN_HEADWAY = 1.5                  # min gap between two departures from one platform [ASSUMPTION]
CAP = 300.0                        # crush capacity per coach [CHECK]
# share of boarders per coach, front -> rear. The women-only coach takes fewer; middle coaches sit
# by the stairs and escalators.  [ASSUMPTION]: replace with platform counts
W_CABIN_BY_N = {4: [0.16, 0.30, 0.31, 0.23],
                6: [0.11, 0.18, 0.21, 0.21, 0.17, 0.12]}
W_CABIN = W_CABIN_BY_N.get(N_CABINS) or [1.0 / N_CABINS] * N_CABINS

# --- Running and dwell times
# Replaced from data/green_line.json when it exists (python model/build_line.py), see "Real line" below.
LEG_MIN = [2.0] * (len(STATIONS) - 1)   # leg k = station k <-> k+1  (fallback, invented)
PAD = 0.04                         # recovery margin in the timetable: trains run this much faster than timetabled [ASSUMPTION]
D_SCHED = 0.75                     # scheduled dwell, ordinary stop        (fallback; real value below)
D_SCHED_INT = 1.0                  # scheduled dwell, interchange          (fallback; real value below)
D_SCHED_TERM = 1.5                 # scheduled dwell, terminal of the corridor (our trains turn round here) [ASSUMPTION]
TURN_SCHED = 3.0                   # scheduled turnaround at a terminal [ASSUMPTION]
TURN_MIN = 1.0                     # fastest possible turnaround [ASSUMPTION]
REGULATE_AFTER = 10.0              # a train this late at the end of the line gets a fresh timetable (control) [ASSUMPTION]
# Dwell is set by the BUSIEST coach's doors: everyone else is ready but the train waits for that coach.
#   dwell = DWELL_BASE + K_COACH x (people on + off at the busiest coach) x crowd friction
DWELL_BASE = 0.30                  # doors open + close with nobody moving (about 18 s) [ASSUMPTION]
K_COACH = 0.0055                   # minutes per person moving through ONE coach's doors [ASSUMPTION: survey with a stopwatch]
K_PAX = 0.0019                     # (old rule, kept for reference: minutes per movement over the whole train)
DWELL_MAX = 1.7                    # station staff cap door-open time [ASSUMPTION]
CROWD_FRICTION = 1.5               # dwell grows when that coach is above 70% full [ASSUMPTION]

# --- Demand: people per minute arriving at a platform, per direction
# Calibrated on REAL BMRCL ridership by model/calibrate_demand.py -> data/bmrcl_calibration.json [DATA].
# STATION_W[s] = [northbound, southbound] weight; at the two ends it includes riders already on board
# from the rest of the Green Line. ALIGHT[s] = [northbound, southbound] share of people on board who
# get off at s. The fallback numbers below are the old invented ones, used only if the JSON is missing.
RATE_BY_HOUR = {6: 3.5, 7: 7, 8: 10.5, 9: 10, 10: 5.5, 11: 5, 12: 5, 13: 5.5, 14: 5, 15: 5.5,
                16: 7.5, 17: 10.5, 18: 12, 19: 8.5, 20: 5.5, 21: 3.5, 22: 2.5}   # [ASSUMPTION] fallback
RATE_DEFAULT = 2
STATION_W = [[1.0, 1.0] for _ in STATIONS]
ALIGHT = [[0.2, 0.2] for _ in STATIONS]
DEMAND_SOURCE = "invented (data/bmrcl_calibration.json not found)"

_cal = _Path(__file__).resolve().parent.parent / "data" / "bmrcl_calibration.json"
if _cal.exists():
    _c = _json.loads(_cal.read_text())
    RATE_BY_HOUR = {int(h): v for h, v in _c["RATE_BY_HOUR"].items()}
    STATION_W = _c["STATION_W"]
    ALIGHT = _c["ALIGHT"]
    DEMAND_SOURCE = _c["source"]

# --- Connecting lines at the interchanges (not simulated train by train: a simple timetable) [ASSUMPTION]
# headway = minutes between trains; offset = first departure minute past the hour; walk = transfer time
CONNECTIONS = {
    RV_ROAD: {"line": "Yellow Line", "color": "#eab308", "headway": 12.0, "offset": 4.0, "walk": 4.0},
    MAJESTIC_IDX: {"line": "Purple Line", "color": "#7c3aed", "headway": 5.0, "offset": 2.0, "walk": 5.0},
}

# --- Platform layout: where lifts, escalators and the line-change escalator stand on each Green Line
# platform. Position = fraction of the platform length from the SOUTH end (Banashankari side, 0.0) to the
# NORTH end (Sampige Road side, 1.0). Coach 1 is at the front in the direction of travel, so on the
# northbound platform coach 1 stops at the north end; on the southbound platform at the south end.
# [ASSUMPTION]: survey each station and replace these numbers.
# Stations not listed get a typical layout (one lift in the middle, escalators at both ends) [ASSUMPTION].
_LAYOUT_BY_NAME = {
    "Banashankari": {"lifts": [0.50], "escalators": [0.20, 0.80]},
    "RV Road": {"lifts": [0.40], "escalators": [0.15, 0.60], "transfer": {"line": "Yellow Line", "pos": 0.90}},
    "Jayanagar": {"lifts": [0.55], "escalators": [0.25, 0.75]},
    "South End Circle": {"lifts": [0.45], "escalators": [0.20, 0.80]},
    "Lalbagh": {"lifts": [0.50], "escalators": [0.30, 0.70]},
    "National College": {"lifts": [0.35], "escalators": [0.25, 0.75]},
    "KR Market": {"lifts": [0.60], "escalators": [0.20, 0.80]},
    "Chickpete": {"lifts": [0.45], "escalators": [0.30, 0.70]},
    "Majestic": {"lifts": [0.30], "escalators": [0.50, 0.85], "transfer": {"line": "Purple Line", "pos": 0.10}},
    "Mantri Sq Sampige Rd": {"lifts": [0.50], "escalators": [0.20, 0.80]},
}
PLATFORM_LAYOUT = {i: _LAYOUT_BY_NAME.get(n, {"lifts": [0.50], "escalators": [0.25, 0.75]}) for i, n in enumerate(STATIONS)}

# --- Toggles
# rain_level: 0 none, 1 rain, 2 heavy rain / severe weather (use this instead of "hail": rare in Bangalore)
RAIN_RUN = [1.00, 1.10, 1.20]      # running-time multiplier (speed restrictions) [ASSUMPTION]
RAIN_RUN_NOISE = [0.03, 0.05, 0.08]
RAIN_DEMAND = [1.00, 1.10, 1.20]   # more people take the metro in rain        [ASSUMPTION]
RAIN_FAULT = [1.0, 1.5, 2.5]       # faults more likely in wet weather         [ASSUMPTION]

FEST_DEMAND = 1.35                 # festival / holiday demand multiplier      [ASSUMPTION]
FEST_EVENING = 1.30                # extra from 17:00 onward                   [ASSUMPTION]
FEST_MAJESTIC = 1.30               # extra at Majestic (bus + rail hub)        [ASSUMPTION]
FEST_DWELL = 0.25                  # festival crowds hold the doors: extra minutes per stop (x2 at interchanges) [ASSUMPTION]

FAULT_BASE = 0.006                 # chance of a door / signal / sensor fault per stop [ASSUMPTION]
FAULT_CROWD = 3.0                  # fault chance grows with crowding           [ASSUMPTION]
FAULT_INTERCHANGE = 2.0            # ...and doubles at junctions                [ASSUMPTION]
FAULT_MEAN = 3.0                   # mean fault duration, minutes
FAULT_MAX = 15.0

# --- What the app can actually see: sensors under-count in crowds
SENSOR_MISS_BASE = 0.03            # [HARDWARE] replace with your measured miss rate
SENSOR_MISS_CROWD = 0.25           # [HARDWARE] extra miss rate per unit of crowding above 50%

# ============================================================================ Real line (open data)
# data/green_line.json is built by model/build_line.py from the unofficial BMRCL GTFS (github.com/Vonter/bmrcl-gtfs,
# ODbL): BMRCL's published timetable + OpenStreetMap. NOTE: BMRCL publishes times only at the ends of the line; the
# GTFS author estimates intermediate stations from stop spacing, dwell and average speed -> tagged [DATA-est].
LINE_SOURCE = "invented (data/green_line.json not found)"
LEG_KM = [1.0] * (len(STATIONS) - 1)          # km between stations
ELEVATED_SHARE = [1.0] * (len(STATIONS) - 1)  # share of each leg that is elevated (rain slows only these parts)
STATION_LEVEL = ["elevated"] * len(STATIONS)  # elevated / underground
GTFS_CORRIDOR_TRIP_MIN = None      # Banashankari -> Sampige Rd in the timetable
GTFS_DWELL = [0.43] * len(STATIONS)
# trains per hour through the corridor (both of BMRCL's services: through trains + short loops), per day type
TRAINS_PER_HOUR = {"weekday": {h: 10 for h in range(5, 24)}}
CONN_TRAINS_PER_HOUR = {}          # interchange station -> {day type: {hour: trains/hour, both directions}}
# day type -> which BMRCL timetable runs (Saturday runs the weekday timetable; Monday has its own but is close to it)
DAY_SERVICE = {"weekday": "weekday", "saturday": "weekday", "sunday": "sunday"}
DAY_TYPES = ["weekday", "saturday", "sunday"]

_line = _Path(__file__).resolve().parent.parent / "data" / "green_line.json"
if _line.exists():
    _g = _json.loads(_line.read_text())
    _legs = _g["corridor"]["legs"]
    _st = _g["corridor"]["stations"]
    LINE_SOURCE = _g["source"]
    LEG_KM = [l["km"] for l in _legs]                                        # [DATA] OSM shape
    GTFS_DWELL = [s["gtfs_dwell_min"] for s in _st]                          # [DATA-est]
    # pure running time (doors closed -> next arrival), timetable includes PAD as recovery margin  [DATA-est]
    LEG_MIN = [round(l["gtfs_run_min"] / (1 + PAD), 3) for l in _legs]
    D_SCHED = float(sorted(GTFS_DWELL)[len(GTFS_DWELL) // 2])                # ordinary stop (median)  [DATA-est]
    # interchange: the GTFS gives every stop a flat estimated dwell (~34 s at RV Road / Majestic), but about half the
    # train changes there and the simulated (busiest-door) dwell is ~1.1 min. Timetable 1 min there. [ASSUMPTION]
    D_SCHED_INT = max(1.0, GTFS_DWELL[RV_ROAD], GTFS_DWELL[MAJESTIC_IDX])
    ELEVATED_SHARE = [l["elevated_share"] for l in _legs]                    # [DATA] OSM level tags; 0.5 = portal [CHECK]
    STATION_LEVEL = [s["level"] for s in _st]                                # KR Market, Chickpete, Sampige Rd [CHECK]
    GTFS_CORRIDOR_TRIP_MIN = _g["services"]["weekday"]["0"]["corridor_trip_min"]
    TRAINS_PER_HOUR = {dt: {int(h): (_g["services"][svc]["0"]["trains_per_hour"].get(str(h), 0)
                                     + _g["services"][svc]["1"]["trains_per_hour"].get(str(h), 0)) / 2
                            for h in range(24)} for dt, svc in DAY_SERVICE.items()}   # [DATA]
    _cs = {"Purple Line": MAJESTIC_IDX, "Yellow Line": RV_ROAD}
    CONN_TRAINS_PER_HOUR = {_cs[k]: {dt: {int(h): n for h, n in v["trains_per_hour_both_directions"][svc].items()}
                                     for dt, svc in DAY_SERVICE.items()}
                            for k, v in _g["connections_timetable"].items()}        # [DATA]


def headway_at(hour, day="weekday"):
    """Minutes between corridor trains at this hour on this day type, from the timetable [DATA]."""
    n = TRAINS_PER_HOUR.get(day, TRAINS_PER_HOUR["weekday"]).get(int(hour) % 24, 0)
    return 60.0 / n if n else 15.0


# Connecting-line timetable for the app's connection advice: daytime (10-16 h) weekday headway per direction [DATA]
for _s, _cn in CONNECTIONS.items():
    _tph = CONN_TRAINS_PER_HOUR.get(_s, {}).get("weekday", {})
    _mid = [n for h, n in _tph.items() if 10 <= h < 16]
    if _mid:
        _cn["headway"] = round(60.0 / (sorted(_mid)[len(_mid) // 2] / 2), 1)

# ============================================================================ Demand by day type [DATA]
# Weekday from origin-destination pairs; Saturday / Sunday = weekday flows x each station's real weekend ratio
# and weekend hourly profile (station-hourly, Sep 2025). See model/calibrate_demand.py.
DEMAND_BY_DAY = {"weekday": {"RATE_BY_HOUR": RATE_BY_HOUR, "STATION_W": STATION_W, "ALIGHT": ALIGHT}}
TRANSFER_SHARE = [[0.0, 0.0] for _ in STATIONS]     # share of boarders who come off the connecting line
if _cal.exists():
    TRANSFER_SHARE = _c["TRANSFER_SHARE"] if "TRANSFER_SHARE" in _c else TRANSFER_SHARE
    for _dt, _v in _c.get("day_types", {}).items():
        DEMAND_BY_DAY[_dt] = {"RATE_BY_HOUR": {int(h): x for h, x in _v["RATE_BY_HOUR"].items()},
                              "STATION_W": _v["STATION_W"], "ALIGHT": _v["ALIGHT"]}

# Interchange waves: people changing from the Purple / Yellow Line reach the Green Line platform in a burst after
# each connecting train arrives (+ walking time), not evenly. Connecting trains: CONN_TRAINS_PER_HOUR [DATA].
WAVE_SPREAD = 2.0                  # minutes over which one connecting train's transfer crowd reaches the platform [ASSUMPTION]

# ============================================================================ Local events (one click in /sim)
# Extra people at ONE station. All sizes are [ASSUMPTION]: replace with BMRCL's event-day station counts.
#   board_mult  x people entering there (leaving the event)    alight_add  extra share of riders getting off there
EVENTS = {
    "flower_show": {"name": "Lalbagh Flower Show", "station": _ix("Lalbagh"), "board_mult": 3.0, "alight_add": 0.25,
                    "hours": [9, 20], "icon": "🌸"},
    "kadlekai": {"name": "Kadlekai Parishe", "station": _ix("National College"), "board_mult": 2.5, "alight_add": 0.20,
                 "hours": [14, 22], "icon": "🥜"},
}

# ============================================================================ Fault types and how long they last
# Typical durations per type (minutes): lognormal around the median, capped. [ASSUMPTION]: replace with BMRCL fault logs (RTI).
FAULT_TYPES = {                    # median, max, share of random faults
    "door":     {"median": 2.5, "max": 10, "share": 0.35},
    "signal":   {"median": 6.0, "max": 25, "share": 0.25},
    "software": {"median": 4.0, "max": 15, "share": 0.15},
    "medical":  {"median": 6.0, "max": 20, "share": 0.10},
    "power":    {"median": 12.0, "max": 40, "share": 0.08},
    "track":    {"median": 15.0, "max": 45, "share": 0.07},
}
FAULT_SIGMA = 0.5                  # spread of the lognormal [ASSUMPTION]

P = {k: v for k, v in globals().items() if k.isupper() and not k.startswith("_")}
P["headway_at"] = headway_at
