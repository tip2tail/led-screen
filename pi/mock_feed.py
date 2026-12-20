#!/usr/bin/env python3
"""Mock of the Pi's JSON feed, for the emulator and the ESP32 while the real
data server isn't written yet. Standard library only; runs on Windows too.

    python pi/mock_feed.py              # rotates through samples/*.json every 15 s
    python pi/mock_feed.py --port 8000 --every 8

Then GET http://<this machine>:8000/screen returns the current screen.
"""
import argparse, json, pathlib, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=8000)
ap.add_argument("--every", type=float, default=15, help="seconds per screen")
args = ap.parse_args()

samples_dir = pathlib.Path(__file__).resolve().parent.parent / "samples"
files = sorted(samples_dir.glob("*.json"))
start = time.time()


def current():
    f = files[int((time.time() - start) // args.every) % len(files)]
    return f.read_bytes()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.split("?")[0] != "/screen":
            self.send_error(404)
            return
        body = current()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")  # lets the emulator page poll it
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


print(f"Serving {len(files)} sample screens on http://0.0.0.0:{args.port}/screen")
ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
