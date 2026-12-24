#!/bin/sh
# Install or update Node.js and the matter.js server on a 64-bit Pi. Safe to run again:
# it only changes what isn't already at the versions below. To update, change a
# version here, run  sudo led-backup run  first, then this. See docs/matter.md.
#   sudo sh deploy/install-matter.sh
set -eu
NODE=24.24.0
MATTER=1.6.2
cd "$(dirname "$0")/.."
here=$(pwd)
[ "$(uname -m)" = aarch64 ] || { echo "needs a 64-bit Raspberry Pi OS"; exit 1; }

id matter >/dev/null 2>&1 || useradd --system --user-group --home-dir /var/lib/matter-server --shell /usr/sbin/nologin matter
install -d -o matter -g matter -m 700 /var/lib/matter-server
install -d -o matter -g matter -m 755 /opt/matter-server

restart=
if [ "$(/opt/node/bin/node --version 2>/dev/null || true)" != "v$NODE" ]; then
  t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
  f=node-v$NODE-linux-arm64.tar.xz
  curl -fsSL -o "$t/$f" "https://nodejs.org/dist/v$NODE/$f"
  curl -fsSL -o "$t/sums" "https://nodejs.org/dist/v$NODE/SHASUMS256.txt"
  (cd "$t" && grep " $f\$" sums | sha256sum -c -)
  rm -rf /opt/node.new; mkdir /opt/node.new
  tar -xJf "$t/$f" -C /opt/node.new --strip-components=1 --no-same-owner
  rm -rf /opt/node.old; [ ! -d /opt/node ] || mv /opt/node /opt/node.old
  mv /opt/node.new /opt/node
  restart=1
fi
have=$(/opt/node/bin/node -p 'require("/opt/matter-server/node_modules/matter-server/package.json").version' 2>/dev/null || true)
if [ "$have" != "$MATTER" ]; then
  cd /opt/matter-server
  sudo -u matter env HOME=/var/lib/matter-server PATH=/opt/node/bin:/usr/bin:/bin \
    npm install --no-fund --no-audit --save-exact "matter-server@$MATTER"
  cd "$here"
  restart=1
fi
if ! cmp -s deploy/matter-server.service /etc/systemd/system/matter-server.service; then
  install -m 644 deploy/matter-server.service /etc/systemd/system/matter-server.service
  systemctl daemon-reload
  restart=1
fi
systemctl enable matter-server >/dev/null 2>&1
[ -z "$restart" ] || systemctl restart matter-server
sleep 5
systemctl is-active matter-server
