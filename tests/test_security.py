"""Production lock-down: what strangers on the internet can and can't do.

Each check starts the server code in a fresh Python process, because the mode (dev / demo /
production) is read once at start-up.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

PROBE = r"""
import json, sys
sys.path.insert(0, "backend")
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)
out = {}
def code(method, url, **kw):
    return getattr(c, method)(url, **kw).status_code
out["meta"] = c.get("/api/meta").json()
out["app"] = code("get", "/app")
out["root_redirect"] = c.get("/", follow_redirects=False).headers.get("location")
out["docs"] = code("get", "/docs")
out["openapi"] = code("get", "/openapi.json")
out["demo_login"] = code("post", "/api/demo/verify", json={"phone": "+919999999999", "code": "123456"})
out["staff_summary"] = code("get", "/api/staff/summary")
out["staff_equipment"] = code("post", "/api/staff/equipment", json={"id": "x", "working": False})
fault = {"train": "G1", "active": True, "kind": "door"}
out["feed_nokey"] = code("post", "/api/feed/fault", json=fault)
out["feed_wrongkey"] = code("post", "/api/feed/fault", json=fault, headers={"X-Feed-Key": "nope"})
out["feed_rightkey"] = code("post", "/api/feed/fault", json=fault, headers={"X-Feed-Key": "s3cret-key"})
out["sim_page"] = c.get("/sim", follow_redirects=False).status_code
out["sim_api"] = code("post", "/api/sim/conditions", json={"rain_level": 2})
out["status"] = code("get", "/api/app/status")
out["headers"] = dict(c.get("/app").headers)
out["devjs"] = code("get", "/__dev/reload.js")
out["app_html_has_dev"] = "/__dev/reload.js" in c.get("/app").text
print("RESULT" + json.dumps(out))
"""


def run(env_extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NAMMA_")}
    env.update(env_extra)
    r = subprocess.run([sys.executable, "-c", PROBE], cwd=ROOT, env=env, capture_output=True, text=True,
                       timeout=180)
    line = [x for x in r.stdout.splitlines() if x.startswith("RESULT")]
    assert line, r.stdout + r.stderr
    return json.loads(line[-1][6:])


def test_production_is_locked_down():
    o = run({"NAMMA_PROD": "1", "NAMMA_FEED_KEY": "s3cret-key", "NAMMA_DEV": "1"})
    assert o["meta"]["prod"] is True and o["meta"]["mode"] == "live"
    assert o["meta"]["staff"] is False and o["meta"]["demo_login"] is False
    assert o["app"] == 200 and o["root_redirect"] == "/app"
    assert o["docs"] == 404 and o["openapi"] == 404                 # API reference hidden
    assert o["demo_login"] == 404                                   # no OTP-123456 login
    assert o["staff_summary"] == 404 and o["staff_equipment"] == 404
    assert o["feed_nokey"] == 401 and o["feed_wrongkey"] == 401     # strangers can't post fake faults
    assert o["feed_rightkey"] == 200                                # BMRCL's systems can
    assert o["sim_page"] in (302, 307) and o["sim_api"] == 409      # simulator off
    assert o["status"] == 200
    assert o["headers"].get("x-content-type-options") == "nosniff"
    assert o["devjs"] == 404 and not o["app_html_has_dev"]          # dev mode can't switch on in prod


def test_production_without_feed_key_switches_feed_off():
    o = run({"NAMMA_PROD": "1"})
    assert o["feed_rightkey"] == 503 and o["feed_nokey"] == 503


def test_demo_mode_still_works_for_presentations():
    o = run({})
    assert o["meta"]["prod"] is False and o["meta"]["mode"] == "sim"
    assert o["meta"]["staff"] is True and o["meta"]["demo_login"] is True
    assert o["demo_login"] == 200 and o["staff_summary"] == 200 and o["docs"] == 200
    assert o["feed_nokey"] == 409                                   # simulator owns the feed in demo mode
    assert not o["app_html_has_dev"]


def test_dev_mode_adds_auto_refresh_and_no_cache():
    o = run({"NAMMA_DEV": "1"})
    assert o["devjs"] == 200 and o["app_html_has_dev"]
    assert o["headers"].get("cache-control") == "no-store"


LOCK_PROBE = r"""
import json, sys, base64
sys.path.insert(0, "backend")
from fastapi.testclient import TestClient
import main
c = TestClient(main.app)
auth = lambda pw: {"Authorization": "Basic " + base64.b64encode(("preview:" + pw).encode()).decode()}
r = c.get("/app")
out = {"no_pw": r.status_code, "asks": r.headers.get("www-authenticate", ""),
       "api_no_pw": c.get("/api/meta").status_code,
       "static_no_pw": c.get("/static/app/app.js").status_code,
       "wrong_pw": c.get("/app", headers=auth("guess")).status_code,
       "right_pw": c.get("/app", headers=auth("open-sesame")).status_code,
       "api_right_pw": c.get("/api/meta", headers=auth("open-sesame")).status_code,
       "noindex": c.get("/app", headers=auth("open-sesame")).headers.get("x-robots-tag", ""),
       "feed_with_key_no_pw": c.post("/api/feed/conditions", json={"festival": True},
                                     headers={"X-Feed-Key": "k"}).status_code}
print("RESULT" + json.dumps(out))
"""


def test_private_preview_lock_hides_everything_without_the_password():
    env = {k: v for k, v in os.environ.items() if not k.startswith("NAMMA_")}
    env.update({"NAMMA_PROD": "1", "NAMMA_FEED_KEY": "k", "NAMMA_ACCESS_PASSWORD": "open-sesame"})
    r = subprocess.run([sys.executable, "-c", LOCK_PROBE], cwd=ROOT, env=env, capture_output=True, text=True,
                       timeout=180)
    o = json.loads([x for x in r.stdout.splitlines() if x.startswith("RESULT")][-1][6:])
    assert o["no_pw"] == 401 and "Basic" in o["asks"]
    assert o["api_no_pw"] == 401 and o["static_no_pw"] == 401 and o["wrong_pw"] == 401
    assert o["right_pw"] == 200 and o["api_right_pw"] == 200
    assert "noindex" in o["noindex"]
    assert o["feed_with_key_no_pw"] == 200          # BMRCL's feed still works with its own key
