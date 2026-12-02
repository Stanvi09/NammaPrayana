"""DEMO-ONLY stand-in for Firebase, used when web/app/firebase-config.js has no config yet.

Same data shapes as the Firestore collections (users, complaints, announcements), saved in
data/demo_store.json. OTP is always 123456 and nothing is secured. Fill in the Firebase config
before anyone real uses the app.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid

from config import ROOT

FILE = ROOT / "data" / "demo_store.json"
DEMO_OTP = "123456"
_L = threading.Lock()


def _load():
    try:
        return json.loads(FILE.read_text())
    except Exception:
        return {"users": {}, "complaints": {}, "announcements": {}}


DB = _load()


def _save():
    FILE.write_text(json.dumps(DB, indent=1, ensure_ascii=False))


def now_ms():
    return int(time.time() * 1000)


def verify(phone, code):
    if code != DEMO_OTP:
        raise ValueError("Wrong code. In demo mode the code is 123456.")
    uid = "demo-" + hashlib.sha1(phone.encode()).hexdigest()[:16]
    return {"uid": uid, "phone": phone}


def get_user(uid):
    return DB["users"].get(uid)


def put_user(uid, data):
    with _L:
        cur = DB["users"].get(uid, {})
        data = {**cur, **data, "uid": uid}
        data.setdefault("createdAt", now_ms())
        # demo mode: staff accounts are approved straight away (in Firebase an admin approves them)
        if data.get("role") == "employee":
            data["approved"] = True
        DB["users"][uid] = data
        _save()
        return data


def add(col, data):
    with _L:
        i = uuid.uuid4().hex[:20]
        data = {**data, "id": i, "createdAt": now_ms()}
        DB[col][i] = data
        _save()
        return data


def update(col, i, patch):
    with _L:
        if i not in DB[col]:
            raise KeyError(i)
        cur = DB[col][i]
        if "updates" in patch and isinstance(patch["updates"], dict):     # append one update
            cur.setdefault("updates", []).append(patch.pop("updates"))
        cur.update(patch)
        _save()
        return cur


def query(col, stations=None, **where):
    """stations: station values to match (network ids like "KGWA", or old Green Line numbers)."""
    want = None if not stations else {str(s) for s in stations}
    rows = [r for r in DB[col].values() if all(r.get(k) == v for k, v in where.items() if v is not None)
            and (want is None or str(r.get("station")) in want)]
    return sorted(rows, key=lambda r: -r.get("createdAt", 0))
