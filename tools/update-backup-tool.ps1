# Give the Pi this copy's version of led-backup, so the scripts here and the tool there
# always match. Run by setup-backup, restore-pi and backup-status; no need to run it yourself.
[CmdletBinding()]
param()
scp -q "$PSScriptRoot\..\pi\deploy\led-backup" pihole:led-backup.new
if ($LASTEXITCODE) { throw "Couldn't reach the Pi." }
ssh pihole 'sed -i "s/\r$//" led-backup.new && { cmp -s led-backup.new /usr/local/bin/led-backup || sudo install -m 755 led-backup.new /usr/local/bin/led-backup; } && rm led-backup.new'
if ($LASTEXITCODE) { throw "Couldn't update the backup tool on the Pi." }
