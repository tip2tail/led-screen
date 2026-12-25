# Architecture

```
 data sources              Raspberry Pi 3 (also runs Pi-hole)          ESP32-S3                 2 x HUB75 panels
 OpenF1 / Jolpica  ──┐     ┌──────────────────────────────────┐        ┌───────────────────┐    ┌──────────────────┐
 adsb.fi (planes)  ──┼───▶ │ data server (Python)             │  HTTP  │ firmware          │    │ 256 x 64 dots    │
 Realtime Trains   ──┤     │ fetch, decide what matters,      │ ◀───── │ polls every 3 s,  │───▶│ 640 x 160 mm     │
 Tuya (Smart Life) ──┘     │ serve GET /screen (one JSON obj) │  JSON  │ draws with        │    │                  │
                           └──────────────────────────────────┘        │ lib/LedScreens    │    └──────────────────┘
                                                                       └───────────────────┘
```

- **The Pi is the brain.** It fetches the feeds, applies the rules (is a plane
  overhead? is a train due?), picks a screen, applies night mode and serves it
  as one JSON object. The same server hosts the password-protected admin page
  with a live viewer, custom messages, settings, health and firmware updates.
  See [pi-server.md](pi-server.md) and [admin.md](admin.md).
- **Smart home.** Matter devices come through a separate program on the Pi, the
  matter.js server, which only the Pi itself can reach ([matter.md](matter.md)). Smart
  Life devices come through Tuya's cloud, read by the display server itself.
- **Backup.** Settings, keys and Matter pairings go to Google Drive every night,
  encrypted on the Pi first ([backup.md](backup.md)).
- **The ESP32 is a dumb display.** It joins Wi-Fi, polls the feed URL every
  3 seconds (with its device token and health), and redraws at about 30 fps (scrolling text needs the frame rate).
  It only resets scrolling when the JSON body actually changes. It keeps its
  own NTP clock (UK time with BST) for the status bar unless the feed sends one.
- **`lib/LedScreens` is shared.** The same C++ draws on the panels and in the
  browser emulator (compiled to WebAssembly), so a screen that looks right in
  the emulator looks the same on the panels.

## Code layout

```
lib/LedScreens/src/
  Canvas.h       the only display interface: setPixel(x, y, r, g, b), clear()
  Font5x7.h      5x7 ASCII font
  Text.h         tiny freestanding string helpers
  ScreenData.*   the screen model + applyField(): the single JSON -> screen mapping
  Renderer.*     draws a ScreenData onto a Canvas (layouts, icons, scrolling)
src/main.cpp     ESP32-S3 firmware: Wi-Fi, poll feed, PanelCanvas over the DMA library
include/         secrets.example.h (copy to secrets.h, which git ignores)
emulator/        wasm_main.cpp, shell.html, build.py -> dist/index.html (self-contained)
pi/ledserver/    the Pi server: feed, admin API + page, modules, scheduler (stdlib only)
pi/deploy/       systemd units, installers (display, Matter, backup), led-display and led-backup commands
pi/mock_feed.py  sample-screen server for the emulator (no auth)
samples/         one example feed JSON per screen
tools/           deploy-pi.ps1, deploy-firmware.ps1, setup-backup.ps1, backup-status.ps1, restore-pi.ps1, extract_wasm.py, preview.mjs
```

## Screens

The Pi picks one screen at a time, highest priority first:

1. **Race weekend live**: session name, countdown or laps, running order.
2. **Plane overhead**: pops up for 20 to 30 s when a plane enters the radius:
   callsign, route, aircraft type, altitude, direction arrow.
3. **Train**: about 2 minutes before a train is due: destination and "departing in 2 min".
4. **Idle board**: clock, next F1 session countdown, next Fauldhouse trains.

## Layout on 256 x 64

Three layouts, chosen by the feed's `layout` field:

- **standard** (default)
  - rows 0 to 8: status bar: mode icon and label on the left, clock on the right, 7-dot font, in the `accent` colour
  - rows 12 to 40: headline, 14-dot double-height font, about 21 characters before it scrolls
  - rows 46 to 63: two detail lines, 7-dot font, 42 characters each
- **split**: the idle board. Left half (for example the F1 countdown) and right half (next trains), each with a title, a big value and two sub lines.
- **grid**: race running order, 6 drivers in two columns of three, in team colours.

Scrolling: text wider than its area holds for 2 s, then scrolls at 32 dots per
second (`Renderer::scrollHoldMs` / `scrollSpeed`).
