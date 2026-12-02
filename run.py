"""Start NammaPrayana.

    python run.py --dev         WHILE YOU BUILD: start once, then just edit and save.
                                The browser refreshes itself; Python edits restart the server.
    python run.py               demo for presentations (3D simulation + app, demo login)
    python run.py --live        no simulator; wait for real data on /api/feed/*
    python run.py --prod        the public app: real data only, demo login off, feed needs
                                NAMMA_FEED_KEY, /docs hidden, staff tools off
    python run.py --port 8080
    python run.py --no-browser

It also prints the address to use on your phone (same Wi-Fi).
"""
import argparse
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="real-data mode (simulator off)")
    ap.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))   # hosts like Cloud Run set PORT
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--dev", action="store_true", help="auto-refresh while you edit")
    ap.add_argument("--prod", action="store_true", help="public, locked-down mode")
    a = ap.parse_args()
    if a.dev and a.prod:
        sys.exit("Choose one: --dev (while building) or --prod (the public app).")
    if a.prod:
        a.live = True
        os.environ["NAMMA_PROD"] = "1"
        if not os.getenv("NAMMA_FEED_KEY"):
            print("  Note: NAMMA_FEED_KEY is not set, so /api/feed/* is switched off.")
    os.environ["NAMMA_MODE"] = "live" if a.live else "sim"
    if a.dev:
        os.environ["NAMMA_DEV"] = "1"
    sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

    try:
        import uvicorn
    except ImportError:
        sys.exit("Missing packages. Run:  pip install -r requirements.txt")

    ip = lan_ip()
    page = "app" if a.live else "sim"
    label = "PRODUCTION" if a.prod else "DEV (auto-refresh on)" if a.dev else "live data" if a.live else "demo"
    print(f"\n  NammaPrayana is starting… [{label}]")
    print(f"  On this computer : http://localhost:{a.port}/{page}")
    if ip:
        print(f"  On your phone    : http://{ip}:{a.port}/app   (same Wi-Fi)")
    print("  Stop with Ctrl+C\n")
    if not a.no_browser:
        threading.Timer(2.0, lambda: webbrowser.open(f"http://localhost:{a.port}/{page}")).start()
    here = Path(__file__).resolve().parent
    if a.dev:
        print("  Edit any file and save: the page refreshes by itself.\n")
        uvicorn.run("main:app", host="0.0.0.0", port=a.port, log_level="warning",
                    app_dir=str(here / "backend"), reload=True,
                    reload_dirs=[str(here / "backend"), str(here / "model")],
                    reload_includes=["*.py"], timeout_graceful_shutdown=1)
    else:
        uvicorn.run("main:app", host="0.0.0.0", port=a.port, log_level="warning",
                    app_dir=str(here / "backend"))


if __name__ == "__main__":
    main()
