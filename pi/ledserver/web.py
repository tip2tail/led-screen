"""HTTP server: the board's feed, the admin API and the admin page.

Routes
  GET  /screen                  board feed (device token)          LAN only
  GET  /device/firmware.bin     OTA image (device token)           LAN only
  POST /device/button           button held / let go (device token) LAN only
  GET  /healthz                 "ok" (no details, for monitoring)
  GET  /, /static/*             admin page and live viewer
  POST /api/login, /api/logout
  GET  /api/state               everything the admin page shows (session)
  GET  /api/live?seq=N          hold countdown, restart, test pattern: answers when it
                                changes, or after 20 s   (session)
  PUT  /api/settings            (session)
  POST /api/messages, DELETE /api/messages/<id>          (session)
  POST /api/backup/check        look in Google Drive now  (session)
  POST /api/backup/run          back up now               (session)
  POST /api/firmware?version=X  raw firmware.bin body    (session)

Security (see docs/remote-access.md):
  - Admin: scrypt-hashed password, random server-side session, HttpOnly +
    SameSite=Strict cookie (Secure when served over HTTPS), login throttling,
    and every write needs the X-LED header (cross-site pages can't send it).
  - Board: per-install device token, and only from private (LAN) addresses.
  - Strict CSP and no-frame headers on every response.
"""
from __future__ import annotations

import datetime as dt
import hmac
import ipaddress
import json
import mimetypes
import re
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__
from .access import AccessVerifier
from . import backup, eventlog, keys
from .eventlog import event
from .live import Live
from .modules import ascii_text, local_now

STATIC = Path(__file__).parent / "static"
SESSION_DAYS = 7
MAX_FIRMWARE = 8 * 1024 * 1024
LOGIN_WINDOW, LOGIN_MAX = 15 * 60, 8  # 8 failures per IP per 15 minutes

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class App:
    def __init__(self, store, scheduler, registry, trust_proxy: list[str]):
        self.store = store
        self.scheduler = scheduler
        self.registry = registry
        self.sessions: dict[str, float] = {}   # token -> expiry
        self.failures: dict[str, list[float]] = {}
        self.trust_proxy = [ipaddress.ip_network(n) for n in trust_proxy]
        self._access: AccessVerifier | None = None
        self.live = Live()
        self.board_online = False
        self.power_state = ""
        self.backup_state = ""
        self.backup_asked = {"check": 0.0, "run": 0.0}
        self.last_presence_log = 0.0
        self.seen_users: dict[str, float] = {}  # Access user -> last sign-in logged
        threading.Thread(target=self._watch_board, daemon=True).start()

    def _watch_board(self) -> None:
        while True:
            time.sleep(10)
            seen = self.store.device.get("last_seen", 0)
            if self.board_online and time.time() - seen > 30:
                self.board_online = False
                self.power_state = ""
                event("board", "Board offline (no poll for 30 s)", "warn")
            self.check_backup()

    def check_backup(self) -> None:
        # log changes only: one line when backups start failing, one when they recover
        b = backup.state()
        if b["state"] == self.backup_state:
            return
        was, self.backup_state = self.backup_state, b["state"]
        if b["state"] == "failed":
            event("server", f"Backup failed: {b['error']}", "error")
        elif b["state"] == "late":
            event("server", "No backup for more than 36 hours", "error")
        elif b["state"] == "problem":
            event("server", f"Backup check: {b['check']['error']}", "error")
        elif b["state"] == "ok" and was in ("failed", "late", "problem"):
            event("server", "Backup working again")

    def health_events(self, old: dict, new: dict) -> None:
        # log changes of state only, so a fault is one line, not one a poll
        def changed(key):
            return old.get(key) != new.get(key)
        if new["panel"] == "failed" and changed("panel"):
            event("board", "Panel driver failed to start (memory or wiring): nothing is being drawn", "error")
        if changed("sensor") and old:
            msgs = {"uart ok": "Presence sensor connected", "uart no data": "Presence sensor not answering (check its TX/RX wires and 5 V)"}
            if new["sensor"] in msgs:
                event("board", msgs[new["sensor"]], "info" if new["sensor"] == "uart ok" else "warn")
        if new["sensor_fw"] and changed("sensor_fw"):
            event("board", f"Presence sensor firmware {new['sensor_fw']}")
        state = power_state(new)
        if state != self.power_state and state:
            self.power_state = state
            level = "info" if state == "ok" else "warn"
            text = {"ok": "Panel power OK", "low": f"Panel supply low: {new['power']}",
                    "dark": f"Panels drawing almost no current ({new['power']}) while they should be lit",
                    "nosense": "Power monitor can't see the 5 V: check the wire to its V+ terminal",
                    "missing": "Power monitor not answering (check SDA/SCL and its power)"}[state]
            event("board", text, level)

    def board_polled(self, new: dict) -> None:
        old = self.store.device
        # frames per second since the last poll: proof the board is still drawing
        try:
            dt_ = new["last_seen"] - old["last_seen"]
            new["fps"] = round((int(new["frames"]) - int(old["frames"])) / dt_, 1) if dt_ > 0 else old.get("fps")
        except (KeyError, ValueError, TypeError):
            new["fps"] = None
        new["power_v"], new["power_a"] = parse_power(new.get("power", ""))
        self.health_events(old, new)
        if not self.board_online:
            self.board_online = True
            gap = time.time() - old["last_seen"] if old else 0
            event("board", f"Board online at {new['ip']}, firmware {new['fw'] or '?'}"
                  + (f" (after {int(gap // 60)} min away)" if gap > 60 else ""))
        m = re.fullmatch(r"(wifi|pi) (\d{1,9})", new.pop("outage", ""))
        if m:
            secs = int(m.group(2))
            event("board", ("The board had no Wi-Fi" if m.group(1) == "wifi" else "The board had Wi-Fi but no answer from the Pi")
                  + f" for {f'{secs // 60} min' if secs >= 90 else f'{secs} s'}", "warn")
        if not old:
            return
        if old.get("fw") and new["fw"] and new["fw"] != old["fw"]:
            event("board", f"Firmware changed {old['fw']} -> {new['fw']}")
        try:
            if int(new["uptime"] or 0) < int(old.get("uptime") or 0):
                event("board", "Board restarted", "warn")
        except ValueError:
            pass
        if new["ota"] and new["ota"] != old.get("ota"):
            event("board", f"Update: {new['ota']}", "warn" if "fail" in new["ota"].lower() else "info")
        if new["presence"] and time.time() - self.last_presence_log > 600:
            self.last_presence_log = time.time()
            event("board", "Presence sensor: someone there")

    def access(self) -> AccessVerifier | None:
        # Cloudflare Access settings live in auth.json (sudo led-display set-access)
        team, aud = self.store.access_config()
        if not (team and aud):
            return None
        if not self._access or (self._access.team, self._access.aud) != (team.lower(), aud):
            self._access = AccessVerifier(team, aud)
        return self._access


