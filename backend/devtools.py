"""Dev mode only (python run.py --dev): the browser refreshes itself when you save a file.

* You edit a file in web/ (HTML, CSS, JS)  -> every open tab reloads straight away.
* You edit a Python file in backend/ or model/ -> the server restarts by itself (uvicorn --reload),
  and the tabs reload as soon as it is back.

How: each page gets a tiny script that listens on /__dev/events. The server sends "reload" when
something in web/ changes. After a server restart the script notices the new start id and reloads.
Nothing here runs in normal or production mode.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, StreamingResponse

WEB = Path(__file__).resolve().parent.parent / "web"
BOOT_ID = str(time.time_ns())
router = APIRouter(include_in_schema=False)

SCRIPT = """
(() => {
  let boot = null, wait = 500;
  const connect = () => {
    const es = new EventSource("/__dev/events");
    es.onmessage = e => {
      wait = 500;
      if (e.data.startsWith("hello ")) {
        const id = e.data.slice(6);
        if (boot && boot !== id) location.reload();   // server restarted after a Python edit
        boot = id;
      } else if (e.data === "reload") {
        location.reload();
      }
    };
    es.onerror = () => { es.close(); setTimeout(connect, wait); wait = Math.min(wait * 2, 4000); };
  };
  connect();
  console.info("[NammaPrayana dev] auto-refresh is on");
})();
"""


def inject(html: str) -> str:
    tag = '<script src="/__dev/reload.js"></script>'
    return html.replace("</body>", tag + "</body>") if "</body>" in html else html + tag


@router.get("/__dev/reload.js")
def reload_js():
    return PlainTextResponse(SCRIPT, media_type="application/javascript")


@router.get("/__dev/events")
async def events():
    async def stream():
        yield f"data: hello {BOOT_ID}\n\n"
        try:
            from watchfiles import awatch
        except ImportError:                      # no watcher: still reload after server restarts
            while True:
                await asyncio.sleep(15)
                yield ": ping\n\n"
        async for _changes in awatch(WEB, step=150):
            yield "data: reload\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
