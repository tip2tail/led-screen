# Cloudflare Tunnel for screen.markyoung.my

Plan agreed 20 December 2026: the admin page goes public at
**https://screen.markyoung.my** through a Cloudflare Tunnel. No router ports open;
`cloudflared` on the Pi dials out to Cloudflare. See [remote-access.md](remote-access.md)
for the security model.

**Status: live since 20 December 2026.** markyoung.my's DNS is on Cloudflare
(Email Routing replaces Namecheap forwarding), tunnel `led-display` runs as
the `cloudflared` service on the Pi (`cloudflared` 2026.12.2 from Cloudflare's apt
repo, `/etc/apt/sources.list.d/cloudflared.list`), and the route is
`screen.markyoung.my` → port 8000 on the Pi. Prefer `http://127.0.0.1:8000` to
`localhost` as the service URL: the server listens on IPv4 only.

**Cloudflare Access** is in front (self-hosted app `screen.markyoung.my`, policy
"Mark only", allow by email, one-time PIN): every path, `/healthz` included,
redirects to the Access login before reaching the Pi. The server then trusts
the Access token as the login (no password through the tunnel); see
[remote-access.md](remote-access.md#two-ways-in). Team domain
`tip2tail-apps.cloudflareaccess.com` (renamed from `dry-lake-1290` on 20 December 2026), AUD tag
`84e8b8214ba263f1b657522e401d5ae48a2969194dec095163084ab2e2505966`.

Tested from outside: admin page over HTTPS (with HSTS), plain http
redirected to https, `/screen` and `/device/firmware.bin` refused (403)
even with the real device token, and the board still polls fine on the LAN.

## markyoung.my before the move (public DNS, 20 Dec 2026)

Registered at Namecheap, DNS on Namecheap (`dns1/dns2.registrar-servers.com`).

| Name | Type | Value |
|---|---|---|
| `markyoung.my` | A | 79.137.79.107 (OVH: the live website) |
| `markyoung.my` | AAAA | 2001:41d0:305:2100::708a |
| `*` (wildcard, so `www`, `screen` and everything else) | CNAME | `markyoung.my` |
| `markyoung.my` | MX 10, 10, 10, 15, 20 | `eforward1` to `eforward5.registrar-servers.com` (Namecheap email forwarding) |
| `markyoung.my` | TXT | `v=spf1 include:spf.efwd.registrar-servers.com ~all` |
| `markyoung.my` | TXT | `protonmail-verification=9473164aa5d63cb812f8138ac7baba6fdfa56c86` |

**Email warning:** Namecheap's free email forwarding works through Namecheap's
DNS. Once the nameservers point at Cloudflare, expect those forwards to stop.
Replace them with **Cloudflare Email Routing** (free): recreate each forward
there, and let it set its own MX and SPF records in place of the `eforward` ones.
Note every forward in Namecheap (Domain List > Manage > Redirect Email) before switching.

## Steps

Mark (accounts and anything with a token or password):

1. Create a free Cloudflare account. **Add a site**: `markyoung.my`, Free plan.
2. Check the imported records against the table above: the A, AAAA, wildcard
   CNAME, both TXT. Set the A, AAAA and `*` records to **DNS only** (grey cloud)
   for now, so the website behaves exactly as before.
3. Email: set up Email Routing with the same forwards as Namecheap.
4. In Namecheap: Domain List > markyoung.my > Nameservers > **Custom DNS**,
   enter the two Cloudflare nameservers. Wait for Cloudflare to say the site is active
   (usually under an hour, up to 24).
5. Cloudflare dashboard > Zero Trust > Networks > Tunnels > **Create a tunnel**
   (Cloudflared), name `led-display`. Copy the token from the install command
   (the long `eyJ...` string). On the Surface run, pasting the token:
   `ssh -t pihole sudo cloudflared service install <token>`
6. In the tunnel, add a **public hostname**: `screen.markyoung.my`, service
   `HTTP`, URL `localhost:8000`.
7. Recommended: Zero Trust > Access > Applications > add a self-hosted app for
   `screen.markyoung.my`, policy "emails: Mark's address", login by one-time
   PIN. That's a second lock in front of the admin password.

Claude (after step 5):

8. Add `--trust-proxy 127.0.0.1/32 --trust-proxy ::1/128` to `ExecStart` in
   `pi/deploy/led-display.service`, deploy, and test: the admin works over
   HTTPS with a `Secure` cookie; `/screen` and `/device/firmware.bin` are
   refused from outside; the board still works on the LAN.

## Undo

`sudo cloudflared service uninstall` on the Pi removes the tunnel connector.
Delete the tunnel and hostname in the dashboard. Moving DNS back means putting
Namecheap BasicDNS back on and re-entering the records above.

## Gotchas we hit (20 December 2026)

- **Old answers stuck in DNS caches.** Namecheap had a wildcard `*` record pointing
  at the OVH server, so for a while after the move `screen.markyoung.my` still
  opened Broadside. Caches at every level held it: 1.1.1.1 (purge at
  https://one.one.one.one/purge-cache/), Pi-hole (`sudo pihole reloaddns`), the
  OpenWrt router's dnsmasq (LuCI > System > Startup > dnsmasq > Restart), Windows
  (`ipconfig /flushdns` in an admin PowerShell) and the browser (Zen/Firefox:
  `about:networking#dns` > Clear DNS Cache). A private window is the quickest check.
- **Renaming the Zero Trust team** changes the domain sign-in tokens come from and
  locked the admin out until the server was updated. The server now takes the
  team from each token's issuer (it must be a `*.cloudflareaccess.com` team whose
  keys sign the token, with this app's AUD tag), so a rename no longer locks you
  out. It logs `access: tokens now come from ...` as a reminder to run
  `sudo led-display set-access <new team domain> <AUD tag>`.
- Refused Access tokens are logged with the reason (`journalctl -u led-display | grep access:`).
## Family tracking links bypass Access (only /t/)

Flight share links (`/t/<token>`) must open without a sign-in. Everything they
need is under `/t/`: the page, its data (`/t/<token>/data`) and the four
public files it loads (`/t/static/style.css`, `viewer.js`, `track.js`,
`screens.wasm`). The server refuses any other file there, and a token is
random (144 bits), tied to one flight and expires 6 hours after landing.

In Cloudflare Zero Trust: Access > Applications > Add an application >
Self-hosted. Name "LED tracking links"; public hostname `screen.markyoung.my`,
path `t/`; policy action **Bypass**, include **Everyone**. Cloudflare applies
the most specific path, so the admin (everything else) keeps its sign-in.
Check from a private window: `/t/<a real link>` opens; `/` still asks to sign in.