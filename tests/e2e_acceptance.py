"""End-to-end acceptance test: the 3D simulation drives the passenger app and the staff portal.

    pip install playwright && python -m playwright install chromium
    python tests/e2e_acceptance.py            # starts its own server on port 8765, prints PASS/FAIL

Checks (from the project brief):
  1. Software fault on G1 from the 3D page -> within ~3 s the app's Delays page shows "Train software fault"
     and the predicted delay.
  2. +100 people into coach 2 at a stop -> the staff Coaches page shows coach 2 fuller, and the trip planner's
     crowding for that train changes.
  3. Rain / festival -> the ML forecast card and the app's delays update.
  + no console errors on any page.
Not part of pytest (needs a browser). Screenshots go to results/e2e/.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.getenv("E2E_PORT", "8765"))
BASE = f"http://localhost:{PORT}"
SHOTS = ROOT / "results" / "e2e"
GL = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]
RESULTS = []


def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=10))


def post(path, body):
    r = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=10))


def check(name, ok, detail=""):
    RESULTS.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""), flush=True)


def console_watch(page, name, errors):
    def on_console(m):
        if m.type == "error":
            errors.append(f"[{name}] {m.text}")
    page.on("console", on_console)
    page.on("pageerror", lambda e: errors.append(f"[{name}] pageerror: {e}"))


async def login(page, staff, phone):
    await page.goto(BASE + "/app" + ("#staff" if staff else ""))
    # passengers don't need an account: the app opens straight on Home (Stage 2)
    await page.wait_for_selector("#lgPhone" if staff else "nav.tabs, #welcome", timeout=15000)
    if not staff:
        for _ in range(4):
            b = await page.query_selector('#welcome [data-act="welcomeEnd"]')
            if not b:
                break
            await b.click()
            await page.wait_for_timeout(200)
        await page.evaluate("location.hash = 'profile'")
        await page.wait_for_selector("[data-act=signIn]")
        await page.click("[data-act=signIn]")
        await page.wait_for_selector("#lgPhone")
    if staff:
        await page.click('[data-act="role"][data-r="employee"]')
    await page.fill("#lgPhone", phone)
    await page.click("#sendBtn")
    await page.fill("#lgCode", "123456")
    await page.click('[data-act="verifyOtp"]')
    await page.wait_for_selector("nav.tabs, #dName", timeout=10000)
    if await page.query_selector("#dName"):
        await page.fill("#dName", "Test Staff" if staff else "Test Passenger")
        if staff:
            await page.fill("#dEmp", "BMRCL-0001")
            await page.select_option("#dDesig", index=1)
            await page.select_option("#dSt", "KGWA")   # Majestic
        await page.check("#dOk")
        await page.click('[data-act="saveDetails"]')
        await page.wait_for_selector("nav.tabs", timeout=10000)
    # close the first-run welcome if it is showing
    for _ in range(4):
        b = await page.query_selector('#welcome [data-act="welcomeEnd"]')
        if not b:
            break
        await b.click()
        await page.wait_for_timeout(200)


async def text_of(page, sel):
    el = await page.query_selector(sel)
    return (await el.inner_text()) if el else ""


async def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONUNBUFFERED": "1"}
    srv = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "--no-browser", "--port", str(PORT)],
                           cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(60):
            try:
                get("/api/meta")
                break
            except Exception:
                time.sleep(0.5)
        post("/api/sim/reset", {"start_hour": 8})
        post("/api/sim/speed", {"speed": "normal", "paused": False})
        errors = []
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=GL)
            sim_ctx = await browser.new_context(viewport={"width": 1440, "height": 900})
            await sim_ctx.add_init_script("localStorage.setItem('np.boardMode2','run');localStorage.setItem('np.boardOn','1')")
            sim = await sim_ctx.new_page()
            console_watch(sim, "sim", errors)
            plan_log = []

            async def on_resp(r):
                if "/api/sim/plan" in r.url or "/api/sim/board" in r.url:
                    plan_log.append(f"{r.status} {r.request.post_data} -> {(await r.text())[:120]}")
            sim.on("response", lambda r: asyncio.ensure_future(on_resp(r)))
            app = await (await browser.new_context(viewport={"width": 1280, "height": 900})).new_page()
            console_watch(app, "app", errors)
            staff = await (await browser.new_context(viewport={"width": 1280, "height": 1000})).new_page()
            console_watch(staff, "staff", errors)

            await sim.goto(BASE + "/sim")
            await sim.wait_for_function("document.getElementById('clock').textContent.includes(':')", timeout=20000)
            await login(app, False, "9876500001")
            await login(staff, True, "9876500002")
            await app.evaluate("location.hash = 'delays'")
            await app.wait_for_selector("#dTrains .tcard", timeout=15000)
            check("3D page loads on the live sim", await sim.is_visible("canvas"), await text_of(sim, "#c1"))

            # ---------------------------------------------------------------- 1. software fault on G1
            await sim.click("#faultBtn")
            await sim.click('#faultKinds button[data-k="software"]')
            await sim.click('#faultDur button[data-min="5"]')
            t0 = time.monotonic()
            await sim.click("#faultGo")
            await app.wait_for_function(
                "[...document.querySelectorAll('#dTrains .tcard')].some(c => c.innerText.includes('G1') && c.innerText.includes('Train software fault'))",
                timeout=15000)
            dt = time.monotonic() - t0
            check("Fault -> app Delays shows 'Train software fault'", dt <= 4.0, f"{dt:.1f} s after the click")
            await app.click('#dTrains .tcard[data-v="G1"]')
            await app.wait_for_selector(".sheet .kv", timeout=5000)
            await app.wait_for_timeout(500)
            sheet = await text_of(app, ".sheet")
            pred = [ln for ln in sheet.splitlines() if "Expected at" in ln or "min" in ln]
            check("App shows the predicted delay for G1", "Expected at" in sheet and "+" in sheet, " | ".join(pred[:3]))
            await app.screenshot(path=str(SHOTS / "1_app_delays_fault.png"))
            await sim.wait_for_timeout(600)
            c2 = await text_of(sim, "#c2")
            check("3D ML card names the fault", "software" in c2.lower(), c2.replace("\n", " | "))
            await sim.screenshot(path=str(SHOTS / "1_sim_fault.png"))
            await app.click('.sheet [data-act="closeSheet"]')
            # clear the fault
            await sim.click("#faultBtn")
            await sim.click("#faultClear")
            await sim.wait_for_function("!document.querySelector('#c1').classList.contains('fault')", timeout=10000)

            # ---------------------------------------------------------------- 2. +100 into coach 2
            post("/api/sim/speed", {"speed": "fast"})
            await sim.wait_for_function(
                "(() => { const b = document.getElementById('board'); return !b.hidden && !b.classList.contains('hide') && document.getElementById('bTitle').textContent.startsWith('G1 arriving'); })()",
                timeout=60000)
            post("/api/sim/speed", {"speed": "slow"})
            post("/api/sim/speed", {"paused": True})          # freeze G1 at the stop while the staff page is set up
            title = await text_of(sim, "#bTitle")
            stop = title.split("arriving at ", 1)[1].strip()
            names = [s["name"] for s in get("/api/meta")["stations"]]
            s_idx = names.index(stop)
            g1 = next(t for t in get("/api/sim/state")["trains"] if t["id"] == "G1")
            nxt = s_idx + 1 if g1["direction"] == 0 else s_idx - 1

            def staff_coach2():
                d = get(f"/api/staff/coaches/{nxt}")["directions"][g1["direction"]]
                tr = next((t for t in d["trains"] if t["train"] == "G1"), None)
                return tr and tr["coaches"][1]["people"]

            sign = 1 if g1["direction"] == 0 else -1
            p_origin = s_idx + 3 * sign          # far enough ahead that a passenger can still catch G1 there
            p_dest = p_origin + sign

            def plan_coach2():
                if not (0 <= p_dest < len(names)):
                    return None
                now = get("/api/meta")["now_min"]
                by = int(now + 60)
                r = post("/api/app/plan", {"origin": p_origin, "dest": p_dest, "arrive_by": f"{by // 60 % 24:02d}:{by % 60:02d}", "walk_min": 0})
                opts = [r.get("recommended")] + (r.get("alternatives") or [])
                for o in opts:
                    if o and o.get("train") == "G1":
                        return o["crowd"]["coaches"][1]["people"]
                return None

            # staff Coaches page on the station after the stop
            await staff.evaluate("location.hash = 'coaches'")
            await staff.wait_for_selector("select[data-chg='staffSt']", timeout=10000)
            await staff.select_option("select[data-chg='staffSt']", str(nxt))
            await staff.click(f'[data-act="coachDir"][data-v="{g1["direction"]}"]')
            await staff.wait_for_timeout(800)
            before_staff, before_plan = staff_coach2(), plan_coach2()
            await staff.screenshot(path=str(SHOTS / "2_staff_before.png"))
            post("/api/sim/speed", {"paused": True})          # hold still while typing (keeps the test deterministic)
            await sim.bring_to_front()                       # clicking the staff page sent the 3D tab to the back (no repaints)
            inp = sim.locator('#bRows .brow[data-c="1"] input[data-f="board"]')
            await inp.wait_for(state="visible", timeout=15000)
            cur = int(await inp.input_value() or 0)
            await inp.fill(str(cur + 100))
            await sim.wait_for_timeout(800)
            post("/api/sim/speed", {"paused": False})
            await sim.screenshot(path=str(SHOTS / "2_sim_boarding_panel.png"))
            post("/api/sim/speed", {"speed": "normal"})
            await sim.wait_for_function("(() => { const s = document.getElementById('strip'); return !s.hidden && document.getElementById('s3').classList.contains('on'); })()", timeout=60000)
            post("/api/sim/speed", {"speed": "slow"})
            await sim.screenshot(path=str(SHOTS / "2_sim_strip.png"))
            lm = next(t for t in get("/api/sim/state")["trains"] if t["id"] == "G1")["last_move"]
            print("   boarding requests:", plan_log[-3:])
            check("Your numbers were applied when the doors closed", lm["custom"] and lm["board"][1] >= cur + 100 - 1 and lm["station"] == stop,
                  f"coach 2 boarded {lm['board'][1]} at {lm['station']} (suggested {cur})")
            after_plan = plan_coach2()
            await staff.wait_for_timeout(3200)          # the staff page refreshes every 3 s
            after_staff = staff_coach2()
            await staff.screenshot(path=str(SHOTS / "2_staff_after.png"))
            body = await text_of(staff, "#coachBody")
            check("Staff Coaches page: coach 2 fuller", after_staff is not None and before_staff is not None and after_staff >= before_staff + 50,
                  f"{names[nxt]}: coach 2 {before_staff} -> {after_staff} people")
            check("Staff page shows the sensor count from this stop", f"Last counted at {stop}" in body or stop in body)
            check("Trip planner crowding changes", after_plan is not None and before_plan is not None and after_plan > before_plan,
                  f"G1 coach 2 at {names[p_origin] if 0 <= p_origin < len(names) else '?'}: {before_plan} -> {after_plan} people")

            # ---------------------------------------------------------------- 3. rain / festival
            post("/api/sim/speed", {"speed": "normal"})
            await sim.wait_for_timeout(1500)
            before = next(t for t in get("/api/app/status")["trains"] if t["train"] == "G1")
            c2_before = await text_of(sim, "#c2Pred")
            await sim.click("#rain")
            await sim.click("#rain")          # heavy
            await sim.click("#fest")
            await sim.wait_for_function("document.getElementById('c3').classList.contains('sent')", timeout=5000)
            await app.wait_for_function("document.querySelector('#dStatus').innerText.toLowerCase().includes('rain')", timeout=6000)
            check("App Delays shows the rain", True, (await text_of(app, "#dStatus")).replace("\n", " "))
            await sim.wait_for_timeout(1500)
            after = next(t for t in get("/api/app/status")["trains"] if t["train"] == "G1")
            check("App forecast reacts to rain + festival", (after["predicted_end"] or 0) > (before["predicted_end"] or 0),
                  f"G1 predicted at trip end {before['predicted_end']} -> {after['predicted_end']} min")
            c2 = await text_of(sim, "#c2")
            check("3D ML card updates", c2 != c2_before and any(k in c2 for k in ("Rain", "crowds", "Festival", "Crowding")), c2.replace("\n", " | "))
            c3 = await text_of(sim, "#c3")
            check("3D line card says 'sent to app'", "SENT TO APP" in c3.upper(), c3.replace("\n", " | "))
            await sim.screenshot(path=str(SHOTS / "3_sim_rain_festival.png"))
            await app.screenshot(path=str(SHOTS / "3_app_rain_festival.png"))

            # drawer: one-click local event + day type reach the app
            await sim.click("#moreBtn")
            await sim.wait_for_timeout(500)
            check("More drawer opens", await sim.evaluate("document.getElementById('drawer').classList.contains('open')"))
            await sim.click('#events [data-ev="flower_show"]')
            await app.wait_for_function("document.querySelector('#dStatus').innerText.includes('Lalbagh Flower Show')", timeout=6000)
            check("Local event (Lalbagh Flower Show) shows in the app", True, (await text_of(app, "#dStatus")).replace("\n", " "))
            await sim.click('#daySeg [data-day="sunday"]')
            await sim.wait_for_function("document.getElementById('clockSub').textContent.includes('sunday')", timeout=5000)
            check("Day type switch (Sunday timetable + ridership)", True, await text_of(sim, "#clockSub"))
            await sim.screenshot(path=str(SHOTS / "4_sim_drawer.png"))
            await sim.click("#drawerClose")
            dm = get("/api/app/demand")
            check("Demand forecast API (real ridership) beats 'same hour last week'",
                  dm["model"]["test_error_pct"] < dm["model"]["baseline_same_hour_last_week_pct"],
                  f"{dm['model']['test_error_pct']}% vs {dm['model']['baseline_same_hour_last_week_pct']}% error; next hour Majestic "
                  f"{next(x for x in dm['stations'] if x['name'] == 'Majestic')['entries_next_hour']} entries")
            await sim.click("#camWhole")
            await sim.wait_for_timeout(2200)
            await sim.screenshot(path=str(SHOTS / "5_sim_whole_line.png"))
            labels = await sim.evaluate("[...document.querySelectorAll('.st-label:not(.ghost)')].filter(e => e.style.opacity === '1').length")
            n_st = len(get("/api/meta")["stations"])
            check("Whole-line view shows the station names", labels >= min(8, n_st), f"{labels} of {n_st} visible")
            # follow another train by clicking its status pill
            post("/api/sim/speed", {"paused": True})          # a moving train's tag never holds still for a click
            await sim.wait_for_timeout(600)
            await sim.click(".tr-pill:has-text('G2')")
            await sim.wait_for_timeout(1500)
            post("/api/sim/speed", {"paused": False})
            check("Click a train to follow it", "G2" in await text_of(sim, "#c1"))
            await sim.screenshot(path=str(SHOTS / "6_sim_follow_g2.png"))
            await browser.close()
        check("No console errors", not errors, "; ".join(errors[:5]))
    finally:
        srv.terminate()
        try:
            srv.wait(5)
        except Exception:
            srv.kill()
    fails = [r for r in RESULTS if not r[1]]
    (ROOT / "results" / "e2e_acceptance.json").write_text(json.dumps(
        [{"check": n, "pass": ok, "detail": d} for n, ok, d in RESULTS], indent=1))
    print(f"\n{len(RESULTS) - len(fails)}/{len(RESULTS)} checks passed", flush=True)
    return 1 if fails else 0


if __name__ == "__main__":
    code = asyncio.run(main())
    sys.stdout.flush()
    os._exit(code)          # don't wait for stray browser / server handles at shutdown
