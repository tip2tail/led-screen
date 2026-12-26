"""More screens: aurora alert, Met Office warnings, football scores. All free and keyless."""
from __future__ import annotations

import datetime as dt
import html
import math
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from .modules import UA, Module, ascii_text, countdown, fit_label, http_json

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
TSDB = "https://www.thesportsdb.com/api/v1/json/123"  # TheSportsDB's free public key
TV_GUIDE = "https://www.live-footballontv.com"  # UK listings, one page per team
# Sky channel numbers (Sky Q / Sky+ in the UK), checked June 2026. A channel
# not listed here shows by name only: no guessed numbers.
SKY_NUMBERS = {
    "sky sports main event": 401, "sky sports premier league": 402, "sky sports football": 403,
    "tnt sports 1": 410, "premier sports 1": 419, "bbc one scotland": 101, "bbc one": 101,
}


def sky_number(channel: str) -> int | None:
    c = re.sub(r"\s+(hd|uhd|uk)$", "", channel.strip().lower())
    return SKY_NUMBERS.get(c)


def guide_channels(page: str, team: str, day: dt.date) -> list[str]:
    """UK channels for this team's match on this day, from a live-footballontv.com team page."""
    def text(s: str) -> str:
        return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())

    # Each date is an anchor such as <a id="2026Dec26">, followed by that day's fixtures.
    parts = re.split(r'<a id="(\d{4}[A-Z][a-z]{2}\d{2})">', page)
    for date, block in zip(parts[1::2], parts[2::2]):
        try:
            if dt.datetime.strptime(date, "%Y%b%d").date() != day:
                continue
        except ValueError:
            continue
        for fixture in block.split('<div class="fixture">')[1:]:
            teams = re.search(r'class="fixture__teams">(.*?)</div>', fixture, re.S)
            if teams and team.strip().lower() in text(teams[1]).lower().split(" v "):
                pills = re.findall(r'class="channel-pill"[^>]*>(.*?)</span>', fixture, re.S)
                return [c for c in map(text, pills) if c]
    return []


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
        self.tv: dict[str, dict] = {}  # match id -> {"channel": str, "sky": int|None, "at": t}
        self.tsdb_team = ""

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
            self.lookup_tv()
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

    def lookup_tv(self) -> None:
        """UK TV channel for the next match: the live-footballontv.com guide, then TheSportsDB (community kept, often missing)."""
        utc = dt.datetime.now(dt.timezone.utc)
        nxt = next((m for m in self.matches if m["state"] != "post" and self.kickoff(m) > utc - dt.timedelta(hours=3)), None)
        if not nxt or self.kickoff(nxt) - utc > dt.timedelta(days=8):
            return
        failed = False
        for source in (self.tv_from_guide, self.tv_from_tsdb):
            try:
                uk = source(nxt)
            except Exception:  # TV is a nice-to-have: never break the scores for it
                failed = True
                continue
            if uk:
                uk.sort(key=lambda c: sky_number(c) is None)  # ones with a Sky number first
                self.tv[nxt["id"]] = {"channel": uk[0], "sky": sky_number(uk[0]), "at": time.time()}
                return
        if not failed:  # keep a channel we already know if a source was only unreachable
            self.tv.pop(nxt["id"], None)

    def tv_from_guide(self, m: dict) -> list[str]:
        team = str(self.cfg().get("team", "Rangers"))
        slug = re.sub(r"[^a-z0-9]+", "-", ascii_text(team).lower()).strip("-")
        self.calls += 1
        return guide_channels(http_text(f"{TV_GUIDE}/{slug}-on-tv.html"), team, self.kickoff(m).astimezone().date())

    def tv_from_tsdb(self, m: dict) -> list[str]:
        if not self.tsdb_team:  # TheSportsDB's id for the same team, matched on its ESPN id
            teams = (self.get(f"{TSDB}/searchteams.php?t={urllib.parse.quote(self.cfg().get('team', 'Rangers'))}") or {}).get("teams") or []
            self.tsdb_team = next((t["idTeam"] for t in teams if str(t.get("idESPN")) == self.team()), "")
        if not self.tsdb_team:
            return []
        evs = (self.get(f"{TSDB}/eventsnext.php?id={self.tsdb_team}") or {}).get("events") or []
        day = self.kickoff(m).strftime("%Y-%m-%d")
        ev = next((e for e in evs if e.get("dateEvent") == day), None)
        if not ev:
            return []
        tv = (self.get(f"{TSDB}/lookuptv.php?id={ev['idEvent']}") or {}).get("tvevent") or []
        return [t["strChannel"] for t in tv if t.get("strCountry") == "United Kingdom" and t.get("strChannel")]

    def tv_text(self, m: dict) -> str:
        t = self.tv.get(m["id"])
        if not t:
            return ""
        return f"TV: {t['channel']}" + (f" (Sky {t['sky']})" if t["sky"] else "")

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
            return {**base, "label": fit_label(name, " LIVE"), "accent": "#1565c0", "headline": self.score_line(m),
                    "headline_color": "#ffffff", "lines": [ascii_text(m["detail"] or m["clock"]), ascii_text(self.tv_text(m) or m["comp_name"])],
                    "line_colors": ["#66bb6a", "#9a9a9a"]}
        if m["state"] == "post":
            side = self.ours(m)
            us, them = (m[side]["score"], m["away" if side == "home" else "home"]["score"]) if side else (0, 0)
            try:
                res = "WON" if int(us) > int(them) else "LOST" if int(us) < int(them) else "DREW"
            except (TypeError, ValueError):
                res = "FT"
            return {**base, "label": fit_label(name, " RESULT"), "headline": self.score_line(m), "headline_color": "#ffffff",
                    "lines": [f"{res}, full time", ascii_text(m["comp_name"])],
                    "line_colors": [{"WON": "#66bb6a", "LOST": "#ef5350"}.get(res, "#ffd54f"), "#9a9a9a"]}
        ko = self.kickoff(m).astimezone(now.tzinfo)
        when = "Today" if ko.date() == now.date() else "Tomorrow" if ko.date() == now.date() + dt.timedelta(days=1) else f"{ko:%a} {ko.day} {ko:%b}"
        return {**base, "label": fit_label(name, " NEXT"), "headline": self.opponent(m), "headline_color": "#ffffff",
                "lines": [f"{when} {ko:%H:%M}  (in {countdown(ko - now)})", ascii_text(self.tv_text(m) or m["comp_name"])],
                "line_colors": ["#ffd54f", "#4fc3f7" if self.tv_text(m) else "#9a9a9a"]}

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


