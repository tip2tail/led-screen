// Tests the case button's hold timing on a PC:
//   clang++ -std=c++17 -I lib/LedScreens/src tools/test_hold.cpp -o test_hold && ./test_hold
#include <stdio.h>

#include "HoldButton.h"

using led::HoldButton;
using Event = HoldButton::Event;
static int failures = 0;

static void check(bool ok, const char* what) {
  printf("%s  %s\n", ok ? "ok  " : "FAIL", what);
  if (!ok) failures++;
}

// Hold for ms, sampling every 10 ms. Nothing may fire before the release.
static Event hold(uint32_t ms, bool wifi, uint32_t start = 1000) {
  HoldButton b;
  b.wifiSetup = wifi;
  b.update(false, start - 100);
  for (uint32_t t = 0; t < ms; t += 10)
    if (b.update(true, start + t) != Event::None) check(false, "fired before release");
  Event e = b.update(false, start + ms);
  check(b.update(false, start + ms + 100) == Event::None, "fires only once");
  return e;
}

int main() {
  check(hold(100, false) == Event::Press, "0.1 s: next screen");
  check(hold(2990, false) == Event::Press, "2.99 s: next screen");
  check(hold(3000, false) == Event::Restart, "3 s: restart");
  check(hold(12000, false) == Event::Restart, "12 s without Wi-Fi setup: restart");
  check(hold(9990, true) == Event::Restart, "9.99 s with Wi-Fi setup: restart");
  check(hold(10000, true) == Event::WifiSetup, "10 s with Wi-Fi setup: Wi-Fi setup");
  check(hold(30000, true) == Event::None, "30 s: treated as stuck, ignored");
  check(hold(3000, false, 0xFFFFFC00u) == Event::Restart, "3 s across the millis() rollover");

  HoldButton b;
  b.update(true, 1000);
  check(b.update(false, 1010) == Event::None && b.heldMs(1500) == 500, "10 ms contact bounce ignored");
  check(b.heldMs(1000 + led::kHoldStuckMs) == 0, "stuck button stops showing");
  b.update(false, 1600);
  check(b.heldMs(1700) == 0, "nothing shown once released");
  printf(failures ? "%d FAILED\n" : "all passed\n", failures);
  return failures != 0;
}
