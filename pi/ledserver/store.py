"""Persistent settings, secrets and runtime state, all behind one lock.

Files in the data directory (LED_DATA_DIR, default ./data next to pi/):
  settings.json   everything the admin page can change
  auth.json       admin password hash and the device token (never served)
  state.json      active custom messages (survive a restart)
  firmware/       the firmware.bin offered to the board, and meta.json
"""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from pathlib import Path

from .eventlog import event

DEFAULT_SETTINGS: dict = {
    "location": {"name": "Fauldhouse", "lat": 55.822, "lon": -3.719},
    "display": {
        "brightness": 128,       # 0-128; 128/255 is the power cap (36 W charger)
        "rotate_seconds": 15,    # how long each idle screen shows
    },
    "night": {
        "mode": "schedule",      # "off" = never, "schedule" = between start and end
        "start": "23:00",
        "end": "07:00",
        "action": "dim",         # "dim" or "blank"
        "dim_brightness": 16,
        "presence_wake": True,   # wake from night mode when the presence sensor sees someone
        "wake_minutes": 2,
    },
    "modules": {
        "clock": {"enabled": True},
        "weather": {"enabled": True},
        "f1": {"enabled": True, "alert_minutes": 10},
        "planes": {"enabled": True, "radius_km": 3.0, "max_alt_ft": 15000, "show_seconds": 25, "recent": True},
        "trains": {"enabled": False, "token": "", "station": "FLD", "daily_cap": 800, "quiet_from": "01:00", "quiet_until": "05:30"},
        "bins": {"enabled": False, "remind_from": "17:00", "collections": []},
        "flights": {"enabled": False, "track": True, "adb_budget": 300, "list": []},
        "holidays": {"enabled": False, "show": 2, "list": []},
        "aurora": {"enabled": False, "alert": True},
        "warnings": {"enabled": False, "region": "dg", "area": "West Lothian", "alert": True},
        "football": {"enabled": False, "team": "Rangers", "team_id": "257", "live": True},
        "darts": {"enabled": False},
        "tuya": {"enabled": True, "region": "eu"},
        "omoda": {"enabled": False},
        "matter": {"enabled": False, "climate": True, "home": True, "ev_node": "", "ev_rate": 0, "ev_show": True},
    },
    "ota": {"auto": True},
}

PRIORITY_ALERT = 100


def _merge(base: dict, over: dict) -> dict:
    """Deep-merge over onto a copy of base, keeping only keys base knows about."""
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if k not in out:
            continue
        if isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + dk.hex()


def check_password(password: str, stored: str) -> bool:
    try:
        algo, salt_hex, dk_hex = stored.split("$")
        if algo != "scrypt":
            return False
        dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(dk.hex(), dk_hex)
    except (ValueError, TypeError):
        return False


