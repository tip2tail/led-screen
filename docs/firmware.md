# Firmware (ESP32-S3)

PlatformIO, Arduino framework, one env: `esp32s3` (`board = esp32-s3-devkitc-1`).
Code: `src/main.cpp`, drawing in `lib/LedScreens`.

## What it does

1. Starts Wi-Fi: the network saved by [Wi-Fi setup](#wi-fi-setup), or
   `WIFI_SSID` / `WIFI_PASSWORD` from `include/secrets.h` if none has been saved.
2. Starts the HUB75 DMA panel (double-buffered, 256 x 64, brightness 128/255).
3. Shows a "CONNECTING" screen.
4. Sets UK time with BST from NTP (`GMT0BST,M3.5.0/1,M10.5.0`).
5. Loop: polls `FEED_URL` every 3 s with the device token and its health in
   headers; renders at about 30 fps and flips the DMA buffer.
   When the body changes, it resets the screen and applies every flattened JSON
   field through `led::applyField()`, sets the brightness from
   `device.brightness` (capped at `BRIGHTNESS_MAX` 128), and starts an
   over-the-air update if `device.fw_version` differs from its own.
6. No good poll for 30 s: shows a local **OFFLINE** screen at quarter brightness,
   kept up to date as the reason changes, and goes back to the feed as soon as it
   answers:

   | Screen | Means |
   |---|---|
   | No Wi-Fi: "Can't find ...", "Password refused by ..." or "Trying ..." | not on the network. Also says to hold the button 10 s to change Wi-Fi |
   | Can't reach the Pi: "No answer from ..." | Wi-Fi is fine, the Pi or its server isn't |
   | Pi has a problem: "... answered error 403" | the server answered with an error (403 = wrong device token) |

   It retries Wi-Fi by itself, at least once a minute. With no network set at all
   (an empty `WIFI_SSID`, nothing saved) it goes straight into Wi-Fi setup.
7. Case button: `lib/LedScreens/src/HoldButton.h` decides what a hold means (on
   release) and `Renderer::renderHold()` draws the countdown. Feed polls wait
   while the button is held, so the countdown doesn't freeze. Its timing is
   tested on a PC by `tools/test_hold.cpp`. The board tells the Pi when a hold
   starts and ends (`POST /device/button`: `X-Device-Hold` = `down`, `up`,
   `restart` or `setup`, plus `X-Device-Held-Ms`) from its own task, so a slow network
   doesn't hold up the display.

What the board sends with every poll (the admin page's Health tab):

| Header | |
|---|---|
| `Authorization: Bearer <DEVICE_TOKEN>` | without it the Pi answers 403 |
| `X-Device-Fw` | `FW_VERSION` |
| `X-Device-Rssi`, `X-Device-Uptime`, `X-Device-Heap` | Wi-Fi signal (dBm), seconds since boot, free heap |
| `X-Device-Presence` | `1` if the presence sensor saw someone since the last poll (only when `PRESENCE_PIN` is set) |
| `X-Device-Ota` | the last failed update, if any |

## Wi-Fi setup

Hold the case button for 10 seconds and let go. Code: `src/wifi_setup.cpp`, page:
`src/setup_page.h`.

1. The board restarts into setup mode and opens a hotspot, **LED-Display**. Its
   8-digit password is made up once per board and kept. It's on the display, in the
   admin's live view, and on the serial port.
2. Join it on a phone. The page should open by itself; if not, go to
   **http://192.168.4.1**. Pick a network, type its password, press Connect.
3. The board tries the network while the hotspot stays up. Only once it has joined
   does it save it (in flash) and restart. The page also says if the Pi doesn't
   answer from the new network.

A wrong password changes nothing: try again. Pressing the case button, Cancel on
the page, 10 minutes without use, or a power cut all go back to the network it had.

- 2.4 GHz only, and no WPA Enterprise (username and password) networks.
- The Pi's address still comes from `FEED_URL`: if the new network gives the Pi a
  different address, change `secrets.h` and flash.
- A saved network wins over `secrets.h`, also after an update. To forget it, run
  Wi-Fi setup again, or erase the flash (`pio run -t erase`) and flash over USB.
- Setup mode starts with a restart so that the hotspot gets its RAM before the panel.
- `node tools/preview_setup_page.cjs` serves the page on a PC with a pretend board.

Not yet tried on a real board (24 December 2026): only compiled, and the page tested
in a browser.

## Over-the-air updates

1. Change the code and **bump `FW_VERSION`** in `platformio.ini`.
2. `.\tools\deploy-firmware.ps1` builds it and offers it on the Pi (or upload
   `.pio\build\esp32s3\firmware.bin` with its version on the admin page's Firmware tab).
3. On its next poll the board sees a different version, shows "UPDATING",
   downloads `/device/firmware.bin` (token in the URL, LAN only) with
   `HTTPUpdate` into the other app slot, and restarts. A failed attempt is
   retried after 10 minutes and shows on the Health tab.

Versions are compared for **difference**, not order, so offering an older
build rolls back. Turn "Let the board install uploaded firmware by itself" off
on the Modules tab to pause updates. USB still works for anything, and is the
way back from a build that can't reach the Pi.

Tested 20 December 2026: 0.2.0 updated itself to 0.2.1 in about a minute.

## Presence sensor (optional)

HLK-LD2410C mmWave sensor (wired up 24 December 2026; switched on in firmware 0.3.11). Its OUT pin goes high while
someone is there. Wire it as in [hardware.md](hardware.md#presence-sensor),
with `-DPRESENCE_PIN=17`, `-DPRESENCE_UART_RX=38` and `-DPRESENCE_UART_TX=39` in
`platformio.ini`. The board latches any "high" between polls and reports it; the Pi
decides whether to wake from night mode (admin, Night mode tab).

Serial output (115200 baud, COM port):

```
wifi: connected, IP 192.168.1.70, gateway 192.168.1.1, feed http://...:8000/screen
feed: HTTP -1        <- can't reach the feed (server down, wrong IP, firewall)
panel: begin() failed (check PSRAM / pins)
```

## secrets.h

Copy `include/secrets.example.h` to `include/secrets.h` (git ignores it):

```c
#define WIFI_SSID "..."
#define WIFI_PASSWORD "..."
#define FEED_URL "http://192.168.1.3:8000/screen"
#define DEVICE_TOKEN "..."   // on the Pi: sudo led-display device-token
```

To test against a server on the Surface instead, point `FEED_URL` at the
Surface's LAN IP (for example `http://192.168.1.118:8000/screen`) and use that
server's device token.

## platformio.ini settings and why

| Setting | Why |
|---|---|
| `board_build.arduino.memory_type = qio_opi` | N16R8 has octal PSRAM |
| `board_upload.flash_size = 16MB`, `default_16MB.csv` | 16 MB flash |
| `-DBOARD_HAS_PSRAM` | enable PSRAM |
| `-DARDUINO_USB_CDC_ON_BOOT=0` | `Serial` goes to the COM (CH343 UART) port we plug into. With 1 it goes to the native USB port and the COM monitor shows nothing. |
| `-DNO_GFX` | the DMA library otherwise needs Adafruit GFX; we only use `drawPixelRGB888`, `clearScreen`, `setBrightness8`, `flipDMABuffer` |
| `-DPIXEL_COLOR_DEPTH_BITS=6` | see memory below |
| `-DFW_VERSION="x.y.z"` | bump on every change; drives over-the-air updates |
| `-DPRESENCE_PIN=17` (commented out) | presence sensor input, once fitted |
| `lib_deps`: ESP32 HUB75 LED MATRIX PANEL DMA Display (3.1.3 at first build), ArduinoJson ^7 (7.4.3) | |

## Memory: lessons from the first build (20 December 2026)

The DMA library puts its frame buffers in **internal** RAM, not PSRAM. At
256 x 64 double-buffered:

- **8-bit colour doesn't fit.** `I2S-DMA: CRITICAL ERROR: Not enough memory
  for requested colour depth of 8 bits!` Fixed by `PIXEL_COLOR_DEPTH_BITS=6`
  (262k colours, plenty for this display). If it's ever short again: drop to 5
  bits, or turn off `double_buff` (risks tearing while scrolling).
- **Wi-Fi must start first.** With the panel started first, Wi-Fi fails with
  `wifi:Expected to init 4 rx buffer, actual is 0`. `setup()` now calls
  `WiFi.mode()` / `WiFi.begin()` before `panel->begin()`.

Build size at first build: RAM 15%, flash 16.5%.

## Flashing and troubleshooting

- Use the **COM** USB-C port. It auto-resets into the bootloader.
- `Could not open COM3 ... Access is denied`: something else has the port open
  (a serial monitor, another upload, a script). Close it and retry.
- `Failed to connect`: hold **BOOT**, tap **RST**, release BOOT, upload again.
- Once the panels are wired: unplug panel power before flashing over USB unless
  the board has a 5V protection diode (see [hardware.md](hardware.md)).

## Not yet verified (needs the panels)

- Anything drawn on the real panels: pin map, chain orientation, `clkphase`,
  whether 6-bit colour looks right, flicker, brightness and power draw.
- First test with panels: flash with one panel, then chain the second
  (build plan steps 5 and 6).
