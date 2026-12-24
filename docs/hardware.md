# Hardware

Summary of the build plan doc
(https://claude.ai/artifact/MbWwKAdfLbFUDuzVSevPDG). If the two disagree, the
plan doc wins; update this file.

## Panels

- Two identical P2.5 indoor RGB 128 x 64 HUB75 panels, 320 x 160 mm each, 1/32 scan.
- Chained side by side: 256 x 64 dots, 640 x 160 mm.
- The ESP32 drives panel 1's input. A short ribbon runs from panel 1's output to
  panel 2's input. Firmware: `PANEL_CHAIN 2`, each panel 128 x 64.
- Mount panel 2 so its input arrow continues the same direction as panel 1, or
  the second half draws upside down.
- Status: not yet arrived (as of 20 December 2026). Everything panel-side is untested.

## Controller

ESP32-S3 dev board, N16R8 (16 MB flash, 8 MB octal PSRAM), two USB-C ports:

- **COM**: CH343 USB-serial bridge (USB VID 1A86, PID 55D3). Use this one for
  flashing and the serial monitor. Windows' built-in driver handles it; it
  shows up as COM3 on the Surface.
- **USB**: the S3's native USB. Not used.

## Pin map (hand-wired HUB75 input)

Female Dupont jumpers from panel 1's input connector to the ESP32-S3. Avoids the
strapping pins (0, 3, 45, 46), USB pins (19, 20) and the flash/PSRAM pins (26 to 37).

| HUB75 | GPIO | | HUB75 | GPIO |
|---|---|---|---|---|
| R1 | 4 | | A | 18 |
| G1 | 5 | | B | 8 |
| B1 | 6 | | C | 9 |
| R2 | 7 | | D | 10 |
| G2 | 15 | | E | 11 |
| B2 | 16 | | CLK | 12 |
| | | | LAT | 13 |
| | | | OE | 14 |

GND: connect at least two of the connector's GND pins.

In `src/main.cpp` this is `kPins` in the library's order:
`{R1, G1, B1, R2, G2, B2, A, B, C, D, E, LAT, OE, CLK}`.

- The input is the connector the arrows on the back point away from.
- E is needed for 64-row panels. On some panels that pin is silkscreened GND but is really E.
- Keep jumpers under 20 cm and bundled; long loose wires cause flicker.
- Only panel 1 is hand-wired; panel 2 takes its data from the ribbon.

## Power

Amazon Basics 65 W USB-C charger → JZK USB-C PD trigger set to 12 V → potted
12 V to 5 V 10 A buck converter.

- 12 V 3 A = 36 W, roughly 6 A at 5 V after the buck's losses.
- Two panels can pull about 8 A on full white, which would overload the
  charger. Text on black draws about 1 to 3 A.
- So brightness is capped at about 50% in software (`BRIGHTNESS 128`) and
  screens avoid big blocks of solid white. Worst case stays under about 5 A.
- Wire each panel separately back to the buck (star layout), each on its own
  18 AWG lead with an XT30U connector. 1000 µF capacitor across each panel's 5 V input.
- The ESP32 is fed from the same 5 V into its 5V pin. **Unplug panel power
  when flashing over USB** unless the board has a protection diode on its 5V pin.
- Check with a multimeter before connecting panels: PD trigger 12 V, buck 5.0 to 5.2 V.

## Case (3D printed, once the printer is fixed)

About 660 x 180 mm front, about 45 mm deep, every part under 200 mm:
eight bezel pieces (four corners, four straights, M3 into heat-set inserts),
two cross brackets on the panels' magnetic posts joined by a splice plate (one
carries the ESP32, PD trigger and buck), four back covers (one with the
panel-mount USB-C, vents along the top), keyhole slots about 320 mm apart.
Front: 3 mm transparent grey tint acrylic, 650 x 170 mm. Matte black PLA or
PETG, about 400 g.

## Parts still to buy

Acrylic front (650 x 170 mm), 2 x 1000 µF 10 V capacitors, panel-mount USB-C,
M3 heat-set inserts, filament.

## Presence sensor

Optional: **HLK-LD2410C** 24 GHz mmWave presence sensor (unlike a PIR it also
sees people sitting still). It wakes the display from night mode; the switch
and wake time are on the admin page. Not bought yet; untested.

| LD2410C pin | Connect to |
|---|---|
| VCC | 5 V (the same 5 V rail as the ESP32; it needs 5 V) |
| GND | GND |
| OUT | ESP32-S3 **GPIO 17** (3.3 V logic, high = someone there) |
| TX, RX | not used (UART for tuning; leave unconnected) |

