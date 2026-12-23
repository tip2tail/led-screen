"""Matter devices, through the matter.js server running on this Pi (localhost:5580).

The Pi is a second Matter controller next to Google Home: each device is shared
from Google Home ("Linked Matter apps & services") and paired here with its code.
Pure stdlib: a tiny WebSocket client is below. Pairing codes are never logged.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import socket
import struct
import threading
import time

from .modules import Module, ascii_text

WS_HOST, WS_PORT, WS_PATH = "127.0.0.1", 5580, "/ws"

# endpoint/cluster/attribute ids (Matter spec)
C_BASIC, C_ONOFF, C_POWER_SRC, C_TEMP, C_HUMID, C_ELEC_POWER, C_ELEC_ENERGY = 40, 6, 47, 1026, 1029, 144, 145
# Charging starts above 500 W (a granny charger draws 1.4-2.3 kW; the EV outlet idles at 0 W)
# and has finished after 5 minutes below 50 W.
EV_ON_W, EV_OFF_W, EV_OFF_AFTER = 500, 50, 300


class WS:
    """Minimal WebSocket client: text frames, ping/pong, close. Enough for one local server."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 10):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise ConnectionError("closed during handshake")
            head += chunk
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            raise ConnectionError("websocket upgrade refused")
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.lock = threading.Lock()

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, obj, opcode: int = 1) -> None:
        data = json.dumps(obj).encode() if opcode == 1 else obj
        mask = os.urandom(4)
        n = len(data)
        head = bytes([0x80 | opcode]) + (bytes([0x80 | n]) if n < 126 else
                                         bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536 else
                                         bytes([0x80 | 127]) + struct.pack(">Q", n))
        with self.lock:
            self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self):
        """The next JSON message (None on a timeout)."""
        parts = b""
        while True:
            try:
                b1, b2 = self._read(2)
            except socket.timeout:
                if parts:
                    raise
                return None
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            data = self._read(n)
            op = b1 & 0x0F
            if op == 9:
                self.send(data, opcode=10)
                continue
            if op == 8:
                raise ConnectionError("server closed the connection")
            parts += data
            if b1 & 0x80:
                return json.loads(parts.decode("utf-8")) if op in (0, 1) else None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def _f(v, scale: float):
    return round(v / scale, 1) if isinstance(v, (int, float)) else None


