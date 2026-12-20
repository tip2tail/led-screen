"""Event log for the admin's Logs tab.

Three kinds:
  server    the server's own messages (module errors and recoveries, sign-in
            check problems, start-up), with a level: info, warn or error
  board     what the board did: online/offline, restarts, firmware changes,
            OTA, the presence sensor
  activity  who did what in the admin: sign-ins, setting changes, messages,
            firmware uploads (kept longer)

Only events are written, never the board's 3-second polls, so the SD card sees a
handful of small appends an hour. Files are one JSON line per event, one file a
day per kind, in <data>/logs/, and old days are deleted.
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import threading
import time
from pathlib import Path

KEEP_DAYS = {"server": 3, "board": 3, "activity": 30}
LEVELS = ("info", "warn", "error")
MEMORY = 2000  # newest events kept in memory per kind


class EventLog:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir) / "logs"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.mem = {k: collections.deque(maxlen=MEMORY) for k in KEEP_DAYS}
        self.pruned_day = ""
        self._load()

    def _file(self, kind: str, day: str) -> Path:
        return self.dir / f"{kind}-{day}.jsonl"

    def _load(self) -> None:
        self.prune()
        for kind in KEEP_DAYS:
            for p in sorted(self.dir.glob(f"{kind}-*.jsonl")):
                try:
                    for line in p.read_text(encoding="utf-8").splitlines():
                        if line.strip():
                            self.mem[kind].append(json.loads(line))
                except (OSError, ValueError):
                    continue

    def prune(self) -> None:
        today = dt.date.today()
        for kind, days in KEEP_DAYS.items():
            oldest = (today - dt.timedelta(days=days - 1)).isoformat()
            for p in self.dir.glob(f"{kind}-*.jsonl"):
                if p.stem[len(kind) + 1:] < oldest:
                    p.unlink(missing_ok=True)
        self.pruned_day = today.isoformat()

    def add(self, kind: str, msg: str, level: str = "info", who: str = "") -> None:
        ev = {"t": round(time.time(), 1), "level": level if level in LEVELS else "info", "msg": str(msg)[:300]}
        if who:
            ev["who"] = who[:120]
        print(f"{kind} {ev['level']}: {ev['msg']}" + (f" ({who})" if who else ""), flush=True)
        with self.lock:
            day = dt.date.today().isoformat()
            if day != self.pruned_day:
                self.prune()
            self.mem[kind].append(ev)
            try:
                with self._file(kind, day).open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev) + "\n")
            except OSError:
                pass

    def get(self, kind: str, min_level: str = "info", limit: int = 500) -> list[dict]:
        floor = LEVELS.index(min_level) if min_level in LEVELS else 0
        cutoff = time.time() - KEEP_DAYS.get(kind, 3) * 86400
        with self.lock:
            out = [e for e in reversed(self.mem.get(kind, ()))
                   if e["t"] >= cutoff and LEVELS.index(e.get("level", "info")) >= floor]
        return out[:limit]


# One log for the process; set by the server at start-up. Before that (CLI
# commands), events just print.
log: EventLog | None = None


def event(kind: str, msg: str, level: str = "info", who: str = "") -> None:
    if log:
        log.add(kind, msg, level, who)
    else:
        print(f"{kind} {level}: {msg}", flush=True)