Then uncomment `-DPRESENCE_PIN=17` in `platformio.ini` ([firmware.md](firmware.md#presence-sensor)).
Mount it behind the case with nothing metal in front; the acrylic is fine.
Its range and sensitivity can be tuned with HLKRadarTool (Bluetooth) if it
wakes for the wrong things.

## Health sensors (optional, arriving 22 December 2026)

Both are switched on by uncommenting build flags in `platformio.ini`, then
`.\tools\deploy-firmware.ps1` (bump `FW_VERSION`) so the board updates itself.

### HLK-LD2410C presence radar: serial link

The OUT pin alone says "someone / nobody". Wiring its serial port too lets the
admin show whether the sensor is connected, its firmware, moving or still, and
the distance.

| LD2410C | ESP32-S3 |
|---|---|
| VCC | 5 V |
| GND | GND |
| OUT | GPIO 17 (`-DPRESENCE_PIN=17`) |
| TX | GPIO 38 (`-DPRESENCE_UART_RX=38`) |
| RX | GPIO 39 (`-DPRESENCE_UART_TX=39`) |

256000 baud, 3.3 V logic on TX/RX. The firmware reads the sensor's basic reports
and asks for its firmware version at start-up (and every 30 s until it answers).
Untested until the sensor arrives.

### INA226 power monitor: is power reaching the panels?

The board can't see its own LEDs. Current drawn from the 5 V feed is the proof
they're lit (a dark panel draws a fraction of an amp; a lit one, amps).
Module: the red board with screw terminals sold as "20 A" INA226.

Seen from the front with the terminals at the top, left to right: **V+**,
**Current +** (orange block), **Current −**, **V−** (green block). They're printed on the back.

| Module | Connect to |
|---|---|
| Current + | 5 V from the converter (Wago 2) |
| Current − | 5 V to the panels (Wago 4). **Never GND**: that would short the supply |
| V+ | 5 V as well. The voltage is measured here and nowhere else: unwired, it reads about 0 V and the Health tab says so |
| V− | GND (same as the GND pin) |
| VCC | 3.3 V from the ESP32 (not 5 V: its pull-ups would put 5 V on the signal pins) |
| GND | GND |
| SDA, SCL | GPIO 1, GPIO 2 (`-DINA226_SDA=1 -DINA226_SCL=2`) |

- **Address**: found automatically (0x40 to 0x4F), whichever A0/A1 pads are soldered.
- **Shunt value**: the big flat resistor on ours is marked `R002` = 2 mOhm
  (`-DINA226_SHUNT_MOHM=2`), which reads to about 40 A. For a module marked `R010`
  use 10 (reads to 8.19 A). A wrong value scales every current reading.

The Health tab shows volts, amps and watts, and the board log records "supply
low" (under 4.6 V) and "panels drawing almost nothing while they should be lit"
(under 0.1 A with the panels on).
## Case button (optional)

Better than reaching for the board's tiny RST button through the case: one
**momentary push button** (any 12 mm or 16 mm panel-mount, normally open) on
the case, wired between **GPIO 21** and **GND**. No resistor: the firmware uses
the ESP32's internal pull-up. Turn it on by uncommenting `-DBUTTON_PIN=21` in
`platformio.ini`; it's on since 0.3.7, now the button is fitted.

- **Short press**: next screen (also wakes the display in night mode, and
  cancels an admin preview).
- **Hold 3 seconds, then let go**: restarts the board. Nothing happens until
  you let go, and letting go before 3 seconds is just a next-screen press.
- **Hold 10 seconds, then let go**: [Wi-Fi setup](firmware.md#wi-fi-setup).
- **While it's held** (from 0.4 s) the display counts down to the next stage and
  says what letting go will do. The board's own RGB light shows the same: blue =
  next screen, amber = let go to restart, purple = Wi-Fi setup. It uses
  GPIO 48 (`-DSTATUS_LED_PIN=48`); some boards need their "RGB" solder pads
  bridged before the light works at all.
- Held for over 30 seconds it's treated as stuck and ignored.

Keep the board's own **EN (reset)** and **BOOT** buttons reachable through
small pin-holes in the case: EN for a hard reset if the firmware ever hangs,
BOOT (held while pressing EN) for a USB re-flash if an update goes badly. The
admin's restart covers the rest remotely.