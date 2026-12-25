# Day-to-day workflow

All commands from `C:\Repos\led-display` in PowerShell. In VS Code the same
actions are on the blue PlatformIO status bar: ✓ build, → upload, 🔌 serial monitor.

## Firmware

```powershell
$pio = "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe"
& $pio run                          # build
& $pio run -t upload                # build and flash (auto-detects COM3)
& $pio device monitor               # serial monitor, 115200; Ctrl+C to quit
& $pio run -t upload -t monitor     # flash then watch
```

Close the monitor before uploading, or the upload can't open COM3.

## Pi server

```powershell
.\tools\deploy-pi.ps1                  # copy pi/ledserver to the Pi, install, restart
.\tools\deploy-pi.ps1 -WithMatter       # the same, and install or update the Matter server
.\tools\backup-status.ps1              # is the backup healthy?
.\tools\restore-pi.ps1                 # restore a backup (docs/backup.md)
.\tools\deploy-firmware.ps1            # build the firmware and offer it to the board over the air
ssh pihole 'journalctl -u led-display -n 50'
ssh pihole 'sudo systemctl restart led-display'
start http://192.168.1.3:8000/         # admin page and live viewer
```

Bump `FW_VERSION` in `platformio.ini` before `deploy-firmware.ps1`, or the board won't update.

## Mock feed and emulator

```powershell
python pi\mock_feed.py                 # http://<this PC>:8000/screen, new sample every 15 s
python pi\mock_feed.py --every 5       # faster rotation
start emulator\dist\index.html         # open the emulator, then press Start polling
```

To point the board at the mock: `FEED_URL` in `include\secrets.h` =
`http://<Surface LAN IP>:8000/screen`, then reflash.

## After changing the drawing code

```powershell
python emulator\build.py               # needs LLVM (winget install LLVM.LLVM)
& $pio run -t upload
```

Check it in the emulator first; it runs the same code.

## Typical loop for a new screen

1. Write a sample in `samples/`, or edit JSON live in the emulator.
2. If it needs a new field: `lib/LedScreens` + [feed-format.md](feed-format.md), rebuild the emulator.
3. When it looks right, flash the board.