SECRET_KEYS = ("token", "password")


def changed_keys(a, b, prefix="") -> list[str]:
    # names of changed settings, e.g. night.start; values only where harmless
    out = []
    for k in sorted(set(a) | set(b)) if isinstance(a, dict) and isinstance(b, dict) else []:
        x, y, name = a.get(k), b.get(k), f"{prefix}{k}"
        if isinstance(x, dict) and isinstance(y, dict):
            out += changed_keys(x, y, name + ".")
        elif x != y:
            if isinstance(y, (list, dict)) or any(s in k for s in SECRET_KEYS):
                out.append(name)
            else:
                out.append(f"{name} {x} -> {y}")
    return out


def power_state(d: dict) -> str:
    if not d.get("power"):
        return ""
    if d["power"] == "no answer":
        return "missing"
    v, a = d.get("power_v"), d.get("power_a")
    if v is None:
        return ""
    if v < 1:  # the board runs from the same 5 V, so this is the sense wire, not the supply
        return "nosense"
    if v < 4.6:
        return "low"
    try:
        lit = d.get("panel") == "ok" and int(d.get("brightness") or 0) > 0
    except ValueError:
        lit = False
    if lit and a is not None and a < 0.1:
        return "dark"
    return "ok"


def parse_power(s: str) -> tuple[float | None, float | None]:
    m = re.fullmatch(r"([\d.]+)V (-?[\d.]+)A", s or "")
    return (float(m.group(1)), float(m.group(2))) if m else (None, None)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "led-display"
        sys_version = ""

        # ---- plumbing ---------------------------------------------------------
        def log_message(self, fmt, *args):  # quieter: skip the board's polls
            if not self.path.startswith("/screen"):
                super().log_message(fmt, *args)

        def peer(self) -> ipaddress._BaseAddress:
            return ipaddress.ip_address(self.client_address[0].split("%")[0])

        def from_trusted_proxy(self) -> bool:
            p = self.peer()
            return any(p in n for n in app.trust_proxy)

        def client_ip(self) -> str:
            if self.from_trusted_proxy():
                fwd = self.headers.get("X-Forwarded-For", "")
                if fwd:
                    return fwd.split(",")[0].strip()
            return str(self.peer())

        def is_https(self) -> bool:
            return self.from_trusted_proxy() and self.headers.get("X-Forwarded-Proto", "") == "https"

        def is_lan(self) -> bool:
            if self.from_trusted_proxy() and self.headers.get("X-Forwarded-For"):
                return False  # came in through the reverse proxy: treat as internet
            p = self.peer()
            if isinstance(p, ipaddress.IPv6Address) and p.ipv4_mapped:
                p = p.ipv4_mapped
            return p.is_private or p.is_loopback

        def send(self, code: int, body: bytes | str | dict | list = b"", ctype: str | None = None,
                 headers: dict | None = None):
            if isinstance(body, (dict, list)):
                body, ctype = json.dumps(body).encode(), "application/json"
            elif isinstance(body, str):
                body = body.encode()
            self.send_response(code)
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            if self.is_https():
                self.send_header("Strict-Transport-Security", "max-age=31536000")
            self.send_header("Cache-Control", "no-store")
            if ctype:
                self.send_header("Content-Type", ctype)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def body(self, limit: int = 64 * 1024) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > limit:
                raise ValueError("too large")
            return self.rfile.read(n) if n else b""

        def json_body(self) -> dict:
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                raise ValueError("expected JSON")
            return json.loads(self.body() or b"{}")

        # ---- auth -------------------------------------------------------------
        def session_token(self) -> str | None:
            for part in self.headers.get("Cookie", "").split(";"):
                k, _, v = part.strip().partition("=")
                if k == "led_session":
                    return v
            return None

        def via_proxy(self) -> bool:
            return self.from_trusted_proxy() and bool(self.headers.get("X-Forwarded-For"))

        def access_user(self) -> str | None:
            # Through the tunnel with Cloudflare Access set up: Access is the login.
            acc = app.access()
            if not (acc and self.via_proxy()):
                return None
            claims = acc.verify(self.headers.get("Cf-Access-Jwt-Assertion", ""))
            return (claims.get("email") or "Cloudflare Access user") if claims else None

        def who(self) -> str:
            u = self.access_user() if (app.access() and self.via_proxy()) else None
            return f"{u} via Cloudflare" if u else f"password, {self.client_ip()}"

        def logged_in(self) -> bool:
            if app.access() and self.via_proxy():
                # Remote requests must carry a valid Access token; no password fallback.
                u = self.access_user()
                if u and time.time() - app.seen_users.get(u, 0) > 12 * 3600:
                    event("activity", "Signed in", who=f"{u} via Cloudflare, {self.client_ip()}")
                app.seen_users[u or ""] = time.time()
                return u is not None
            t = self.session_token()
            exp = app.sessions.get(t or "")
            if exp and exp > time.time():
                return True
            if t:
                app.sessions.pop(t, None)
            return False

        def device_ok(self) -> bool:
            if not self.is_lan():
                return False
            tok = ""
            auth = self.headers.get("Authorization", "")
            if auth.startswith("Bearer "):
                tok = auth[7:]
            else:
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                tok = q.get("token", [""])[0]
            return bool(tok) and hmac.compare_digest(tok, app.store.device_token())

        def cookie(self, value: str, max_age: int) -> str:
            c = f"led_session={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"
            return c + ("; Secure" if self.is_https() else "")

        def throttled(self) -> bool:
            ip, now = self.client_ip(), time.time()
            recent = [t for t in app.failures.get(ip, []) if now - t < LOGIN_WINDOW]
            app.failures[ip] = recent
            return len(recent) >= LOGIN_MAX

        # ---- routes -------------------------------------------------------------
        def via_proxy_plain_http(self) -> bool:
            # Through the tunnel over plain http: send them to https before any
            # password or cookie can cross the internet unencrypted.
            if (self.from_trusted_proxy() and self.headers.get("X-Forwarded-For")
                    and self.headers.get("X-Forwarded-Proto", "https") != "https"):
                host = self.headers.get("Host", "")
                if not re.fullmatch(r"[A-Za-z0-9.-]+(:\d+)?", host):
                    self.send(400, {"error": "bad host"})
                    return True
                self.send(301, b"", headers={"Location": f"https://{host}{self.path}"})
                return True
            return False

        def parse_request(self) -> bool:
            if not super().parse_request():
                return False
            return not self.via_proxy_plain_http()

        def do_HEAD(self):
            self.do_GET()

        def do_GET(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/screen":
                return self.device_screen()
            if path == "/device/firmware.bin":
                return self.device_firmware()
            if path == "/healthz":
                return self.send(200, "ok", "text/plain")
            if path == "/":
                return self.static("index.html")
            if path in ("/manifest.webmanifest", "/sw.js"):  # at the root, so the app's scope is the whole admin
                return self.static(path[1:])
            if path == "/favicon.ico":
                return self.static("icons/icon-32.png")
            if path.startswith("/static/"):
                return self.static(path[len("/static/"):])
            if path == "/api/state":
                if not self.logged_in():
                    if app.access() and self.via_proxy():
                        return self.send(401, {"error": "Cloudflare Access sign-in missing or expired. Reload the page.", "access": True})
                    return self.send(401, {"error": "login", "setup": not app.store.has_password()})
                return self.send(200, self.state())
            if path == "/api/live":
                if not self.logged_in():
                    return self.send(401, {"error": "login"})
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                try:
                    seq = int(q.get("seq", ["-1"])[0])
                except ValueError:
                    return self.send(400, {"error": "seq"})
                return self.send(200, app.live.wait(seq, 20))
            if path.startswith("/t/"):
                return self.shared_track(path)
            if path == "/track":  # the same page for a signed-in admin
                return self.static_track(shared=False)
            if path == "/api/track":
                if not self.logged_in():
                    return self.send(401, {"error": "login"})
                m = app.registry.get("flights")
                view = m.track_view(local_now()) if m and m.enabled() else None
                return self.send(200, {"flight": view})
            if path == "/api/devices":  # smart devices for the Devices tab, with their state now
                if not self.logged_in():
                    return self.send(401, {"error": "login"})
                out, errors = [], []
                if "matter" in app.registry and app.registry["matter"].ws:
                    out += app.registry["matter"].control_list()
                tm = app.registry.get("tuya")
                if tm and tm.enabled():
                    try:
                        out += tm.controls.list()
                    except Exception as e:
                        errors.append(f"Smart Life: {e}")
                rooms = app.store._load("rooms.json")
                for d in out:  # a room set here wins; else the Smart Life app's room
                    d["room"] = rooms.get(f"{d['source']}:{d['id']}", d.pop("app_room", ""))
                return self.send(200, {"devices": out, "errors": errors})
            if path == "/api/stations":  # [[code, name], ...] for the trains card's search
                if not self.logged_in():
                    return self.send(401, {"error": "login"})
                try:
                    return self.send(200, json.loads((app.store.dir / "stations.json").read_text()))
                except (OSError, ValueError):
                    return self.send(200, [])
            if path == "/api/logs":
                if not self.logged_in():
                    return self.send(401, {"error": "login"})
                q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                kind = q.get("kind", ["server"])[0]
                if kind not in eventlog.KEEP_DAYS:
                    return self.send(400, {"error": "kind"})
                return self.send(200, {"kind": kind, "keep_days": eventlog.KEEP_DAYS[kind],
                                       "events": eventlog.log.get(kind, q.get("level", ["info"])[0]) if eventlog.log else []})
            self.send(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlsplit(self.path).path
            if path == "/api/login":
                return self.login()
            if path == "/device/button":
                return self.device_button()
            if not self.write_allowed():
                return
            if path == "/api/logout":
                event("activity", "Logged out", who=self.who())
                app.seen_users.pop(self.access_user() or "", None)
                app.sessions.pop(self.session_token() or "", None)
                return self.send(200, {"ok": True}, headers={"Set-Cookie": self.cookie("", 0)})
            if path == "/api/messages":
                return self.add_message()
            if path == "/api/firmware":
                return self.upload_firmware()
            if path == "/api/preview":
                return self.preview()
            if path == "/api/keys/test":
                try:
                    name = str(self.json_body()["name"])
                except (KeyError, ValueError, TypeError):
                    return self.send(400, {"error": "bad request"})
                if name not in keys.KEYS:
                    return self.send(400, {"error": "unknown key"})
                if name in ("tuya_id", "tuya_secret"):
                    from . import tuya
                    ok, msg = tuya.test(app.store.get_key("tuya_id"), app.store.get_key("tuya_secret"),
                                        app.store.get_settings()["modules"]["tuya"].get("region", "eu"))
                    if not (app.store.get_key("tuya_id") and app.store.get_key("tuya_secret")):
                        ok, msg = False, "save both the Access ID and the Access Secret first"
                else:
                    ok, msg = keys.test(name, app.store.get_key(name))
                event("activity", f"API key {keys.KEYS[name]['label']} tested: {msg}", "info" if ok else "warn", who=self.who())
                return self.send(200, {"ok": ok, "message": msg})
            if path == "/api/devices":
                # {"source": "tuya"|"matter", "id": "...", "action": "on"|"off"|"bright"|"open"|"close"|"stop", "value": n}
                try:
                    b = self.json_body()
                    src, did, action = str(b["source"]), str(b["id"]), str(b["action"])
                except (KeyError, ValueError, TypeError, AttributeError):
                    return self.send(400, {"error": "bad request"})
                if action == "room":  # {"action": "room", "value": "Living room"}; empty clears it
                    if src not in ("tuya", "matter") or len(did) > 64:
                        return self.send(400, {"error": "bad request"})
                    rooms = app.store._load("rooms.json")
                    room = ascii_text(str(b.get("value") or "")).strip()[:30]
                    if room:
                        rooms[f"{src}:{did}"] = room
                    else:
                        rooms.pop(f"{src}:{did}", None)
                    app.store._save("rooms.json", rooms)
                    return self.send(200, {"ok": True})
                try:
                    if src == "tuya" and "tuya" in app.registry and app.registry["tuya"].enabled():
                        app.registry["tuya"].controls.act(did, action, b.get("value"))
                        name = next((d["name"] for d in app.registry["tuya"].list if d["id"] == did), did)
                    elif src == "matter" and "matter" in app.registry and app.registry["matter"].ws:
                        app.registry["matter"].act(int(did), action, b.get("value"))
                        name = app.registry["matter"].device(app.registry["matter"].nodes[int(did)])["name"]
                    else:
                        return self.send(400, {"error": "that source isn't set up"})
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                except Exception as e:
                    msg = str(e)
                    if "permission" in msg.lower() or "1106" in msg:
                        msg += ": the Smart Life link may be read-only (see the Devices tab note)"
                    return self.send(502, {"error": msg})
                event("activity", f"Device {ascii_text(name)}: {action}" + (f" {b.get('value')}" if action == "bright" else ""), who=self.who())
                return self.send(200, {"ok": True})
            if path == "/api/omoda":
                # {"action": "login", "email": "...", "password": "..."} | {"action": "logout"}; the password isn't kept
                car = app.registry.get("omoda")
                try:
                    b = self.json_body()
                    action, email, pw = str(b["action"]), str(b.get("email", "")).strip(), str(b.get("password", ""))
                except (KeyError, ValueError, TypeError, AttributeError):
                    return self.send(400, {"error": "bad request"})
                if not car or action not in ("login", "logout"):
                    return self.send(400, {"error": "bad request"})
                if action == "logout":
                    car.logout()
                    event("activity", "Omoda account removed", who=self.who())
                    return self.send(200, car.summary())
                if not re.fullmatch(r"[^@\s]{1,100}@[^@\s]{1,150}", email) or not 0 < len(pw) <= 200:
                    return self.send(400, {"error": "type the account's email and password"})
                try:
                    out = car.login(email, pw)
                except Exception as e:  # our own wording only: these never contain the login
                    event("activity", "Omoda sign-in failed", "warn", who=self.who())
                    return self.send(502, {"error": str(e) if isinstance(e, RuntimeError) else "sign-in failed: try again later"})
                event("activity", "Omoda account signed in", who=self.who())
                return self.send(200, out)
            if path == "/api/matter":
                # {"action": "pair", "code": "..."} | {"action": "rename", "node": 1, "name": "Lounge"} | {"action": "remove", "node": 1}
                mt = app.registry.get("matter")
                try:
                    b = self.json_body()
                    action = str(b.get("action", ""))
                except (ValueError, AttributeError):
                    return self.send(400, {"error": "bad request"})
                if not mt or not mt.enabled():
                    return self.send(400, {"error": "Switch the Matter card on and save first"})
                try:
                    if action == "pair":
                        code = str(b.get("code", "")).strip()
                        if not (code.upper().startswith("MT:") or 11 <= sum(ch.isdigit() for ch in code) <= 21):
                            return self.send(400, {"error": "That doesn't look like a Matter pairing code (11 or 21 digits, or MT:...)"})
                        name = ascii_text(str(b.get("name", ""))).strip()[:24]
                        room = ascii_text(str(b.get("room", ""))).strip()[:30]
                        who = self.who()
                        event("activity", "Matter pairing queued" + (f": {name}" if name else ""), who=who)  # never log the code

                        def done(job, r, who=who, room=room):
                            if room:
                                rooms = app.store._load("rooms.json")
                                rooms[f"matter:{r['node_id']}"] = room
                                app.store._save("rooms.json", rooms)
                            event("activity", f"Matter device paired: {job['message']}", who=who)
                        jid = mt.queue_pair(code, name, room, done)
                        return self.send(200, {"ok": True, "job": jid})
                    node = int(b.get("node"))
                    if action == "rename":
                        mt.rename(node, ascii_text(str(b.get("name", ""))).strip())
                        return self.send(200, {"ok": True})
                    if action == "remove":
                        mt.remove(node)
                        event("activity", f"Matter device {node} removed", who=self.who())
                        return self.send(200, {"ok": True})
                except (TypeError, ValueError):
                    return self.send(400, {"error": "bad request"})
                except Exception as e:
                    return self.send(502, {"error": f"Matter: {e}"})
                return self.send(400, {"error": "unknown action"})
            if path == "/api/rotation":
                # {"action": "prev" | "next" | "pause" | "resume"}
                try:
                    action = str(self.json_body().get("action", ""))
                except (ValueError, AttributeError):
                    return self.send(400, {"error": "bad request"})
                if action not in ("prev", "next", "pause", "resume"):
                    return self.send(400, {"error": "action must be prev, next, pause or resume"})
                sch = app.scheduler
                if action in ("prev", "next"):
                    sch.step(-1 if action == "prev" else 1)
                else:
                    sch.pause(action == "pause")
                sch.current()
                event("activity", {"prev": "Previous screen", "next": "Next screen", "pause": "Rotation paused",
                                   "resume": "Rotation resumed"}[action], who=self.who())
                return self.send(200, {"ok": True, "paused": sch.paused, "key": app.store.current.get("key")})
            if path == "/api/share":
                # {"action": "create"} -> a link for the next flight, valid until 6 h after landing
                # {"action": "stop"} -> switch every link off
                try:
                    action = str(self.json_body().get("action", "create"))
                except (ValueError, AttributeError):
                    return self.send(400, {"error": "bad request"})
                if action == "stop":
                    app.store.remove_shares()
                    event("activity", "Flight tracking links switched off", who=self.who())
                    return self.send(200, {"ok": True})
                m = app.registry.get("flights")
                up = m.upcoming(local_now()) if m else []
                if not up:
                    return self.send(400, {"error": "No flight coming up: add one and press Save first"})
                f = up[0]
                ck = m.cache_key(f)
                token = app.store.add_share(ck, (f["arrive"] + dt.timedelta(hours=6)).timestamp())
                event("activity", f"Flight tracking link made for {f.get('flight', '').upper()}", who=self.who())
                return self.send(200, {"path": "/t/" + token, "expires": (f["arrive"] + dt.timedelta(hours=6)).timestamp()})
            if path in ("/api/backup/check", "/api/backup/run"):  # systemd sees the request and does it as root
                what = path.rsplit("/", 1)[1]
                if time.time() - app.backup_asked[what] < (5 if what == "check" else 30):
                    return self.send(429, {"error": "only just asked: give it half a minute"})
                app.backup_asked[what] = time.time()
                backup.request(app.store.dir, what)
                if what == "run":
                    event("activity", "Backup asked for", who=self.who())
                return self.send(200, {"ok": True})
            if path == "/api/test-pattern":
                try:
                    secs = max(5, min(120, int(self.json_body().get("seconds", 15))))
                except (ValueError, TypeError):
                    return self.send(400, {"error": "seconds"})
                app.store.test = {"id": secrets.token_hex(4), "seconds": secs, "until": time.time() + secs + 10}
                event("activity", f"Test pattern for {secs} s", who=self.who())
                return self.send(200, {"ok": True, "seconds": secs})
            self.send(404, {"error": "not found"})

        def do_PUT(self):
            if not self.write_allowed():
                return
            if urllib.parse.urlsplit(self.path).path == "/api/keys":
                # {"name": "aerodatabox", "value": "..."}; an empty value removes the key
                try:
                    b = self.json_body()
                    name, value = str(b["name"]), str(b.get("value", "")).strip()
                except (KeyError, ValueError, TypeError):
                    return self.send(400, {"error": "bad request"})
                if name not in keys.KEYS or len(value) > 500 or any(c.isspace() for c in value):
                    return self.send(400, {"error": "unknown key or bad value"})
                app.store.set_key(name, value)
                event("activity", f"API key {keys.KEYS[name]['label']} " + ("saved" if value else "removed"), who=self.who())
                mod = app.registry.get(keys.KEYS[name]["module"])
                if mod:
                    mod.refresh_soon()
                return self.send(200, keys.status(app.store)[name])
            if urllib.parse.urlsplit(self.path).path == "/api/settings":
                try:
                    new = self.json_body()
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                before = app.store.get_settings()
                settings = app.store.update_settings(new)
                changed = changed_keys(before, settings)
                if changed:
                    event("activity", "Settings changed: " + ", ".join(changed), who=self.who())
                for m in app.registry.values():
                    m.refresh_soon()
                return self.send(200, settings)
            self.send(404, {"error": "not found"})

        def do_DELETE(self):
            if not self.write_allowed():
                return
            m = re.fullmatch(r"/api/messages/([0-9a-f]{8})", urllib.parse.urlsplit(self.path).path)
            if m:
                app.store.delete_message(m.group(1))
                event("activity", "Message removed", who=self.who())
                return self.send(200, {"ok": True})
            self.send(404, {"error": "not found"})

        def write_allowed(self) -> bool:
            # The custom header can't be sent cross-site without a CORS preflight,
            # which we never approve: a cheap, solid CSRF guard on top of SameSite.
            if self.headers.get("X-LED") != "1":
                self.send(403, {"error": "missing X-LED header"})
                return False
            if not self.logged_in():
                self.send(401, {"error": "login"})
                return False
            return True

        # ---- handlers -------------------------------------------------------------
        def device_screen(self):
            if not self.device_ok():
                return self.send(403, {"error": "device token required"})
            h = self.headers
            button = h.get("X-Device-Button")
            if button is not None:
                last = app.store.device.get("button")
                if last is not None and button != last:  # a short press: next screen, and wake
                    app.scheduler.step(1)
                    app.store.last_presence = time.time()
                    event("activity", "Case button pressed: next screen", who="board")
            presence = h.get("X-Device-Presence") == "1"
            if presence:
                app.store.last_presence = time.time()
            dev = {
                "ip": str(self.peer()), "last_seen": time.time(),
                "fw": h.get("X-Device-Fw", ""), "rssi": h.get("X-Device-Rssi", ""),
                "uptime": h.get("X-Device-Uptime", ""), "heap": h.get("X-Device-Heap", ""),
                "presence_sensor": h.get("X-Device-Presence", "") != "",
                "presence": presence, "last_presence": app.store.last_presence,
                "button": button,
                "ota": h.get("X-Device-Ota", ""), "outage": h.get("X-Device-Outage", ""),
                "panel": h.get("X-Device-Panel", ""), "panel_size": h.get("X-Device-Panel-Size", ""),
                "frames": h.get("X-Device-Frames", ""), "brightness": h.get("X-Device-Brightness", ""),
                "psram": h.get("X-Device-Psram", ""), "test": h.get("X-Device-Test", "") == "on",
                "power": h.get("X-Device-Power", ""),
                "sensor": h.get("X-Device-Sensor", ""), "sensor_fw": h.get("X-Device-Sensor-Fw", ""),
                "target": h.get("X-Device-Target", ""), "target_cm": h.get("X-Device-Target-Cm", ""),
                "target_energy": h.get("X-Device-Target-Energy", ""),
            }
            try:
                restarted = int(dev["uptime"] or 0) < int(app.store.device.get("uptime") or 0)
            except ValueError:
                restarted = False
            app.board_polled(dev)
            app.store.device = dev
            feed = app.scheduler.current()
            app.live.polled(restarted, feed["device"].get("test_id", ""), feed["device"].get("test_seconds", 0))
            self.send(200, feed)

        def device_button(self):
            # X-Device-Hold: down | up | restart | setup, sent as it happens
            if not self.device_ok():
                return self.send(403, {"error": "device token required"})
            state = self.headers.get("X-Device-Hold", "")
            try:
                held = max(0, min(60000, int(self.headers.get("X-Device-Held-Ms", "0"))))
            except ValueError:
                held = 0
            hotspot = self.headers.get("X-Device-Hotspot-Password", "")
            if not re.fullmatch(r"\d{8}", hotspot):
                hotspot = ""
            if not app.live.button(state, held, self.headers.get("X-Device-Wifi-Setup") == "1", hotspot):
                return self.send(400, {"error": "X-Device-Hold"})
            if state in ("restart", "setup"):
                event("board", "Case button held: " + ("restarting" if state == "restart" else "Wi-Fi setup"))
            self.send(200, {"ok": True})

        def device_firmware(self):
            if not self.device_ok():
                return self.send(403, {"error": "device token required"})
            p = app.store.firmware_path()
            if not p.exists():
                return self.send(404, {"error": "no firmware"})
            self.send(200, p.read_bytes(), "application/octet-stream")

        def shared_track(self, path: str):
            # Family share links: /t/<token> (page), /t/<token>/data (JSON) and
            # /t/static/<file> (the few public files the page needs). This is the
            # only part of the site Cloudflare Access lets through without a sign-in.
            parts = path.split("/")[2:]
            if parts[:2] == ["static", "icons"] and len(parts) == 3:
                if parts[2] not in ("icon.svg", "icon-16.png", "icon-32.png", "apple-touch-icon.png"):
                    return self.send(404, {"error": "not found"})
                return self.static("icons/" + parts[2])
            if parts[:1] == ["static"] and len(parts) == 2:
                if parts[1] not in ("style.css", "viewer.js", "track.js", "screens.wasm"):
                    return self.send(404, {"error": "not found"})
                return self.static(parts[1])
            token = parts[0] if parts else ""
            share = app.store.shares().get(token) if token else None
            if not share:
                return self.send(404, {"error": "expired"}) if parts[1:] == ["data"] else self.static_track(shared=True)
            if parts[1:] == ["data"]:
                m = app.registry.get("flights")
                view = m.track_view(local_now(), only=share["flight"]) if m else None
                return self.send(200, {"flight": view})
            if len(parts) == 1:
                return self.static_track(shared=True)
            return self.send(404, {"error": "not found"})

        def static_track(self, shared: bool):
            html = (STATIC / "track.html").read_text(encoding="utf-8")
            if shared:
                html = html.replace('"/static/', '"/t/static/')
            self.send(200, html, "text/html; charset=utf-8", headers={"X-Robots-Tag": "noindex", "Referrer-Policy": "no-referrer"})

        def static(self, name: str):
            p = (STATIC / name).resolve()
            if STATIC.resolve() not in p.parents or not p.is_file():
                return self.send(404, {"error": "not found"})
            ctype = {".js": "text/javascript", ".wasm": "application/wasm", ".css": "text/css",
                     ".html": "text/html; charset=utf-8", ".webmanifest": "application/manifest+json", ".svg": "image/svg+xml"}.get(p.suffix) or mimetypes.guess_type(p.name)[0]
            self.send(200, p.read_bytes(), ctype)

        def login(self):
            if self.headers.get("X-LED") != "1":
                return self.send(403, {"error": "missing X-LED header"})
            if app.access() and self.via_proxy():
                return self.send(403, {"error": "Through screen.markyoung.my, Cloudflare Access is the login."})
            if self.throttled():
                event("activity", "Sign-in blocked: too many wrong passwords", "warn", who=self.client_ip())
                return self.send(429, {"error": "Too many attempts. Try again in 15 minutes."})
            try:
                pw = str(self.json_body().get("password", ""))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            if not app.store.has_password():
                return self.send(403, {"error": "No password set. On the Pi run: led-display set-password"})
            if not app.store.check_password(pw):
                app.failures.setdefault(self.client_ip(), []).append(time.time())
                event("activity", "Wrong password", "warn", who=self.client_ip())
                time.sleep(1)
                return self.send(401, {"error": "Wrong password"})
            tok = secrets.token_urlsafe(32)
            app.sessions[tok] = time.time() + SESSION_DAYS * 86400
            event("activity", "Signed in", who=f"password, {self.client_ip()}")
            self.send(200, {"ok": True}, headers={"Set-Cookie": self.cookie(tok, SESSION_DAYS * 86400)})

        def add_message(self):
            try:
                b = self.json_body()
                text = str(b["text"]).strip()[:95]
                if not text:
                    raise ValueError("empty message")
                color = str(b.get("color") or "#ffffff")
                if not re.fullmatch(r"#?[0-9a-fA-F]{3}([0-9a-fA-F]{3})?", color):
                    raise ValueError("bad colour")
                m = app.store.add_message(text, color, float(b.get("minutes", 10)), bool(b.get("alert")))
            except (KeyError, ValueError, TypeError) as e:
                return self.send(400, {"error": str(e)})
            event("activity", f"Message sent: {text}" + (" (alert)" if m["alert"] else ""), who=self.who())
            self.send(200, m)

        def preview(self):
            # Show a screen on the board for a while, e.g. the bin reminder, to check it.
            try:
                b = self.json_body()
                key = str(b.get("key", ""))
                secs = max(5, min(120, int(b.get("seconds", 30))))
            except (ValueError, TypeError):
                return self.send(400, {"error": "bad request"})
            if key == "stop":
                app.store.preview = {}
                return self.send(200, {"ok": True})
            if key == "bins":
                bins = app.registry.get("bins")
                up = bins.upcoming(dt.date.today()) if bins else []
                if not up:
                    return self.send(400, {"error": "No collections set up yet"})
                day = dt.date.fromisoformat(up[0]["date"])
                screen = bins.screen(up[0]["bins"], bins.when_label(day, dt.date.today()))
            elif key == "trains" and "trains" in app.registry:
                screen = app.registry["trains"].screen(local_now())
                if not screen:
                    tm = app.registry["trains"]
                    why = ("Trains is switched off" if not tm.enabled() else
                           f"Nothing calling at {(tm.data or {}).get('station', 'the station')} in the next 2 hours" if tm.data else "Not loaded yet: give it a few seconds")
                    return self.send(400, {"error": why})
            elif key in ("flights", "holidays") and key in app.registry:
                m = app.registry[key]
                now = local_now()
                if key == "flights":
                    up = m.upcoming(now)
                    screen = m.screen(up[0], now) if up else None
                else:
                    up = m.upcoming(now.date())
                    screen = m.screen(up[0], now.date()) if up else None
                if not screen:
                    return self.send(400, {"error": "Nothing coming up: add one and press Save first"})
            elif key == "planes-overhead" and "planes" in app.registry:
                screen, why = app.registry["planes"].preview_overhead(local_now())
            elif key in app.registry and hasattr(app.registry[key], "preview_screen"):
                screen, why = app.registry[key].preview_screen(local_now())
                if not screen:
                    return self.send(400, {"error": why})
            else:
                return self.send(400, {"error": "unknown screen"})
            pages = screen if isinstance(screen, list) else [screen]  # several pages flip, as they do live
            screen = pages[0]
            app.store.preview = {"key": key, "screen": screen, "pages": pages, "at": time.time(), "until": time.time() + secs}
            event("activity", f"Preview of {key} on the display for {secs} s", who=self.who())
            self.send(200, {"ok": True, "seconds": secs, "screen": screen})

        def upload_firmware(self):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            version = q.get("version", [""])[0].strip()
            if not re.fullmatch(r"[0-9A-Za-z._-]{1,32}", version):
                return self.send(400, {"error": "version: letters, digits, dots, dashes (max 32)"})
            try:
                data = self.body(MAX_FIRMWARE)
            except ValueError:
                return self.send(413, {"error": "firmware too large"})
            if len(data) < 1024 or data[0] != 0xE9:
                return self.send(400, {"error": "not an ESP32 firmware image (.pio/build/esp32s3/firmware.bin)"})
            event("activity", f"Firmware {version} uploaded ({len(data) // 1024} KB)", who=self.who())
            self.send(200, app.store.save_firmware(version, data))

        def state(self) -> dict:
            feed = app.scheduler.current()
            cur = app.store.current
            return {
                "server": {"version": __version__, "uptime": time.time() - app.store.started},
                "auth": {"method": "access", "user": self.access_user()} if (app.access() and self.via_proxy())
                        else {"method": "password"},
                "feed": feed, "key": cur.get("key"), "night": cur.get("night"),
                "rotation": {"paused": app.scheduler.paused, "count": len(app.scheduler.idle_keys),
                             "period": app.store.get_settings()["display"]["rotate_seconds"],
                             "left": max(0, app.store.get_settings()["display"]["rotate_seconds"]
                                         - (time.time() - app.scheduler.changed_at))},
                "settings": app.store.get_settings(),
                "messages": app.store.active_messages(),
                "device": app.store.device,
                "modules": app.store.module_status,
                "backup": backup.state(),
                "bins_upcoming": app.registry["bins"].upcoming(dt.date.today()) if "bins" in app.registry else [],
                "keys": keys.status(app.store),
                "trains": app.registry["trains"].summary() if "trains" in app.registry else {},
                "extra": {
                    "aurora": (app.registry["aurora"].data or {}).get("level") if "aurora" in app.registry else None,
                    "warnings": [{"level": w["level"], "hazard": w["hazard"], "valid": w["valid"]}
                                 for w in (app.registry["warnings"].data or {}).get("warnings", [])] if "warnings" in app.registry else [],
                    "football": app.registry["football"].summary(local_now()) if "football" in app.registry else [],
                    "darts": app.registry["darts"].summary(local_now()) if "darts" in app.registry else [],
                    "matter": app.registry["matter"].devices() if "matter" in app.registry else [],
                    "ev": app.registry["matter"].ev_state() if "matter" in app.registry else {},
                    "tuya": {"devices": app.registry["tuya"].list, "readings": app.registry["tuya"].readings,
                             "calls": (app.registry["tuya"].data or {}).get("calls", 0)} if "tuya" in app.registry else {},
                    "omoda": app.registry["omoda"].summary() if "omoda" in app.registry else {},
                    "matter_connected": bool("matter" in app.registry and app.registry["matter"].ws),
                    "matter_jobs": [{k: j[k] for k in ("id", "label", "room", "status", "message")} for j in app.registry["matter"].jobs] if "matter" in app.registry else [],
                    "planes_recent": [f"{time.strftime('%a %H:%M', time.localtime(r['at']))}  " + " ".join(
                                          x for x in ((r.get("who") or {}).get("airline"), r["call"], r["type"], r["route"]) if x)
                                      for r in (app.registry["planes"].recent if "planes" in app.registry else [])[:5]],
                },
                "flights_usage": app.registry["flights"].usage() if "flights" in app.registry else {},
                "shares": [{"path": "/t/" + k, "flight": v["flight"], "expires": v["expires"]} for k, v in app.store.shares().items()],
                "flights": [{"flight": f.get("flight"), "date": f.get("date"), "info": f["info"]}
                            for f in app.registry["flights"].upcoming(local_now())] if "flights" in app.registry else [],
                "airports": [a for a in (app.registry["airports"].data or []) if a["ident"] != "EGPH"][:3]
                            if "airports" in app.registry else [],
                "preview": app.store.preview if app.store.preview.get("until", 0) > time.time() else None,
                "firmware": app.store.firmware_meta(),
                "now": time.time(),
            }

    return Handler


def serve(app: App, host: str, port: int):
    httpd = ThreadingHTTPServer((host, port), make_handler(app))
    httpd.daemon_threads = True
    print(f"led-display listening on http://{host}:{port}/", flush=True)
    httpd.serve_forever()
