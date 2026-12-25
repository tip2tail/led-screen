# Is the Pi's backup healthy? Google sign-in, last backup, next backup. Changes nothing.
#   .\tools\backup-status.ps1
# To also prove that your key opens a backup: .\tools\restore-pi.ps1 -Check
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
& "$PSScriptRoot\update-backup-tool.ps1"
ssh pihole 'sudo led-backup check'
if ($LASTEXITCODE) { Write-Host 'Needs attention: docs\backup.md says what to do.' -ForegroundColor Yellow; exit 1 }
