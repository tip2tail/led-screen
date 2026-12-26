# Charging away: the Omoda E5

Shows a CHARGING AWAY screen when the car says it's charging and the home
charger is idle. It covers any charging network, because it asks the car and
not the charge point. Code: `pi/ledserver/omoda.py`, off by default.

**Not yet tried with a real account or car.** Tested against a pretend service only.

## Unofficial, and read-only

Omoda has no public API. This talks to the private cloud service behind the
European OMODA JAECOO app, following two open-source projects:
[raldred/ha-omoda-jaecoo](https://github.com/raldred/ha-omoda-jaecoo) (tested on a
UK E5) and [chery-connect-ha/omoda9-ha](https://github.com/chery-connect-ha/omoda9-ha).
It can change or stop without notice, and Omoda's terms haven't been checked.

- It can call four addresses (`ROUTES`): sign in, list the account's cars, sign in
  to the car service, and read the last snapshot. Nothing wakes, locates or controls the car.
- **Never add the car PIN.** It's only needed for commands, and wrong tries can lock the account.
- The password is used once and not saved. The session tokens are in `omoda.json`
  (mode 600) with the car's VIN, so they're also in the encrypted nightly backup.
  They're never logged or sent to the browser.
- One session per account, as far as those projects can tell: using the same account
  in the phone app signs the display out, and the other way round. Use a second app
  account with the car shared to it. Whether the UK app offers sharing is unconfirmed.
- Only email and password sign-in is supported, not phone numbers or emailed codes.

## Home or away

The Pi asks every 5 minutes. The car counts as charging when a cable is connected
(`chargeGunState` or `fastChargingGunStatus` is 1) and `chargeState` is 1. Then, once per charge:

- **Home** if the charger picked in the EV charging card has drawn 500 W or more during
  the charge, or in the 10 minutes before it.
- **Away** if that charger is idle in a reading taken at least 2 minutes after the car
  was first seen charging.
- **Not known** (nothing shows) if the home charger has no recent reading, for example because its plug is offline.

So the screen can take 5 to 10 minutes to appear. The car only sends snapshots when it
chooses to: after 15 minutes' silence the screen says how old the report is, and after
an hour it goes. A finished charge shows for an hour. Times are from when the Pi first noticed.

## Licence notice

The protocol details come from the projects above, both under this licence:

    MIT License

    Copyright (c) 2026 raldred
    Copyright (c) 2026 Caslinovich

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
