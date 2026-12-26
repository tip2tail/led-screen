"""Data modules. Each one fetches on its own thread and offers candidate screens.

A candidate is {"priority": int, "key": str, "screen": {...feed JSON...}}.
Priority 0 joins the idle rotation; anything higher interrupts it, highest
first (see scheduler.py). Screen fields are documented in docs/feed-format.md.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

UA = "led-display/0.1 (personal home LED sign)"

# Priorities (higher interrupts lower)
P_F1_ALERT = 90
P_F1_LIVE = 85
P_PLANE = 80
P_TRAIN = 70


def ascii_text(s: str) -> str:
    """The panel font is ASCII only: strip accents, drop anything else."""
    s = unicodedata.normalize("NFKD", str(s))
    return s.encode("ascii", "ignore").decode()


LABEL_MAX = 23  # status bar label: char label[24] in ScreenData.h


def fit_label(name: str, tag: str = "") -> str:
    """Status bar label in capitals. A long name loses whole words so the tag always shows in full."""
    name, tag = ascii_text(name).upper().strip(), ascii_text(tag).upper()
    room = LABEL_MAX - len(tag)
    if len(name) > room:
        cut = name[:room + 1].rpartition(" ")[0] or name[:room]
        name = cut.rstrip(" ,-&")
    return name + tag


class RateLimited(Exception):
    def __init__(self, url: str, retry_after: float):
        super().__init__(f"rate limited by {urllib.parse.urlsplit(url).netloc}, retrying in {int(retry_after)} s")
        self.retry_after = retry_after


def http_json(url: str, timeout: float = 10):
    return json.loads(http_text(url, timeout, "application/json"))


def http_text(url: str, timeout: float = 10, accept: str = "*/*") -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8-sig")
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                wait = float(e.headers.get("Retry-After", ""))
            except ValueError:
                wait = 0
            raise RateLimited(url, max(wait, 60)) from None
        raise


def local_now() -> dt.datetime:
    return dt.datetime.now().astimezone()


def countdown(delta: dt.timedelta) -> str:
    s = max(0, int(delta.total_seconds()))
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m = s // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m:02d}m"
    return f"{m} min"


COMPASS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


def compass(deg: float) -> str:
    return COMPASS[int((deg % 360) / 45 + 0.5) % 8]


class Module:
    name = "module"
    interval = 60.0  # seconds between fetches
    min_gap = 0.0    # a settings save can't make it fetch more often than this
    retry_max = 1800.0  # longest wait between retries after errors

    def __init__(self, store, registry: dict):
        self.store = store
        self.registry = registry
        self.data = None
        self._wake = threading.Event()
        self.last_fetch = 0.0
        self.failures = 0

    def cfg(self) -> dict:
        return self.store.get_settings()["modules"].get(self.name, {})

    def enabled(self) -> bool:
        return bool(self.cfg().get("enabled"))

    def fetch(self) -> None:  # override
        pass

    def candidates(self, now: dt.datetime) -> list[dict]:  # override
        return []

    def refresh_soon(self) -> None:
        if time.time() - self.last_fetch >= self.min_gap:
            self._wake.set()

    def run(self) -> None:
        while True:
            wait = self.interval
            if self.enabled():
                self.last_fetch = time.time()
                try:
                    self.fetch()
                    self.failures = 0
                    self.store.set_module_status(self.name, True)
                except Exception as e:  # keep the thread alive whatever happens
                    # Back off: 1, 2, 4... minutes (or what the server asked for), capped,
                    # and never later than the normal interval. Old data keeps showing.
                    self.failures += 1
                    wait = min(60 * 2 ** (self.failures - 1), self.retry_max, self.interval)
                    if isinstance(e, RateLimited):
                        wait = max(wait, e.retry_after)
                        msg = str(e)
                    else:
                        msg = f"{type(e).__name__}: {e}"
                    self.store.set_module_status(self.name, False, msg)
            self._wake.wait(wait)
            self._wake.clear()


# ---- weather (Open-Meteo, free, no key) --------------------------------------
WMO = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Fog",
    51: "Drizzle", 53: "Drizzle", 55: "Drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Showers", 81: "Showers", 82: "Heavy showers", 85: "Snow showers", 86: "Snow showers",
    95: "Thunder", 96: "Thunder, hail", 99: "Thunder, hail",
}


class Weather(Module):
    name = "weather"
    interval = 900

    def fetch(self):
        loc = self.store.get_settings()["location"]
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={loc['lat']}&longitude={loc['lon']}"
            "&current=temperature_2m,weather_code,wind_speed_10m"
            "&daily=temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max"
            "&timezone=auto&forecast_days=2&wind_speed_unit=mph"
        )
        self.data = http_json(url)

    def summary(self):
        if not self.data:
            return None
        c, d = self.data["current"], self.data["daily"]
        return {
            "temp": round(c["temperature_2m"]),
            "now": WMO.get(c["weather_code"], "?"),
            "wind": round(c["wind_speed_10m"]),
            "days": [
                {
                    "hi": round(d["temperature_2m_max"][i]),
                    "lo": round(d["temperature_2m_min"][i]),
                    "what": WMO.get(d["weather_code"][i], "?"),
                    "rain": d.get("precipitation_probability_max", [None, None])[i],
                }
                for i in range(2)
            ],
        }

    def candidates(self, now):
        w = self.summary()
        if not w:
            return []
        loc = self.store.get_settings()["location"]["name"]

        def day(label, x):  # keep within the 42 characters that fit without scrolling
            rain = f" {x['rain']}%" if x["rain"] else ""
            return f"{label} {x['hi']}/{x['lo']}C {x['what']}{rain}"

        today = day("Today", w["days"][0])
        if len(today) + len(f"  wind {w['wind']}mph") <= 42:
            today += f"  wind {w['wind']}mph"

        return [{
            "priority": 0, "key": "weather",
            "screen": {
                "mode": "idle", "layout": "standard",
                "label": fit_label(f"WEATHER {loc}"), "accent": "#1c6fb8",
                "headline": ascii_text(f"{w['temp']}C {w['now']}"), "headline_color": "#ffffff",
                "lines": [ascii_text(today),
                          ascii_text(day("Tomorrow", w["days"][1]))],
                "line_colors": ["#8fc3ff", "#9a9a9a"],
            },
        }]


# ---- F1 schedule (OpenF1, free for schedules) ----------------------------------
class F1(Module):
    name = "f1"
    interval = 6 * 3600
    min_gap = 6 * 3600  # the calendar barely changes: settings saves don't refetch it
    CACHE = "f1-cache.json"

    def raw(self) -> tuple[list, list]:
        # OpenF1 allows only a few requests a second: cache to disk so restarts
        # don't refetch, and space the four requests out.
        p = self.store.dir / self.CACHE
        try:
            c = json.loads(p.read_text())
            if time.time() - c["at"] < self.interval:
                return c["sessions"], c["meetings"]
        except (OSError, ValueError, KeyError):
            pass
        year = local_now().year
        sessions, meetings = [], []
        for y in (year, year + 1):
            sessions += http_json(f"https://api.openf1.org/v1/sessions?year={y}")
            time.sleep(2)
            meetings += http_json(f"https://api.openf1.org/v1/meetings?year={y}")
            time.sleep(2)
        p.write_text(json.dumps({"at": time.time(), "sessions": sessions, "meetings": meetings}))
        return sessions, meetings

    def fetch(self):
        raw_sessions, raw_meetings = self.raw()
        sessions = raw_sessions
        meetings = {m["meeting_key"]: m for m in raw_meetings}
        out = []
        for s in sessions:
            if s.get("is_cancelled"):
                continue
            m = meetings.get(s["meeting_key"], {})
            out.append({
                "start": dt.datetime.fromisoformat(s["date_start"]),
                "end": dt.datetime.fromisoformat(s["date_end"]),
                # testing days are named "Day 1": say "Testing day 1" instead
                "session": ("Testing " + s["session_name"].lower()) if s["session_name"].startswith("Day ")
                           else s["session_name"],
                "meeting": ascii_text(self.meeting_name(m, s)),
            })
        out.sort(key=lambda x: x["start"])
        self.data = out

    def next_and_live(self, now):
        nxt = live = None
        for s in self.data or []:
            if s["start"] <= now < s["end"]:
                live = s
            elif s["start"] > now and nxt is None:
                nxt = s
        return nxt, live

    @staticmethod
    def meeting_name(m: dict, s: dict) -> str:
        name = m.get("meeting_name") or s.get("country_name") or "F1"
        if "testing" in name.lower():  # "Pre-Season Testing" says nothing about where
            where = m.get("country_name") or s.get("country_name") or m.get("location") or ""
            return f"{where} testing".strip()
        return name

    @staticmethod
    def short_meeting(name: str) -> str:
        return name.replace("Grand Prix", "GP").upper()

    @staticmethod
    def when(s) -> str:
        t = s["start"].astimezone()
        return f"{t:%a} {t.day} {t:%b %H:%M}"

    def candidates(self, now):
        nxt, live = self.next_and_live(now)
        out = []
        if live:
            left = live["end"] - now
            out.append({"priority": P_F1_LIVE, "key": "f1-live", "screen": {
                "mode": "f1", "layout": "standard", "label": "F1 SESSION LIVE", "accent": "#e10600",
                "headline": f"{live['session']} LIVE", "headline_color": "#ffffff",
                "lines": [self.short_meeting(live["meeting"]), f"Ends in {countdown(left)}"],
                "line_colors": ["#ff8a80", "#9a9a9a"],
            }})
        if nxt:
            mins = (nxt["start"] - now).total_seconds() / 60
            alert = int(self.cfg().get("alert_minutes", 10))
            if 0 <= mins <= alert:
                out.append({"priority": P_F1_ALERT, "key": "f1-alert", "screen": {
                    "mode": "f1", "layout": "standard", "label": "F1 STARTING SOON", "accent": "#e10600",
                    "headline": f"{nxt['session']} in {max(1, math.ceil(mins))} min",
                    "headline_color": "#ffffff",
                    "lines": [self.short_meeting(nxt["meeting"]), f"Starts {self.when(nxt)}"],
                    "line_colors": ["#ff8a80", "#9a9a9a"],
                }})
            out.append({"priority": 0, "key": "f1-countdown", "screen": {
                "mode": "f1", "layout": "standard", "label": "F1 NEXT SESSION", "accent": "#e10600",
                "headline": f"{nxt['session']} {countdown(nxt['start'] - now)}", "headline_color": "#ffffff",
                "lines": [self.short_meeting(nxt["meeting"]), self.when(nxt)],
                "line_colors": ["#ff8a80", "#9a9a9a"],
            }})
        return out


# ---- planes overhead (adsb.fi open data, 1 request a second max) ---------------
FLIP_SECONDS = 6  # a screen with two pages; the board polls every 3 s, so much shorter could be missed

# The three-letter code that starts an airline callsign (RYR7HP). Only the ones
# likely over central Scotland; adsbdb is asked about any other.
AIRLINES = {
    "AAL": "American Airlines", "ABR": "ASL Airlines", "ACA": "Air Canada", "AFR": "Air France",
    "AUR": "Aurigny", "BAW": "British Airways", "BCS": "DHL", "BOX": "AeroLogic", "CFE": "BA CityFlyer",
    "CLX": "Cargolux", "DAL": "Delta", "DHK": "DHL", "DLH": "Lufthansa", "EIN": "Aer Lingus",
    "EJU": "easyJet", "EUK": "Aer Lingus UK", "EWG": "Eurowings", "EXS": "Jet2", "EZS": "easyJet",
    "EZY": "easyJet", "FDX": "FedEx", "FIN": "Finnair", "IBE": "Iberia", "ICE": "Icelandair",
    "JBU": "JetBlue", "KLM": "KLM", "LOG": "Loganair", "NOZ": "Norwegian", "NSZ": "Norwegian",
    "QTR": "Qatar Airways", "RRR": "Royal Air Force", "RUK": "Ryanair UK", "RYR": "Ryanair",
    "SAS": "SAS", "SHT": "British Airways", "SWR": "Swiss", "THY": "Turkish Airlines", "TOM": "TUI",
    "UAE": "Emirates", "UAL": "United", "UPS": "UPS", "VIR": "Virgin Atlantic", "VLG": "Vueling",
    "WJA": "WestJet", "WUK": "Wizz Air UK", "WZZ": "Wizz Air",
}


# For the recent planes headline, when the full name and the route don't fit together
SHORT_AIRLINES = {
    "Aer Lingus UK": "Aer Lingus", "American Airlines": "American", "British Airways": "BA", "Qatar Airways": "Qatar",
    "Royal Air Force": "RAF", "Turkish Airlines": "Turkish", "Virgin Atlantic": "Virgin",
}

# Where the airport's listed city or full name isn't what anyone calls it
AIRPORT_NAMES = {"GLA": "Glasgow", "PIK": "Prestwick", "ALC": "Alicante", "AGP": "Malaga", "EMA": "East Midlands",
                 "BFS": "Belfast Intl", "BHD": "Belfast City"}


def airport_name(a: dict) -> str:
    """'Edinburgh', 'London Stansted': the airport's own name when it starts with its city, else the city."""
    if a.get("iata_code") in AIRPORT_NAMES:
        return AIRPORT_NAMES[a["iata_code"]]
    city = str(a.get("municipality") or "").split(",")[0].strip()
    name = re.sub(r"\b(International|Airport)\b", " ", str(a.get("name") or ""))
    name = " ".join(name.split())
    return name if name and name.lower().startswith(city.lower()) else city


