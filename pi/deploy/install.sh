#!/bin/sh
# Install or update the LED display server on the Pi. Safe to run again.
# Run from the unpacked bundle:  sudo sh deploy/install.sh
# (tools/deploy-pi.ps1 does the copying and runs this for you.)
set -eu
cd "$(dirname "$0")/.."

id leddisplay >/dev/null 2>&1 || useradd --system --home-dir /var/lib/led-display --shell /usr/sbin/nologin leddisplay
install -d -o leddisplay -g leddisplay -m 700 /var/lib/led-display
install -d -m 755 /opt/led-display
rm -rf /opt/led-display/ledserver
cp -r ledserver /opt/led-display/
find /opt/led-display -name __pycache__ -prune -exec rm -rf {} +
chown -R root:root /opt/led-display
chmod -R a+rX,go-w /opt/led-display

install -m 755 deploy/led-display /usr/local/bin/led-display
install -m 644 deploy/led-display.service /etc/systemd/system/led-display.service
systemctl daemon-reload
systemctl enable led-display >/dev/null 2>&1
systemctl restart led-display
sleep 2
systemctl is-active led-display
sh deploy/install-backup.sh
