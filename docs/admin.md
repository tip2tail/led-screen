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
brightness and firmware. If the board isn't polling, it shows what the board
*would* show.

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