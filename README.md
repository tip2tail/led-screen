# F1 / planes / trains LED display

Firmware and screen emulator for the 256 x 64 LED display (two chained P2.5
128 x 64 HUB75 panels on an ESP32-S3).

```
lib/LedScreens/   shared C++ drawing code: font, icons, layouts, JSON field mapping
src/main.cpp      ESP32-S3 firmware: Wi-Fi, poll the Pi's feed, draw with LedScreens
emulator/         the same LedScreens code compiled to WebAssembly, in one web page
samples/          example feed JSON, one per screen
pi/ledserver/     the Pi server: feed, admin page with live viewer, modules (stdlib only)
pi/deploy/        systemd service and installer for the Pi
pi/mock_feed.py   sample-screen server for the emulator (stdlib only)
tools/preview.mjs renders the samples headlessly (node) for quick checks
```

## Emulator

Open `emulator/dist/index.html` in a browser. Pick a sample screen, edit the
JSON and the display redraws as you type.

After changing anything in `lib/LedScreens` or `samples/`, rebuild it:

```
winget install LLVM.LLVM          # once; gives clang + wasm-ld
python emulator\build.py
```

To try the live feed path the ESP32 will use:

```
python pi\mock_feed.py            # serves http://localhost:8000/screen, rotating samples
```

then press **Start polling** in the emulator.

## Firmware

1. Copy `include/secrets.example.h` to `include/secrets.h` and fill in Wi-Fi and the feed URL.
2. In VS Code with PlatformIO, build and upload the `esp32s3` env.

Pins match the build plan's hand-wiring table. Brightness starts at 128/255
(about 50%) to stay inside the charger's 36 W. Colour depth is 6 bits and Wi-Fi
starts before the panel, both for memory reasons: see docs/firmware.md.

## The feed

One JSON object per screen. Nested keys are flattened to `a.b.0` and passed to
`led::applyField()`, which is the single place the JSON maps onto the screen,
for both the firmware and the emulator. See `samples/` and the key list in the
emulator page.

Text is ASCII only: the 5x7 font has no accented letters, so anything outside
ASCII shows as `?`. The Pi should send plain ASCII.

## Documentation

- [CLAUDE.md](CLAUDE.md): project rules and decisions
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
