# Pi data server

`pi/ledserver/`: Python, **standard library only** (no pip, no venv), so it
runs on the Pi's system Python and on Windows for development. One process
serves three things on port 8000:

- the board's feed (`GET /screen`) and over-the-air firmware (`GET /device/firmware.bin`)
- the admin web app with the live viewer (`/`): see [admin.md](admin.md)
- `GET /healthz`, which returns `ok` and nothing else, for monitoring

## The Pi

Mark's existing **Raspberry Pi 3 Model B**, which also runs **Pi-hole**.
Pi-hole must keep working: the server has its own port, its own user and a
locked-down systemd service capped at 150 MB of RAM and half a CPU.

| | |
|---|---|
| Address | `192.168.1.3` (static, also `pihole.local`) |
| Login | `ssh pihole` from the Surface (key `~\.ssh\pihole`, user `pihole`, passwordless sudo) |
| OS | Debian 13 (trixie) |
| Python | 3.13.5 |
| Memory | 906 MiB, about 590 MiB available with Pi-hole running |
| Disk | 29 GB card, 25 GB free |
| Updated | 20 Dec 2026: all OS packages (kernel 6.18.65), Pi-hole Core 6.7, Web 6.6.2, FTL 6.9.1 |
| Ports | 53 and 80: Pi-hole. 8000: this server. 5580, from the Pi itself only: the Matter server. |

## Install layout

| Path | What |
|---|---|
| `/opt/led-display/ledserver/` | the code (root-owned, read-only to the service) |
| `/var/lib/led-display/` | data: `settings.json`, `auth.json` (password hash, device token, mode 600), `state.json` (messages), `firmware/` |
| `/etc/systemd/system/led-display.service` | runs as user `leddisplay`; source in `pi/deploy/` |
| `/usr/local/bin/led-display` | admin commands, below |
| `/var/lib/matter-server/data` | the Matter server's certificates and pairings ([matter.md](matter.md)) |
| `/etc/led-backup/`, `/var/lib/led-backup/` | the nightly backup's settings and last result ([backup.md](backup.md)) |

Deploy or update from the Surface: `.\tools\deploy-pi.ps1` (copies, installs,
restarts; keeps the data directory).

## Commands on the Pi

```
sudo led-display set-password       # admin password, 12+ characters (asks, never echoes)
sudo led-display device-token       # the token for include/secrets.h
sudo led-display new-device-token   # replace it, then update secrets.h and reflash
sudo led-display offer-firmware VERSION FILE
sudo led-display set-access TEAM_DOMAIN AUD   # Cloudflare Access sign-in through the tunnel
sudo led-backup check               # the nightly backup; also run, list, restore, test
systemctl status led-display
journalctl -u led-display -f
```

## How it picks a screen (`scheduler.py`)

Every poll, each enabled module offers candidate screens with a priority:

| Priority | Screen |
|---|---|
| 100 | custom message sent as an **alert** |
| 90 | F1 session starting (within the alert window) |
| 85 | F1 session live |
| 80 | plane overhead (for `show_seconds`, then a 10-minute cool-down per plane) |
| 70 | train (reserved) |
| 0 | the idle rotation: idle board, weather, F1 countdown, bin day, custom messages |

The highest alert wins. With no alert, the priority-0 screens take turns, each
for `display.rotate_seconds`.

Then night mode sets the brightness (sent as `device.brightness`):

- `night.mode` = `off` (never) or `schedule` (between `start` and `end`, wrapping midnight)
- at night: `dim` to `dim_brightness`, or `blank` (brightness 0)
- `presence_wake`: if the board's presence sensor saw someone in the last
  `wake_minutes`, use the daytime brightness
- daytime brightness is `display.brightness`, at most 128 (the power cap)

## Modules (`modules.py`)

| Module | Source | Refresh | Shows |
|---|---|---|---|
| clock | none | | idle board: split screen, F1 countdown (or the date) on the left, weather (or the time) on the right |
| weather | Open-Meteo, free, no key | 15 min | current temperature and conditions, today and tomorrow |
| f1 | OpenF1 `/v1/sessions` and `/v1/meetings`, free for schedules | 6 h | countdown in the rotation; alert before a session; "LIVE" during one |
| planes | adsb.fi open data `/api/v3/lat/../lon/../dist/..` (1 request a second max) | 10 s | planes within `radius_km` and below `max_alt_ft`: callsign, type, height, climbing or descending, distance and direction, track arrow. It flips every 6 s or so between that and the airline with the route (Virtual Radar Server's standing data on GitHub, then adsbdb; both free, no key, looked up once a day per callsign) |
| matter | the Matter server on this Pi ([matter.md](matter.md)) | as it changes | INDOORS (temperature, humidity), HOME (what's on), EV charging |
| tuya | Tuya's cloud API, for Smart Life devices ([admin.md](admin.md#ev-charging-from-smart-life-tuya-devices)) | 5 min, 1 min while charging | feeds the EV screen and the Devices tab |
| omoda | the Omoda app's cloud service, unofficial and read-only ([omoda.md](omoda.md)) | 5 min | CHARGING AWAY, when the car charges and the home charger is idle |
| trains | Realtime Trains | | **not written**: needs an API token from api-portal.rtt.io to build and test against |
| bins | settings | | "BIN DAY TOMORROW" from `remind_from` the evening before, and "today" until 10:00 |

All text goes through `ascii_text()` (the panel font is ASCII only).
Each module's last success or error shows on the admin page's Health tab.

Not done yet: live F1 positions (OpenF1's paid tier), trains.

## Rules from the build plan, still to tune

- **Overhead**: within about 3 km and below about 15,000 ft. Fauldhouse is between
  Edinburgh and Glasgow airports; tune after a week of data.
- **Trains**: Fauldhouse (FLD), Shotts line, ScotRail. Light service, so one
  Realtime Trains call every 2 to 3 minutes is plenty (limits: 10 a minute,
  100 an hour, 1,000 a day). Idle board: next train each way; alert before each.
- **F1**: takes over from Friday practice to Sunday race; countdowns all week.

## Developing on the Surface

```powershell
cd pi
$env:LED_DATA_DIR = "$env:TEMP\led-dev"     # keep test data out of the repo
python -m ledserver set-password
python -m ledserver serve --port 8000       # admin at http://localhost:8000/
```

`pi/mock_feed.py` still serves the sample screens without auth, for the emulator.

## Rate limits and errors

- A source that fails retries after 1, 2, 4... minutes (capped at 30 minutes and at
  its normal interval), keeping its last good data on screen. An HTTP 429 waits at
  least 60 s, or longer if the server's `Retry-After` says so. The health page shows
  the error until the next success, then clears it.
- F1 (OpenF1) is cached in `/var/lib/led-display/f1-cache.json` for 6 hours, so
  restarts and deploys don't refetch it. Its four requests are spaced 2 s apart, and
  saving settings doesn't refetch it. OpenF1 returned 429s on 20 December 2026,
  when every settings save refetched all four at once.
- Pre-season testing shows as "<country> testing" (for example BAHRAIN TESTING),
  because OpenF1 names those meetings just "Pre-Season Testing".
