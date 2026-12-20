"""Command line for the LED display server.

  python -m ledserver serve [--host 0.0.0.0] [--port 8000] [--trust-proxy 127.0.0.1/32]
  python -m ledserver set-password        set the admin password (asks, never echoes)
  python -m ledserver device-token        print the token for include/secrets.h
  python -m ledserver new-device-token    replace it (then reflash the board)
  python -m ledserver offer-firmware VERSION FILE   offer a firmware.bin to the board (OTA)
  python -m ledserver set-access TEAM_DOMAIN AUD    use Cloudflare Access as the login through the tunnel
                                                  (set-access off off to turn it off)

The data directory is $LED_DATA_DIR, or ./data under pi/ when unset.
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

from .store import Store


def main() -> None:
    ap = argparse.ArgumentParser(prog="ledserver")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--trust-proxy", action="append", default=[],
                   help="address or network of a reverse proxy whose X-Forwarded-* headers to trust")
    sub.add_parser("set-password")
    sub.add_parser("device-token")
    sub.add_parser("new-device-token")
    o = sub.add_parser("offer-firmware")
    o.add_argument("version")
    o.add_argument("file")
    a = sub.add_parser("set-access")
    a.add_argument("team_domain", help="e.g. dry-lake-1290.cloudflareaccess.com")
    a.add_argument("aud", help="the Access application's AUD tag")
    args = ap.parse_args()

    data = os.environ.get("LED_DATA_DIR") or str(Path(__file__).resolve().parent.parent / "data")
    store = Store(data)

    if args.cmd == "set-password":
        pw = getpass.getpass("New admin password (12+ characters): ")
        if len(pw) < 12:
            sys.exit("Too short: use at least 12 characters.")
        if pw != getpass.getpass("Again: "):
            sys.exit("They didn't match.")
        store.set_password(pw)
        print("Password set.")
    elif args.cmd == "device-token":
        print(store.device_token())
    elif args.cmd == "new-device-token":
        print(store.new_device_token())
    elif args.cmd == "offer-firmware":
        data = Path(args.file).read_bytes()
        if len(data) < 1024 or data[0] != 0xE9:
            sys.exit("Not an ESP32 firmware image.")
        m = store.save_firmware(args.version, data)
        print(f"Offering firmware {m['version']} ({m['size']} bytes) to the board.")
    elif args.cmd == "set-access":
        if args.team_domain == "off":
            store.set_access("", "")
            print("Cloudflare Access login off: the password is used through the tunnel too.")
        else:
            store.set_access(args.team_domain, args.aud)
            print(f"Cloudflare Access login on for {args.team_domain}.")
    else:
        from . import __version__, eventlog, modules, scheduler, web
        eventlog.log = eventlog.EventLog(store.dir)
        eventlog.event("server", f"Server {__version__} started")
        registry = modules.start_all(store)
        sched = scheduler.Scheduler(store, registry)
        web.serve(web.App(store, sched, registry, args.trust_proxy), args.host, args.port)


if __name__ == "__main__":
    main()
