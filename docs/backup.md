# Backup and restore

Every night at 02:30 the Pi packs up what can't be downloaded again, encrypts it,
and puts it in Google Drive in the folder **LED Display Pi backups**. One a day
is kept for the last 30 days (all of them for the newest day); older ones go to Drive's bin.

| In the backup | From | Why |
|---|---|---|
| Display settings, API keys, admin password hash, device token, device names, rooms, EV totals, firmware | `/var/lib/led-display` (not `logs/`) | otherwise typed in again, and the board reflashed |
| Matter certificates and pairings | `/var/lib/matter-server/data` | otherwise every device is paired again |
| The backup's own settings and Google sign-in | `/etc/led-backup` | so a rebuilt Pi carries on backing up |

**Not in the backup:** Pi-hole's settings (use its Teleporter export, Settings >
Teleporter), and the Cloudflare tunnel's token (get it again from Cloudflare, see
[cloudflare-tunnel.md](cloudflare-tunnel.md)). The code is on GitHub.

## The key

The backup is locked with [age](https://age-encryption.org). The key that opens it
starts `AGE-SECRET-KEY-1` and lives in **Mark's Proton Pass, nowhere else**. The Pi
has only the public half, which can lock a backup but not open one. **Without the
key a backup can't be opened by anyone.** The Google sign-in can only see files the
backup made, not the rest of the Drive.

## Restore

**The Pi is working, but something was lost or broken.** On the Surface, in
`C:\Repos\led-display`:

```powershell
.\tools\restore-pi.ps1
```

It lists the backups, asks which one (Enter for the newest), asks for the key, checks
every file, and puts everything back. On the Pi itself: `sudo led-backup restore`.

To check now and then that the key in Proton Pass opens a backup, without changing
anything: `.\tools\restore-pi.ps1 -Check`.

**The SD card died.**

1. With Raspberry Pi Imager, write **Raspberry Pi OS Lite (64-bit)** to a new card.
   In its settings: user name `pihole`, SSH on with the Surface's public key
   (`~\.ssh\pihole.pub`), hostname `pihole`. Give it the old address,
   `192.168.1.3`, because the board looks for the Pi there.
2. On the Surface, forget the old card's identity: `ssh-keygen -R 192.168.1.3`, then
   check that `ssh pihole` works.
3. In a browser, open Google Drive, folder **LED Display Pi backups**, and download
   the newest file. No sign-in is needed on the Pi.
4. In `C:\Repos\led-display`:
   ```powershell
   .\tools\restore-pi.ps1 -Fresh
   ```
   It installs the display server, Node, the Matter server and the backup, then
   restores the newest backup in Downloads. It asks for the key.
5. Install Pi-hole and cloudflared again; they aren't part of this.

What was there before a restore is renamed, not deleted:
`/var/lib/led-display.before-restore-<time>` and
`/var/lib/matter-server/data.before-restore-<time>`. To undo a restore, stop both
services, swap the names back, and start them. Delete the old copies once happy.
A device paired after the backup was made has to be paired again.

**Tested** (25 December 2026) on the live Pi, from a backup kept on the Pi: everything
came back, including the one paired Matter device, without pairing it again. The admin
was away for about 4 seconds and Matter for about a minute. Not tested yet: a restore
from Google Drive, and `-Fresh` on a new SD card. A restore may leave folder permissions
slightly tighter than before, which does no harm.

## When it goes wrong

**Is it healthy?** Look at the Backup card on the admin's **Health** tab, or run
`.\tools\backup-status.ps1` on the Surface. Both say whether the Google sign-in still
works, when the last good backup was and when the next is due. The Pi looks in Google
Drive after each backup and at 08:10, 14:10 and 20:10; **Check now** on the card looks
straight away, and **Back up now** makes an extra backup, for example before a big change.

If something is wrong, a red "Backup failed", "Backup late" or "Backup problem" chip
shows at the top of every tab. Late means nothing for 36 hours. The Logs
tab records when it starts failing and when it recovers. A failed night is tried again
three times, half an hour apart.

| Message | Do |
|---|---|
| the Google sign-in has expired | `.\tools\setup-backup.ps1 -SignIn`. If it happens every week, the app is still in "Testing": press Publish app (below) |
| the Google Drive API is switched off | switch it on ([step 2](#first-time-setup)), then run `.\tools\setup-backup.ps1` again: it keeps your key and sign-in |
| couldn't reach Google Drive | usually passes by itself |
| Google Drive is full | free some space |

```
sudo led-backup check       # Google sign-in, last backup, next one
sudo led-backup run         # back up now
sudo led-backup list        # what's in Google Drive
sudo led-backup test        # full round trip on the real data with a throwaway key; uploads nothing
sudo led-backup new-key     # new key (older backups still need the old one)
journalctl -u led-backup    # the timer's runs
```

## First-time setup

Google needs an app of your own to sign in with: rclone's shared one
[is being retired](https://rclone.org/drive/#making-your-own-client-id). It's free
and needs no card. Google moves these menus about; checked December 2026.

1. [console.cloud.google.com](https://console.cloud.google.com/projectcreate): create a
   project called `led-display-backup`.
2. [Google Drive API](https://console.cloud.google.com/apis/library/drive.googleapis.com):
   check that project is selected at the top, press **Enable**.
3. [Google Auth Platform](https://console.cloud.google.com/auth/overview): **Get started**.
   App name `LED display backup`, your email, audience **External**, your email again,
   agree, **Create**.
4. Google won't publish an app without a home page and a privacy policy. Ours are in
   `tools/google-pages`, on Cloudflare Pages (project `led-backup`) at
   https://led-backup.markyoung.my. They must be public, so no Cloudflare Access on
   that name. Then [Branding](https://console.cloud.google.com/auth/branding): home page
   `https://led-backup.markyoung.my/`, privacy policy
   `https://led-backup.markyoung.my/privacy`, authorised domain `markyoung.my`,
   **Save**. Leave the logo empty, because a logo starts a review.
5. [Audience](https://console.cloud.google.com/auth/audience): **Publish app**, confirm.
   In "Testing", Google ends the sign-in after 7 days.
6. [Clients](https://console.cloud.google.com/auth/clients): **Create client**, type
   **Desktop app**, **Create**. Keep the window open: the secret is shown once.
7. On the Surface, in `C:\Repos\led-display`: `.\tools\setup-backup.ps1`. It shows the
   key to save in Proton Pass (copy it by selecting it and right-clicking), asks for the
   client ID and secret, gives one link to open in the browser for Google's sign-in, and
   makes the first backup. It's safe to run again: a key that was pasted back is kept.
8. `.\tools\restore-pi.ps1 -Check` proves the saved key opens what's in Google Drive.

No Google verification is needed: the only permission asked for is `drive.file`
(files this app made).

## How it works

- `pi/deploy/led-backup`: one Python file, standard library only, using Debian's `age`
  and `rclone`. Installed by `install-backup.sh`, which `deploy-pi.ps1` runs.
- `led-backup.timer` runs `led-backup.service` as root, locked down so it can write only
  to its own folders. Unlocked copies exist only in `/run` (memory) for a few seconds.
- The services aren't stopped for a backup: a folder that changed while it was being
  copied is copied again.
- A restore checks every file against the checksums in the backup before touching
  anything.
- The result goes to `/var/lib/led-backup/status.json`, which the display server reads
  (`pi/ledserver/backup.py`). The server never sees the key or the Google sign-in.
- **Check now** and **Back up now** have the server touch `backup-check.request` or
  `backup-now.request` in `/var/lib/led-display`; `led-backup-check.path` and
  `led-backup-now.path` see that and run the same fixed job as root.
- To use somewhere other than Google Drive, add an rclone remote to
  `/etc/led-backup/rclone.conf` and put `{"destination": "remote:folder", "keep": 30}`
  in `/etc/led-backup/config.json`.
