"""Cloudflare Access single sign-on: verify the Cf-Access-Jwt-Assertion header.

Requests through the tunnel carry a JWT signed by the team's Access keys. We
check the RS256 signature against the team's published certs, the audience
(the Access application's AUD tag), issuer, and expiry. Standard library only,
so the RSA check (PKCS#1 v1.5 with SHA-256) is done by hand, comparing the whole
padded block in constant time.

https://developers.cloudflare.com/cloudflare-one/identity/authorization-cookie/validating-json/
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import threading
import time
import urllib.request

from .eventlog import event

# DER prefix of DigestInfo for SHA-256 (RFC 8017, section 9.2)
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")
LEEWAY = 60  # seconds of clock skew allowed


def _b64url(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _int(s: str) -> int:
    return int.from_bytes(_b64url(s), "big")


def rsa_sha256_verify(n: int, e: int, message: bytes, signature: bytes) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(signature) != k:
        return False
    s = int.from_bytes(signature, "big")
    if s >= n:
        return False
    em = pow(s, e, n).to_bytes(k, "big")
    t = SHA256_PREFIX + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        return False
    expected = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return hmac.compare_digest(em, expected)


class AccessVerifier:
    def __init__(self, team_domain: str, aud: str):
        self.team = team_domain.strip().lower()
        self.aud = aud.strip()
        # keys per team domain: a team rename in Zero Trust changes the domain the
        # tokens come from, while the application's AUD tag stays the same
        self.keys: dict[str, dict[str, tuple[int, int]]] = {}
        self.fetched: dict[str, float] = {}
        self.lock = threading.Lock()
        self.last_log = 0.0

    def _refresh(self, team: str, force: bool = False) -> None:
        with self.lock:
            # at most once a minute when forced (unknown kid), else hourly
            if time.time() - self.fetched.get(team, 0) < (60 if force else 3600):
                return
            self.fetched[team] = time.time()
            url = f"https://{team}/cdn-cgi/access/certs"
            req = urllib.request.Request(url, headers={"User-Agent": "led-display"})
            with urllib.request.urlopen(req, timeout=10) as r:
                data = json.loads(r.read())
            self.keys[team] = {k["kid"]: (_int(k["n"]), _int(k["e"]))
                               for k in data.get("keys", []) if k.get("kty") == "RSA"}

    def verify(self, token: str) -> dict | None:
        """Returns the claims if the token is valid for this app, else None."""
        claims, why = self.check(token)
        if why:
            now = time.time()
            if now - self.last_log > 30:  # say why, but not on every 2-second poll
                self.last_log = now
                event("server", f"Cloudflare Access sign-in refused: {why}", "warn")
        return claims

    def check(self, token: str) -> tuple[dict | None, str]:
        if not token:
            return None, "no Cf-Access-Jwt-Assertion header"
        try:
            h64, p64, s64 = token.split(".")
            header = json.loads(_b64url(h64))
            claims = json.loads(_b64url(p64))
            if header.get("alg") != "RS256":
                return None, f"alg {header.get('alg')}"
            # The issuer must be a Cloudflare Access team; its keys must sign the
            # token, and the AUD tag (unique to this app) must match below.
            team = str(claims.get("iss", "")).removeprefix("https://").lower()
            if not re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", team):
                return None, f"iss {claims.get('iss')}"
            kid = header.get("kid", "")
            self._refresh(team)
            if kid not in self.keys.get(team, {}):
                self._refresh(team, force=True)
            if kid not in self.keys.get(team, {}):
                return None, f"unknown key {kid[:12]} for {team}"
            n, e = self.keys[team][kid]
            if not rsa_sha256_verify(n, e, f"{h64}.{p64}".encode(), _b64url(s64)):
                return None, "bad signature"
            aud = claims.get("aud")
            auds = aud if isinstance(aud, list) else [aud]
            now = time.time()
            if self.aud not in auds:
                return None, f"aud {str(auds)[:40]}"
            if team != self.team:
                if now - self.last_log > 3600:
                    self.last_log = now
                    event("server", f"Sign-ins now come from {team}: run sudo led-display set-access {team} <AUD tag>", "warn")
            if float(claims.get("exp", 0)) < now - LEEWAY:
                return None, f"expired {int(now - float(claims['exp']))} s ago"
            if float(claims.get("nbf", 0)) > now + LEEWAY:
                return None, "not yet valid"
            return claims, ""
        except Exception as e:
            return None, f"{type(e).__name__}: {e}"
