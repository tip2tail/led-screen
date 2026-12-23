"""Smart Life / Tuya devices through Tuya's cloud API (free developer trial).

Needs a Tuya developer cloud project linked to the Smart Life app; its Access ID
and Access Secret are stored with the API keys (auth.json, never logged).
Pure stdlib: requests are signed with HMAC-SHA256 as Tuya's docs describe.
Polls only what the EV screen needs: one device, every 5 minutes, every
minute while it's drawing power.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from .modules import UA, Module

REGIONS = {  # Tuya data centres (pick the one your Smart Life account is in)
    "eu": "https://openapi.tuyaeu.com",        # Central Europe: most UK accounts
    "weaz": "https://openapi-weaz.tuyaeu.com",  # Western Europe
    "us": "https://openapi.tuyaus.com",
    "in": "https://openapi.tuyain.com",
    "cn": "https://openapi.tuyacn.com",
}
# Status codes that carry power (watts) or a running energy total (kWh), most likely first
POWER_CODES = ("cur_power", "power_total", "charge_power", "power", "active_power")
ENERGY_CODES = ("forward_energy_total", "total_forward_energy", "energy_total", "total_ele")


class TuyaError(RuntimeError):
    pass


class Client:
    def __init__(self, base: str, cid: str, secret: str):
        self.base, self.cid, self.secret = base, cid, secret
        self.token, self.token_until = "", 0.0
        self.calls = 0

    def _sign(self, method: str, path: str, body: bytes, token: str) -> dict:
        t = str(int(time.time() * 1000))
        nonce = uuid.uuid4().hex
        u = urllib.parse.urlsplit(path)
        q = "&".join(sorted(u.query.split("&"))) if u.query else ""
        url = u.path + (f"?{q}" if q else "")
        to_sign = "\n".join([method, hashlib.sha256(body).hexdigest(), "", url])
        msg = self.cid + token + t + nonce + to_sign
        sign = hmac.new(self.secret.encode(), msg.encode(), hashlib.sha256).hexdigest().upper()
        h = {"client_id": self.cid, "sign": sign, "t": t, "nonce": nonce, "sign_method": "HMAC-SHA256",
             "User-Agent": UA, "Content-Type": "application/json"}
        if token:
            h["access_token"] = token
        return h

    def _req(self, method: str, path: str, token: str = "", body: bytes = b""):
        self.calls += 1
        req = urllib.request.Request(self.base + path, data=body or None, method=method,
                                     headers=self._sign(method, path, body, token))
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                d = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise TuyaError(f"HTTP {e.code}") from None
        if not d.get("success"):
            raise TuyaError(f"Tuya said: {d.get('msg', 'error')} (code {d.get('code')})")
        return d.get("result")

    def post(self, path: str, body: dict):
        self.get_token()
        return self._req("POST", path, self.token, json.dumps(body, separators=(",", ":")).encode())

    def get_token(self):
        if time.time() > self.token_until:
            r = self._req("GET", "/v1.0/token?grant_type=1")
            self.token, self.token_until = r["access_token"], time.time() + int(r.get("expire_time", 3600)) - 120

    def get(self, path: str):
        if time.time() > self.token_until:
            r = self._req("GET", "/v1.0/token?grant_type=1")
            self.token, self.token_until = r["access_token"], time.time() + int(r.get("expire_time", 3600)) - 120
        try:
            return self._req("GET", path, self.token)
        except TuyaError as e:
            if "token" in str(e).lower():  # expired early: one fresh try
                self.token_until = 0
                return self.get(path)
            raise

    def devices(self) -> list[dict]:
        r = self.get("/v1.0/iot-01/associated-users/devices?size=100")
        return r.get("devices", []) if isinstance(r, dict) else []

    def status(self, dev_id: str) -> list[dict]:
        return self.get(f"/v1.0/iot-03/devices/{urllib.parse.quote(dev_id)}/status") or []

    def statuses(self, ids: list[str]) -> dict[str, dict]:
        """Status of up to 20 devices in one call: {id: {code: value}}."""
        out = {}
        for i in range(0, len(ids), 20):
            r = self.get("/v1.0/iot-03/devices/status?device_ids=" + ",".join(ids[i:i + 20])) or []
            for d in r:
                out[d["id"]] = {x["code"]: x["value"] for x in d.get("status", [])}
        return out

    def functions(self, dev_id: str) -> dict[str, dict]:
        """The commands a device accepts: {code: {"type": ..., "values": {...}}}."""
        r = self.get(f"/v1.0/iot-03/devices/{urllib.parse.quote(dev_id)}/functions") or {}
        out = {}
        for f in r.get("functions", []):
            try:
                out[f["code"]] = {"type": f.get("type"), "values": json.loads(f.get("values") or "{}")}
            except ValueError:
                out[f["code"]] = {"type": f.get("type"), "values": {}}
        return out

    def command(self, dev_id: str, code: str, value) -> None:
        self.post(f"/v1.0/iot-03/devices/{urllib.parse.quote(dev_id)}/commands", {"commands": [{"code": code, "value": value}]})

    def scales(self, dev_id: str) -> dict[str, int]:
        r = self.get(f"/v1.0/iot-03/devices/{urllib.parse.quote(dev_id)}/specification") or {}
        out = {}
        for s in r.get("status", []):
            try:
                out[s["code"]] = int(json.loads(s.get("values") or "{}").get("scale", 0))
            except (ValueError, TypeError):
                pass
        return out


def reading(status: list[dict], scales: dict[str, int]) -> dict:
    vals = {s["code"]: s["value"] for s in status if "code" in s}

    def num(code):
        v = vals.get(code)
        return v / 10 ** scales.get(code, 0) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    watts = next((num(c) for c in POWER_CODES if num(c) is not None), None)
    if watts is not None and any(c in vals for c in ("power_total", "charge_power")) and "cur_power" not in vals and watts < 50:
        watts *= 1000  # chargers usually report kW
    kwh = next((num(c) for c in ENERGY_CODES if num(c) is not None), None)
    on = vals.get("switch_1", vals.get("switch"))
    return {"watts": round(watts) if watts is not None else None, "kwh_total": kwh,
            "on": on if isinstance(on, bool) else None, "codes": sorted(vals)}


class Tuya(Module):
    name = "tuya"
    interval = 300

    def __init__(self, *a):
        super().__init__(*a)
        self.client: Client | None = None
        self.list: list[dict] = []
        self.list_at = 0.0
        self.readings: dict[str, dict] = {}
        self._scales: dict[str, dict] = {}
        self.controls = Controls(self)
        self.app_rooms: dict[str, str] = {}

    def enabled(self) -> bool:
        on = self.store.get_settings()["modules"]["tuya"].get("enabled", True)
        return bool(on and self.store.get_key("tuya_id") and self.store.get_key("tuya_secret"))

    # The EV session maths and screen live in the Matter module (shared by both kinds of outlet)
    def candidates(self, now):
        mt = self.registry.get("matter")
        c = self.store.get_settings()["modules"]["matter"]
        if not mt or not self.wanted():
            return []
        mt.ev_tick(now)
        s = mt.ev_screen(now) if c.get("ev_show", True) else None
        return [{"priority": 0, "key": "matter-ev", "screen": s}] if s else []

    def preview_screen(self, now):
        from .matter import EV_ON_W
        mt = self.registry.get("matter")
        dev = self.wanted()
        if not dev:
            return None, "Pick the EV outlet first and press Save"
        if mt:
            s = mt.ev_screen(now)
            if s:
                return s, None
        r = self.readings.get(dev)
        if not r:
            return None, "No reading from the outlet yet: give it a minute"
        st = mt.ev_state() if mt else {}
        rate = float(self.store.get_settings()["modules"]["matter"].get("ev_rate") or 0) / 100
        month = f"This month {st.get('month_kwh', 0):.1f} kWh" + (f"  GBP {st.get('month_kwh', 0) * rate:.2f}" if rate else "")
        return {"mode": "idle", "layout": "standard", "label": "EV  NOT CHARGING", "accent": "#2e7d32",
                "headline": f"Outlet {r['watts'] or 0} W", "headline_color": "#ffffff",
                "lines": [f"Starts counting above {EV_ON_W} W", month],
                "line_colors": ["#a5d6a7", "#9a9a9a"]}, None

    def make_client(self) -> Client:
        cid, sec = self.store.get_key("tuya_id"), self.store.get_key("tuya_secret")
        base = REGIONS.get(self.store.get_settings()["modules"]["tuya"].get("region", "eu"), REGIONS["eu"])
        if not self.client or (self.client.cid, self.client.secret, self.client.base) != (cid, sec, base):
            self.client = Client(base, cid, sec)
        return self.client

    def wanted(self) -> str:
        node = str(self.store.get_settings()["modules"]["matter"].get("ev_node") or "")
        return node[5:] if node.startswith("tuya:") else ""

    def fetch(self):
        c = self.make_client()
        if time.time() - self.list_at > 6 * 3600 or not self.list:
            raw = c.devices()
            self.list = [{"id": d["id"], "name": d.get("name", d["id"]), "category": d.get("category", ""),
                          "online": d.get("online", True)} for d in raw]  # never keep local_key and the like
            self.list_at = time.time()
            self.app_rooms = {}
            for home in {d.get("owner_id") for d in raw if d.get("owner_id")}:
                try:  # the rooms set up in the Smart Life app, as a starting point for the Devices tab
                    r = c.get(f"/v1.0/homes/{home}/rooms")
                    for room in (r.get("rooms", []) if isinstance(r, dict) else r or []):
                        for d in c.get(f"/v1.0/homes/{home}/rooms/{room['room_id']}/devices") or []:
                            self.app_rooms[d["id"]] = room.get("name", "")
                except Exception:
                    pass
        dev = self.wanted()
        if dev:
            if dev not in self._scales:
                self._scales[dev] = c.scales(dev)
            r = reading(c.status(dev), self._scales[dev])
            r["online"] = next((d["online"] for d in self.list if d["id"] == dev), True)
            r["at"] = time.time()
            self.readings[dev] = r
            self.interval = 60 if (r["watts"] or 0) >= 100 else 300
        self.data = {"at": time.time(), "calls": c.calls}


SWITCH_CODES = ("switch_led", "switch_1", "switch")
BRIGHT_CODES = ("bright_value_v2", "bright_value", "bright_value_1")
CONFIRM_CATEGORIES = {"qn": "a heater"}  # turning these on asks first


class Controls:
    """What the Devices tab can do with each Smart Life device. Functions are cached for a day."""

    def __init__(self, mod: "Tuya"):
        self.mod = mod
        self.funcs: dict[str, tuple[float, dict]] = {}

    def fn(self, c: Client, dev_id: str) -> dict:
        at, f = self.funcs.get(dev_id, (0, None))
        if f is None or time.time() - at > 86400:
            f = c.functions(dev_id)
            self.funcs[dev_id] = (time.time(), f)
        return f

    def list(self) -> list[dict]:
        m = self.mod
        c = m.make_client()
        if not m.list:
            m.fetch()
        devs = m.list
        st = c.statuses([d["id"] for d in devs if d["online"]])
        ev = m.wanted()
        out = []
        for d in devs:
            f = self.fn(c, d["id"]) if d["online"] else {}
            s = st.get(d["id"], {})
            sw = next((k for k in SWITCH_CODES if k in f), None)
            br = next((k for k in BRIGHT_CODES if k in f), None)
            item = {"source": "tuya", "id": d["id"], "name": d["name"], "online": d["online"], "category": d["category"],
                    "app_room": m.app_rooms.get(d["id"], "")}
            if sw:
                item["on"] = bool(s.get(sw))
            if br:
                v = f[br]["values"]
                item["bright"] = {"min": v.get("min", 10), "max": v.get("max", 1000), "value": s.get(br)}
            if "control" in f:
                item["blinds"] = [a for a in ("open", "stop", "close") if a in f["control"]["values"].get("range", ["open", "stop", "close"])]
                if "percent_state" in s:
                    item["percent"] = s["percent_state"]
            if d["id"] == ev:
                item["confirm_off"] = "This is the EV charger's outlet: switching it off stops any charge."
            if d["category"] in CONFIRM_CATEGORIES:
                item["confirm_on"] = f"This is {CONFIRM_CATEGORIES[d['category']]}: switch it on?"
            if d["category"] == "ywbj" and "smoke_sensor_status" in s:  # smoke alarm
                item["reading"] = "smoke!" if s["smoke_sensor_status"] == "alarm" else "all clear"
            if "battery_percentage" in s:
                item["reading"] = (item.get("reading", "") + f", battery {s['battery_percentage']}%").lstrip(", ")
            if "cur_power" in s:
                item["watts"] = round(s["cur_power"] / 10)
            out.append(item)
        return out

    def act(self, dev_id: str, action: str, value=None) -> None:
        c = self.mod.make_client()
        if dev_id not in {d["id"] for d in self.mod.list}:
            raise ValueError("unknown device")
        f = self.fn(c, dev_id)
        if action in ("on", "off"):
            sw = next((k for k in SWITCH_CODES if k in f), None)
            if not sw:
                raise ValueError("this device has no on/off switch")
            c.command(dev_id, sw, action == "on")
        elif action == "bright":
            br = next((k for k in BRIGHT_CODES if k in f), None)
            if not br:
                raise ValueError("this device can't dim")
            v = f[br]["values"]
            c.command(dev_id, br, max(int(v.get("min", 10)), min(int(v.get("max", 1000)), int(value))))
        elif action in ("open", "close", "stop"):
            rng = f.get("control", {}).get("values", {}).get("range", [])
            if action not in rng:
                raise ValueError("this device doesn't open and close")
            c.command(dev_id, "control", action)
        else:
            raise ValueError("unknown action")


def test(cid: str, secret: str, region: str) -> tuple[bool, str]:
    try:
        c = Client(REGIONS.get(region, REGIONS["eu"]), cid, secret)
        n = len(c.devices())
        return True, f"accepted: {n} Smart Life device{'s' if n != 1 else ''} found" + ("" if n else " (is the app account linked to the project, in the right data centre?)")
    except Exception as e:
        return False, str(e)