class Matter(Module):
    name = "matter"
    interval = 30  # only used to (re)connect; readings arrive as events
    NAMES = "matter-names.json"

    def __init__(self, *a):
        super().__init__(*a)
        self.jobs: list[dict] = []
        self._codes: dict[int, str] = {}
        self._jobn = 0
        self._worker = None
        import threading
        self._qlock = threading.Lock()
        self.nodes: dict[int, dict] = {}
        self.ws: WS | None = None
        self.pending: dict[str, dict] = {}
        self.msg = 0
        self.names: dict[str, str] = self.store._load(self.NAMES).get("names", {})

    # ---- connection -----------------------------------------------------------
    def fetch(self):
        if self.ws:
            return  # the listener thread is running
        ws = WS(WS_HOST, WS_PORT, WS_PATH)
        ws.recv()  # server info
        self.ws = ws
        threading.Thread(target=self.listen, daemon=True, name="matter-ws").start()
        nodes = self.call("start_listening", {}, timeout=60)
        self.nodes = {n["node_id"]: n for n in nodes or []}
        self.data = {"at": time.time()}

    def listen(self):
        ws = self.ws
        ws.sock.settimeout(60)
        try:
            while True:
                m = ws.recv()
                if m is None:
                    ws.send({"message_id": "ping", "command": "server_info"})  # keep it alive
                    continue
                if "message_id" in m and m["message_id"] in self.pending:
                    p = self.pending[m["message_id"]]
                    p["reply"] = m
                    p["done"].set()
                elif "event" in m:
                    self.on_event(m["event"], m.get("data"))
        except Exception as e:
            self.store.set_module_status(self.name, False, f"connection to the Matter server lost: {type(e).__name__}")
        finally:
            ws.close()
            self.ws = None
            for p in self.pending.values():
                p["done"].set()

    def call(self, command: str, args: dict, timeout: float = 30):
        if not self.ws:
            raise RuntimeError("the Matter server isn't connected yet")
        self.msg += 1
        mid = f"m{self.msg}"
        p = {"done": threading.Event(), "reply": None}
        self.pending[mid] = p
        try:
            self.ws.send({"message_id": mid, "command": command, "args": args})
            if not p["done"].wait(timeout):
                raise TimeoutError(f"no answer to {command} after {int(timeout)} s")
        finally:
            self.pending.pop(mid, None)
        r = p["reply"]
        if r is None:
            raise RuntimeError("connection to the Matter server lost")
        if "error_code" in r:
            raise RuntimeError(r.get("details") or f"error {r['error_code']}")
        return r.get("result")

    def on_event(self, event: str, data):
        if event in ("node_added", "node_updated") and isinstance(data, dict):
            self.nodes[data["node_id"]] = data
        elif event == "node_removed":
            self.nodes.pop(data, None)
        elif event == "attribute_updated" and isinstance(data, list) and len(data) == 3:
            node_id, path, value = data
            n = self.nodes.get(node_id)
            if n is not None:
                n.setdefault("attributes", {})[path] = value
        elif event == "node_event":
            pass

    # ---- actions (from the admin) ---------------------------------------------
    def commission(self, code: str) -> dict:
        code = "".join(ch for ch in code if ch.isdigit()) if not code.upper().startswith("MT:") else code.strip()
        node = self.call("commission_with_code", {"code": code, "network_only": True}, timeout=180)
        if isinstance(node, dict) and "node_id" in node:
            self.nodes[node["node_id"]] = node
            return {"node_id": node["node_id"], "name": self.device(node)["name"]}
        return {"node_id": None, "name": "?"}

    # ---- pairing queue: codes typed one after another, paired in order in the background ----
    def queue_pair(self, code: str, name: str, room: str, on_done=None) -> int:
        import threading
        with self._qlock:
            self._jobn += 1
            job = {"id": self._jobn, "label": name or f"Device {self._jobn}", "room": room, "status": "waiting",
                   "message": "", "at": time.time()}
            self.jobs.append(job)
            self.jobs[:] = [j for j in self.jobs if j["status"] in ("waiting", "pairing") or time.time() - j["at"] < 1800][-20:]
            self._codes[job["id"]] = code  # held in memory only until it's used
            if not self._worker or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._pair_loop, args=(on_done,), daemon=True)
                self._worker.start()
        return job["id"]

    def _pair_loop(self, on_done) -> None:
        while True:
            with self._qlock:
                job = next((j for j in self.jobs if j["status"] == "waiting"), None)
                if not job:
                    return
                job["status"], job["at"] = "pairing", time.time()
                code = self._codes.pop(job["id"], "")
            try:
                r = self.commission(code)
                if r["node_id"] is None:
                    raise RuntimeError("the hub didn't say which device it was")
                if job["label"] and not job["label"].startswith("Device "):
                    self.rename(r["node_id"], job["label"])
                job.update(status="done", node_id=r["node_id"], message=f"Paired as {self.device(self.nodes[r['node_id']])['name']}" if r["node_id"] in self.nodes else "Paired")
                if on_done:
                    on_done(job, r)
            except Exception as e:
                msg = str(e)
                low = msg.lower()
                if "timeout" in low or "timed out" in low:
                    msg = "timed out: the code may have expired, or the device is out of reach. Get a fresh code and try again"
                elif "commission" in low or "pase" in low or "passcode" in low:
                    msg = f"the device refused the code ({msg}). Get a fresh code from Google Home"
                job.update(status="failed", message=msg[:200])
            job["at"] = time.time()

    def rename(self, node_id: int, name: str) -> None:
        if name:
            self.names[str(node_id)] = name[:24]
        else:
            self.names.pop(str(node_id), None)
        self.store._save(self.NAMES, {"names": self.names})

    def control_list(self) -> list[dict]:
        out = []
        for n in self.nodes.values():
            d = self.device(n)
            item = {"source": "matter", "id": str(d["node_id"]), "name": d["name"], "online": d["online"]}
            if d["on"] is not None:
                item["on"] = d["on"]
            if d["temp"] is not None:
                item["reading"] = f"{d['temp']:.1f} °C" + (f", {d['humidity']:.0f}%" if d["humidity"] is not None else "")
            lvl = next((v for k, v in n.get("attributes", {}).items() if k.split("/")[1:] == ["8", "0"]), None)
            if isinstance(lvl, int):
                item["bright"] = {"min": 1, "max": 254, "value": lvl}
            if d["watts"] is not None:
                item["watts"] = d["watts"]
            if str(d["node_id"]) == str(self.cfg().get("ev_node")):
                item["confirm_off"] = "This is the EV charger's outlet: switching it off stops any charge."
            out.append(item)
        return out

    def act(self, node_id: int, action: str, value=None) -> None:
        n = self.nodes.get(node_id)
        if not n:
            raise ValueError("unknown device")
        ep = next((int(k.split("/")[0]) for k in n.get("attributes", {}) if k.split("/")[1:] == ["6", "0"]), 1)
        if action in ("on", "off"):
            self.call("device_command", {"node_id": node_id, "endpoint_id": ep, "cluster_id": C_ONOFF,
                                         "command_name": "On" if action == "on" else "Off", "payload": {}}, timeout=30)
        elif action == "bright":
            self.call("device_command", {"node_id": node_id, "endpoint_id": ep, "cluster_id": 8, "command_name": "MoveToLevelWithOnOff",
                                         "payload": {"level": max(1, min(254, int(value))), "transitionTime": 5}}, timeout=30)
        else:
            raise ValueError("unknown action")

    def remove(self, node_id: int) -> None:
        self.call("remove_node", {"node_id": node_id}, timeout=60)
        self.nodes.pop(node_id, None)
        self.rename(node_id, "")

    # ---- reading devices ----------------------------------------------------------
    def device(self, n: dict) -> dict:
        a = n.get("attributes", {})

        def find(cluster: int, attr: int):
            """The attribute's value on the first endpoint that has it."""
            for k in sorted(a, key=lambda k: int(k.split("/")[0])):
                _, c, at = k.split("/")
                if int(c) == cluster and int(at) == attr:
                    return a[k]
            return None
        nid = n["node_id"]
        label = find(C_BASIC, 5) or ""
        product = find(C_BASIC, 3) or ""
        vendor = find(C_BASIC, 1) or ""
        name = self.names.get(str(nid)) or label or product or f"Device {nid}"
        temp = _f(find(C_TEMP, 0), 100)
        hum = _f(find(C_HUMID, 0), 100)
        on = find(C_ONOFF, 0)
        power = find(C_ELEC_POWER, 8)
        energy = find(C_ELEC_ENERGY, 1)  # CumulativeEnergyImported: a struct with the energy in mWh
        if isinstance(energy, dict):
            energy = energy.get("energy", energy.get("0"))
        batt = find(C_POWER_SRC, 12)
        return {"node_id": nid, "name": name, "product": " ".join(x for x in (vendor, product) if x),
                "online": bool(n.get("available", True)), "temp": temp, "humidity": hum,
                "on": on if isinstance(on, bool) else None,
                "watts": round(power / 1000) if isinstance(power, (int, float)) else None,
                "kwh_total": round(energy / 1e6, 3) if isinstance(energy, (int, float)) else None,
                "battery": round(batt / 2) if isinstance(batt, (int, float)) else None}

    def devices(self) -> list[dict]:
        return sorted((self.device(n) for n in self.nodes.values()), key=lambda d: d["name"].lower())

    # ---- screens ---------------------------------------------------------------------
    def climate_screen(self, devs: list[dict]) -> dict | None:
        sensors = [d for d in devs if d["temp"] is not None and d["online"]]
        if not sensors:
            return None

        def one(d):
            # the reading first, so it's in view straight away however long the name is
            return f"{d['temp']:.1f}C" + (f" {d['humidity']:.0f}%" if d["humidity"] is not None else "") + f"  {d['name']}"
        return {"mode": "idle", "layout": "standard", "label": "INDOORS", "accent": "#00838f",
                "headline": ascii_text(one(sensors[0])), "headline_color": "#ffffff",
                "lines": ([ascii_text(one(d)) for d in sensors[1:3]] + ["", ""])[:2],
                "line_colors": ["#80deea", "#80deea"]}

    def home_screen(self, devs: list[dict]) -> dict | None:
        switches = [d for d in devs if d["on"] is not None]
        offline = [d for d in devs if not d["online"]]
        if not switches and not offline:
            return None
        on = [d for d in switches if d["on"] and d["online"]]
        head = "Everything off" if not on else (f"{len(on)} on" if len(on) > 2 else " + ".join(d["name"] for d in on) + " on")
        l1 = ", ".join(d["name"] + (f" {d['watts']}W" if d["watts"] else "") for d in on) if len(on) > 2 else \
            ", ".join(f"{d['name']} {d['watts']}W" for d in on if d["watts"])
        l2 = ("Offline: " + ", ".join(d["name"] for d in offline)) if offline else ""
        return {"mode": "idle", "layout": "standard", "label": "HOME", "accent": "#4527a0",
                "headline": ascii_text(head), "headline_color": "#ffffff",
                "lines": [ascii_text(l1), ascii_text(l2)], "line_colors": ["#ffd54f", "#ef9a9a"]}

    # ---- EV charging (from the charger's smart outlet) ------------------------------------
    EV = "ev.json"

    def ev_state(self) -> dict:
        if not hasattr(self, "_ev"):
            self._ev = self.store._load(self.EV) or {}
            self._ev_saved = 0.0
        return self._ev

    def ev_tick(self, now: dt.datetime) -> None:
        """Track a charging session from power (and the outlet's energy meter when it has one)."""
        c = self.cfg()
        node = str(c.get("ev_node") or "")
        st = self.ev_state()
        month = now.strftime("%Y-%m")
        if st.get("month") != month:
            st.update({"month": month, "month_kwh": 0.0})
        if node.startswith("tuya:"):  # a Smart Life device, read through Tuya's cloud
            tm = self.registry.get("tuya")
            r = tm.readings.get(node[5:]) if tm else None
            d = {"online": r.get("online", True), "watts": r["watts"], "kwh_total": r["kwh_total"]} if r and time.time() - r["at"] < 900 else None
        else:
            n = self.nodes.get(int(node)) if node.isdigit() else None
            d = self.device(n) if n else None
        t = time.time()
        watts = (d or {}).get("watts") if d and d["online"] else None
        ses = st.get("session")
        if watts is not None and watts >= EV_ON_W and not ses:
            ses = st["session"] = {"start": t, "kwh": 0.0, "last_t": t, "last_meter": d.get("kwh_total"), "low_since": None, "peak_w": watts}
        if ses:
            add = 0.0
            meter = (d or {}).get("kwh_total")
            if meter is not None and ses.get("last_meter") is not None and meter >= ses["last_meter"]:
                add = meter - ses["last_meter"]
            elif watts is not None:
                add = watts * min(t - ses["last_t"], 120) / 3.6e6  # no meter: add up power over time
            ses["kwh"] += add
            st["month_kwh"] = st.get("month_kwh", 0.0) + add
            ses["last_t"], ses["last_meter"] = t, meter if meter is not None else ses.get("last_meter")
            ses["watts"] = watts or 0
            ses["peak_w"] = max(ses.get("peak_w", 0), watts or 0)
            if watts is None or watts < EV_OFF_W:
                ses["low_since"] = ses.get("low_since") or t
                if t - ses["low_since"] > EV_OFF_AFTER:
                    ses["end"] = ses["low_since"]
                    st["last"] = ses
                    st["session"] = None
            else:
                ses["low_since"] = None
        if t - self._ev_saved > 60 or (ses and not st.get("session")):
            self.store._save(self.EV, st)
            self._ev_saved = t

    def ev_screen(self, now: dt.datetime) -> dict | None:
        st = self.ev_state()
        rate = float(self.cfg().get("ev_rate") or 0) / 100  # pence per kWh -> pounds
        def money(kwh: float) -> str:  # the panel font is ASCII only: no pound sign
            return f"  GBP {kwh * rate:.2f}" if rate else ""
        month = f"This month {st.get('month_kwh', 0):.1f} kWh" + money(st.get("month_kwh", 0))
        ses = st.get("session")
        if ses:
            mins = int((time.time() - ses["start"]) // 60)
            return {"mode": "idle", "layout": "standard", "label": "EV CHARGING", "accent": "#2e7d32",
                    "headline": f"{ses['kwh']:.1f} kWh" + money(ses["kwh"]), "headline_color": "#ffffff",
                    "lines": [f"{mins // 60}h {mins % 60:02d}m so far, {ses.get('watts', 0) / 1000:.1f} kW", month],
                    "line_colors": ["#a5d6a7", "#9a9a9a"]}
        last = st.get("last")
        if last and time.time() - last.get("end", 0) < 3600:  # the finished session, for an hour
            mins = int((last["end"] - last["start"]) // 60)
            return {"mode": "idle", "layout": "standard", "label": "EV CHARGED", "accent": "#2e7d32",
                    "headline": f"{last['kwh']:.1f} kWh" + money(last["kwh"]), "headline_color": "#ffffff",
                    "lines": [f"Took {mins // 60}h {mins % 60:02d}m", month], "line_colors": ["#a5d6a7", "#9a9a9a"]}
        return None

    def candidates(self, now):
        devs = self.devices()
        out = []
        c = self.cfg()
        if c.get("ev_node") and not str(c["ev_node"]).startswith("tuya:"):  # Smart Life ones run from the tuya card
            self.ev_tick(now)
            if c.get("ev_show", True):
                s = self.ev_screen(now)
                if s:
                    out.append({"priority": 0, "key": "matter-ev", "screen": s})
        if c.get("climate", True):
            s = self.climate_screen(devs)
            if s:
                out.append({"priority": 0, "key": "matter-climate", "screen": s})
        if c.get("home", True):
            s = self.home_screen(devs)
            if s:
                out.append({"priority": 0, "key": "matter-home", "screen": s})
        return out

    def preview_screen(self, now):
        devs = self.devices()
        s = self.climate_screen(devs) or self.home_screen(devs)
        return (s, None) if s else (None, "No Matter devices paired yet" if not devs else "No readings yet")