# ---- PDC darts (TheSportsDB: free; results are typed in by its community) --------------
SPONSORS = ("Paddy Power ", "Mr Vegas ", "Cazoo ", "BetMGM ", "Betfred ", "Ladbrokes ", "Unibet ", "bet365 ", "Grand Slam of ", "Boylesports ")
PARTICLES = {"van", "de", "der", "den", "von", "da", "le"}


def surname(name: str) -> str:
    w = name.split()
    i = len(w) - 1
    while i > 0 and w[i - 1].lower() in PARTICLES:
        i -= 1
    return " ".join(w[i:]) if w else name


def parse_order(text: str) -> list[dict]:
    """The order of play: sessions, each with matches, played ones with a score."""
    sessions, cur = [], None
    for raw in (text or "").replace("\r", "").split("\n"):
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"(.+?session)\s*\((\d{4})\s*(GMT|BST)?\)", line, re.I)
        if m:
            cur = {"name": m.group(1).strip(), "time": m.group(2), "gmt": (m.group(3) or "").upper() == "GMT", "matches": []}
            sessions.append(cur)
            continue
        if cur is None:
            cur = {"name": "Matches", "time": "", "matches": []}
            sessions.append(cur)
        line = re.sub(r"^\d+\s+", "", line)
        sets = re.search(r"\(([^)]*)\)\s*$", line)
        body = line[: sets.start()].strip() if sets else line
        r = re.match(r"(.+?)\s+(\d+)\s*-\s*(\d+)\s+(.+)$", body)
        if r:
            cur["matches"].append({"a": r.group(1), "b": r.group(4), "score": f"{r.group(2)}-{r.group(3)}"})
            continue
        v = re.match(r"(.+?)\s+v\s+(.+)$", body)
        if v:
            score = None
            if sets:  # "A v B (3-2 3-2 3-1)": no total given, so count the sets
                pairs = re.findall(r"(\d+)-(\d+)", sets.group(1))
                if pairs:
                    a = sum(int(x) > int(y) for x, y in pairs)
                    score = f"{a}-{len(pairs) - a}"
            cur["matches"].append({"a": v.group(1), "b": v.group(2), "score": score})
    return sessions


