"""More screens: aurora alert, Met Office warnings, football scores. All free and keyless."""
from __future__ import annotations

import datetime as dt
import math
import re
import time
import urllib.request
import xml.etree.ElementTree as ET

from .modules import UA, Module, ascii_text, countdown, http_json

P_GOAL = 88
P_AURORA = 60
P_WARNING = 55
P_FOOTBALL_LIVE = 45
FLASH = 120  # seconds a new aurora or warning alert takes over


def http_text(url: str, timeout: float = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(4_000_000).decode("utf-8", "replace")


def sun_elevation(lat: float, lon: float, when: dt.datetime) -> float:
    """Approximate solar elevation in degrees (good to about a degree)."""
    t = when.astimezone(dt.timezone.utc)
    n = t.timetuple().tm_yday
    hour = t.hour + t.minute / 60
    g = 2 * math.pi / 365 * (n - 1 + (hour - 12) / 24)
    decl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    eqt = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    ha = math.radians(((hour * 60 + eqt + 4 * lon) / 4) - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(decl) + math.cos(la) * math.cos(decl) * math.cos(ha)
    return math.degrees(math.asin(max(-1.0, min(1.0, cz))))


# ---- aurora (AuroraWatch UK, Lancaster University) --------------------------------
AURORA = {  # status: (accent, headline, line)
    "yellow": ("#827717", "Minor activity", "Might show on camera low on the northern horizon"),
    "amber": ("#e65100", "Aurora possible", "Might be visible by eye from Scotland: look north"),
    "red": ("#b71c1c", "Aurora likely", "Likely visible by eye: get somewhere dark, look north"),
}


class Aurora(Module):
    name = "aurora"
    interval = 600  # AuroraWatch updates a few times an hour; asks clients not to hammer it

    def __init__(self, *a):
        super().__init__(*a)
        self.flash_until = 0.0
        self.last_level = "green"

    def fetch(self):
        xml = http_text("https://aurorawatch-api.lancs.ac.uk/0.2/status/current-status.xml")
        root = ET.fromstring(xml)
        st = root.find("site_status")
        level = st.get("status_id", "green") if st is not None else "green"
        order = ["green", "yellow", "amber", "red"]
        if order.index(level) > order.index(self.last_level) and level in ("amber", "red"):
            self.flash_until = time.time() + FLASH
        self.last_level = level
        self.data = {"level": level, "at": time.time()}

    def dark(self, now: dt.datetime) -> bool:
        loc = self.store.get_settings()["location"]
        return sun_elevation(loc["lat"], loc["lon"], now) < -6

    def screen(self, level: str) -> dict:
        accent, head, line = AURORA[level]
        return {"mode": "idle", "layout": "standard", "label": "AURORA  AuroraWatch UK", "accent": accent,
                "headline": head, "headline_color": {"yellow": "#fff176", "amber": "#ffb74d", "red": "#ff8a80"}[level],
                "lines": [line, f"Status {level}"], "line_colors": ["#ffffff", "#9a9a9a"]}

    def candidates(self, now):
        level = (self.data or {}).get("level", "green")
        if level not in AURORA or not self.dark(now):
            return []
        flash = self.cfg().get("alert", True) and time.time() < self.flash_until
        return [{"priority": P_AURORA if flash else 0, "key": "aurora", "screen": self.screen(level)}]

    def preview_screen(self, now):
        level = (self.data or {}).get("level")
        if level is None:
            return None, "Not loaded yet: give it a few seconds"
        return self.screen(level if level in AURORA else "amber"), None


# ---- Met Office weather warnings (RSS by region) ---------------------------------------
WARN_REGIONS = {
    "os": "Orkney & Shetland", "he": "Highlands & Eilean Siar", "gr": "Grampian", "st": "Strathclyde",
    "ta": "Central, Tayside & Fife", "dg": "Dumfries, Galloway, Lothian & Borders", "ni": "Northern Ireland",
    "wl": "Wales", "nw": "North West England", "ne": "North East England", "yh": "Yorkshire & Humber",
    "wm": "West Midlands", "em": "East Midlands", "ee": "East of England", "sw": "South West England",
    "se": "London & South East England",
}
WARN_COLOURS = {"yellow": ("#f9a825", "#fff176"), "amber": ("#e65100", "#ffb74d"), "red": ("#b71c1c", "#ff8a80")}


class Warnings(Module):
    name = "warnings"
    interval = 900

    def __init__(self, *a):
        super().__init__(*a)
        self.seen: set[str] = set()
        self.flash: dict[str, float] = {}

    @staticmethod
    def parse_item(title: str, desc: str) -> dict:
        text = f"{title} {desc}"
        level = next((c for c in ("red", "amber", "yellow") if re.search(rf"\b{c}\b", text, re.I)), "yellow")
        m = re.search(r"warning of (.+?) affecting", text, re.I)
        hazard = (m.group(1) if m else "severe weather").strip()
        m = re.search(r"valid from (\d{4} \w{3} \d{1,2} \w{3}) to (\d{4} \w{3} \d{1,2} \w{3})", text, re.I)
        valid = f"{m.group(1)} to {m.group(2)}" if m else ""
        return {"level": level, "hazard": hazard, "valid": valid, "text": desc}

    def fetch(self):
        region = self.cfg().get("region", "dg")
        if region not in WARN_REGIONS:
            raise RuntimeError(f"unknown Met Office region {region!r}")
        root = ET.fromstring(http_text(f"https://www.metoffice.gov.uk/public/data/PWSCache/WarningsRSS/Region/{region}"))
        area = self.cfg().get("area", "").strip().lower()
        out = []
        for it in root.iter("item"):
            title, desc = it.findtext("title", ""), it.findtext("description", "")
            # Descriptions list the council areas affected after a colon; keep the
            # warning if it names ours, or if it has no list at all.
            if area and ":" in desc and area not in desc.lower():
                continue
            w = self.parse_item(title, desc)
            w["id"] = it.findtext("guid") or it.findtext("link") or title
            out.append(w)
            if w["id"] not in self.seen and w["level"] in ("amber", "red"):
                self.flash[w["id"]] = time.time() + FLASH
            self.seen.add(w["id"])
        self.data = {"warnings": out, "region": WARN_REGIONS[region], "at": time.time()}

    def screen(self, w: dict) -> dict:
        accent, head = WARN_COLOURS[w["level"]]
        return {"mode": "idle", "layout": "standard", "label": "MET OFFICE WARNING", "accent": accent,
                "headline": ascii_text(f"{w['level'].capitalize()}: {w['hazard']}"), "headline_color": head,
                "lines": [ascii_text(w["valid"] or "Check the Met Office for times"), ascii_text(self.data.get("region", ""))],
                "line_colors": ["#ffffff", "#9a9a9a"]}

    def candidates(self, now):
        out = []
        for i, w in enumerate((self.data or {}).get("warnings", [])):
            flash = self.cfg().get("alert", True) and time.time() < self.flash.get(w["id"], 0)
            out.append({"priority": P_WARNING if flash else 0, "key": f"warning-{i}", "screen": self.screen(w)})
        return out

    def preview_screen(self, now):
        ws = (self.data or {}).get("warnings")
        if ws is None:
            return None, "Not loaded yet: give it a few seconds"
        if ws:
            return self.screen(ws[0]), None
        return {"mode": "idle", "layout": "standard", "label": "MET OFFICE WARNING", "accent": "#f9a825",
                "headline": "Yellow: snow, ice (example)", "headline_color": "#fff176",
                "lines": ["No warnings now: this is a sample", ascii_text(self.data.get("region", ""))],
                "line_colors": ["#ffffff", "#9a9a9a"]}, None


# ---- football (ESPN's public site API: unofficial, free, no key) ------------------------
ESPN = "https://site.api.espn.com/apis/site/v2/sports/soccer"
COMPETITIONS = ["sco.1", "sco.tennents", "sco.cis", "uefa.champions", "uefa.europa", "uefa.europa.conf"]


class Football(Module):
    name = "football"
    interval = 1800

    def __init__(self, *a):
        super().__init__(*a)
        self.matches: list[dict] = []
        self.sched_at = 0.0
        self.goal: dict | None = None
        self.calls = 0

    def team(self) -> str:
        return str(self.cfg().get("team_id", "257"))

    @staticmethod
    def parse(e: dict, comp: str) -> dict:
        c = e["competitions"][0]
        teams = {}
        for t in c["competitors"]:
            sc = t.get("score")
            sc = sc.get("displayValue") if isinstance(sc, dict) else sc
            teams[t["homeAway"]] = {"id": str(t["team"]["id"]), "name": t["team"].get("shortDisplayName") or t["team"]["displayName"],
                                    "abbr": t["team"].get("abbreviation", ""), "score": sc}
        st = c.get("status") or e.get("status") or {}
        return {"id": str(e["id"]), "date": e["date"], "comp": comp,
                "comp_name": (e.get("league") or {}).get("abbreviation") or comp,
                "home": teams.get("home"), "away": teams.get("away"),
                "state": st.get("type", {}).get("state", "pre"),  # pre, in, post
                "detail": st.get("type", {}).get("shortDetail", ""), "clock": st.get("displayClock", "")}

    def get(self, url: str) -> dict:
        self.calls += 1
        return http_json(url, timeout=15)

    def fetch(self):
        now = time.time()
        if now - self.sched_at > 6 * 3600 or not self.matches:
            found = {}
            for comp in COMPETITIONS:
                for q in ("", "?fixture=true"):
                    try:
                        d = self.get(f"{ESPN}/{comp}/teams/{self.team()}/schedule{q}")
                    except Exception:
                        continue
                    for e in d.get("events", []):
                        try:
                            m = self.parse(e, comp)
                            found[m["id"]] = m
                        except (KeyError, IndexError, TypeError):
                            pass
            if not found:
                raise RuntimeError("no fixtures or results found for this team")
            self.matches = sorted(found.values(), key=lambda m: m["date"])
            self.sched_at = now
        live = self.live_window()
        if live:
            day = self.kickoff(live).astimezone(dt.timezone.utc).strftime("%Y%m%d")
            d = self.get(f"{ESPN}/{live['comp']}/scoreboard?dates={day}")
            for e in d.get("events", []):
                if str(e["id"]) == live["id"]:
                    m = self.parse(e, live["comp"])
                    us = self.ours(m)
                    old = self.ours(live)
                    if us and old and m["state"] == "in":
                        for side in ("home", "away"):
                            if (m[side]["score"] or "0") != (live[side]["score"] or "0") and live["state"] == "in":
                                self.goal = {"until": now + 45, "side": side, "match": m}
                    live.update(m)
        self.interval = 60 if live else 1800
        self.data = {"at": now, "calls": self.calls}

    @staticmethod
    def kickoff(m: dict) -> dt.datetime:
        return dt.datetime.fromisoformat(m["date"].replace("Z", "+00:00"))

    def ours(self, m: dict) -> str | None:
        if m.get("home") and m["home"]["id"] == self.team():
            return "home"
        if m.get("away") and m["away"]["id"] == self.team():
            return "away"
        return None

    def live_window(self) -> dict | None:
        now = dt.datetime.now(dt.timezone.utc)
        for m in self.matches:
            ko = self.kickoff(m)
            if ko - dt.timedelta(minutes=15) <= now <= ko + dt.timedelta(hours=3) and m["state"] != "post":
                return m
            if m["state"] == "in":
                return m
        return None

    def score_line(self, m: dict) -> str:
        h, a = m["home"], m["away"]
        return ascii_text(f"{h['name']} {h['score'] or 0}-{a['score'] or 0} {a['name']}")

    def opponent(self, m: dict) -> str:
        side = self.ours(m)
        o = m["away"] if side == "home" else m["home"]
        return ascii_text(f"{o['name']} ({'H' if side == 'home' else 'A'})")

    def screen(self, m: dict, now: dt.datetime) -> dict:
        name = ascii_text(self.cfg().get("team", "Rangers")).upper()
        base = {"mode": "idle", "layout": "standard", "accent": "#0d47a1", "line_colors": ["#ffffff", "#9a9a9a"]}
        if m["state"] == "in":
            return {**base, "label": f"{name} LIVE", "accent": "#1565c0", "headline": self.score_line(m),
                    "headline_color": "#ffffff", "lines": [ascii_text(m["detail"] or m["clock"]), ascii_text(m["comp_name"])],
                    "line_colors": ["#66bb6a", "#9a9a9a"]}
        if m["state"] == "post":
            side = self.ours(m)
            us, them = (m[side]["score"], m["away" if side == "home" else "home"]["score"]) if side else (0, 0)
            try:
                res = "WON" if int(us) > int(them) else "LOST" if int(us) < int(them) else "DREW"
            except (TypeError, ValueError):
                res = "FT"
            return {**base, "label": f"{name} RESULT", "headline": self.score_line(m), "headline_color": "#ffffff",
                    "lines": [f"{res}, full time", ascii_text(m["comp_name"])],
                    "line_colors": [{"WON": "#66bb6a", "LOST": "#ef5350"}.get(res, "#ffd54f"), "#9a9a9a"]}
        ko = self.kickoff(m).astimezone(now.tzinfo)
        when = "Today" if ko.date() == now.date() else "Tomorrow" if ko.date() == now.date() + dt.timedelta(days=1) else f"{ko:%a} {ko.day} {ko:%b}"
        return {**base, "label": f"{name} NEXT", "headline": self.opponent(m), "headline_color": "#ffffff",
                "lines": [f"{when} {ko:%H:%M}  (in {countdown(ko - now)})", ascii_text(m["comp_name"])],
                "line_colors": ["#ffd54f", "#9a9a9a"]}

    def pick(self, now: dt.datetime) -> list[dict]:
        """The live match, else the last result (for 2 days) and the next fixture (within 8 days)."""
        live = [m for m in self.matches if m["state"] == "in"]
        if live:
            return live[:1]
        utc = now.astimezone(dt.timezone.utc)
        out = []
        past = [m for m in self.matches if m["state"] == "post" and utc - self.kickoff(m) < dt.timedelta(days=2)]
        if past:
            out.append(past[-1])
        nxt = [m for m in self.matches if m["state"] == "pre" and self.kickoff(m) > utc - dt.timedelta(hours=3)]
        if nxt and self.kickoff(nxt[0]) - utc < dt.timedelta(days=8):
            out.append(nxt[0])
        return out

    def candidates(self, now):
        out = []
        if self.goal and time.time() < self.goal["until"]:
            m = self.goal["match"]
            who = m[self.goal["side"]]["name"]
            ours = m[self.goal["side"]]["id"] == self.team()
            out.append({"priority": P_GOAL, "key": "football-goal", "screen": {
                "mode": "idle", "layout": "standard", "label": "GOAL!" if ours else "GOAL", "accent": "#1565c0" if ours else "#424242",
                "headline": ascii_text(f"GOAL {who}!") if ours else ascii_text(f"{who} score"),
                "headline_color": "#ffffff" if ours else "#bdbdbd",
                "lines": [self.score_line(m), ascii_text(m["detail"] or m["clock"])], "line_colors": ["#ffd54f", "#9a9a9a"]}})
        for i, m in enumerate(self.pick(now)):
            live = m["state"] == "in" and self.cfg().get("live", True)
            out.append({"priority": P_FOOTBALL_LIVE if live else 0, "key": f"football-{i}", "screen": self.screen(m, now)})
        return out

    def preview_screen(self, now):
        if not self.matches:
            return None, "Not loaded yet: give it a few seconds"
        p = self.pick(now) or [m for m in self.matches if m["state"] == "pre"][:1] or self.matches[-1:]
        return self.screen(p[0], now), None

    def summary(self, now: dt.datetime) -> list[str]:
        return [self.screen(m, now)["headline"] + "  " + self.screen(m, now)["lines"][0] for m in self.pick(now)]


ALL = [Aurora, Warnings, Football]
