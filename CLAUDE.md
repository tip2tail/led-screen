# LED display: rules for Claude Code

A wall display showing F1, planes overhead and trains at Fauldhouse. Two
chained P2.5 128x64 HUB75 panels (256x64) are driven by an ESP32-S3, which
polls a JSON feed served by a Raspberry Pi. Use British English everywhere,
including text shown on the display.

Source of truth for the hardware and the plan: the build plan doc
(https://claude.ai/artifact/MbWwKAdfLbFUDuzVSevPDG), summarised in
[docs/hardware.md](docs/hardware.md). Start with [docs/architecture.md](docs/architecture.md).

## Decisions (don't reopen without saying why)

- The Pi does all fetching and deciding. The ESP32 only polls one JSON feed and
  draws it. API keys live on the Pi, never in the firmware. Behaviour changes
  should be Python changes on the Pi, not reflashes.
- All drawing code lives in `lib/LedScreens` and is shared by the firmware and
  the browser emulator. Keep it freestanding: no Arduino, std or heap
  headers, so it still compiles to WebAssembly. The only display interface is
  `led::Canvas`.
- The JSON-to-screen mapping lives in exactly one place: `led::applyField()` in
  `lib/LedScreens/src/ScreenData.cpp`. New feed fields go there and in
  [docs/feed-format.md](docs/feed-format.md).
- Develop natively on Windows (the Surface): VS Code + PlatformIO for the
  firmware, Windows Python for the Pi code. Not WSL, because flashing over USB
  from WSL is fiddly.
- The Pi data server runs on Mark's existing Raspberry Pi 3 alongside Pi-hole.
  It must not disturb Pi-hole: own port (not 80 or 53), own systemd service.
- Flash and monitor through the board's **COM** port (CH343 USB-serial, COM3 on
  the Surface), so `ARDUINO_USB_CDC_ON_BOOT=0`.
- Brightness is capped at 128/255 (about 50%) so two panels stay inside the
  charger's 36 W. Don't raise it, or design screens with big blocks of solid
  white, without checking the power budget in [docs/hardware.md](docs/hardware.md).
- Display text is ASCII only (5x7 font). The Pi sends plain ASCII.
- Never commit `include/secrets.h` (Wi-Fi password, feed URL, device token) or any API keys.
- The Pi server (`pi/ledserver`) is **standard library only**: no pip packages,
  so it runs on the Pi's system Python and on Windows without installs.
- Security is not optional: the admin needs the password login, the board
  endpoints need the device token and a LAN address, every write needs the
  `X-LED` header, and the CSP forbids inline script. Read
  [docs/remote-access.md](docs/remote-access.md) before touching `web.py`.
- The admin is public at https://screen.markyoung.my via a Cloudflare Tunnel on
  the Pi (`--trust-proxy` 127.0.0.1 and ::1), behind Cloudflare Access (team
  `tip2tail-apps`, policy "Mark only", email one-time PIN). Through the tunnel the
  server trusts the verified Access token instead of the password; on the LAN the
  password still applies. See docs/remote-access.md. **Nothing else goes on the internet
  without Mark's OK**: no router, DNS or tunnel changes.
- Firmware changes ship over the air: bump `FW_VERSION` in `platformio.ini`
  and run `tools\deploy-firmware.ps1`. Versions compare for difference, not order.
- Night mode, alerts and screen choice live on the Pi, not in the firmware.
  The firmware only obeys `device.brightness` and reports presence.
- The live viewer runs `screens.wasm`, built from `lib/LedScreens`: after
  changing drawing code, rebuild or re-extract it (docs/admin.md) and redeploy.
- The backup key (`AGE-SECRET-KEY-1...`) is in Mark's Proton Pass only. Never put it on
  the Pi, in the repo, in a log or in chat. This repo is public.

## Known firmware constraints

See [docs/firmware.md](docs/firmware.md) before changing `setup()` or `platformio.ini`:
- Wi-Fi must start **before** `panel->begin()`, or Wi-Fi fails to allocate RAM.
- Colour depth is 6 bits (`PIXEL_COLOR_DEPTH_BITS=6`): 8 bits double-buffered
  at 256x64 doesn't fit in internal DMA RAM.
- `NO_GFX` is set: our code doesn't use Adafruit GFX.

## Working style

- Repo: https://github.com/tip2tail/led-screen (branch `main`), commits as tip2tail.
- Small, reviewable commits. Mark's standing OK (20 Dec 2026): push to GitHub whenever it makes sense. Ask before installing anything.
- If something fails twice, stop and report what was tried.
- Say clearly when something is unverified (for example, anything that needs
  the panels before they've arrived).
- **Never** any Claude or Claude Code attribution on commits or PRs: no Co-Authored-By trailer, no "Generated with" line.
- Document as you go in `docs/*.md`, and keep the index below and in README.md up to date.

- Be gentle with free data APIs: cache, space requests, and back off on 429.
  OpenF1 rate-limited us when every settings save refetched the calendar.

## Docs index

- [docs/architecture.md](docs/architecture.md): how the pieces fit together, screens and layout
- [docs/hardware.md](docs/hardware.md): panels, pin map, power, case, parts
- [docs/firmware.md](docs/firmware.md): ESP32-S3 firmware, config, OTA updates, presence sensor, memory notes, troubleshooting
- [docs/feed-format.md](docs/feed-format.md): the JSON feed the Pi serves
- [docs/emulator.md](docs/emulator.md): browser emulator and how to rebuild it
- [docs/pi-server.md](docs/pi-server.md): the Pi server: install, commands, screen priorities, modules, data sources
- [docs/admin.md](docs/admin.md): the admin page and live viewer
- [docs/backup.md](docs/backup.md): the nightly encrypted backup to Google Drive, and restoring
- [docs/matter.md](docs/matter.md): the Matter server: install, update, where its data is
- [docs/omoda.md](docs/omoda.md): the car's unofficial read-only connection, for "Charging away"
- [docs/backlog.md](docs/backlog.md): queued work and ideas
- [docs/remote-access.md](docs/remote-access.md): security model and options for reaching it from outside
- [docs/cloudflare-tunnel.md](docs/cloudflare-tunnel.md): the plan for screen.markyoung.my, step by step
- [docs/setup-notes.md](docs/setup-notes.md): Surface toolchain: what's installed, versions, gotchas
- [docs/dev-workflow.md](docs/dev-workflow.md): day-to-day build, flash and run commands
