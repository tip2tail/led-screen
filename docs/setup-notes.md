# Setup notes (Surface, Windows 11)

What's installed for this project, as checked on 20 December 2026.

| Tool | Version | Notes |
|---|---|---|
| VS Code | 1.150.0 | user install |
| PlatformIO IDE extension | 3.3.4 | core in `%USERPROFILE%\.platformio`; CLI is `%USERPROFILE%\.platformio\penv\Scripts\pio.exe` (not on PATH) |
| C/C++ extension | 1.35.6 | installed with PlatformIO |
| Python extension | 2026.14.0 | with Pylance and debugpy |
| Python | 3.11.9 | `python` / `py` |
| Git | 2.56.0 | |
| OpenSSH client | 9.5 | built into Windows; for the Pi |
| Raspberry Pi Imager | 2.1.0 | via `winget install RaspberryPiFoundation.RaspberryPiImager` |
| espressif32 platform, toolchains | whatever PlatformIO pulled on 20 December 2026 | downloaded on first project open |

Not installed: LLVM (only needed to rebuild the emulator: `winget install LLVM.LLVM`),
Node (only for `tools/preview.mjs`), Arduino IDE (not needed).

## Gotchas

- **USB driver**: none needed. The board's COM port is a WCH CH343 (VID 1A86,
  PID 55D3) and Windows' built-in USB serial driver handles it as COM3. If
  uploads ever get flaky, WCH's own CH343 driver is the fallback.
- **First PlatformIO open** takes several minutes while it downloads its core,
  the ESP32 platform and the toolchains. Until it's finished, the build button
  says `command 'platformio-ide.build' not found`.
- **COM3 busy / Access is denied**: only one program can hold the port. Close
  the serial monitor (or anything else) before uploading.
- **Firewall**: the ESP32 must reach the mock feed on the Surface. Windows
  Firewall already allows inbound Python 3.11 on Private networks, and the home
  LAN is Private. If the board logs `feed: HTTP -1` while the feed works
  locally, check this first.
- **Surface IPs**: LAN `192.168.1.118` (wired), Wi-Fi `192.168.1.209`. The
  board got `192.168.1.70`. These come from DHCP and may change.
- Develop on Windows, not WSL (USB passthrough to WSL is fiddly).
