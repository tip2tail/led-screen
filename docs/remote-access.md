# Remote access and security

**Status: public at https://screen.markyoung.my** through a Cloudflare Tunnel
(no router ports open). See [cloudflare-tunnel.md](cloudflare-tunnel.md). The
router's DuckDNS name (`tip2tail.duckdns.org`) isn't used. Any further router
or DNS change waits for Mark's OK.

## Two ways in

- **Through https://screen.markyoung.my**: Cloudflare Access is the login (email
  one-time PIN, policy "Mark only"). The server checks the
  `Cf-Access-Jwt-Assertion` token on every request: RS256 signature against
  the issuing team's certs (`https://tip2tail-apps.cloudflareaccess.com/cdn-cgi/access/certs`,
  refreshed hourly; any `*.cloudflareaccess.com` issuer is checked against its own certs, so a team
  rename doesn't lock you out), the application's AUD tag, issuer and expiry
  (`pi/ledserver/access.py`). No valid token, no access, and the password login
  is refused on this route. Log out goes to `/cdn-cgi/access/logout`. If
  the Access session runs out, the page reloads once into Cloudflare's sign-in, then
  shows a **Sign in again** button; it never shows the password form on this route.
- **At home, http://192.168.1.3:8000**: the admin password, as below.

Set or change the Access details: `sudo led-display set-access <team domain> <AUD tag>`
(`set-access off off` turns it off, and the password then works through the tunnel too).
The AUD tag is on the Access application's overview in the Zero Trust dashboard.

## What the server already does

- **Admin login**: one password, scrypt-hashed in `/var/lib/led-display/auth.json`
  (mode 600, readable only by the service user). Set with `sudo led-display set-password`.
- **Sessions**: random 256-bit token kept server-side, in an `HttpOnly`,
  `SameSite=Strict` cookie, `Secure` when the request came over HTTPS through a
  trusted proxy. Seven days, cleared on logout or restart.
- **Brute force**: 8 wrong passwords from one address locks it out for 15
  minutes, plus a one-second delay per failure.
- **CSRF**: every write needs the `X-LED: 1` header, which another site's page
  can't send without a CORS preflight the server never approves.
- **HTTPS only from outside**: a request through the proxy over plain http gets
  a 301 to https before anything else runs, and HTTPS responses carry HSTS.
- **Headers**: strict Content-Security-Policy (no inline script, no third-party
  anything), `X-Frame-Options: DENY`, `nosniff`, no referrer.
- **Board endpoints** (`/screen`, `/device/firmware.bin`, `/device/button`): need the device
  token **and** a private (LAN) source address. Through a trusted proxy they're
  refused, so the internet can never fetch the feed or the firmware.
- **The service**: own user, read-only code, `ProtectSystem=strict`, no home
  access, memory and CPU caps. It can't touch Pi-hole.

## Putting it on the internet: options

Whichever option, the admin needs **HTTPS end to end**, and the service must be
told which proxy to trust: add `--trust-proxy <proxy address>` to `ExecStart`
in `pi/deploy/led-display.service` and redeploy. Only then are
`X-Forwarded-For` (for the lockout) and `X-Forwarded-Proto` (for the `Secure`
cookie) believed. **Don't skip this**: without it, a proxy on the Pi itself looks like a LAN client, and the board endpoints would be reachable through it (still behind the device token, but they shouldn't be reachable at all).

1. **Cloudflare Tunnel** (recommended if the domain's DNS is on Cloudflare).
   `cloudflared` on the Pi dials out to Cloudflare; no router port opens; HTTPS
   is automatic. Optionally put Cloudflare Access (email one-time code) in
   front, as a second lock before the password. Trust proxy: `127.0.0.1/32`.
2. **Existing reverse proxy to DuckDNS.** Port-forward 443 on the router to the
   Pi, run Caddy on the Pi with a Let's Encrypt certificate for the DuckDNS
   name (DNS challenge, because Pi-hole owns port 80), proxy to
   `127.0.0.1:8000`, and point the custom domain's proxy at it over HTTPS.
   Exposes a port at home; more moving parts.
3. **Tailscale.** Private: only Mark's own devices, no public URL at all. The
   most secure, but needs the Tailscale app on each device.

Chosen: option 1, at https://screen.markyoung.my. Steps in [cloudflare-tunnel.md](cloudflare-tunnel.md).
