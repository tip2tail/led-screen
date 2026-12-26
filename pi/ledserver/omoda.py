"""Omoda / Jaecoo car data, to show when the car is charging away from home.

UNOFFICIAL: this is the private cloud service behind the European OMODA JAECOO
app. It can change or stop at any time. Read-only by design: ROUTES below is
everything this file can call. There is no command, wake or location request,
and the car's control PIN is never asked for.

The account password is used once to sign in and is not stored; the session
tokens are, in omoda.json (mode 600). The service seems to allow one session per
account, so use a second app account or the phone app gets signed out.

The protocol (paths, headers, signing, charging codes) follows two MIT-licensed projects:
  raldred/ha-omoda-jaecoo, tested on a UK E5: https://github.com/raldred/ha-omoda-jaecoo
  chery-connect-ha/omoda9-ha, Copyright (c) 2026 Caslinovich: https://github.com/chery-connect-ha/omoda9-ha
See docs/omoda.md for how it works and the licence notice.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import math
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .modules import Module, RateLimited, ascii_text

BFF = "https://legend-oj.omodaauto.nl/api"
TSP = "https://tspconsole-eu.cheryinternational.com"
ROUTES = {
    "token": (BFF, "/auth/oauth2/token"),
    "vehicles": (BFF, "/tsp/v1/app/vmc/queryList"),
    "tsp_login": (BFF, "/tsp/v1/app/auth/login"),
    "realtime": (TSP, "/asr/manager/realtime"),  # the last snapshot the car sent; doesn't wake it
}
# Constants of the public app, the same for everyone: not account credentials
APP_BASIC = "Basic bGVnZW5kQXBwOmxlZ2VuZEFwcA=="
APP_VERSION = "1.1.9"
SIGN_NONCE = "chery_legend_h5"
SIGN_SECRET = "cX5fR8lJ6pK2xD4uH1eK4pY6wA4xO0sK"
PASSWORD_KEY = b"w9R8Ag1KiL0pvMHc"
TSP_SECRET = "EBUJPYr7oDd48C9Te9c755942Y7T48dV293Y4Z931J098X41aYf0"[::2]
OK_CODES = {"000000", "0", "200"}
ASLEEP = "A07900"

HOME_ON_W = 500        # the home charger is charging the car above this
HOME_SETTLE = 120      # a home reading must be this much newer than the car's first "charging"
HOME_FRESH = 900       # ignore home readings older than this
HOME_RECENT = 600      # home charged this recently: the car's report is probably a late one
STALE_AFTER = 3600     # stop showing a charge the car hasn't updated for this long
LAST_FOR = 3600        # show the finished charge for this long


class OmodaError(RuntimeError):
    """Fixed wording only: never a URL (the refresh token is in one) or a server message."""


class SignedOut(OmodaError):
    pass


# ---- AES-128-CBC, encrypt only: the login wants it and the standard library has none ----
def _make_sbox() -> list[int]:
    p = q = 1
    box = [0] * 256
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        rot = lambda n: ((q << n) | (q >> (8 - n))) & 0xFF  # noqa: E731
        box[p] = q ^ rot(1) ^ rot(2) ^ rot(3) ^ rot(4) ^ 0x63
        if p == 1:
            break
    box[0] = 0x63
    return box


_SBOX = _make_sbox()


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _round_keys(key: bytes) -> list[list[int]]:
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [_SBOX[b] for b in t[1:] + t[:1]]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        w.append([a ^ b for a, b in zip(w[i - 4], t)])
    return [sum(w[i:i + 4], []) for i in range(0, 44, 4)]


def _aes_block(block: bytes, keys: list[list[int]]) -> bytes:
    s = [a ^ b for a, b in zip(block, keys[0])]
    for r in range(1, 11):
        s = [_SBOX[s[(i + 4 * (i % 4)) % 16]] for i in range(16)]  # SubBytes and ShiftRows
        if r < 10:
            m = []
            for c in range(0, 16, 4):
                col = s[c:c + 4]
                x = col[0] ^ col[1] ^ col[2] ^ col[3]
                m += [col[i] ^ x ^ _xtime(col[i] ^ col[(i + 1) % 4]) for i in range(4)]
            s = m
        s = [a ^ b for a, b in zip(s, keys[r])]
    return bytes(s)


def aes_cbc(data: bytes, key: bytes, iv: bytes) -> bytes:
    pad = 16 - len(data) % 16
    data += bytes([pad]) * pad
    keys, out = _round_keys(key), b""
    for i in range(0, len(data), 16):
        iv = _aes_block(bytes(a ^ b for a, b in zip(data[i:i + 16], iv)), keys)
        out += iv
    return out


# ---- the cloud service ------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):  # never carry tokens to another address
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _bff_headers(path: str, access: str = "") -> dict:
    ts = str(int(time.time() * 1000))
    return {
        "Accept": "application/json, text/plain, */*", "Accept-Language": "en-GB",
        "Content-Type": "application/json; charset=UTF-8" if access else "application/x-www-form-urlencoded",
        "agent": "android", "version": APP_VERSION, "appversion": APP_VERSION,
        "Authorization": f"Bearer {access}" if access else APP_BASIC,
        "DEPT-ID": "44", "TENANT-ID": "300006", "TENANT-CODE": "300006", "CLIENT-TOC": "Y",
        "tenantCode": "300006", "tenantID": "300006", "channelId": "1", "countryId": "1",
        "User-Agent": "okhttp/4.9.0", "nonce": SIGN_NONCE, "timestamp": ts, "url": path,
        "signature": hashlib.sha256(f"{SIGN_SECRET}{SIGN_NONCE}{path}{ts}".encode()).hexdigest(),
    }


def _tsp_request(vin: str, user_token: str) -> tuple[dict, dict]:
    ts = int(time.time() * 1000)
    body = {"appId": "eu-1", "vin": vin}
    text = f"appId=eu-1&vin={vin}&secretKey={TSP_SECRET}&timestamp={ts}"
    body["sign"] = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode().upper()
    return body, {"Authorization": user_token, "timestamp": str(ts), "x-TenantId": "",
                  "Content-Type": "application/json; charset=UTF-8", "Accept": "application/json",
                  "User-Agent": "okhttp/4.9.0", "version": APP_VERSION, "agent": "android"}


def _post(route: str, headers: dict, body: bytes, query: dict | None = None) -> dict:
    host, path = ROUTES[route]
    account = host == BFF
    url = host + path + ("?" + urllib.parse.urlencode(query) if query else "")
    try:
        with _open(urllib.request.Request(url, data=body, method="POST", headers=headers), timeout=25) as r:
            raw = r.read(2_000_000)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                wait = float(e.headers.get("Retry-After", ""))
            except ValueError:
                wait = 0
            raise RateLimited(host + path, max(wait, 600)) from None
        if account and e.code in (401, 424):
            raise SignedOut("Omoda refused the sign-in") from None
        raise OmodaError(f"Omoda's service answered HTTP {e.code}") from None
    except (urllib.error.URLError, OSError):
        raise OmodaError("couldn't reach Omoda's service") from None
    try:
        d = json.loads(raw)
    except ValueError:
        d = None
    if not isinstance(d, dict):
        raise OmodaError("Omoda's service sent something unreadable")
    code = d.get("code")
    if str(code) == "429":
        raise RateLimited(host + path, 600)
    if route == "realtime" and code == ASLEEP:  # no snapshot while the car sleeps
        return {}
    if account and (str(code) in ("401", "424") or {"invalid_grant", "invalid_token"} & {
            v for v in (d.get("error"), d.get("key"), code) if isinstance(v, str)}):
        raise SignedOut("Omoda refused the sign-in")
    if (code is not None and str(code) not in OK_CODES) or d.get("success") is False or d.get("ok") is False or d.get("error"):
        shown = str(code) if re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", str(code)) else "?"
        raise OmodaError(f"Omoda's service refused the request (code {shown})")
    return d


def _payload(d: dict) -> dict:
    return next((d[k] for k in ("data", "body") if isinstance(d.get(k), dict) and d[k]), {})


def _tokens(d: dict, old_refresh: str = "") -> dict:
    d = d if d.get("access_token") else _payload(d)
    if not isinstance(d.get("access_token"), str) or not d["access_token"]:
        raise OmodaError("Omoda's sign-in reply had no session in it")
    life = _num(d.get("expires_in"))
    return {"access": d["access_token"], "refresh": d.get("refresh_token") or old_refresh,
            "expires": time.time() + life if life else None}


def sign_in(email: str, password: str) -> dict:
    form = {"username": email, "password": base64.b64encode(aes_cbc(password.encode(), PASSWORD_KEY, PASSWORD_KEY)).decode(),
            "grant_type": "password", "scope": "server", "needDecode": "1", "loginType": "email"}
    return _tokens(_post("token", _bff_headers(ROUTES["token"][1]), urllib.parse.urlencode(form).encode()))


def renew(refresh: str) -> dict:
    if not refresh:
        raise SignedOut("the Omoda session has ended")
    return _tokens(_post("token", _bff_headers(ROUTES["token"][1]), b"",
                         {"grant_type": "refresh_token", "refresh_token": refresh, "scope": "server"}), refresh)


def list_cars(access: str) -> list[dict]:
    data = _post("vehicles", _bff_headers(ROUTES["vehicles"][1], access), b"{}").get("data")
    rows = list(data) if isinstance(data, list) else []
    if isinstance(data, dict):
        rows = [data] if data.get("vin") else []
        for k in ("controlCarList", "authorizedControlCarList", "carList", "list", "vehicles"):
            rows += data[k] if isinstance(data.get(k), list) else []
    out = {}
    for r in rows:
        vin = str(r.get("vin") or r.get("VIN") or "").upper() if isinstance(r, dict) else ""
        if re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
            name = next((r[k] for k in ("nickname", "nickName", "model", "modelName") if isinstance(r.get(k), str) and r[k]), "Car")
            out.setdefault(vin, {"vin": vin, "name": ascii_text(name)[:30]})
    return list(out.values())


# ---- reading a snapshot -----------------------------------------------------------------
def _num(v, lo: float = 0, hi: float = 1e15) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        return None
    try:
        n = float(v)
    except ValueError:
        return None
    return n if math.isfinite(n) and lo <= n <= hi else None


def _seen_at(d: dict, now: float) -> float | None:
    """When the car sent this, if it says so with a clear time zone."""
    for k in ("time", "resultTime", "reportTime", "collectTime", "timestamp", "updateTime"):
        t = _num(d.get(k))
        if t is None and isinstance(d.get(k), str):
            try:
                x = dt.datetime.fromisoformat(d[k].replace("Z", "+00:00"))
                t = x.timestamp() if x.tzinfo else None
            except (ValueError, OverflowError):
                pass
        if t is not None:
            t = t / 1000 if t >= 1e12 else t
            if 946684800 <= t <= now + 300:  # after 2000 and not in the future
                return min(t, now)
    return None


def parse(d: dict, now: float) -> dict:
    """status is "charging", "plugged in", "unplugged" or None when the codes don't make sense."""
    plug, fast, charge = _num(d.get("chargeGunState")), _num(d.get("fastChargingGunStatus")), _num(d.get("chargeState"))
    status = None
    if plug == 1 or fast == 1:
        status = "charging" if charge == 1 else "plugged in" if charge in (0, 2) else None
    elif plug == 0 and fast in (0, None) and charge in (0, 2):
        status = "unplugged"
    battery = _num(d.get("dumpEnergy"), 0, 100)
    km = next((v for v in (_num(d.get(k), 0, 2000) for k in ("dynamicPureElectricRange", "electricRange", "pureElectricRange")) if v is not None), None)
    if _num(d.get("totalVoltage")) == 0 and _num(d.get("totalCurrent"), -2000) == -1000 and (battery == 0 or km == 0):
        battery = km = None  # the empty frame the car sends as it powers down
    on = status == "charging"
    return {"status": status, "battery": battery, "miles": round(km / 1.609344) if km is not None else None,
            "kw": _num(d.get("chargingPower"), 0, 1000) if on else None,
            "mins_left": _num(d.get("remainChargeTime"), 0, 10080) if on else None, "seen": _seen_at(d, now)}


