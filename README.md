# NammaPrayana

A web app for Namma Metro: **every line and station** (Green, Purple, Yellow: 83 stations) for passengers, plus a staff side and an ML model of the **whole Green Line** (Silk Institute ↔ Madavara, 32 stations).

**Passengers** (no account needed; phone OTP only to report problems)
* **Home: when should I leave?** Any two stations, "leave now", "leave at" or "arrive by". The app tells you when to leave, which trains to take, where to change lines, the fare (token/QR and smart card), and how busy the station usually is then. **Planned on the phone from the BMRCL timetable, so it works offline**, even underground. Saved trips, ♿ step-free option, optional women-only-coach tips.
* On the Green Line demo stretch, when live train data exists (the simulator now, BMRCL's feed later), Home uses the **ML delay and coach-crowding forecast** instead.
* **Trains**: next trains from your station, how often every line runs now, first/last train; plus the live Green Line board with **likely causes** of delays from the ML model when there is live data.
* **Calendar**: a live calendar with Karnataka festivals and holidays marked, and a crowd warning for each.
* **Help** (sign in to report): report accidents, broken equipment, card loss, lost items, safety and cleanliness issues by station; track their status and read staff replies. **SOS** button: 112, BMRCL helpline, WhatsApp.

**Metro staff** (phone OTP login + employee details + approval)
* **Delays & causes**: the same as passengers, plus forecast ranges, stops ahead and a live "is the model right?" check.
* **Coach crowding**: all 4 coaches for the next trains at any station, drawn where they stop on the platform next to the lifts and escalators, with recommendations: general boarding, women, people changing to the Yellow/Purple Line (coach nearest the line-change escalator), lift users. *Staff only*: if every passenger got the same "board coach 3" tip, coach 3 would fill up.
* **Complaints**: passengers' reports for your station or all stations; urgent ones first; update the status and reply.
* **Station**: mark lifts and escalators out of service (this warns step-free passengers and changes the coach advice); post announcements to passengers.
* **Summary**: today's reports, open issues by station, equipment out, model accuracy, busiest hours.

**The simulation is separate** (`/sim`): a 3D model of the **whole Green Line** (Silk Institute ↔ Madavara, 32 stations) on its **real alignment**, with **real running times** from BMRCL's timetable and **real passenger demand** from BMRCL's RTI ridership. It feeds the app only through the data feed a real line would send (timetable, arrivals, departures with coach-sensor counts, faults, conditions), so the app works unchanged on real BMRCL data later.

---

## Run it (Windows, VS Code)

You need **Python 3.11 or newer**.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
```

That is the only command. It opens the 3D simulation; everything (three.js included) is served locally, so the demo works **offline**.

### Four ways to start it

| Command | Use it for |
|---|---|
| `python run.py --dev` | **While you build.** Start it once and leave it running. Edit any file and save: the browser tab refreshes by itself. Python edits restart the server automatically, then the tab refreshes. |
| `python run.py` | Presentations: 3D simulation + app, demo login (OTP 123456). |
| `python run.py --live` | No simulator; the app waits for real data on `/api/feed/*`. |
| `python run.py --prod` | **The public app.** Real data only. Demo login, staff tools, the simulator and `/docs` are all off. |

### Production settings (set these on the server, never in the code)

| Setting | What it does |
|---|---|
| `NAMMA_FEED_KEY` | Secret key BMRCL's systems send in the `X-Feed-Key` header to post train data. Without it, the feed is off. Make it long and random. |
| `NAMMA_ACCESS_PASSWORD` | **Private preview lock.** While set, every page asks for this password (any user name). Remove it on launch day to open the app to everyone. Also tells Google not to list the site. |

PowerShell example: `$env:NAMMA_ACCESS_PASSWORD="choose-a-long-password"; python run.py --prod`

### Undo a change

The project has version history (git). Each stage is saved as a commit, so if something breaks: `git log --oneline` lists the saved versions, and `git checkout -- .` throws away unsaved edits. In VS Code, the Source Control tab (Ctrl+Shift+G) shows the same thing with buttons.

| Address | What it is |
|---|---|
| `http://localhost:8000/sim` | The 3D simulation (rain, festival, faults, boarding, events) |
| `http://localhost:8000/app` | The app: passengers and staff (choose at login). On your phone use the address `run.py` prints (same Wi-Fi) |
| `http://localhost:8000/app#staff` | Opens the login with *Metro staff* selected |
| `http://localhost:8000/docs` | API reference |

Without Firebase the app runs in **demo mode**: any 10-digit mobile number works, the OTP is **123456**, staff are approved automatically, and profiles/complaints are saved in `data/demo_store.json`.

### The 3D simulation screen

* **Toolbar:** ▶/⏸ and speed (**Live · IST**, the default: the clock is the real time in India and the day type is today's; outside metro hours, 00:00–05:00, it starts at the first train instead. Pick Slow–Faster to fast-forward, or ☰ More → Restart → *Now (live IST)* to go back to live. In live mode ⏸ holds the trains but **not** the clock, and a train waiting for you at a station keeps the clock running too: those minutes become real delay, the app shows *Held by control room* / *Held at platform for boarding* and the ML forecast grows) · 🌧 Rain (off / rain / heavy) · 🎉 Festival · ⚠ Fault (type + how long; *Typical* draws a realistic duration for that fault type) · ↺ Restart · ☰ More.
* **Scene:** follows one train (G1 at first; click another train or its label to switch). *Whole line* shows the corridor as a map, with the Purple and Yellow Lines and the rest of the Green Line faded. Grey station boards are the underground stations. Platform figures are the people waiting; **platform colour** is the ML forecast of how busy the station will be in the next hour.
* **Cards:** (1) the train you follow, (2) the ML forecast for the end of its trip and its top causes, (3) the line, or **"Sent to app ✓"** with what the app now shows, right after you change something.
* **Coach boarding:** when the followed train comes into a station, a panel slides up with one row per coach (coach 1 is women-only). Change who gets on/off, or use *Rush hour* / *Festival*; if you do nothing it uses the suggested numbers. The coach that will hold the doors longest is marked. When the doors close you see *sensors counted → model corrected → sent to app ✓*. Two modes in ☰ More: **Stop at every station** (the default: the simulation pauses at each stop until you press *Board & close doors*; it then shows the true load next to the percentage the app received, plus the app's forecast for the next stop, and stays paused until you press *▶ Resume*) and **Keep running** (your numbers go in when the doors close, nothing pauses).
* **☰ More:** boarding mode, pause-at-every-stop, day (weekday / Saturday / Sunday: real ridership + timetable), one-click local events (🌸 Lalbagh Flower Show at Lalbagh, 🥜 Kadlekai Parishe at National College), restart hour, crowd level, Purple/Yellow Line delays, add people to a platform, model accuracy, event log.
---

## Connect Firebase (project `nammaprayanamain`)

1. **Add a web app.** Firebase console → ⚙ Project settings → General → *Your apps* → **</>** (Web). Copy the `firebaseConfig` object into `web/app/firebase-config.js` (replace `null`).
2. **Turn on phone sign-in.** Build → Authentication → Sign-in method → **Phone** → Enable.
   * Since September 2024 Firebase only sends SMS codes if the project is linked to a **Cloud Billing account (Blaze plan)**. For a demo without billing, add **test phone numbers** with fixed codes on the same page (e.g. `+91 99999 00001` → `123456`); no SMS is sent for those.
   * Authentication → Settings → **Authorized domains**: `localhost` is there already. To sign in from your phone over Wi-Fi, add your laptop's address or host it (e.g. Firebase Hosting / a tunnel); phone sign-in won't work from an address that isn't listed.
3. **Create the database.** Build → Firestore Database → Create database (region `asia-south1`, Mumbai). Then **Rules** → paste `firestore.rules` from this folder → Publish.
4. **Approve staff.** When a staff member signs up, Firestore → `users` → their document → set `approved` to `true`. Until then they see "Waiting for approval".

What is stored: `users/{uid}` (role, name, phone, gender, age group or employee ID / designation / station of reporting / shift, saved trips, consent time), `complaints/{id}` (category, station, details, description, status, staff updates), `announcements/{id}`. Lift/escalator status and all train data live on the NammaPrayana server, not in Firebase.

---

## The 3-minute demo (for judges)

Laptop on the projector with `/sim`; phone with `/app` (passenger); second tab `/app#staff` (station *Majestic*).

1. **(0:00) The line is real.** Click *Whole line*: "This is the whole Green Line, Silk Institute to Madavara, 32 stations on its real alignment from OpenStreetMap, with the three underground stations (KR Market, Chickpete, Majestic), the Yellow Line at RV Road and the Purple Line at Majestic. Running times come from BMRCL's timetable; our simulated end-to-end trip takes 60.8 min against 60.0 in the timetable. Passenger demand comes from BMRCL's RTI ridership data." Click *Follow G1*.
2. **(0:40) A fault.** ⚠ Fault → *Train software fault* → *Typical* → Start. Card 3 turns into **Sent to app ✓**; on the phone, *Delays* shows *G1 Stopped · Train software fault* within about 3 s, and the ML forecast with its causes.
3. **(1:20) Weather and crowds.** 🌧 twice (heavy rain), then 🎉 Festival. Card 2 shows the new forecast and its causes (e.g. *Rain +2.1 · Festival crowds +1.3*). The phone's Home *leave time* moves.
4. **(1:50) Boarding.** When G1 comes into a station, add +100 to coach 2 (or press *Rush hour*). When the doors close: *sensors counted → model corrected → sent to app ✓*. On the staff tab, *Coaches* shows coach 2 fuller at the next station; the passenger trip planner's crowding changes too.
5. **(2:30) Real data.** ☰ More → *Lalbagh Flower Show*: the platform at Lalbagh fills and turns amber (demand forecast); the phone shows the event under conditions. Close by saying it honestly: "trains are simulated, demand is real, and the demand forecast is trained and tested on real BMRCL data."

---

## How it works

```
 3D page (/sim) ── /api/sim/* ──▶ Live simulation (backend/live_sim.py)          Real line (later)
                                   same rules as the training simulator         BMRCL signalling, coach sensors
                                   (model/rules.py)                              weather, gate counts
                                          │ the same 6 calls                              │
                                          ▼                                               ▼
 ┌──────────────────────────────── Data feed (backend/feed.py) ─────────────────────────────────┐
 │ timetable · arrival · doors closed (raw sensor counts) · departure · fault · conditions      │
 └──────┬─────────────────────────┬───────────────────────────┬──────────────────────┬──────────┘
        ▼                         ▼                           ▼                      ▼
  Delay model + "why"       Occupancy model            Accuracy check         Demand forecast
  (re-runs on any change)   sensor → true people       (every forecast        (real RTI ridership,
                                                         scored on arrival)     next hour per station)
        └────────────────────────┬────────────────────────────────────────────────────┘
                                 ▼
          planner.py + ops.py: boards · Leave Now · staff coach advice
                                 ▼
                    App (/app): passengers + staff portal
```

### What is real and what is assumed

Every number lives in `model/params.py`, tagged **[DATA]** (from a source), **[DATA-est]** (from a source, but estimated by that source), **[ASSUMPTION]** (invented, to replace), **[CHECK]** (plausible, verify) or **[HARDWARE]** (to measure on your sensors).

| | Source | Tag |
|---|---|---|
| Stations, order, coordinates, track shape | OpenStreetMap via the unofficial BMRCL GTFS (`model/build_line.py`) | DATA |
| Elevated / underground | OSM level tags + Wikipedia (3 underground Green Line stations) | DATA; tunnel portal positions CHECK |
| Running time and dwell per station | BMRCL timetable via GTFS (intermediate stations estimated by the GTFS author) | DATA-est |
| Trains per hour, by hour and day; first/last train | BMRCL timetable via GTFS | DATA |
| Purple / Yellow Line trains per hour at Majestic / RV Road | BMRCL timetable via GTFS | DATA |
| Passengers per platform per hour, weekday / Saturday / Sunday; who gets off where; share who come off the Purple / Yellow Line | BMRCL RTI ridership (`model/calibrate_demand.py`), Yellow-Line era (from 11 Aug 2025) | DATA |
| Holidays in the ridership data | found from the data (weekdays well below normal) | DATA |
| Six coaches per real train | Wikipedia | DATA |
| Coach capacity, dwell per passenger, rain effects, festival effects, event sizes, fault rates and durations, sensor misses | — | ASSUMPTION / CHECK / HARDWARE |

### Simulation rules (`model/rules.py`, shared by the live simulation and the training simulator)

* **Demand:** people arrive on each platform at the real RTI rate for that station, direction, hour and day type. At **Majestic and RV Road** most boarders change from the Purple / Yellow Line, so they arrive **in waves** after each connecting train (timetabled frequency from the GTFS) plus the walk. If a connecting line stops (☰ More → Purple +10), nobody comes across, then everyone arrives at once.
* **Dwell is decided by the busiest door:** the train leaves when its fullest coach has finished loading, so one packed coach holds everyone (the panel marks that coach).
* **Rain slows only elevated track**; tunnels (KR Market – Chickpete – Majestic) run normally.
* **Faults** have a type and a realistic duration (door ~2.5 min, signal ~6, power ~12, track ~15 median); the train behind cannot leave a platform until the one ahead has gone (knock-on), and gaps recover gradually.
* **Local events** add crowds at one station during their hours; **day type** switches both the ridership and the timetable (Sunday: a train every 10 min in the morning instead of 5).
* **4 coaches** by default (the app is built for 4). Each simulated coach stands for one real coach, so a 4-coach train carries 4/6 of a real train's passengers. Set `N_CABINS = 6` in `model/params.py` for the real formation and retrain.

### Results (whole Green Line, 32 stations)

**Calibration** (`python model/calibration_check.py` → `results/calibration.md`)

| | |
|---|---|
| Trip time Silk Institute → Madavara, BMRCL timetable | **60.0 min** |
| Simulated (weekday, no disruption) | **60.8 min** |
| Running time per leg (31 legs), simulated vs timetable | 3.7 s apart on average |
| Ordinary-station dwell, simulated vs timetable | 19–25 s vs 26 s; Majestic 66 s, RV Road 32 s (about half the train changes there) |
| People boarding per station per day, simulated vs RTI | within ±2% at all the busy stations; whole day −1.1% |
| Platform-by-hour boardings, simulated vs RTI | correlation 0.91 (median error 26% for a single platform-hour) |

**Delay model** (gradient boosting; 400 simulated sessions = 2.4 million forecast rows. Cross-validation uses a random 400k of them, the final model all of them.) Trains more than 10 min late at the end of the line get a fresh timetable, in the training simulator as in the live one.

| On days with rain, festival or faults | Baseline ("stays as late as now") | Model |
|---|---|---|
| Locked test set (80 sessions never trained on) | 2.85 min | **1.51 min** (47% better), 80% within 1 min |
| Rain + festival + faults combination never seen in training | 8.49 min | **4.27 min** (50% better) |
| Assumptions weaker / stronger (rain, dwell, demand, fault length ×0.5–×2), model not retrained | — | still 25–67% better than the baseline in every case |
| Cause shown in the app is the true cause (delayed trips) | — | **66%** |

Removing the weather + festival inputs makes the model clearly worse (1.18 → 1.48 min), so it really uses them. Errors are larger than on the old 10-station pilot because forecasts now reach up to an hour ahead.

**Occupancy model:** on crowded coaches the raw sensor is off by 36.5 people, the model by **4.2**.

**Demand forecast on REAL data** (`python model/train_demand.py`): next-hour entries per station, trained on 1 Aug – 14 Sep 2025, tested on 15–30 Sep 2025 (never seen).

| Next-hour entries error (WAPE) | All 83 stations | Green Line (32) |
|---|---|---|
| Same hour last week (seasonal baseline) | 11.3% | 11.4% |
| Station's usual for this hour and day | 11.0% | 11.1% |
| **Model** | **9.5%** | **9.7%** |

**End-to-end test** (`python tests/e2e_acceptance.py`, Playwright; 19 checks, all pass): a software fault from `/sim` reaches the app's Delays page in about 3 s with the cause and predicted delay; +100 into coach 2 makes coach 2 fuller on the staff Coaches page and in the trip planner; rain/festival update the ML card and the app; local event and day type reach the app; no console errors. Screenshots in `results/e2e/`.

### Honest limits (put these in the report)

* **Trains are simulated; demand is real.** The delay model learns the simulator: its accuracy shows the method works on a simulation calibrated on BMRCL's timetable and ridership, not yet on live BMRCL trains. The **demand forecast is trained and tested on real BMRCL data**.
* BMRCL publishes times only at the ends of the line; times at intermediate stations are the GTFS author's estimates (expect a minute or two off on the ground).
* Ridership covers 1–18 Aug and Sep 2025 (station-pair data only 1–18 Aug). Saturday/Sunday flows are the weekday origin–destination pattern scaled by each station's real weekend entries.
* The simulation covers the whole Green Line (32 stations) with about one train every 12 minutes each way (BMRCL runs about every 5 at peak), to keep the laptop demo light. Extra trains wait "in the depot" and join from the two ends.
* Lift and escalator positions are a typical layout at the 22 stations added in Stage 13 (and still invented at the first 10): survey them.
* "Why" is a model what-if, a hint, not a diagnosis. Rain/festival effect sizes, event sizes and fault rates/durations are assumptions.
* The occupancy model's training pairs come from the simulator's sensor-miss assumption (`SENSOR_MISS_*`): **replace them with your hardware experiment's numbers.**
* The 3D trains are procedural models in the Green Line's livery (silver with a green streak), drawn about 1.7× real length so they read on screen.

---

## Switching to real data

1. `python run.py --live`: the simulator is off and the app waits for data.
2. Real systems post to `POST /api/feed/timetable`, `/arrival`, `/departure` (with `coach_counts`), `/fault`, `/conditions` (incl. `line_delay`). Full schemas at `/docs`.
3. Retrain on real history: export trips in the columns of `data/sim_laps.csv`, then run `python model/train.py` and `python model/evaluate.py`. Replace `make_pairs()` in `model/train_occupancy.py` with real sensor/true-count pairs.
4. Before going public, add login and signing to `/api/feed/*`.

**Rebuild everything from the data** (each step reads the previous one's output):

```powershell
python model/build_line.py          # GTFS + OSM -> data/green_line.json (stations, shape, run times, timetable)
python model/calibrate_demand.py    # RTI ridership -> data/bmrcl_calibration.json (demand by day type)
python model/calibration_check.py   # simulator vs timetable + ridership -> results/calibration.md
python model/simulator.py           # training data (about 20 min, ~350 MB, not kept in git) -> data/sim_laps.csv
python model/train.py               # delay model -> models/delay_model.joblib
python model/evaluate.py            # locked test, unseen combination, sensitivity (about 15 min)
python model/train_occupancy.py     # occupancy model
python model/train_demand.py        # demand forecast on real ridership -> models/demand_model.joblib
python model/build_network.py       # every line: timetable, fares, Kannada names, typical crowding -> data/network.json
python -m pytest                    # 34 tests (incl. production lock-down, network data, service regulation)
python tests/e2e_acceptance.py      # browser test (pip install playwright; python -m playwright install chromium)
```

The saved models need **scikit-learn 1.8.0** exactly.

---

**Whole network** (`python model/build_network.py` → `data/network.json`, 116 KB, 31 KB on the wire): all 83 stations with Kannada names, 3,279 trips, fares for every station pair, interchange walks and typical crowding per station/hour/day type. The app plans trips itself from this file with a connection-scan search (about 50 ms on a laptop for a two-change trip). `node tests/planner_check.mjs` prints sample trips.

---

## Putting it online

See **[DEPLOY.md](DEPLOY.md)**: Google Cloud Run (Mumbai) + Firebase Hosting, private preview password until launch day, then one command to open it to everyone.

## Data sources and credits

* **Unofficial BMRCL GTFS**, Vivek Matthew, [github.com/Vonter/bmrcl-gtfs](https://github.com/Vonter/bmrcl-gtfs), **ODbL**. Built from BMRCL's published timetable ([bmrc.co.in/metro-timings](https://www.bmrc.co.in/metro-timings/)) and OpenStreetMap. Copied in `data/bmrcl-gtfs/` with its licence and citation.
* **BMRCL hourly ridership (RTI)**, [github.com/Vonter/bmrcl-ridership-hourly](https://github.com/Vonter/bmrcl-ridership-hourly), **ODbL**. In `data/bmrcl-ridership-hourly/` with its licence and citation.
* **OpenStreetMap contributors** (station positions, alignment, level tags), © OpenStreetMap contributors, ODbL.
* Wikipedia, *Green Line (Namma Metro)*: 26 elevated + 3 underground stations; six-coach trains, silver with a green streak.
* **three.js** r160 (MIT), bundled in `web/vendor/`.

---

## Project layout

```
run.py                     start everything
firestore.rules            Firestore security rules (paste into the console)
backend/
  main.py                  web server + API
  feed.py                  the data feed: the only thing the app and the models read (fault types live here)
  live_sim.py              the live simulation (writes to the feed; uses model/rules.py)
  demand.py                next-hour demand forecast (API + platform colour)
  planner.py               station boards, connections, Leave Now
  ops.py                   staff: lifts/escalators, coach recommendations, summary
  demo_store.py            demo-mode stand-in for Firebase
web/
  index.html               landing page
  sim/                     the 3D simulation (index.html, sim.js, sim.css)
  vendor/                  three.js + OrbitControls (offline)
  app/                     the app: index.html, app.js, store.js, firebase-config.js, festivals.js,
                           network.js (trip planner for the whole network, runs on the phone),
                           sw.js (offline support)
  control/index.html       the old 2D simulation (kept for reference; /control now opens /sim)
model/
  params.py                every assumption, tagged; loads data/green_line.json + data/bmrcl_calibration.json
  rules.py                 the simulation rules shared by the live and the training simulator
  build_line.py, calibrate_demand.py, calibration_check.py
  simulator.py, train.py, evaluate.py, predict.py, model_utils.py, train_occupancy.py, train_demand.py
data/  models/  results/  tests/
```

**Assumptions to check before you present:** lift/escalator positions (`PLATFORM_LAYOUT` in `model/params.py`) are invented; survey the stations. Tunnel portal positions between National College – KR Market and Majestic – Sampige Road are approximate. 2027 festival dates in `web/app/festivals.js` are tentative. The fault *type* comes from the train's report; the ML model says how many minutes it adds.
