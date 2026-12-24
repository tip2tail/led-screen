# Backlog

Queued by Mark on 20 December 2026, to do after the health visibility work.

1. **See what the board is served**: a Health view of the exact JSON the Pi
   sent the board on its last poll (and the request headers it sent).
2. **Liveness history**: keep the board's polls, Wi-Fi signal, and INA226
   voltage/current over time and draw graphs (hours to days), plus a missed-poll
   timeline.
3. **Reset**: buttons to restart the board (via the feed, like the test pattern)
   and the Pi server; maybe restart the Pi.
4. **Wi-Fi setup without a rebuild**: if the board can't join Wi-Fi, it starts
   its own access point with a captive web page to choose the network and enter
   the password, saved in flash (NVS). Then `secrets.h` only holds defaults.

Also open:
- Case button hold 10 s: start the Wi-Fi setup hotspot (with the access-point item above). The hold screen and timing are ready: handle `Event::WifiSetup` in `src/main.cpp` and set `button.wifiSetup = true`.
- More optional keys where they'd add something real (each module stays free by default): Met Office DataHub for weather, OpenF1 sponsor access for live timing, a plane-route source for planes overhead (adsbdb is free and could do routes now).
- Trains module (needs a Realtime Trains API token).
- Plane route lookup (where a plane overhead is flying from and to).
- Test on the real panels, the LD2410C serial link and the INA226 when they arrive.
- Not planned (Mark, 20 Dec 2026): a light sensor (night mode is schedule-based) and an RTL-SDR plane receiver (planes come from adsb.fi; Mark uses Flightradar24).