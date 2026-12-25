"""How the nightly backup is doing, for the Health tab (docs/backup.md).

The backup itself is pi/deploy/led-backup, which runs as root from a systemd timer
and leaves a small status file. This only reads it: the server never sees the
backup key or the Google sign-in.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from pathlib import Path

STATUS = Path(os.environ.get("LED_BACKUP_STATUS", "/var/lib/led-backup/status.json"))
# in the data folder: led-backup-check.path and led-backup-now.path watch for these
REQUESTS = {"check": "backup-check.request", "run": "backup-now.request"}
OFFLINE = "couldn't reach Google Drive"  # the usual passing network trouble: shown, but no alarm
LATE_AFTER = 36 * 3600  # it runs every 24 h, and retries for an hour and a half


_next: dict = {"at": 0.0, "due": None}


def next_run() -> float | None:
    """When the nightly timer is next due, or None if it's off. Asks systemd once a minute."""
    if time.time() - _next["at"] > 60:
        try:
            out = subprocess.run(["busctl", "get-property", "org.freedesktop.systemd1",
                                  "/org/freedesktop/systemd1/unit/led_2dbackup_2etimer",
                                  "org.freedesktop.systemd1.Timer", "NextElapseUSecRealtime"],
                                 capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        # microseconds; a stopped or missing timer gives 0 or the largest number there is
        m = re.fullmatch(r"t (\d{16})\s*", out)
        _next.update(at=time.time(), due=int(m.group(1)) / 1e6 if m else None)
    return _next["due"]


def request(data_dir: Path, what: str) -> None:
    (data_dir / REQUESTS[what]).write_text(str(int(time.time())))


def state() -> dict:
    """state: none (never run) | ok | failed | late | problem (Google sign-in or Drive), plus the details to show."""
    try:
        s = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return {"state": "none"}
    now, last = time.time(), s.get("last_ok")
    out = {"last_ok": last, "tried": s.get("tried"), "error": str(s.get("error", ""))[:200], "size": s.get("size"),
           "count": s.get("count"), "destination": s.get("destination", ""), "next": next_run()}
    c = s.get("check") or {}
    out["check"] = {"at": c.get("at"), "ok": bool(c.get("ok")), "error": str(c.get("error", ""))[:200]}
    if not s.get("ok"):
        out["state"] = "failed"
    elif not last or now - last > LATE_AFTER:
        out["state"] = "late"
    elif c and not c.get("ok") and c.get("error") != OFFLINE:
        out["state"] = "problem"
    else:
        out["state"] = "ok"
    return out
