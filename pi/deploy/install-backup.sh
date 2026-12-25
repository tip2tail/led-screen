#!/bin/sh
# Install or update the backup tool on the Pi. Safe to run again.
# Uploads nothing until it's set up: run tools/setup-backup.ps1 on the Surface.
set -eu
cd "$(dirname "$0")/.."

if ! command -v age >/dev/null || ! command -v rclone >/dev/null; then
  apt-get update -q
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends age rclone
fi
install -d -m 700 /etc/led-backup
install -d -m 755 /var/lib/led-backup
install -m 755 deploy/led-backup /usr/local/bin/led-backup
install -m 644 deploy/led-backup.service deploy/led-backup.timer \
  deploy/led-backup-check.service deploy/led-backup-check.timer deploy/led-backup-check.path \
  deploy/led-backup-now.service deploy/led-backup-now.path /etc/systemd/system/
systemctl daemon-reload
if [ -s /etc/led-backup/recipient.txt ] && grep -q '^token = ' /etc/led-backup/rclone.conf 2>/dev/null; then
  systemctl enable --now led-backup.timer led-backup-check.timer led-backup-check.path led-backup-now.path >/dev/null 2>&1
fi
echo "led-backup installed"
