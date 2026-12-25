# Copy the Pi server to the Pi and (re)install it as the led-display service.
# Needs the "pihole" entry in ~/.ssh/config (key login, passwordless sudo).
#   .\tools\deploy-pi.ps1
#   .\tools\deploy-pi.ps1 -WithMatter   also install or update Node and the Matter server
[CmdletBinding()]  # so a mistyped or unknown switch is an error, not ignored
param([switch]$WithMatter)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$stage = Join-Path $env:TEMP "led-display-deploy"
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $stage | Out-Null
Copy-Item "$root\pi\ledserver" "$stage\ledserver" -Recurse
Copy-Item "$root\pi\deploy" "$stage\deploy" -Recurse
Get-ChildItem $stage -Recurse -Directory -Filter __pycache__ | Remove-Item -Recurse -Force
$tar = Join-Path $env:TEMP "led-display-deploy.tgz"
tar -czf $tar -C $stage ledserver deploy
scp -q $tar pihole:/tmp/led-display-deploy.tgz
$matter = if ($WithMatter) { 'sudo sh /tmp/led-display-deploy/deploy/install-matter.sh; ' } else { '' }
ssh pihole ('set -e; rm -rf /tmp/led-display-deploy; mkdir /tmp/led-display-deploy; tar -xzf /tmp/led-display-deploy.tgz -C /tmp/led-display-deploy; sed -i "s/\r$//" /tmp/led-display-deploy/deploy/*; sudo sh /tmp/led-display-deploy/deploy/install.sh; ' + $matter + 'rm -rf /tmp/led-display-deploy /tmp/led-display-deploy.tgz')
$failed = $LASTEXITCODE
Remove-Item $stage, $tar -Recurse -Force
if ($failed) { throw 'The Pi reported a problem: see above.' }
