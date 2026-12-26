## Layout (December 2026)

The live view sits at the top of every tab (pinned while scrolling on a phone). Tabs:

- **Messages**: send a message, and the ones on the display now.
- **Screens**: one collapsible card per screen (home location, idle board, weather, F1, planes, bin day, next flight, next holiday, trains). Each card's header shows On/Off and any problem; inside are its settings, its preview button, its optional API key and its last update. One Save at the bottom (pinned).
- **Display**: daytime brightness and rotation, and night mode.
- **Health**: board, panels (test pattern), power, presence sensor, data sources.
- **Airband**: Edinburgh frequencies and nearby airports.
- **System**: firmware (automatic updates, upload) and a summary of API keys.
- **Logs**.

On phones, the bin, flight and holiday tables turn into one labelled mini-card per row.
# Admin page and live viewer

- At home: **http://192.168.1.3:8000/**, with the password set by
  `sudo led-display set-password` on the Pi.
- Anywhere: **https://screen.markyoung.my**, signed in with Cloudflare Access
  (email code), no password. Log out there also ends the Access session.

See [remote-access.md](remote-access.md).

## Live viewer

The top of the page draws exactly what the board is showing, refreshed every
2 seconds. It runs the same LedScreens C++ as the board, compiled to
WebAssembly (`pi/ledserver/static/screens.wasm`), and dims to match night
mode. The chips above it show whether the board is online, day or night,
brightness and firmware. 20 seconds after the board's last poll the line
under the picture says "Board offline, last seen ...". The picture itself is never
covered or dimmed: it carries on showing what the board *would* show. The Health tab marks old readings "(when last seen)". The Pi
can't tell an unplugged board from one without Wi-Fi until it's back: the board
then says which it was, and the board log records it ("The board had no Wi-Fi for
4 min", firmware 0.3.10).

It also follows what the board draws by itself: the case button's hold
countdown, "Restarting...", the Wi-Fi setup hotspot's name and password, and the
test pattern. The page keeps one request open
(`GET /api/live`) that the Pi answers as soon as one of those starts or stops.
The test pattern works with any firmware from 0.3.0 (the Pi knows when the board
picks it up); the button needs 0.3.8, which tells the Pi (`POST /device/button`).

## Tabs

- **Messages**: send text to the display with a colour and a duration.
  Ticking "Interrupt everything" makes it an alert (top priority); otherwise
  it joins the idle rotation. Remove messages early from the list.
- **Night mode**: off or on a schedule (from, until), dim or turn off at
  night, dim level, and "wake when someone is in front of it" with how long
  to stay awake (needs the presence sensor). Also the daytime brightness (max
  128, the power cap) and seconds per idle screen.
- **Modules**: location (used for weather and planes), which screens are on,
  F1 alert minutes, plane radius, height and show time, the trains token
  (not used yet), bin collections (name, colour, any one collection date and
  every how many days), and whether the board may update its firmware by itself.
- **Health**: board online, last seen, IP, firmware, Wi-Fi signal, uptime,
  free memory, presence sensor, last firmware update attempt; each module's
  last success or error; server version and uptime.
- **Firmware**: what the board runs and what's uploaded. Upload a
  `firmware.bin` with its version (see [firmware.md](firmware.md#over-the-air-updates)).

## Rebuilding the viewer's wasm

`python emulator\build.py` (needs LLVM) also copies the wasm into
`pi/ledserver/static/`. Without LLVM, `python tools\extract_wasm.py` copies it
out of `emulator/dist/index.html`. Then redeploy with `.\tools\deploy-pi.ps1`.

## Logs

The **Logs** tab has three lists, newest first:

- **Server messages** (kept 3 days): start-ups, a data source failing and working
  again, refused Cloudflare sign-ins. Tick "Warnings and errors only" to filter.
- **Board events** (kept 3 days): online/offline, restarts, firmware changes, OTA
  progress, the presence sensor (at most every 10 minutes).
- **Activity** (kept 30 days): sign-ins (password or Cloudflare, with email and IP),
  wrong passwords, setting changes (names and old -> new values; tokens never
  shown), messages, firmware uploads, log outs.

Files are `/var/lib/led-display/logs/<kind>-<date>.jsonl`: only events are written
(never the board's polls), so the SD card sees a few small writes an hour. Old days
are deleted automatically. Code: `pi/ledserver/eventlog.py`.
## Health tab

The page asks the Pi for new values every 2 seconds. If they stop arriving for
7 seconds (server unreachable, not answering, or the Cloudflare sign-in expired), a
"Not live" notice at the top says how old the values are and why, with a Reload button.
"... ago" times use the Pi's clock, so a phone or laptop clock that is slightly out
doesn't matter.

- **Board**: online, IP, firmware, Wi-Fi signal, uptime, free memory.
- **Panels**: driver started or failed, frames a second (proof it's still
  drawing), size, brightness (and night mode), what's showing, free PSRAM.
  **Show test pattern** shows 15 s of borders (left panel red, right green),
  colour bars and a moving line. The board can't see its LEDs, so "lit" needs the
  power monitor or eyes.
- **Power** (INA226 fitted): volts, amps, watts of the 5 V feed.
- **Backup**: whether last night's backup worked, when the next is due, how many are
  kept, and whether the Google sign-in still works (**Check now** looks straight away, **Back up now** makes one)
  ([backup.md](backup.md)). A failed or late one also shows as a red chip on every tab.
- **Presence sensor**: not fitted / OUT pin only / connected / not answering,
  its firmware, moving or still, distance (with a 0 to 6 m bar), when it last
  saw someone, and whether it wakes night mode.

Needs firmware 0.3.0 or later: older firmware just shows the Board section.
## Bin reminders: check them

Modules > Bin day reminders lists the next six weeks of collections ("Coming up"),
with each bin's colour and when its reminder starts (the evening before, from the
"remind from" time; and on the morning itself until 10:00). **Show the reminder
on the display** puts the next collection's BIN DAY TOMORROW screen on the board
(and the viewer) for 30 s, even at night; press it again to stop. Save changes
to the bins first: the preview uses the saved settings.

Under the hood this is a general preview (`POST /api/preview {key, seconds}`),
ready for other screens.
## Edinburgh ATC frequencies

A fold-out card under the viewer lists Edinburgh Airport's (EGPH) radio channels for
listening on an airband scanner: ATIS, Approach, Radar, Tower, Ground, Fire and
121.5. Source: UK AIP (NATS) EGPH AD 2.18, AIRAC 26 November 2026, at
https://www.aurora.nats.co.uk/htmlAIP/Publications/2026-11-26-AIRAC/html/eAIP/EG-AD-2.EGPH-en-GB.html.
Frequencies change from time to time: re-check the AIP each year and update
`pi/ledserver/static/index.html`. "Tune to" converts the 8.33 kHz channel names to
the frequency a scanner needs.
## Next flight

Modules > Next flight: add the flight number (`BA 1441` or `U2 6807`), date and
departure time. The display counts down with the route, e.g. `EDI > LHR 75d 8h`.

- **Free (default)**: route and airline from adsbdb.com (no key), looked up once
  per flight; the time is the one you typed.
- **With an AeroDataBox key**: from 7 days before, daily, then every 30 minutes
  on the day: scheduled and revised departure, terminal, gate, aircraft and
  status. The free Basic plan's monthly quota is small (hundreds of units; check
  RapidAPI's pricing page), so the lookups are rationed. Untested until a key is
  added.

## Next holiday

Modules > Next holiday: name, type, first and last day. Types: beach, cruise,
city, staycation, ski, camping, other; each has its own icon and colour. Shows
"N days to go", then "Day 3 of 8" while you're away. "How many to show" puts
the next few in the idle rotation.

Both have **Preview on the display (30 s)**, like the bins.

### AeroDataBox budget

Basic (free) plan: 400 units a month, hard limit; a flight lookup (Tier 2) costs
2 units. The Pi looks a flight up daily from 3 days before, hourly from 6 hours
before, every 30 minutes from 90 minutes before until departure: about 12
lookups, 24 units, per flight. It stops at the budget set in the Next flight
card (default 300) and shows this month's use there. Route and tracking are free
and carry on regardless.

### Track me

From 30 minutes before departure until landing, the Pi asks adsb.fi (free, no
key) every minute where the flight's callsign is (`BAW1441` for BA 1441, from
adsbdb). While airborne, the display shows "IN THE AIR", time to go, a progress
bar, height, speed and distance left, interrupting the rotation (switch: Track
me in the card). `/track` is a phone-friendly read-only tracking page with the
same information and the sign's current screen. For now it needs the admin
sign-in; sharing it with family is a separate decision (see the thread).
Coverage over the open ocean is patchy (volunteer receivers).

## API keys

Every module works on a free source without a key. Modules > API keys lists the
optional keys, what each adds, where to sign up, and has Save, Test and Remove.
Keys are stored in `/var/lib/led-display/auth.json` (mode 600, never in GitHub),
shown only as the last four characters, and never written to the logs (only
"saved", "removed" and test results). Code: `pi/ledserver/keys.py`. Current keys:
AeroDataBox (flight details) and Realtime Trains (needed for trains).

## Bin day wording

From the reminder time the day before: "BIN DAY TOMORROW / Put the bins out tonight". On the day until noon: "BIN DAY TODAY / Collection today: bins out now". One or two bins show big, name beside the icon; three or four show as a 2 x 2 grid. Black bins are drawn grey (black is "off" on LEDs). The preview uses the next collection's real day.

## Trains (Realtime Trains)

Source: RTT's next-generation API (`data.rtt.io`). The key saved under API keys
is a long-life *refresh* token; the Pi swaps it for a ~20-minute access token
only when needed. Personal limits (RTT blog, October 2026): 10 a minute, 100 an
hour, 1000 a day. The Pi checks every 2 minutes while trains are due, every 15 when the next 2 hours are empty, and not at all in the quiet hours set in the card (default 01:00 to 05:30) and stops at the daily cap in the card
(default 800). The card lists the next two hours and today's call count.

The screen: next departure (time, destination, on time / expected / cancelled,
platform), plus the next one the other way. Passing trains and freight only
appear with RTT's **detailed mode** (`allowDetailed`) on the key; the Pi
already asks for it, so they appear as soon as RTT grants it: each interrupts
for its last 3 minutes ("FREIGHT PASSING", headcode, operator, origin >
destination). RTT only says whether a train carries passengers, so the label for
the rest comes from the headcode's first digit: 5 is "ECS PASSING" (empty
coaching stock), 0 is "LIGHT ENGINE PASSING", 4, 6, 7 and 8 (or no headcode) are
"FREIGHT PASSING", and anything else is "TRAIN PASSING". Unit and loco numbers need an allocation entitlement
(`allowAllocationsPassenger` for passenger trains; freight allocations are
enterprise-only per RTT's spec). Press **Test** on the key to see what it has.
Spec: https://realtimetrains.github.io/api-specification/

Station: type a CRS code (the card shows the name) or start typing a name and pick from the list. The list is RTT's own (`/data/stops`), refreshed weekly on the Pi. The main screen shows the next train of any kind, passing and freight included, with the BR double arrow on a red square in the top bar (firmware 0.3.4+). Unit numbers come from a service lookup for at most two trains due in the next 45 minutes.


## Install as an app

The admin is an installable web app: `/manifest.webmanifest` (standalone, theme colour #0e0e0e), a service worker `/sw.js` that caches nothing (so data is always live), and an LED dot-matrix icon in `static/icons` (SVG, 16/32/180/192/512 PNG, maskable 192/512). Regenerate the icons with `python tools/make_icons.py` (pure Python, no libraries). The manifest link uses `crossorigin="use-credentials"` so it's fetched with the Cloudflare Access cookie.

- Android (Chrome): open https://screen.markyoung.my, menu > Install app (or Add to Home screen).
- iPhone (Safari): Share > Add to Home Screen.

## Previous / pause / next

Under the live view: previous screen, pause and next screen. They step the idle rotation, and the new screen gets a full rotate period. Pause holds the current idle screen until you press play. Alerts (messages marked alert, F1 live, planes, passing trains, flight tracking) still interrupt while paused, then the held screen comes back. If the held screen goes away (switched off or expired), rotation carries on by itself. The case button is the same as next. API: `POST /api/rotation {"action": "prev"|"next"|"pause"|"resume"}`.

## Aurora alert, weather warnings, football

- **Aurora alert** (`aurora`): AuroraWatch UK's status (Lancaster University, free, no key, checked every 10 minutes). Shows only after dark (sun more than 6 degrees below the horizon at the home location). Yellow joins the rotation; a rise to amber or red interrupts for 2 minutes (switchable), then stays in the rotation while it lasts. The screen credits AuroraWatch UK, as they ask.
- **Weather warnings** (`warnings`): the Met Office's free regional warnings RSS feed, every 15 minutes. Pick the region (Fauldhouse is in "Dumfries, Galloway, Lothian & Borders", code `dg`). "Only warnings that name" filters to warnings whose text names that council area (default West Lothian); a warning with no area list is always kept. New amber or red warnings interrupt for 2 minutes. Unverified: the exact wording of a live warning item (none were in force when this was built), so the hazard and times are parsed loosely.
- **Football** (`football`): ESPN's public site API (free, no key, unofficial and undocumented, so it can change). Team number 257 is Rangers. Fixtures and results from the league, Scottish Cup, League Cup and European competitions every 6 hours; from 15 minutes before kick-off until the end, the scoreboard every minute. Shows the next match within 8 days, the last result for 2 days, and the live score during a match (priority 45, can be switched to rotation only). Goals flash up for 45 seconds. ESPN refuses some networks (the Surface got "Access Denied"); the Pi gets through.

## Recent planes, football on TV, PDC darts

- **Recent planes** (in the Planes card): every plane that comes overhead (inside the radius and below the height limit) is remembered in `planes-recent.json`, newest first, with its route when one is known. A screen in the rotation lists the last three from the past 24 hours: the title gives the time of the newest ("LAST PLANE AT 21:38"), which is the big line, and the two before it have their times beside them. Switch it off with "Also show the last three planes".
- **Recent planes flips too**, every 6 s: airlines with routes ("Ryanair EDI>ALC", with the two before it below), then callsigns with types. Long names shorten in the big line ("BA EDI>LHR"). The airline and route are saved with each plane once looked up (`fill_in()`), and it tries again after a network error.
- **Plane previews**: "Preview plane overhead" (key `planes-overhead`) shows the plane that's here now, else the last one, else a made-up example, without using up a real plane's alert. A preview can have several pages, which flip as they do live.
- **Plane overhead flips** between the airline with its route ("Ryanair", "Edinburgh > London Stansted") and the flight details (callsign, type, height). The airline comes from the callsign's first three letters (`AIRLINES` in `modules.py`, else adsbdb), so it shows even when the route isn't known; then the screen says "Route not known". Routes come from Virtual Radar Server's standing data (CSV files on GitHub, rebuilt nightly) and then adsbdb, both free with no key. Private planes have neither and don't flip. A listed route can be out of date because airlines reuse callsigns (adsbdb had RYR7HP as Seville to Nantes), so `leg_fits()` drops any that wouldn't bring the plane past here.
- **Football on TV**: for the next match, the Pi reads the team's page on live-footballontv.com (UK listings, no key; the page name comes from the team name on the display, so Rangers is `rangers-on-tv.html`), once every 6 hours with the fixtures. It has no API, so the page's HTML is parsed (`guide_channels()` in `extra.py`) and a redesign could break it. If the match isn't there, the Pi tries TheSportsDB's free TV listings (its public key `123`; it finds the team by matching ESPN's team number) and keeps only UK channels; volunteers type those in, so they're often missing (Kilmarnock v Rangers on 26 Dec 2026 only had a US channel). When a channel is found, the screen's second line reads e.g. "TV: Premier Sports 1 (Sky 419)", otherwise the competition. If a site can't be reached, a channel already found is kept. Sky numbers come from a short table in `extra.py` (checked June 2026: Main Event 401, Premier League 402, Football 403, TNT Sports 1 410, Premier Sports 1 419); a channel not in the table shows by name only. wheresthematch.com isn't used because it doesn't allow scraping.
- **PDC darts** (`darts`): today's PDC event from TheSportsDB (free). Its order of play and results are typed in by volunteers soon after each match, so this isn't a live leg-by-leg score; no free source offers that (Sofascore refuses scripts; Flashscore/Sportradar/Statorium are paid). Two screens: the latest three results, and the next match with its session time. Checked every 15 minutes on match days, hourly otherwise. Nothing shows on days without PDC darts (such as the World Championship's Christmas break).

## Smart home (Matter)

The Pi is a second Matter controller next to Google Home, through the **matter.js server** (`matter-server` on npm, 1.6.2 when installed; the successor to python-matter-server).

- On the Pi: Node.js 24 from nodejs.org in `/opt/node` (checksum checked), the server in `/opt/matter-server` under its own `matter` user, data in `/var/lib/matter-server/data`, systemd unit `matter-server`. It listens on **127.0.0.1:5580 only** (it has no login), with its dashboard and OTA updates off and a 256 MB heap cap. About 210 MB of RAM in use; Pi-hole and the display server unaffected.
- The display server talks to it over a small built-in WebSocket client (`pi/ledserver/matter.py`), listens for attribute changes, and shows two rotation screens: **INDOORS** (temperature and humidity from sensors) and **HOME** (lights and sockets that are on, with power when the socket measures it, and anything offline).
- Thread devices (like IKEA TIMMERFLOTTE) are reached through Google's Thread border router: the Pi already receives its route advertisements (a `fd13:…::/64` route via the Nest hub), NetworkManager 1.52 accepts them.
- **Pairing:** in Google Home, open the device > Settings > Linked Matter apps & services > Link apps & services > Use pairing code; type the code into the Smart home card and press Pair. The code is never logged. Names on the display can be changed in the card (stored in `matter-names.json`). Remove takes it off the display's controller only.
- Versions, installing, updating and service commands: [matter.md](matter.md). Pairings are [backed up nightly](backup.md).
- Pairing over Thread from this Pi works: an IKEA TIMMERFLOTTE sensor was paired on 23 December 2026 and reads temperature and humidity.

### EV charging from Smart Life (Tuya) devices

Smart Life plugs and chargers that aren't Matter are read through Tuya's cloud (`pi/ledserver/tuya.py`, stdlib only, HMAC-SHA256 signed requests). Keys: **Access ID** and **Access Secret** from a Tuya developer cloud project, typed into the "EV charging (Smart Life)" card (separate from the Smart home (Matter) card; it has its own preview button that works when the car isn't charging) (stored in `auth.json`, never logged), plus the data centre (Central Europe for most UK accounts). Once saved, sockets, power strips and EV chargers appear in the "Charger or its outlet" list (Tuya categories `cz`, `pc`, `qccdz`; "My charger isn't listed" shows everything); pick one and Save. The card then lists only that device: the others are on the Devices tab. The Pi asks for that one device's status every 5 minutes, every minute while it draws 100 W or more, so the free monthly quota is plenty. Power comes from `cur_power` (plugs) or `power_total`/`charge_power` (chargers), scaled by the device's own specification.

Getting the keys (Tuya's console changes its wording often, so this is approximate):
1. Sign up at platform.tuya.com (free).
2. Cloud > Development > Create Cloud Project: any name, industry "Smart Home", development method "Smart Home", data centre "Central Europe" (or the one your Smart Life account uses). Accept the default API services (IoT Core and Authorization must be there).
3. In the project: Devices > Link App Account > Add App Account, and scan the QR code with the Smart Life app (Me > the scan icon at the top). Your devices appear in the project.
4. Overview: copy the Access ID and Access Secret into the admin.

Expiry: the free IoT Core trial runs for up to 6 months (new accounts may start with 1); extend it from Cloud > Cloud Services > IoT Core > View Details before it runs out. When it lapses, the EV screen stops updating and the card shows a Tuya error. A local, cloud-free alternative (tinytuya, one-time key fetch) would need a Python package installed on the Pi.

### Settings forms and Save

Save sends every value in the form, so a form that was never filled saves blanks. On 26 Dec 2026 that wiped the EV charger choice, train station, bins, flights and holidays: anything that fires `input` before the first `/api/state` arrives (a password manager's autofill, say) counted as editing and stopped the form being filled. Now the first state always fills the forms, Save refuses until it has, only real settings count as editing, and a saved charger that isn't in the list keeps its place.

## Devices tab

Switch smart devices from the admin. `GET /api/devices` lists Matter devices paired with the display (on/off, and level where the light has the Level Control cluster) and Smart Life devices (on/off via `switch_led`/`switch_1`/`switch`, brightness via `bright_value_v2`/`bright_value`, blinds via `control` open/stop/close). States are fetched when the tab opens or on Refresh (one batched Tuya status call, plus each device's function list once a day), not on a timer. `POST /api/devices {"source", "id", "action", "value"}` sends the command and logs it in the activity log. The EV outlet asks before switching off, and heaters (Tuya category `qn`, the fireplace) ask before switching on. If Smart Life refuses commands, the app account was linked to the Tuya project read-only: change the linked account's permission to controllable in the Tuya console (project > Devices > Link App Account), or unlink and link again.

Rooms: every device in the Devices tab (Smart Life and Matter, sensors included) has a room box, and the tab groups by room. Rooms typed here are kept in `rooms.json` on the Pi (keyed `tuya:<id>` or `matter:<node>`); devices with none use the room from the Smart Life app (read from Tuya's homes/rooms API when the device list refreshes, every 6 hours). Each device has a badge: purple "M" for Matter, orange "SL" for Smart Life. Linked devices with nothing to switch (sensors, the smoke alarm) are listed too, with their reading where there is one. Blinds show Open, Stop and Close only (Tuya's "continue" resumes a stopped blind and is left out).

Pairing several Matter devices: there's no bulk route with Google Home as the hub (each device must open its own pairing window and give its own code), so the Matter card has a pairing queue. Each code is added with an optional name and room and paired in order in a background thread, one at a time; the list under the button shows waiting, pairing, done or failed (with the reason). Codes are held in memory only until they're used and never logged. The name is saved as the display name, and the room goes into `rooms.json` for the Devices tab.

Darts timing: TheSportsDB (free) posts the order of play in the morning but adds scores only some hours after the matches (results for a session were missing an hour into it on 23 Dec; the previous day's were all there the next day). No free live darts feed was found (the live ones are paid: Sportradar, Statorium; Sofascore isn't usable). So once a session has started, the NEXT screen becomes "ON NOW?" and picks the match from the clock, assuming about 65 minutes a match (`Darts.MATCH_MIN`), and moves to the next session once the last one should be over. Real scores replace the guess as soon as the source has them.