class Store:
    def __init__(self, data_dir: str | os.PathLike):
        self.dir = Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "firmware").mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.started = time.time()
        self.settings = _merge(DEFAULT_SETTINGS, self._load("settings.json"))
        self.auth = self._load("auth.json")
        if not self.auth.get("device_token"):
            self.auth["device_token"] = secrets.token_urlsafe(24)
            self._save("auth.json", self.auth, private=True)
        state = self._load("state.json")
        self.messages: list[dict] = state.get("messages", [])
        self.device: dict = {}          # health reported by the board
        self.test: dict = {}            # test pattern request: id, seconds, until
        self.preview: dict = {}         # a screen shown on demand from the admin: key, screen, until
        self.last_presence = 0.0        # epoch seconds the sensor last saw someone
        self.module_status: dict = {}   # name -> {"ok": bool, "at": t, "error": str}
        self.current: dict = {}         # the screen the board was last sent

    # ---- files -------------------------------------------------------------
    def _load(self, name: str) -> dict:
        p = self.dir / name
        if not p.exists():
            return {}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _save(self, name: str, data: dict, private: bool = False) -> None:
        p = self.dir / name
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        if private:
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
        os.replace(tmp, p)

    # ---- settings ------------------------------------------------------------
    def get_settings(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.settings)

    def update_settings(self, new: dict) -> dict:
        with self.lock:
            self.settings = _merge(self.settings, new)
            d = self.settings["display"]
            d["brightness"] = max(0, min(128, int(d["brightness"])))
            d["rotate_seconds"] = max(3, min(600, int(d["rotate_seconds"])))
            n = self.settings["night"]
            n["dim_brightness"] = max(0, min(128, int(n["dim_brightness"])))
            n["wake_minutes"] = max(1, min(60, int(n["wake_minutes"])))
            self._save("settings.json", self.settings)
            return copy.deepcopy(self.settings)

    # ---- auth ----------------------------------------------------------------
    def set_password(self, password: str) -> None:
        with self.lock:
            self.auth["password"] = hash_password(password)
            self._save("auth.json", self.auth, private=True)

    def _reload_auth(self) -> None:
        # set-password / new-device-token run as a separate process: pick up their changes
        p = self.dir / "auth.json"
        try:
            mtime = p.stat().st_mtime
        except OSError:
            return
        if mtime != getattr(self, "_auth_mtime", None):
            with self.lock:
                self.auth = self._load("auth.json") or self.auth
                self._auth_mtime = mtime

    def has_password(self) -> bool:
        self._reload_auth()
        return bool(self.auth.get("password"))

    def check_password(self, password: str) -> bool:
        self._reload_auth()
        stored = self.auth.get("password")
        return bool(stored) and check_password(password, stored)

    def access_config(self) -> tuple[str, str]:
        self._reload_auth()
        return self.auth.get("access_team", ""), self.auth.get("access_aud", "")

    def set_access(self, team: str, aud: str) -> None:
        with self.lock:
            self.auth["access_team"], self.auth["access_aud"] = team, aud
            self._save("auth.json", self.auth, private=True)

    # ---- family flight-tracking share links (shares.json, mode 600) ---------------
    def shares(self) -> dict:
        try:
            s = json.loads((self.dir / "shares.json").read_text())
        except (OSError, ValueError):
            s = {}
        now = time.time()
        return {k: v for k, v in s.items() if v.get("expires", 0) > now}

    def add_share(self, flight: str, expires: float) -> str:
        with self.lock:
            s = self.shares()
            token = secrets.token_urlsafe(18)
            s[token] = {"flight": flight, "expires": expires, "created": time.time()}
            self._save("shares.json", s, private=True)
            return token

    def remove_shares(self, flight: str | None = None) -> None:
        with self.lock:
            s = {k: v for k, v in self.shares().items() if flight and v["flight"] != flight}
            self._save("shares.json", s, private=True)

    # ---- optional API keys (auth.json, mode 600; see keys.py) ----------------------
    def get_key(self, name: str) -> str:
        self._reload_auth()
        return self.auth.get("keys", {}).get(name, "")

    def set_key(self, name: str, value: str) -> None:
        with self.lock:
            keys = self.auth.setdefault("keys", {})
            if value:
                keys[name] = value
            else:
                keys.pop(name, None)
            self._save("auth.json", self.auth, private=True)

    def device_token(self) -> str:
        self._reload_auth()
        return self.auth["device_token"]

    def new_device_token(self) -> str:
        with self.lock:
            self.auth["device_token"] = secrets.token_urlsafe(24)
            self._save("auth.json", self.auth, private=True)
            return self.auth["device_token"]

    # ---- messages ------------------------------------------------------------
    def add_message(self, text: str, color: str, minutes: float, alert: bool) -> dict:
        with self.lock:
            m = {
                "id": secrets.token_hex(4),
                "text": text,
                "color": color,
                "alert": bool(alert),
                "created": time.time(),
                "expires": time.time() + max(0.1, float(minutes)) * 60,
            }
            self.messages.append(m)
            self._save("state.json", {"messages": self.messages})
            return m

    def active_messages(self) -> list[dict]:
        with self.lock:
            now = time.time()
            live = [m for m in self.messages if m["expires"] > now]
            if len(live) != len(self.messages):
                self.messages = live
                self._save("state.json", {"messages": self.messages})
            return copy.deepcopy(live)

    def delete_message(self, mid: str) -> None:
        with self.lock:
            self.messages = [m for m in self.messages if m["id"] != mid]
            self._save("state.json", {"messages": self.messages})

    # ---- firmware ------------------------------------------------------------
    def firmware_meta(self) -> dict:
        return self._load("firmware/meta.json")

    def firmware_path(self) -> Path:
        return self.dir / "firmware" / "firmware.bin"

    def save_firmware(self, version: str, data: bytes) -> dict:
        with self.lock:
            tmp = self.firmware_path().with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, self.firmware_path())
            meta = {
                "version": version,
                "size": len(data),
                "md5": hashlib.md5(data).hexdigest(),
                "uploaded": time.time(),
            }
            self._save("firmware/meta.json", meta)
            return meta

    # ---- runtime status --------------------------------------------------------
    def set_module_status(self, name: str, ok: bool, error: str = "") -> None:
        with self.lock:
            prev = self.module_status.get(name)
            self.module_status[name] = {"ok": ok, "at": time.time(), "error": error[:200]}
        # log changes only, not every successful fetch
        if not ok and (not prev or prev["ok"] or prev["error"] != error[:200]):
            event("server", f"{name}: {error}", "error")
        elif ok and prev and not prev["ok"]:
            event("server", f"{name}: working again")
