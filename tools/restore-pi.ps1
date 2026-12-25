# Put the display's settings and keys and the Matter pairings back on the Pi. See docs/backup.md.
#   .\tools\restore-pi.ps1              pick a backup from Google Drive
#   .\tools\restore-pi.ps1 -Check       only check that your key opens a backup; changes nothing
#   .\tools\restore-pi.ps1 -Fresh       after a new SD card: installs everything first, then
#                                       restores the newest backup in your Downloads folder
#   .\tools\restore-pi.ps1 -Fresh -File C:\path\led-pi-....tar.gz.age
# It asks for the backup key (in Proton Pass).
[CmdletBinding()]  # so a mistyped or unknown switch is an error, not ignored
param([switch]$Fresh, [switch]$Check, [string]$File)
$ErrorActionPreference = 'Stop'
if (-not $Fresh) { & "$PSScriptRoot\update-backup-tool.ps1" }
if ($Check) {
    ssh -t pihole 'sudo led-backup restore --check'
    if ($LASTEXITCODE) { throw 'Not checked: see the message above.' }
    return
}
if (-not $Fresh -and -not $File) {
    ssh -t pihole 'sudo led-backup restore'
    if ($LASTEXITCODE) { throw 'Not restored: see the message above.' }
    return
}
if (-not $File) {
    $newest = Get-ChildItem "$env:USERPROFILE\Downloads\led-pi-*.age" -ErrorAction SilentlyContinue | Sort-Object Name | Select-Object -Last 1
    if (-not $newest) { throw 'No led-pi-....age file in Downloads: download the newest one from the "LED Display Pi backups" folder in Google Drive.' }
    $File = $newest.FullName
}
if (-not (Test-Path -LiteralPath $File)) { throw "There's no file $File" }
Write-Host "Restoring from $File"
if ($Fresh) {
    & "$PSScriptRoot\deploy-pi.ps1" -WithMatter
}
scp -q -- "$File" pihole:led-restore.age
if ($LASTEXITCODE) { throw "Couldn't copy the backup to the Pi." }
ssh -t pihole 'sudo led-backup restore --file led-restore.age; r=$?; rm -f led-restore.age; exit $r'
if ($LASTEXITCODE) { throw 'Not restored: see the message above.' }
