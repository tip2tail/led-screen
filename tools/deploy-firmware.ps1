# Build the firmware and offer it to the board through the Pi (over-the-air).
# Bump FW_VERSION in platformio.ini first: the board updates when the Pi's
# version differs from its own.
#   .\tools\deploy-firmware.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$pio = "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe"
$m = Select-String "$root\platformio.ini" -Pattern 'FW_VERSION=\\"([^\\]+)\\"'
if (-not $m) { throw "FW_VERSION not found in platformio.ini" }
$version = $m.Matches[0].Groups[1].Value
Push-Location $root
try { & $pio run -e esp32s3; if ($LASTEXITCODE) { throw "build failed" } } finally { Pop-Location }
$bin = "$root\.pio\build\esp32s3\firmware.bin"
scp -q $bin pihole:/tmp/firmware.bin
ssh pihole "chmod 644 /tmp/firmware.bin && sudo led-display offer-firmware $version /tmp/firmware.bin; rm -f /tmp/firmware.bin"
