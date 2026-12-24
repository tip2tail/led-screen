"""How the nightly backup is doing, for the Health tab (docs/backup.md).

The backup itself is pi/deploy/led-backup, which runs as root from a systemd timer
and leaves a small status file. This only reads it: the server never sees the
backup key or the Google sign-in.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

STATUS = Path(os.environ.get("LED_BACKUP_STATUS", "/var/lib/led-backup/status.json"))
LATE_AFTER = 36 * 3600  # it runs every 24 h, and retries for an hour and a half


def state() -> dict:
    """state: none (never run) | ok | failed | late, plus the details to show."""
    try:
        s = json.loads(STATUS.read_text())
    except (OSError, ValueError):
        return {"state": "none"}
    now, last = time.time(), s.get("last_ok")
    out = {"last_ok": last, "tried": s.get("tried"), "error": str(s.get("error", ""))[:200], "size": s.get("size"),
           "count": s.get("count"), "destination": s.get("destination", "")}
    if not s.get("ok"):
        out["state"] = "failed"
    elif not last or now - last > LATE_AFTER:
        out["state"] = "late"
    else:
        out["state"] = "ok"
    return out
