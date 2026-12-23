"""Optional API keys. Every module works on a free, keyless source by default;
a key listed here upgrades it. Keys live in auth.json (mode 600, outside git),
are never sent back to the browser in full, and are never logged.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

UA = "led-display/0.1 (personal home LED sign)"

KEYS = {
    "aerodatabox": {
        "label": "AeroDataBox (via RapidAPI)",
        "module": "flights",
        "free_default": "Route and airline from adsbdb (free, no key); times as you typed them",
        "adds": "Scheduled and estimated times, terminal, gate, aircraft and live status, from a week before the flight",
        "signup": "https://rapidapi.com/aedbx-aedbx/api/aerodatabox",
        "how": "Sign up at RapidAPI, subscribe to AeroDataBox's free Basic plan, copy the X-RapidAPI-Key.",
    },
    "rtt": {
        "label": "Realtime Trains",
        "module": "trains",
        "free_default": "None: the trains screen needs this key (free for personal use)",
        "adds": "Live departures from your station",
        "signup": "https://api-portal.rtt.io/",
        "how": "Register on the RTT API portal and copy your API token.",
    },
    "tuya_id": {
        "label": "Smart Life (Tuya) Access ID",
        "module": "tuya",
        "free_default": "None: needed only to read Smart Life devices (the EV charger's outlet)",
        "adds": "Power and energy from Smart Life plugs and chargers, for the EV charging screen",
        "signup": "https://platform.tuya.com/",
        "how": "Tuya developer platform > Cloud > your project > Overview: Access ID/Client ID.",
    },
    "tuya_secret": {
        "label": "Smart Life (Tuya) Access Secret",
        "module": "tuya",
        "free_default": "None",
        "adds": "Pairs with the Access ID",
        "signup": "https://platform.tuya.com/",
        "how": "Same page: Access Secret/Client Secret.",
    },
}


def mask(value: str) -> str:
    return ("..." + value[-4:]) if len(value) > 8 else ("set" if value else "")


def test(name: str, value: str) -> tuple[bool, str]:
    """Make one cheap call with the key. Returns (ok, message)."""
    if not value:
        return False, "no key saved"
    try:
        if name == "aerodatabox":
            req = urllib.request.Request(
                "https://aerodatabox.p.rapidapi.com/health/services/feeds/FlightSchedules",
                headers={"X-RapidAPI-Key": value, "X-RapidAPI-Host": "aerodatabox.p.rapidapi.com",
                         "User-Agent": UA})
        elif name == "rtt":
            # the key is a refresh token: swap it for an access token, then ask what it may see
            hdr = {"Authorization": f"Bearer {value}", "User-Agent": UA}
            with urllib.request.urlopen(urllib.request.Request("https://data.rtt.io/api/get_access_token", headers=hdr), timeout=15) as r:
                tok = json.loads(r.read())["token"]
            with urllib.request.urlopen(urllib.request.Request("https://data.rtt.io/api/info", headers={**hdr, "Authorization": f"Bearer {tok}"}), timeout=15) as r:
                ent = json.loads(r.read()).get("credentials", {}).get("entitlements", [])
            extra = ("detailed mode on (passing and freight)" if "allowDetailed" in ent else "no detailed mode, so no passing or freight trains")
            return True, f"accepted; {extra}" + ("; unit numbers on" if any("Allocation" in e for e in ent) else "; no unit numbers")
        else:
            return False, "unknown key"
        with urllib.request.urlopen(req, timeout=15) as r:
            r.read(2048)
            return True, f"accepted (HTTP {r.status})"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return False, f"refused (HTTP {e.code}): check the key and your plan"
        if e.code == 429:
            return False, "rate limited (HTTP 429): the key works but the quota is used up for now"
        return False, f"HTTP {e.code}"
    except Exception as e:  # network trouble
        return False, f"{type(e).__name__}: {e}"


def status(store) -> dict:
    out = {}
    for name, info in KEYS.items():
        v = store.get_key(name)
        out[name] = {**info, "set": bool(v), "hint": mask(v)}
    return out

