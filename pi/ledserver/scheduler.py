"""Pick the one screen to show now, and the brightness to show it at.

Order: custom alert messages, then module alerts (F1 starting, F1 live, plane
overhead, train), highest priority first. With no alert, the idle rotation
cycles through every priority-0 screen (idle board, weather, F1 countdown,
bin day, custom messages), each for display.rotate_seconds.
"""
from __future__ import annotations

import datetime as dt
import time

from .modules import ascii_text, local_now
from .store import PRIORITY_ALERT


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def night_state(settings: dict, now: dt.datetime, last_presence: float) -> dict:
    """Returns {"night": bool, "woken": bool, "brightness": int}."""
    n, day = settings["night"], settings["display"]["brightness"]
    night = False
    if n["mode"] == "schedule":
        t, start, end = now.hour * 60 + now.minute, _minutes(n["start"]), _minutes(n["end"])
        night = (start <= t < end) if start <= end else (t >= start or t < end)
    woken = night and n.get("presence_wake") and time.time() - last_presence < n["wake_minutes"] * 60
    if not night or woken:
        return {"night": night, "woken": bool(woken), "brightness": day}
    return {"night": True, "woken": False,
            "brightness": 0 if n["action"] == "blank" else min(day, n["dim_brightness"])}


def message_screen(m: dict) -> dict:
    text = ascii_text(m["text"])
    return {"mode": "idle", "layout": "standard", "label": "ALERT" if m["alert"] else "MESSAGE",
            "accent": "#7b1fa2" if m["alert"] else "#4a148c",
            "headline": text, "headline_color": m.get("color") or "#ffffff",
            "lines": ["", ""]}


class Scheduler:
    skip = 0  # case-button presses move the idle rotation on

    def __init__(self, store, registry):
        self.store = store
        self.registry = registry

    def candidates(self, now) -> list[dict]:
        out = []
        for m in self.store.active_messages():
            out.append({"priority": PRIORITY_ALERT if m["alert"] else 0,
                        "key": "msg-" + m["id"], "screen": message_screen(m)})
        for mod in self.registry.values():
            if mod.enabled():
                try:
                    out += mod.candidates(now)
                except Exception as e:
                    self.store.set_module_status(mod.name, False, f"screen: {type(e).__name__}: {e}")
        return out

    def current(self) -> dict:
        """The full feed for the board: screen fields plus a "device" block."""
        s = self.store.get_settings()
        now = local_now()
        cands = self.candidates(now)
        alerts = sorted((c for c in cands if c["priority"] > 0), key=lambda c: -c["priority"])
        preview = self.store.preview
        if preview and preview["until"] > time.time() and self.skip == preview.get("skip_at", self.skip):
            preview.setdefault("skip_at", self.skip)
            alerts.insert(0, {"key": "preview-" + preview["key"], "screen": preview["screen"]})
        if alerts:
            pick = alerts[0]
        else:
            idle = sorted((c for c in cands if c["priority"] == 0), key=lambda c: c["key"])
            if idle:
                slot = int(time.time() // s["display"]["rotate_seconds"]) + self.skip
                pick = idle[slot % len(idle)]
            else:
                pick = {"key": "blank", "screen": {"label": "LED DISPLAY", "headline": "No screens on"}}
        night = night_state(s, now, self.store.last_presence)
        feed = dict(pick["screen"])
        device = {"brightness": night["brightness"]}
        if pick["key"].startswith("preview-"):  # a preview should be visible even at night
            device["brightness"] = max(night["brightness"], s["display"]["brightness"] // 2)
        fw = self.store.firmware_meta()
        if s["ota"]["auto"] and fw.get("version"):
            device["fw_version"] = fw["version"]
            device["fw_url"] = "/device/firmware.bin"
        test = self.store.test
        if test and test["until"] > time.time():
            device["test_id"] = test["id"]
            device["test_seconds"] = test["seconds"]
        feed["device"] = device
        self.store.current = {"key": pick["key"], "feed": feed, "night": night, "at": time.time()}
        return feed
