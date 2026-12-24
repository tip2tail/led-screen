# The Matter server

The display controls and reads Matter devices through a separate program on the Pi,
the [matter.js server](https://github.com/matter-js/matterjs-server) (`matter-server`
on npm). Using it, from pairing to rooms, is in
[admin.md](admin.md#smart-home-matter). Smart Life isn't separate software: it's
`pi/ledserver/tuya.py` inside the display server, using
[Tuya's cloud API](https://developer.tuya.com/en/docs/cloud).

| | |
|---|---|
| Versions | matter-server 1.6.2, Node.js 24.24.0 (set in `pi/deploy/install-matter.sh`) |
| Program | `/opt/matter-server` (npm), Node in `/opt/node` |
| Data | `/var/lib/matter-server/data`: certificates and pairings, [backed up nightly](backup.md) |
| Runs as | user `matter`, systemd unit `matter-server` (source: `pi/deploy/matter-server.service`) |
| Listens on | `127.0.0.1:5580` only, because it has no login. Its own dashboard and device updates are off |
| Memory | about 210 MB; its heap is capped at 256 MB |

```
systemctl status matter-server
sudo systemctl restart matter-server     # devices reconnect by themselves
sudo journalctl -u matter-server -f
```

## Install or update

From the Surface: `.\tools\deploy-pi.ps1 -WithMatter`. It installs Node from
nodejs.org (checksum checked), the server from npm, and the systemd unit, and changes
only what isn't already at the versions in `install-matter.sh`. It needs 64-bit
Raspberry Pi OS.

To move to a newer version:

1. Read the [release notes](https://github.com/matter-js/matterjs-server/releases) and
   stay on a Node version it supports.
2. Back up: `ssh pihole sudo led-backup run`.
3. Change `MATTER` or `NODE` in `pi/deploy/install-matter.sh`, commit, and run
   `.\tools\deploy-pi.ps1 -WithMatter`.
4. Check that the Devices tab lists everything. If not, put the old number back, deploy
   again, and [restore](backup.md#restore) that backup, since a newer version may have
   changed the data.

Nothing updates it automatically. The previous Node is left in `/opt/node.old`.

## Thread devices

Sensors such as IKEA's TIMMERFLOTTE are reached through Google's Thread border router.
The Pi needs no special network settings: it accepts the route the Google hub
advertises (see it with `ip -6 route | grep "proto ra"`).