class Omoda(Module):
    name = "omoda"
    interval = 300   # the slowest that's useful and the fastest the projects above use
    min_gap = 240    # settings saves don't make it ask more often
    FILE = "omoda.json"

    def __init__(self, *a):
        super().__init__(*a)
        self.saved = self.store._load(self.FILE)
        self.lock = threading.RLock()      # the state: held briefly, the board waits on it
        self.net = threading.Lock()        # one conversation with Omoda at a time: can take a minute
        self.user_token = ""
        self._sig = None
        self.home_hot = 0.0  # when the home charger was last seen charging

    def _save(self) -> None:
        with self.lock:
            self.store._save(self.FILE, self.saved, private=True)

    def enabled(self) -> bool:
        return bool(self.cfg().get("enabled") and self.saved.get("tokens"))

    # ---- account -----------------------------------------------------------
    def login(self, email: str, password: str) -> dict:
        try:
            tokens = sign_in(email, password)
        except SignedOut:
            raise OmodaError("Omoda refused that email and password") from None
        cars = list_cars(tokens["access"])
        if not cars:
            raise OmodaError("signed in, but that account has no car on it yet")
        with self.net, self.lock:
            self.saved = {"tokens": tokens, "car": cars[0], "cars": len(cars)}
            self.user_token, self.data, self._sig = "", None, None
            self._save()
        self._wake.set()
        return self.summary()

    def logout(self) -> None:
        """Forget the session here. (Omoda has no known way to end it at their side.)"""
        with self.net, self.lock:
            self.saved, self.user_token, self.data = {}, "", None
            self._save()

    def summary(self) -> dict:
        """For the admin: no tokens, no VIN."""
        d, e = self.data or {}, self.saved.get("charge") or {}
        return {"signed_in": bool(self.saved.get("tokens")), "signed_out": bool(self.saved.get("signed_out")),
                "car": (self.saved.get("car") or {}).get("name"), "cars": self.saved.get("cars", 0),
                "status": d.get("status"), "battery": d.get("battery"), "seen": d.get("seen"),
                "where": e.get("where") if e else None, "charging": bool(e), "home_known": self.home()[0] is not None}

    # ---- fetching ----------------------------------------------------------
    def _access(self, force: bool = False) -> str:
        t = self.saved["tokens"]
        if force or (t["expires"] and time.time() > t["expires"] - 60):
            try:
                self.saved["tokens"] = t = renew(t["refresh"])
            except SignedOut:
                self.saved["signed_out"] = True  # don't keep sending a dead session
                self._save()
                raise
            self.user_token = ""
            self._save()
        return t["access"]

    def _car_login(self, force: bool = False) -> None:
        path = ROUTES["tsp_login"][1]
        d = _post("tsp_login", _bff_headers(path, self._access(force)), b'{"channelId":"1"}')
        self.user_token = _payload(d).get("userToken") or ""
        if not self.user_token:
            raise OmodaError("Omoda's car service didn't sign in")

    def fetch(self) -> None:
        with self.net:
            if not self.saved.get("tokens"):
                return
            if self.saved.get("signed_out"):
                raise SignedOut("signed out by Omoda, probably because the same account was used in the app: sign in again")
            self._access()
            if not self.user_token:
                try:
                    self._car_login()
                except SignedOut:
                    self._car_login(force=True)  # once, with a renewed session
            body, headers = _tsp_request(self.saved["car"]["vin"], self.user_token)
            try:
                raw = _payload(_post("realtime", headers, json.dumps(body).encode()))
            except OmodaError:
                self.user_token = ""  # sign in to the car service afresh next time
                raise
            if raw:
                self.take(parse(raw, time.time()))

    def take(self, d: dict) -> None:
        """Keep a snapshot. Without a time of its own, it counts as new when its numbers change."""
        sig = tuple(d[k] for k in ("status", "battery", "miles", "kw", "mins_left"))
        if d["seen"] is None:
            d["seen"] = (self.data or {}).get("seen") if sig == self._sig else time.time()
        self._sig, self.data = sig, d
        self.tick()

    # ---- home or away ------------------------------------------------------
    def home(self) -> tuple[float | None, float]:
        """(watts at the home charger, when read), or (None, 0) if that isn't known."""
        node, now = str(self.store.get_settings()["modules"]["matter"].get("ev_node") or ""), time.time()
        if node.startswith("tuya:"):
            tm = self.registry.get("tuya")
            r = tm.readings.get(node[5:]) if tm and tm.enabled() else None
            if r and r.get("online", True) and r["watts"] is not None and now - r["at"] < HOME_FRESH:
                return r["watts"], r["at"]
        elif node.isdigit():
            mt = self.registry.get("matter")
            n = mt.nodes.get(int(node)) if mt and mt.enabled() else None
            d = mt.device(n) if n else None
            if d and d["online"] and d["watts"] is not None:
                return d["watts"], now
        return None, 0.0

    def tick(self) -> None:
        """Follow one charge from start to end and decide, once, whether it's at home.

        Both sources lag by minutes, so "away" needs a home reading taken well after the
        car started, and any sign of home charging settles it as "home" for good.
        """
        with self.lock:
            now, d, before = time.time(), self.data or {}, json.dumps(self.saved.get("charge"))
            watts, at = self.home()
            if watts is not None and watts >= HOME_ON_W:
                self.home_hot = at
            fresh = d.get("seen") and now - d["seen"] < STALE_AFTER
            e = self.saved.get("charge")
            if d.get("status") == "charging" and fresh:
                if not e:
                    e = self.saved["charge"] = {"start": now, "from": d["battery"], "where": None}
                if self.home_hot > e["start"] - HOME_RECENT:
                    e["where"] = "home"
                elif e["where"] is None and watts is not None and at > e["start"] + HOME_SETTLE:
                    e["where"] = "away"
            elif e and (d.get("status") in ("plugged in", "unplugged") or (d and not fresh)):
                if e["where"] == "away":
                    self.saved["last"] = {**e, "end": now, "to": d.get("battery"), "lost": not fresh}
                self.saved["charge"] = None
            if json.dumps(self.saved.get("charge")) != before:
                self._save()

    # ---- screens -----------------------------------------------------------
    @staticmethod
    def _screen(label: str, headline: str, l1: str, l2: str) -> dict:
        return {"mode": "idle", "layout": "standard", "label": label, "accent": "#1565c0",
                "headline": headline, "headline_color": "#ffffff",
                "lines": [l1, l2], "line_colors": ["#90caf9", "#9a9a9a"]}

    @staticmethod
    def _took(secs: float) -> str:
        m = max(0, int(secs // 60))
        return f"{m // 60}h {m % 60:02d}m"

    def charging_screen(self, d: dict, start: float) -> dict:
        now = time.time()
        head = f"{d['battery']:.0f}%" if d["battery"] is not None else "Charging"
        if d["kw"]:
            head += f"  {d['kw']:.0f} kW"
        l1 = self._took(now - start) + " so far"
        if d["mins_left"]:
            l1 += f", {self._took(d['mins_left'] * 60)} left"
        l2 = f"Range {d['miles']} miles" if d["miles"] is not None else ""
        if now - d["seen"] > 900:  # say so when the car has gone quiet
            l2 = f"Car last reported {int((now - d['seen']) // 60)} min ago"
        return self._screen("CHARGING AWAY", head, l1, l2)

    def candidates(self, now) -> list[dict]:
        self.tick()
        e, last = self.saved.get("charge"), self.saved.get("last")
        s = None
        if e:
            s = self.charging_screen(self.data, e["start"]) if e["where"] == "away" and self.data else None
        elif last and not last["lost"] and time.time() - last["end"] < LAST_FOR:
            gain = f"From {last['from']:.0f}%" if last["from"] is not None else ""
            s = self._screen("CHARGED AWAY", f"{last['to']:.0f}%" if last["to"] is not None else "Finished",
                             "Took about " + self._took(last["end"] - last["start"]), gain)
        return [{"priority": 0, "key": "omoda-away", "screen": s}] if s else []

    def preview_screen(self, now):
        t = time.time()
        return self.charging_screen({"battery": 62, "kw": 48, "mins_left": 25, "miles": 140, "seen": t}, t - 1500), None