def km_between(a: tuple, b: tuple) -> float:
    """Great-circle distance between two (lat, lon) points."""
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(min(1.0, math.sqrt(h)))


def leg_fits(leg: dict, a: dict) -> bool:
    """Could this aircraft (an adsb.fi record) really be flying this leg?

    Airlines reuse callsigns, so a listed route can be an old one: adsbdb had RYR7HP
    as Seville to Nantes while it climbed over Fauldhouse. A leg is believed only if
    passing here is no big detour, and it isn't climbing out of its destination or
    descending into its origin (the same flight number's other leg).
    """
    if a.get("lat") is None or a.get("lon") is None:
        return False
    here, o, d = (a["lat"], a["lon"]), leg["from_at"], leg["to_at"]
    direct, done, left = km_between(o, d), km_between(o, here), km_between(here, d)
    if done + left - direct > 80 + 0.05 * direct:
        return False
    rate = a.get("baro_rate", 0) or 0
    if rate > 300 and left < 100 and left < done:
        return False
    if rate < -300 and done < 100 and done < left:
        return False
    return True


def make_leg(o: dict, d: dict) -> dict:
    """One flight between two airports, given as adsbdb describes them."""
    return {"from": o["iata_code"], "to": d["iata_code"],
            "from_name": airport_name(o), "to_name": airport_name(d),
            "from_at": (float(o["latitude"]), float(o["longitude"])),
            "to_at": (float(d["latitude"]), float(d["longitude"]))}