class Darts(Module):
    name = "darts"
    interval = 900

    def fetch(self):
        today = dt.date.today()
        evs = (http_json(f"{TSDB}/eventsday.php?d={today:%Y-%m-%d}&s=Darts", timeout=15) or {}).get("events") or []
        evs = [e for e in evs if "pdc" in (e.get("strLeague") or "").lower()]
        out = []
        for e in evs:
            title = e.get("strEvent") or "PDC darts"
            for sp in SPONSORS:
                title = title.replace(sp, "")
            out.append({"title": title, "sessions": parse_order(e.get("strResult") or "")})
        self.interval = 900 if out else 3600
        self.data = {"events": out, "date": today.isoformat(), "at": time.time()}

    def screens(self, now: dt.datetime) -> list[dict]:
        out = []
        for ev in (self.data or {}).get("events", []):
            if (self.data or {}).get("date") != now.date().isoformat():
                break
            played = [(s, m) for s in ev["sessions"] for m in s["matches"] if m["score"]]
            todo = [(s, m) for s in ev["sessions"] for m in s["matches"] if not m["score"]]
            base = {"mode": "idle", "layout": "standard", "accent": "#1b5e20", "headline_color": "#ffffff"}
            label = ascii_text(ev["title"].replace("World Darts Championship", "World Champs").replace("Round ", "R")).upper()
            if played:
                res = [f"{surname(m['a'])} {m['score']} {surname(m['b'])}" for _, m in played[::-1][:3]]
                out.append({**base, "label": fit_label(label), "headline": ascii_text(res[0]),
                            "lines": [ascii_text(x) for x in (res[1:] + ["", ""])[:2]], "line_colors": ["#a5d6a7", "#a5d6a7"]})
            if todo:
                s, m, when, est = self.on_now(ev, now)
                nxt_list = [x for _, x in todo]
                i = next((k for k, x in enumerate(nxt_list) if x is m), 0)
                nxt = [f"Then {surname(x['a'])} v {surname(x['b'])}" for x in nxt_list[i + 1:i + 2]]
                tag = " ON NOW?" if est else " NEXT"
                out.append({**base, "label": fit_label(label, tag), "headline": ascii_text(f"{surname(m['a'])} v {surname(m['b'])}"),
                            "lines": [ascii_text(when or "Today"), ascii_text((nxt or [""])[0])], "line_colors": ["#ffd54f", "#9a9a9a"]})
        return out

    MATCH_MIN = 65  # a best-of-5-sets match plus the walk-on: about an hour

    def session_start(self, s: dict, now: dt.datetime):
        if not s["time"]:
            return None
        if s.get("gmt"):  # given in GMT: right for the UK in winter, an hour out in summer
            return dt.datetime.combine(now.date(), dt.time(int(s["time"][:2]), int(s["time"][2:])), dt.timezone.utc).astimezone(now.tzinfo)
        return now.replace(hour=int(s["time"][:2]), minute=int(s["time"][2:]), second=0, microsecond=0)

    def on_now(self, ev: dict, now: dt.datetime):
        """The match to show: the next one, or once a session has started, the one probably being played.
        The free source only adds scores some hours later, so mid-session it's worked out from the clock."""
        first = None
        for s in ev["sessions"]:
            t = self.session_start(s, now)
            todo = [m for m in s["matches"] if not m["score"]]
            if not todo:
                continue
            if first is None:
                first = (s, todo[0], t)
            if t is None or t > now:
                return s, todo[0], (f"{s['name']} {t:%H:%M} (in {countdown(t - now)})" if t else ""), False
            # session under way: skip matches that should be over by now, scores or not
            k = int((now - t).total_seconds() // (self.MATCH_MIN * 60))
            if k < len(s["matches"]):
                m = s["matches"][k]
                if m["score"]:  # already has a result: the next unplayed one is on
                    m = next((x for x in s["matches"][k:] if not x["score"]), None)
                if m:
                    return s, m, f"{s['name']}, match {s['matches'].index(m) + 1} of {len(s['matches'])}", True
            # past the session's likely end: move on to the next session
        s, m, t = first
        return s, m, f"{s['name']} {t:%H:%M}" if t else "", False

    def candidates(self, now):
        return [{"priority": 0, "key": f"darts-{i}", "screen": sc} for i, sc in enumerate(self.screens(now))]

    def preview_screen(self, now):
        sc = self.screens(now)
        if sc:
            return sc[0], None
        return None, "No PDC darts today" if self.data else "Not loaded yet: give it a few seconds"

    def summary(self, now: dt.datetime) -> list[str]:
        out = []
        for ev in (self.data or {}).get("events", []):
            out.append(ev["title"])
            for s in ev["sessions"]:
                for m in s["matches"]:
                    out.append(f"{s['name'][:9]} {s['time']}: {m['a']} {m['score'] or 'v'} {m['b']}")
        return out


ALL = [Aurora, Warnings, Football, Darts]
