# Set up the Pi's nightly backup to Google Drive, once. See docs/backup.md.
#   .\tools\setup-backup.ps1            key, Google sign-in, first backup
#   .\tools\setup-backup.ps1 -SignIn    sign in to Google again
# The key is shown in this window once: save it in Proton Pass. Google's sign-in page
# opens on this computer and answers the Pi through the ssh connection (port 53682).
[CmdletBinding()]  # so a mistyped or unknown switch is an error, not ignored
param([switch]$SignIn)
$ErrorActionPreference = 'Stop'
$cmd = if ($SignIn) { 'sign-in && sudo led-backup run' } else { 'setup' }
# make sure the Pi has this version of the tool
scp -q "$PSScriptRoot\..\pi\deploy\led-backup" pihole:led-backup.new
if ($LASTEXITCODE) { throw "Couldn't reach the Pi." }
ssh pihole 'sed -i "s/\r$//" led-backup.new && sudo install -m 755 led-backup.new /usr/local/bin/led-backup && rm led-backup.new'
if ($LASTEXITCODE) { throw "Couldn't update the backup tool on the Pi." }
ssh -t -o ExitOnForwardFailure=yes -L 127.0.0.1:53682:127.0.0.1:53682 pihole "sudo led-backup $cmd"
if ($LASTEXITCODE) { throw 'Not finished: see the message above. It is safe to run this again.' }