class Planes(Module):
    name = "planes"
    interval = 10

    RECENT = "planes-recent.json"

    def __init__(self, *a):
        super().__init__(*a)
        self.seen: dict[str, float] = {}  # hex -> first time we showed it
        self.recent: list[dict] = self.store._load(self.RECENT).get("list", [])
        self.flights: dict[str, dict] = {}   # callsign -> {"until": time, "info": flight_info(), "partial": bool}
        self.airlines: dict[str, str] = {}   # airline codes looked up on adsbdb
        self.airports: dict[str, dict] = {}  # ICAO code -> airport, from Virtual Radar Server's data

    @staticmethod
    def adsbdb(path: str):
        """adsbdb's answer (free, no key), or None when it doesn't know."""
        try:
            return http_json(f"https://api.adsbdb.com/v0/{path}", timeout=8)["response"]
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None
            raise

    VRS = "https://raw.githubusercontent.com/vradarserver/standing-data/main/"

    def vrs_rows(self, path: str):
        """Rows of one of Virtual Radar Server's CSV files, or None if there's no such file."""
        try:
            return csv.DictReader(http_text(self.VRS + path, timeout=15).splitlines())
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def vrs_airport(self, icao: str) -> dict | None:
        if icao not in self.airports:
            for r in self.vrs_rows(f"airports/schema-01/{icao[0]}/{icao[:2]}.csv") or []:
                if r["Code"] == icao:
                    self.airports[icao] = {"iata_code": r["IATA"] or icao, "name": r["Name"], "municipality": r["Location"],
                                           "latitude": r["Latitude"], "longitude": r["Longitude"]}
                    break
        return self.airports.get(icao)

    def vrs_legs(self, code: str, number: str) -> list[dict]:
        """The legs of a callsign's route from Virtual Radar Server's standing data
        (free, no key, rebuilt nightly on GitHub): one CSV per airline, or ten for a big one."""
        number = re.sub(r"^0+(?=\d)", "", number)
        folder = f"routes/schema-01/{code[0]}/{code}-"
        rows = self.vrs_rows(folder + "all.csv")
        if rows is None:
            rows = self.vrs_rows(f"{folder}{number[0]}.csv") or []
        for r in rows:
            if r["Callsign"] == code + number:
                stops = [self.vrs_airport(c) for c in r["AirportCodes"].split("-") if c]
                return [make_leg(o, d) for o, d in zip(stops, stops[1:]) if o and d]
        return []

    def flight_info(self, call: str) -> dict:
        """{"airline": name or "", "legs": [make_leg(), ...]}, the likeliest source first.

        A listed leg may be out of date: use who() to get the one that fits the aircraft.
        Fetches, so only call it from the fetch thread. Answers are kept for a day,
        but after a network error it asks again 5 minutes later.
        """
        call = call.strip().upper()
        info = {"airline": "", "legs": []}
        if not any(ch.isdigit() for ch in call):  # a registration (GABCD): no airline or route
            return info
        now = time.time()
        if call in self.flights and self.flights[call]["until"] > now:
            return self.flights[call]["info"]
        keep = 86400
        code = call[:3] if re.fullmatch(r"[A-Z]{3}\d[A-Z0-9]*", call) else ""
        info["airline"] = AIRLINES.get(code) or self.airlines.get(code, "")
        if code:
            try:
                info["legs"] += self.vrs_legs(code, call[3:])
            except Exception:
                keep = 300
        try:
            r = self.adsbdb("callsign/" + urllib.parse.quote(call, safe=""))
            fr = r.get("flightroute") if isinstance(r, dict) else None
            if fr:
                info["airline"] = info["airline"] or (fr.get("airline") or {}).get("name", "")
                info["legs"].append(make_leg(fr["origin"], fr["destination"]))
            if code and not info["airline"]:
                found = self.adsbdb("airline/" + code)
                if isinstance(found, list) and found:
                    self.airlines[code] = info["airline"] = found[0]["name"]
        except Exception:
            keep = 300
        self.flights = {k: v for k, v in self.flights.items() if v["until"] > now}
        self.flights[call] = {"until": now + keep, "info": info, "partial": keep < 86400}
        return info

    def who(self, call: str, a: dict) -> dict | None:
        """Who is flying this aircraft where: {"airline", "from", "to", "from_name", "to_name"}, each ""
        if unknown. Never fetches: None until flight_info() has been asked about the callsign."""
        info = self.flights.get(call.upper(), {}).get("info")
        if info is None:
            return None
        leg = next((x for x in info["legs"] if leg_fits(x, a)), {})
        return {"airline": info["airline"], **{k: leg.get(k, "") for k in ("from", "to", "from_name", "to_name")}}

    # the parts of an adsb.fi record worth keeping for the recent planes list and the previews
    KEEP = ("flight", "t", "r", "desc", "alt_baro", "baro_rate", "track", "dir", "km", "lat", "lon")

    def remember(self, a: dict) -> None:
        """Keep the last few planes that came overhead (newest first)."""
        if any(r["hex"] == a["hex"] and time.time() - r["at"] < 1800 for r in self.recent):
            return
        call = (a.get("flight") or a.get("r") or a["hex"]).strip()
        self.recent.insert(0, {"hex": a["hex"], "at": time.time(), "call": call, "type": a.get("t", ""),
                               "desc": a.get("desc", ""), "alt": a.get("alt_baro"), "route": "",
                               "a": {k: a[k] for k in self.KEEP if k in a}})
        del self.recent[10:]
        self.store._save(self.RECENT, {"list": self.recent})

    def fill_in(self, loc: dict) -> None:
        """Look up the airline and route of remembered planes that don't have them yet: new
        ones, any whose lookup failed, and those saved before airlines were kept."""
        changed = False
        for r in self.recent:
            if "who" in r:
                continue
            self.flight_info(r["call"])
            if self.flights.get(r["call"].upper(), {}).get("partial"):
                continue  # a network error: try again later
            who = self.who(r["call"], {"lat": loc["lat"], "lon": loc["lon"], **r.get("a", {})}) or {}
            r["who"], r["route"] = who, f"{who['from']}>{who['to']}" if who.get("from") else ""
            changed = True
        if changed:
            self.store._save(self.RECENT, {"list": self.recent})

    def recent_pages(self, now: dt.datetime) -> list[dict]:
        """The last three planes, as two pages: airlines with routes, then callsigns with types."""
        rs = [r for r in self.recent if time.time() - r["at"] < 86400][:3]
        if not rs:
            return []

        def hhmm(r):
            return f"{dt.datetime.fromtimestamp(r['at']).astimezone(now.tzinfo):%H:%M}"

        def codes(w):
            return f"{w['from']}>{w['to']}" if w.get("from") else ""

        def who_big(r):  # up to 21 characters stand still
            w = r.get("who") or {}
            name = w.get("airline") or r["call"]
            text = f"{name} {codes(w)}".strip()
            return text if len(text) <= 21 else f"{SHORT_AIRLINES.get(name, name)} {codes(w)}".strip()

        def who_line(r):  # up to 42 characters stand still
            w = r.get("who") or {}
            name = w.get("airline") or r["call"]
            if not w.get("from"):
                return f"{hhmm(r)} {name}"
            full = f"{hhmm(r)} {name}  {w['from_name']} > {w['to_name']}"
            return full if w["from_name"] and w["to_name"] and len(full) <= 42 else f"{hhmm(r)} {name}  {codes(w)}"

        def what(r):
            return " ".join(x for x in (r["call"], r["type"]) if x)

        def what_line(r):
            return f"{hhmm(r)} {what(r)}" + (f"  {r['desc']}" if r.get("desc") else "")

        def page(headline, lines):
            return {"mode": "idle", "layout": "standard", "label": f"LAST PLANE AT {hhmm(rs[0])}", "accent": "#0b6e4f",
                    "headline": ascii_text(headline), "headline_color": "#ffffff",
                    "lines": [ascii_text(x) for x in (lines + ["", ""])[:2]], "line_colors": ["#ffb000", "#ffb000"]}
        pages = [page(what(rs[0]), [what_line(r)[:42].rstrip() for r in rs[1:]])]
        if any((r.get("who") or {}).get("airline") or (r.get("who") or {}).get("from") for r in rs):
            pages.insert(0, page(who_big(rs[0]), [who_line(r) for r in rs[1:]]))
        return pages

    def fetch(self):
        s = self.store.get_settings()
        loc, c = s["location"], s["modules"]["planes"]
        nm = max(1, math.ceil(float(c["radius_km"]) / 1.852) + 1)
        data = http_json(f"https://opendata.adsb.fi/api/v3/lat/{loc['lat']}/lon/{loc['lon']}/dist/{nm}")
        near = []
        for a in data.get("ac", []):
            alt = a.get("alt_baro")
            if not isinstance(alt, (int, float)) or "dst" not in a:
                continue  # on the ground, or no position
            km = a["dst"] * 1.852
            if km <= float(c["radius_km"]) and alt <= int(c["max_alt_ft"]):
                near.append({**a, "km": km})
        near.sort(key=lambda a: a["km"])
        self.data = near
        for a in near:
            self.flight_info(a.get("flight") or "")  # ready for the overhead screen
            self.remember(a)
        self.fill_in(loc)

    def candidates(self, now):
        out = []
        if self.cfg().get("recent", True):
            pages = self.recent_pages(now)
            if pages:
                out.append({"priority": 0, "key": "planes-recent",
                            "screen": pages[int(time.time() / FLIP_SECONDS) % len(pages)]})
        return self.overhead(now) or out

    def preview_screen(self, now):
        pages = self.recent_pages(now)
        return (pages, None) if pages else (None, "No planes have come overhead in the last 24 hours")

    def preview_overhead(self, now):
        """The overhead screen for the plane that's here now, else the last one, else an example."""
        if self.data:
            a = self.data[0]
            return self.overhead_pages(a, self.who((a.get("flight") or "").strip(), a)), None
        if self.recent:
            r = self.recent[0]
            old = {"flight": r["call"], "t": r["type"], "desc": r["desc"], "alt_baro": r["alt"]}  # saved before "a" was
            return self.overhead_pages(r.get("a") or old, r.get("who")), None
        return self.overhead_pages(
            {"flight": "BAW1443", "t": "A20N", "r": "G-TTNA", "desc": "AIRBUS A-320neo", "alt_baro": 9200,
             "baro_rate": 1800, "km": 2.1, "dir": 45, "track": 150},
            {"airline": "British Airways", "from": "EDI", "to": "LHR",
             "from_name": "Edinburgh", "to_name": "London Heathrow"}), None

    def overhead(self, now):
        if not self.data:
            return []
        t, show = time.time(), float(self.cfg().get("show_seconds", 25))
        for h, first in list(self.seen.items()):
            if t - first > 600:
                del self.seen[h]  # cool-down over: may alert again
        for a in self.data:
            first = self.seen.setdefault(a["hex"], t)
            if t - first > show:
                continue
            pages = self.overhead_pages(a, self.who((a.get("flight") or "").strip(), a))
            # equal turns that fill the show time
            turns = max(2, round(show / FLIP_SECONDS))
            turn = min(int((t - first) * turns / show), turns - 1)
            return [{"priority": P_PLANE, "key": "plane-" + a["hex"], "screen": pages[turn % len(pages)]}]
        return []

    def overhead_pages(self, a: dict, who: dict | None) -> list[dict]:
        """The airline with the route (when either is known), then the flight details."""
        call = (a.get("flight") or a.get("r") or a.get("hex") or "").strip()
        parts = [a.get("t") or "?"]
        if isinstance(a.get("alt_baro"), (int, float)):
            parts.append(f"{a['alt_baro']:,} ft")
        if "km" in a:
            rate = a.get("baro_rate", 0) or 0
            parts.append("climbing" if rate > 300 else "descending" if rate < -300 else "level")
            parts.append(f"{a['km']:.1f} km {compass(a.get('dir', 0))}")

        def page(headline, l1, l2):
            return {"mode": "plane", "layout": "standard", "label": "PLANE OVERHEAD", "accent": "#0b6e4f",
                    "heading": int(a["track"]) if a.get("track") is not None else -1,
                    "headline": ascii_text(headline), "headline_color": "#ffffff",
                    "lines": [ascii_text(l1), ascii_text(l2)], "line_colors": ["#ffb000", "#9a9a9a"]}
        pages = [page(call, "  ".join(parts), " ".join(x for x in (a.get("r", ""), a.get("desc", "")) if x))]
        if who and who.get("from"):
            codes = f"{who['from']} > {who['to']}"
            names = f"{who['from_name']} > {who['to_name']}" if who["from_name"] and who["to_name"] else codes
            pages.insert(0, page(who["airline"], names, f"{codes}  {call}") if who["airline"]
                         else page(codes, names, call))
        elif who and who.get("airline"):
            pages.insert(0, page(who["airline"], "Route not known", call))
        return pages


