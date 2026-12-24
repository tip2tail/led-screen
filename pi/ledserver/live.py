"""What the board is drawing by itself, on top of the feed: the case button's hold
countdown, restarting, Wi-Fi setup and the test pattern. The admin's live view waits
on this (GET /api/live), so it follows a button press without a 2 s poll in between.
"""
from __future__ import annotations

import threading
import time

HOLD_MAX = 30      # seconds: after this the board treats the button as stuck
RESTART_MAX = 60   # stop saying "restarting" if the board never comes back
SETUP_MAX = 660    # the board leaves Wi-Fi setup by itself after 10 minutes


class Live:
    def __init__(self):
        self.cond = threading.Condition()
        self.seq = 0
        self.mode = ""          # "", "hold", "restart" or "setup"
        self.since = 0.0        # when that began
        self.hotspot = ""       # its setup hotspot's password, as shown on the display
        self.wifi = False       # the board's hold has a Wi-Fi setup stage
        self.test_id = ""       # last test pattern the board was given
        self.test_since = 0.0
        self.test_until = 0.0

    def _limit(self) -> float:
        return {"hold": HOLD_MAX, "restart": RESTART_MAX, "setup": SETUP_MAX}.get(self.mode, 0)

    def _changed(self) -> None:
        self.seq += 1
        self.cond.notify_all()

    def button(self, state: str, held_ms: int, wifi: bool, hotspot: str = "") -> bool:
        """The board says the button is down, up, or let go to restart / set up Wi-Fi."""
        mode = {"down": "hold", "up": "", "restart": "restart", "setup": "setup"}.get(state)
        if mode is None:
            return False
        with self.cond:
            self.mode, self.wifi, self.hotspot = mode, wifi, hotspot
            self.since = time.time() - (held_ms / 1000 if mode == "hold" else 0)
            self._changed()
        return True

    def polled(self, restarted: bool, test_id: str, test_seconds: int) -> None:
        """The board fetched the feed. It never does while the button is held, so that
        (or a restart, or Wi-Fi setup) is over. A new test pattern starts now."""
        with self.cond:
            before = (self.mode, self.test_id, self.test_until)
            self.mode = ""
            if restarted:  # it has forgotten which test it ran
                self.test_id, self.test_until = "", 0.0
            if test_id and test_id != self.test_id:
                self.test_id, self.test_since = test_id, time.time()
                self.test_until = self.test_since + test_seconds
            if (self.mode, self.test_id, self.test_until) != before:
                self._changed()

    def view(self) -> dict:
        now = time.time()
        mode = self.mode if now - self.since < self._limit() else ""
        return {"seq": self.seq, "mode": mode, "wifi": self.wifi,
                "hotspot": self.hotspot if mode == "setup" else "",
                "ms": int((now - self.since) * 1000) if mode else 0,
                "left_ms": int((self.since + self._limit() - now) * 1000) if mode else 0,
                "test_ms": int((now - self.test_since) * 1000),
                "test_left_ms": max(0, int((self.test_until - now) * 1000))}

    def wait(self, seq: int, timeout: float) -> dict:
        """The view as soon as it differs from seq, or after timeout."""
        with self.cond:
            self.cond.wait_for(lambda: self.seq != seq, timeout)
            return self.view()