# ---- trains (Realtime Trains: needs a token) -----------------------------------
class Trains(Module):
    """Departures (and, with RTT's detailed mode, passing and freight trains) from
    Realtime Trains' API (data.rtt.io), with the key saved under API keys.

    The saved key is a long-life refresh token; it's swapped for a short-life
    access token (about 20 minutes) only when the last one runs out. Limits on a
    personal key: 10 a minute, 100 an hour, 1000 a day. This polls every 2
    minutes while trains are due and every 15 when the next 2 hours are empty,
    and stops for the day at a cap (default 800).
    """
    name = "trains"
    interval = 120
    API = "https://data.rtt.io"

    def __init__(self, store, registry):
        super().__init__(store, registry)
        self.token, self.token_until, self.entitlements = "", 0.0, []
        self.calls = {"day": "", "n": 0}
        self.units: dict[str, dict] = {}  # service uid -> {"units": [...], "at": time}

    def _count(self) -> None:
        today = dt.date.today().isoformat()
        if self.calls["day"] != today:
            self.calls = {"day": today, "n": 0}
        if self.calls["n"] >= int(self.cfg().get("daily_cap", 800)):
            raise RuntimeError("daily call cap reached: resumes tomorrow")
        self.calls["n"] += 1

    def _get(self, path: str, token: str, retry: bool = True) -> dict:
        self._count()
        req = urllib.request.Request(self.API + path, headers={"Authorization": f"Bearer {token}", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited(self.API + path.split("?")[0], int(e.headers.get("Retry-After") or 300)) from None
            if e.code in (401, 403):
                if retry and token == self.token and not path.startswith("/api/"):
                    self.token_until = 0  # the access token ran out early: get a new one and try again
                    return self._get(path, self.access_token(), retry=False)
                self.token_until = 0
                raise RuntimeError(f"RTT refused the key (HTTP {e.code}): check it under API keys") from None
            raise

    def access_token(self) -> str:
        key = self.store.get_key("rtt") or self.cfg().get("token", "")
        if not key:
            raise RuntimeError("needs a Realtime Trains API key: add it in this card")
        if time.time() < self.token_until - 60:
            return self.token
        try:
            d = self._get("/api/get_access_token", key)
        except RuntimeError:
            # some keys are long-life access tokens rather than refresh tokens
            self.token, self.token_until = key, time.time() + 86400
            return key
        self.token = d["token"]
        self.entitlements = d.get("entitlements", [])
        try:
            self.token_until = dt.datetime.fromisoformat(d["validUntil"]).timestamp()
        except (KeyError, ValueError):
            self.token_until = time.time() + 900
        return self.token

    def fetch(self):
        now = local_now()
        q = self.quiet_until(now)
        if q:  # the quiet hours set in the card: no calls until they end
            self.data = {**(self.data or {}), "services": [], "quiet": True}
            self.interval = max(60, (q - now).total_seconds())
            return
        code = (self.cfg().get("station") or "FLD").upper()
        tok = self.access_token()
        d = self._get(f"/gb-nr/location?code={urllib.parse.quote(code)}&timeWindow=120&detailed=true", tok)
        services = [self.parse(s) for s in d.get("services") or []]
        self.lookup_units(services, now, tok)
        for s in services:
            s["units"] = self.units.get(s["uid"], {}).get("units", [])
        self.data = {"services": services,
                     "station": (d.get("query", {}).get("location") or {}).get("description", code),
                     "detailed": bool(d.get("query", {}).get("detailed")), "at": time.time()}
        self.refresh_stations(tok)
        # every 2 minutes while trains are due; every 15 when the next 2 hours are empty (overnight)
        self.interval = 120 if services else 900

    def quiet_until(self, now: dt.datetime) -> dt.datetime | None:
        c = self.cfg()
        try:
            f = dt.time.fromisoformat(c.get("quiet_from") or "01:00")
            u = dt.time.fromisoformat(c.get("quiet_until") or "05:30")
        except ValueError:
            return None
        if f == u:
            return None
        t = now.time()
        inside = f <= t < u if f < u else (t >= f or t < u)
        if not inside:
            return None
        end = dt.datetime.combine(now.date(), u, now.tzinfo)
        return end if end > now else end + dt.timedelta(days=1)

    def lookup_units(self, services: list[dict], now: dt.datetime, tok: str) -> None:
        # Unit numbers sit on the service, not the station list: ask for at most two
        # trains due in the next 45 minutes, once each (again after 15 minutes if
        # nothing was allocated yet). Needs allowAllocationsPassenger on the key.
        if not any("Allocation" in e for e in self.entitlements):
            return
        cutoff = time.time() - 6 * 3600
        self.units = {k: v for k, v in self.units.items() if v["at"] > cutoff}
        asked = 0
        for s in services:
            try:
                when = dt.datetime.fromisoformat(s["real"] or s["sched"]).replace(tzinfo=now.tzinfo)
            except ValueError:
                continue
            if not s["uid"] or not (now - dt.timedelta(minutes=2) <= when <= now + dt.timedelta(minutes=45)):
                continue
            if s["passing"] or not s["passenger"]:  # no allocation data for these on this plan
                continue
            # once when first in range, and once more in its last 10 minutes if nothing came back
            got = self.units.get(s["uid"])
            if got and (got["units"] or got.get("tries", 1) >= 2 or when - now > dt.timedelta(minutes=10)):
                continue
            if asked >= 1:
                break
            asked += 1
            try:
                d = self._get(f"/gb-nr/service?uniqueIdentity={urllib.parse.quote(s['uid'])}&detailed=true", tok)
            except RuntimeError:
                raise
            except Exception:
                continue
            units = []
            for a in (d.get("service") or {}).get("allocationData") or []:
                for item in a.get("allocationItems") or []:
                    if item.get("identity") and not item.get("identitySuppressed"):
                        units.append(str(item["identity"]))
            self.units[s["uid"]] = {"units": units[:4], "at": time.time(), "tries": (got or {}).get("tries", 0) + 1}

    def refresh_stations(self, tok: str) -> None:
        # The station list for the admin's search: weekly, one call
        p = self.store.dir / "stations.json"
        try:
            if time.time() - p.stat().st_mtime < 7 * 86400:
                return
        except OSError:
            pass
        try:
            d = self._get("/data/stops", tok)
        except Exception:
            return
        stops = sorted({(s["shortCode"], s["description"]) for s in d.get("stops", []) if s.get("shortCode")}, key=lambda x: x[1])
        if stops:
            p.write_text(json.dumps(stops))

    @staticmethod
    def parse(s: dict) -> dict:
        t, m = s.get("temporalData", {}), s.get("scheduleMetadata", {})
        dep, arr = t.get("departure") or {}, t.get("arrival") or {}
        side = dep or arr or t.get("pass") or {}

        def first(*ks):
            for k in ks:
                if side.get(k):
                    return side[k]
            return ""

        sched = first("scheduleAdvertised", "scheduleInternal")
        real = first("realtimeActual", "realtimeForecast", "realtimeEstimate")
        loc = s.get("locationMetadata") or {}
        plat = loc.get("platform")
        if isinstance(plat, dict):
            plat = plat.get("actual") or plat.get("planned") or plat.get("forecast") or ""
        units: list[str] = []

        o = (s.get("origin") or [{}])[0].get("location", {}).get("description", "")
        dst = (s.get("destination") or [{}])[-1].get("location", {}).get("description", "")
        return {
            "uid": m.get("uniqueIdentity", ""),
            "sched": sched, "real": real, "cancelled": bool(side.get("isCancelled")),
            "passing": t.get("displayAs") == "PASS" or not dep and not arr,
            "passenger": bool(m.get("inPassengerService", True)),
            "operator": (m.get("operator") or {}).get("name") or (m.get("operator") or {}).get("code", ""), "headcode": m.get("trainReportingIdentity", ""),
            "origin": o, "dest": dst, "platform": str(plat or ""), "units": units[:4],
        }

    @staticmethod
    def hhmm(iso: str) -> str:
        return iso[11:16] if len(iso) >= 16 else "?"

    def status(self, s: dict) -> tuple[str, str]:
        if s["cancelled"]:
            return "Cancelled", "#ff5252"
        try:
            late = round((dt.datetime.fromisoformat(s["real"]) - dt.datetime.fromisoformat(s["sched"])).total_seconds() / 60)
        except ValueError:
            return "", "#9a9a9a"
        if late >= 1:
            return f"Exp {self.hhmm(s['real'])} ({late} late)", "#ffb74d"
        return "On time", "#66bb6a"

    def upcoming(self, now: dt.datetime) -> list[dict]:
        out = []
        for s in (self.data or {}).get("services", []):
            try:
                sched = dt.datetime.fromisoformat(s["sched"]).replace(tzinfo=now.tzinfo)
                real = dt.datetime.fromisoformat(s["real"]).replace(tzinfo=now.tzinfo) if s["real"] else sched
            except ValueError:
                continue
            # a forecast more than an hour early is stale data: use the timetable
            when = real if real > sched - dt.timedelta(hours=1) else sched
            if when >= now - dt.timedelta(minutes=1):
                out.append({**s, "when": when})
        return sorted(out, key=lambda s: s["when"])

    @staticmethod
    def kind(s: dict) -> str:
        """passenger, ecs, light, freight or other, from the first digit of the headcode.
        RTT only says whether a train carries passengers; not carrying them isn't always freight."""
        if s["passenger"]:
            return "passenger"
        # 5 = empty coaching stock, 0 = light engine, 4/6/7/8 = freight. The rest (1, 2, 3, 9)
        # can be empty, test, railhead or mail trains, so they get no particular name.
        # No headcode: assume freight.
        return {"5": "ecs", "0": "light", "1": "other", "2": "other", "3": "other", "9": "other"}.get(s["headcode"][:1], "freight")

    def describe(self, s: dict) -> str:
        if s["passenger"] and not s["passing"]:
            return ascii_text(f"{self.hhmm(s['sched'])} {s['dest']}")
        what = {"ecs": "ECS", "light": "Light loco", "freight": "Freight"}.get(self.kind(s), "Pass")
        return ascii_text(f"{self.hhmm(s['real'] or s['sched'])} {what} {s['headcode']} {s['dest']}")

    def screen(self, now: dt.datetime) -> dict | None:
        # The next train of any kind (stopping, passing or freight), then the one after
        up = self.upcoming(now)
        if not up:
            return None
        first = up[0]
        st, colour = self.status(first)
        if first["passing"] or not first["passenger"]:
            bits = [f"{first['operator']}", f"{first['origin']} > {first['dest']}" if first["origin"] else first["dest"]]
            colour = "#ffd54f"
        else:
            bits = [st] + ([f"Plat {first['platform']}"] if first["platform"] else [])
        if first["units"]:
            bits.append("/".join(first["units"]))
        lines, cols = [ascii_text("  ".join(b for b in bits if b))], [colour]
        if len(up) > 1:
            nxt = up[1]
            st2, c2 = self.status(nxt)
            lines.append(self.describe(nxt) + (f" {st2}" if nxt["passenger"] and not nxt["passing"] and st2 != "On time" else ""))
            cols.append(c2 if nxt["cancelled"] or "late" in st2 else "#9a9a9a")
        station = (self.data or {}).get("station", "")
        return {"mode": "train", "layout": "train", "label": fit_label(f"TRAINS {station}"), "accent": "#1a237e",
                "headline": self.describe(first), "headline_color": "#ffffff", "lines": lines, "line_colors": cols}
    def passing_screen(self, s: dict) -> dict:
        kind = self.kind(s)
        label = {"ecs": "ECS PASSING", "light": "LIGHT ENGINE PASSING", "freight": "FREIGHT PASSING"}.get(kind, "TRAIN PASSING")
        route = f"{s['origin']} > {s['dest']}" if s["origin"] else s["dest"]
        units = "/".join(s["units"])
        return {"mode": "train", "layout": "train", "label": label,
                "accent": "#6d4c41" if kind in ("freight", "light") else "#1a237e",
                "headline": ascii_text(f"{s['headcode']} {s['operator']}".strip()), "headline_color": "#ffffff",
                "lines": [ascii_text(route), ascii_text(f"Passing {self.hhmm(s['real'] or s['sched'])}" + (f"  {units}" if units else ""))],
                "line_colors": ["#ffd54f", "#9a9a9a"]}

    def candidates(self, now):
        out = []
        sc = self.screen(now)
        if sc:
            out.append({"priority": 0, "key": "trains", "screen": sc})
        # a passing or freight train (detailed mode only) interrupts for its last 3 minutes
        for s in self.upcoming(now):
            if (s["passing"] or not s["passenger"]) and s["when"] - now <= dt.timedelta(minutes=3):
                out.append({"priority": P_TRAIN, "key": f"train-pass-{s['headcode']}", "screen": self.passing_screen(s)})
                break
        return out

    def summary(self) -> dict:
        d = self.data or {}
        return {"calls_today": self.calls["n"] if self.calls["day"] == dt.date.today().isoformat() else 0,
                "cap": int(self.cfg().get("daily_cap", 800)), "detailed": d.get("detailed", False), "quiet": d.get("quiet", False),
                "entitlements": self.entitlements, "station": d.get("station", ""),
                "services": [{**{k: v for k, v in s.items() if k != "when"}, "kind": self.kind(s)} for s in self.upcoming(local_now())[:8]]}


# ---- bin day -------------------------------------------------------------------
class Bins(Module):
    name = "bins"
    interval = 3600

    def next_dates(self, today: dt.date):
        out = []
        for c in self.cfg().get("collections", []):
            try:
                first = dt.date.fromisoformat(c["first"])
                every = max(1, int(c["every_days"]))
            except (KeyError, ValueError, TypeError):
                continue
            n = max(0, math.ceil((today - first).days / every))
            out.append({**c, "date": first + dt.timedelta(days=n * every)})
        return out

    def candidates(self, now):
        today = now.date()
        h, m = (int(x) for x in self.cfg().get("remind_from", "17:00").split(":"))
        due = []
        for c in self.next_dates(today):
            if c["date"] == today + dt.timedelta(days=1) and (now.hour, now.minute) >= (h, m):
                due.append((c, "tomorrow"))
            elif c["date"] == today and now.hour < 12:  # collections are in the morning
                due.append((c, "today"))
        if not due:
            return []
        return [{"priority": 0, "key": "bins", "screen": self.screen([c for c, _ in due], due[0][1])}]

    def upcoming(self, today: dt.date, weeks: int = 6) -> list[dict]:
        # every collection in the next few weeks, grouped by day, for the admin
        days: dict[dt.date, list] = {}
        for c in self.cfg().get("collections", []):
            try:
                first = dt.date.fromisoformat(c["first"])
                every = max(1, int(c["every_days"]))
            except (KeyError, ValueError, TypeError):
                continue
            d = first + dt.timedelta(days=max(0, math.ceil((today - first).days / every)) * every)
            while d <= today + dt.timedelta(weeks=weeks):
                days.setdefault(d, []).append({"name": c.get("name", "?"), "color": c.get("color", "#ffffff")})
                d += dt.timedelta(days=every)
        return [{"date": d.isoformat(), "bins": b} for d, b in sorted(days.items())]

    @staticmethod
    def when_label(day: dt.date, today: dt.date) -> str:
        if day == today:
            return "today"
        if day == today + dt.timedelta(days=1):
            return "tomorrow"
        return f"{day:%a} {day.day} {day:%b}"

    @staticmethod
    def led_color(c: str) -> str:
        # black is "off" on LEDs: lift very dark colours so the bin still shows
        try:
            r, g, b = (int(c.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        except ValueError:
            return "#ffffff"
        return "#505050" if max(r, g, b) < 0x40 else c

    def screen(self, bins: list[dict], when: str) -> dict:
        # Layout "bins": a wheelie bin per bin, each in its own colour, name below.
        # headline/lines are a fallback for older renderers that draw "standard".
        bins = bins[:4]
        names = " + ".join(ascii_text(c["name"]) for c in bins)
        return {
            "mode": "bin", "layout": "bins", "label": f"BIN DAY {when.upper()}",
            "accent": self.led_color(bins[0].get("color", "#2e7d32")) if len(bins) == 1 else "#303030",
            "bins": [{"name": ascii_text(c["name"])[:15], "color": self.led_color(c.get("color", "#ffffff"))} for c in bins],
            "headline": names, "headline_color": self.led_color(bins[0].get("color", "#ffffff")),
            "lines": ["Put the bins out tonight" if when == "tomorrow" else
                      "Collection today: bins out now" if when == "today" else "Next collection", ""],
            "line_colors": ["#c0c0c0", "#9a9a9a"],
        }


# ---- next flight -----------------------------------------------------------------
class Flights(Module):
    """Countdown to the next flight, and live tracking while it's in the air.

    Free by default: route, airline, callsign and airport positions from adsbdb
    (no key, once per flight); live position from adsb.fi by callsign (no key).
    With an AeroDataBox key: the real schedule, terminal, gate, aircraft and status,
    rationed to stay inside the free Basic plan (400 units a month, 2 per lookup):
    daily from 3 days before, hourly from 6 hours before, every 30 minutes from
    90 minutes before until departure. About 12 lookups (24 units) per flight, and
    never more than the monthly budget set in the admin (default 300 units).
    """
    name = "flights"
    interval = 600
    CACHE = "flights-cache.json"
    UNITS_PER_LOOKUP = 2

    def upcoming(self, now: dt.datetime) -> list[dict]:
        out = []
        for f in self.cfg().get("list", []):
            try:
                day = dt.date.fromisoformat(f["date"])
                hh, mm = (int(x) for x in (f.get("time") or "00:00").split(":"))
            except (KeyError, ValueError):
                continue
            when = dt.datetime.combine(day, dt.time(hh, mm)).astimezone()
            info = (self.data or {}).get(self.cache_key(f), {})
            if info.get("dep_local"):
                try:
                    when = dt.datetime.fromisoformat(info["dep_local"])
                except ValueError:
                    pass
            arrive = self.arrival(when, info)
            if arrive > now - dt.timedelta(minutes=30):
                out.append({**f, "when": when, "arrive": arrive, "info": info})
        return sorted(out, key=lambda x: x["when"])

    @staticmethod
    def arrival(dep: dt.datetime, info: dict) -> dt.datetime:
        if info.get("arr_sched"):
            try:
                return dt.datetime.fromisoformat(info["arr_sched"].replace(" ", "T"))
            except ValueError:
                pass
        if info.get("from_lat") is not None and info.get("to_lat") is not None:
            km = haversine_km(info["from_lat"], info["from_lon"], info["to_lat"], info["to_lon"])
            return dep + dt.timedelta(minutes=40 + km / 13)  # ~780 km/h plus taxi and climb
        return dep + dt.timedelta(hours=3)

    @staticmethod
    def cache_key(f: dict) -> str:
        return f"{f.get('flight', '').replace(' ', '').upper()}@{f.get('date', '')}"

    def usage(self) -> dict:
        u = (self.data or {}).get("_usage", {})
        month = dt.date.today().strftime("%Y-%m")
        if u.get("month") != month:
            u = {"month": month, "units": 0, "lookups": 0}
        u["budget"] = int(self.cfg().get("adb_budget", 300))
        return u

    def fetch(self):
        p = self.store.dir / self.CACHE
        try:
            cache = json.loads(p.read_text())
        except (OSError, ValueError):
            cache = {}
        self.data = cache
        now = local_now()
        key = self.store.get_key("aerodatabox")
        usage = self.usage()
        errors, tracking = [], False
        for f in self.upcoming(now):
            ck, num = self.cache_key(f), f.get("flight", "").replace(" ", "").upper()
            info = cache.get(ck, {})
            if not num:
                continue
            if "to_lat" not in info and time.time() - info.get("route_at", 0) > 86400:
                try:  # route, callsign and airport positions, free, once per flight
                    r = http_json(f"https://api.adsbdb.com/v0/callsign/{urllib.parse.quote(num)}")["response"]
                    fr = r.get("flightroute") if isinstance(r, dict) else None
                    if fr:
                        o, d = fr["origin"], fr["destination"]
                        info.update({
                            "airline": fr["airline"]["name"], "callsign": fr.get("callsign_icao") or num,
                            "from": o["iata_code"], "from_city": o["municipality"], "from_lat": o["latitude"], "from_lon": o["longitude"],
                            "to": d["iata_code"], "to_city": d["municipality"], "to_lat": d["latitude"], "to_lon": d["longitude"],
                        })
                    info["route_at"] = time.time()
                    time.sleep(1)
                except Exception as e:
                    errors.append(f"{num} route: {e}")
            left = (f["when"] - now).total_seconds()
            due = (86400 if left > 6 * 3600 else 3600 if left > 5400 else 1800)
            if (key and -1800 < left <= 3 * 86400 and time.time() - info.get("adb_at", 0) > due
                    and usage["units"] + self.UNITS_PER_LOOKUP <= usage["budget"]):
                try:
                    usage["units"] += self.UNITS_PER_LOOKUP
                    usage["lookups"] += 1
                    info.update(self.aerodatabox(key, num, f["date"]))
                    info["adb_at"] = time.time()
                except Exception as e:
                    errors.append(f"{num} details: {e}")
            # live tracking from 30 minutes before departure until after landing
            if f["when"] - dt.timedelta(minutes=30) <= now <= f["arrive"] + dt.timedelta(minutes=30):
                tracking = True
                info["live"] = self.track(info.get("callsign") or num)
                info["live_at"] = time.time()
            else:
                info.pop("live", None)
            cache[ck] = info
        cache["_usage"] = {k: usage[k] for k in ("month", "units", "lookups")}
        p.write_text(json.dumps(cache))
        self.data = cache
        self.interval = 60 if tracking else 600
        if errors:
            raise RuntimeError("; ".join(errors)[:200])

    @staticmethod
    def track(callsign: str) -> dict | None:
        """Where the plane is now, from adsb.fi (free). None when it's not seen."""
        try:
            d = http_json(f"https://opendata.adsb.fi/api/v2/callsign/{urllib.parse.quote(callsign)}")
        except Exception:
            return None
        ac = (d.get("ac") or [])
        if not ac or ac[0].get("lat") is None:
            return None
        a = ac[0]
        alt = a.get("alt_baro")
        return {"lat": a["lat"], "lon": a["lon"], "alt_ft": alt if isinstance(alt, (int, float)) else 0,
                "on_ground": alt == "ground", "gs_kt": a.get("gs") or 0, "track": a.get("track") or 0,
                "rate": a.get("baro_rate") or 0, "seen": time.time()}

    @staticmethod
    def aerodatabox(key: str, num: str, date: str) -> dict:
        req = urllib.request.Request(
            f"https://aerodatabox.p.rapidapi.com/flights/number/{urllib.parse.quote(num)}/{date}",
            headers={"X-RapidAPI-Key": key, "X-RapidAPI-Host": "aerodatabox.p.rapidapi.com", "User-Agent": UA})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                body = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 429:
                raise RateLimited(req.full_url, 3600) from None
            raise
        flights = json.loads(body) if body.strip() else []
        if not flights:
            return {"status": "not found for that date"}
        x = flights[0]
        dep, arr = x.get("departure", {}), x.get("arrival", {})

        def t(side, k):
            return (side.get(k) or {}).get("local", "")

        out = {
            "status": x.get("status", ""), "aircraft": (x.get("aircraft") or {}).get("model", ""),
            "airline": (x.get("airline") or {}).get("name", ""),
            "terminal": dep.get("terminal", ""), "gate": dep.get("gate", ""),
            "dep_sched": t(dep, "scheduledTime"), "dep_rev": t(dep, "revisedTime"),
            "arr_sched": t(arr, "revisedTime") or t(arr, "scheduledTime"),
        }
        local = out["dep_rev"] or out["dep_sched"]
        if local:  # "2027-03-06 07:15+00:00" -> ISO
            out["dep_local"] = local.replace(" ", "T")
        return {k: v for k, v in out.items() if v}

    def progress(self, f: dict) -> dict | None:
        """Live position as distance flown, distance left and time left."""
        i, live = f["info"], f["info"].get("live")
        if not live or i.get("to_lat") is None:
            return None
        total = haversine_km(i["from_lat"], i["from_lon"], i["to_lat"], i["to_lon"])
        left = haversine_km(live["lat"], live["lon"], i["to_lat"], i["to_lon"])
        speed = live["gs_kt"] * 1.852
        return {"pct": max(0, min(100, round(100 * (1 - left / total)))) if total else 0, "left_km": round(left),
                "eta_min": round(left / speed * 60) if speed > 150 else None, **live}

    def screen(self, f: dict, now: dt.datetime) -> dict:
        i = f["info"]
        frm, to = i.get("from", ""), i.get("to", "")
        route = f"{frm} > {to} " if frm and to else ""
        num = f.get("flight", "").upper()
        pr = self.progress(f)
        if pr and not pr["on_ground"] and pr["alt_ft"] > 500:
            bar = 20
            filled = round(bar * pr["pct"] / 100)
            eta = f"{pr['eta_min'] // 60}h {pr['eta_min'] % 60:02d}m to go" if pr["eta_min"] and pr["eta_min"] >= 60 else (
                f"{pr['eta_min']} min to go" if pr["eta_min"] else "")
            return {"mode": "plane", "layout": "standard", "label": f"IN THE AIR {num}", "accent": "#0d47a1",
                    "headline": ascii_text(eta or f"{pr['left_km']} km to go"), "headline_color": "#ffffff",
                    "lines": [ascii_text(f"{frm} [{'#' * filled}{'-' * (bar - filled)}] {to} {pr['pct']}%"),
                              ascii_text(f"{pr['alt_ft']:,} ft  {round(pr['gs_kt'])} kt  {pr['left_km']} km left")],
                    "line_colors": ["#8fc3ff", "#9a9a9a"]}
        when = f["when"].astimezone()
        line1 = f"{num} {f'{when:%a} {when.day} {when:%b %H:%M}'}"
        extras = [x for x in (i.get("status"), f"T{i['terminal']}" if i.get("terminal") else "",
                              f"Gate {i['gate']}" if i.get("gate") else "", i.get("aircraft")) if x]
        line2 = " ".join(extras) if extras else (
            f"{i.get('from_city', '')} to {i.get('to_city', '')}" if i.get("to_city") else (f.get("note") or ""))
        left = f["when"] - now
        head = route + ("boarding soon" if -1800 < left.total_seconds() <= 0 else countdown(left))
        if now > f["when"] + dt.timedelta(minutes=20):
            head = route + ("landed" if pr and pr["on_ground"] else "on the way")
        return {"mode": "plane", "layout": "standard", "label": "NEXT FLIGHT", "accent": "#0d47a1",
                "headline": ascii_text(head), "headline_color": "#ffffff",
                "lines": [ascii_text(line1), ascii_text(line2)], "line_colors": ["#8fc3ff", "#9a9a9a"]}

    def candidates(self, now):
        up = self.upcoming(now)
        if not up:
            return []
        f = up[0]
        # while in the air (and Track me is on) it interrupts the rotation like an alert
        flying = bool(self.progress(f)) and self.cfg().get("track", True) and f["when"] <= now
        return [{"priority": 15 if flying else 0, "key": "flight", "screen": self.screen(f, now)}]

    def track_view(self, now: dt.datetime, only: str | None = None) -> dict | None:
        """What the family tracking page shows: no settings, no notes, nothing private.
        only: a share link's flight (cache key); the link shows that flight and no other."""
        up = [f for f in self.upcoming(now) if only is None or self.cache_key(f) == only]
        if not up:
            return None
        f = up[0]
        i, pr = f["info"], self.progress(f)
        return {"flight": f.get("flight", "").upper(), "airline": i.get("airline", ""),
                "from": i.get("from", ""), "from_city": i.get("from_city", ""),
                "to": i.get("to", ""), "to_city": i.get("to_city", ""),
                "departs": f["when"].isoformat(), "arrives": f["arrive"].isoformat(), "status": i.get("status", ""),
                "from_pos": [i.get("from_lat"), i.get("from_lon")], "to_pos": [i.get("to_lat"), i.get("to_lon")],
                "live": pr, "screen": self.screen(f, now)}


# ---- next holidays ---------------------------------------------------------------
HOLIDAY_TYPES = {  # type -> (status bar icon, accent colour)
    "beach": ("beach", "#00838f"), "cruise": ("ship", "#1565c0"), "city": ("city", "#6a1b9a"),
    "staycation": ("home", "#2e7d32"), "ski": ("snow", "#0277bd"), "camping": ("tent", "#558b2f"),
    "other": ("plane", "#ef6c00"),
}


class Holidays(Module):
    name = "holidays"
    interval = 3600

    def upcoming(self, today: dt.date) -> list[dict]:
        out = []
        for h in self.cfg().get("list", []):
            try:
                start = dt.date.fromisoformat(h["start"])
                end = dt.date.fromisoformat(h.get("end") or h["start"])
            except (KeyError, ValueError):
                continue
            if end >= today:
                out.append({**h, "start_d": start, "end_d": end})
        return sorted(out, key=lambda h: h["start_d"])

    def screen(self, h: dict, today: dt.date) -> dict:
        icon, accent = HOLIDAY_TYPES.get(h.get("type", "other"), HOLIDAY_TYPES["other"])
        s, e = h["start_d"], h["end_d"]
        nights = (e - s).days
        if s <= today:
            head = f"Day {(today - s).days + 1} of {nights + 1}"
            label = "ON HOLIDAY"
        else:
            d = (s - today).days
            head = "Tomorrow!" if d == 1 else f"{d} days to go"
            label = "NEXT HOLIDAY"
        dates = f"{s:%a} {s.day} {s:%b}" + (f" to {e:%a} {e.day} {e:%b}" if nights else "")
        kind = h.get("type", "other").capitalize()
        return {"mode": "idle", "icon": icon, "layout": "standard", "label": label, "accent": accent,
                "headline": ascii_text(f"{h.get('name', 'Holiday')}: {head}"), "headline_color": "#ffffff",
                "lines": [ascii_text(dates + (f", {nights} nights" if nights else "")), ascii_text(kind)],
                "line_colors": ["#ffd54f", "#9a9a9a"]}

    def candidates(self, now):
        up = self.upcoming(now.date())[: int(self.cfg().get("show", 2))]
        return [{"priority": 0, "key": f"holiday-{i}", "screen": self.screen(h, now.date())} for i, h in enumerate(up)]


# ---- nearest airports' radio frequencies (OurAirports, admin only) ---------------
class Airports(Module):
    # Community data from OurAirports, refreshed weekly: 12.8 MB + 1.3 MB of CSV,
    # streamed and filtered to airports within RADIUS_KM, so memory stays small.
    name = "airports"
    interval = 7 * 86400
    min_gap = 0  # a settings save only refetches if the home location moved (cache check)
    RADIUS_KM = 150
    BASE = "https://davidmegginson.github.io/ourairports-data/"
    CACHE = "airports-cache.json"

    def enabled(self) -> bool:
        return True  # admin information only, never on the display

    def fetch(self):
        loc = self.store.get_settings()["location"]
        p = self.store.dir / self.CACHE
        try:
            c = json.loads(p.read_text())
            if time.time() - c["at"] < self.interval and c.get("home") == [loc["lat"], loc["lon"]]:
                self.data = c["airports"]
                return
        except (OSError, ValueError, KeyError):
            pass
        near = {}
        for row in self.csv_rows("airports.csv"):
            if row.get("type") not in ("large_airport", "medium_airport", "small_airport"):
                continue
            try:
                km = haversine_km(loc["lat"], loc["lon"], float(row["latitude_deg"]), float(row["longitude_deg"]))
            except (KeyError, ValueError):
                continue
            if km <= self.RADIUS_KM:
                near[row["ident"]] = {"ident": row["ident"], "name": row["name"], "type": row["type"],
                                      "km": round(km, 1), "freqs": []}
        time.sleep(2)
        for row in self.csv_rows("airport-frequencies.csv"):
            a = near.get(row.get("airport_ident"))
            if a:
                try:
                    mhz = float(row["frequency_mhz"])
                except (KeyError, ValueError):
                    continue
                if 108 <= mhz <= 137:  # airband only; the data has the odd stray entry
                    a["freqs"].append({"type": row["type"], "desc": row["description"], "mhz": mhz})
        # "controlled": has a tower, approach or radar frequency
        ctrl = [a for a in near.values()
                if any(f["type"].upper() in ("TWR", "APP", "RDR", "RADAR", "A/G", "AFIS") for f in a["freqs"])]
        ctrl.sort(key=lambda a: a["km"])
        self.data = ctrl[:8]
        p.write_text(json.dumps({"at": time.time(), "home": [loc["lat"], loc["lon"]], "airports": self.data}))

    def csv_rows(self, name: str):
        import csv
        import io
        req = urllib.request.Request(self.BASE + name, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            yield from csv.DictReader(io.TextIOWrapper(r, encoding="utf-8", newline=""))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


# ---- idle board (split screen: F1 left, weather or trains right) -----------------
class Clock(Module):
    name = "clock"
    interval = 3600

    def candidates(self, now):
        left = {"title": now.strftime("%A").upper(), "big": now.strftime("%d %b").lstrip("0"),
                "sub": [now.strftime("%B %Y"), ""], "title_color": "#ffb000", "sub_color": "#a0a0a0"}
        f1 = self.registry.get("f1")
        if f1 and f1.enabled() and f1.data:
            nxt, _ = f1.next_and_live(now)
            if nxt:
                left = {"title": ("F1 " + F1.short_meeting(nxt["meeting"]))[:21],
                        "big": countdown(nxt["start"] - now),
                        "sub": [f"{nxt['session']} {F1.when(nxt)}"[:21], ""],
                        "title_color": "#e10600", "sub_color": "#a0a0a0"}
        right = {"title": "FAULDHOUSE", "big": now.strftime("%H:%M"), "sub": ["", ""],
                 "title_color": "#ffb000", "sub_color": "#a0a0a0"}
        w = self.registry.get("weather")
        ws = w.summary() if w and w.enabled() else None
        if ws:
            right = {"title": "WEATHER", "big": f"{ws['temp']}C",
                     "sub": [ws["now"][:21], f"{ws['days'][0]['hi']}/{ws['days'][0]['lo']}C today"],
                     "title_color": "#8fc3ff", "big_color": "#ffffff", "sub_color": "#a0a0a0"}
        loc = self.store.get_settings()["location"]["name"]
        return [{"priority": 0, "key": "idle-board", "screen": {
            "mode": "idle", "layout": "split", "label": fit_label(loc), "accent": "#1c3f8f",
            "left": left, "right": right,
        }}]


ALL = [Clock, Weather, F1, Planes, Trains, Bins, Flights, Holidays, Airports]


def start_all(store) -> dict:
    from . import extra, matter, omoda, tuya  # aurora, warnings, football, darts; Matter; the car; Smart Life
    registry: dict = {}
    for cls in ALL + extra.ALL + [matter.Matter, tuya.Tuya, omoda.Omoda]:
        registry[cls.name] = cls(store, registry)
    for m in registry.values():
        threading.Thread(target=m.run, name=f"module-{m.name}", daemon=True).start()
    return registry
