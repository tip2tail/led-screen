// HoldButton.h - what the case button means, from how long it's held.
// Everything happens when the button is let go, so the display can say what
// letting go will do (Renderer::renderHold draws that). Pure logic with no
// Arduino calls: tools/test_hold.cpp tests it on a PC.
#pragma once
#include <stdint.h>

namespace led {

constexpr uint32_t kHoldShowMs = 400;      // shorter than this is just a press: don't flash the hold screen
constexpr uint32_t kHoldRestartMs = 3000;
constexpr uint32_t kHoldWifiMs = 10000;
constexpr uint32_t kHoldStuckMs = 30000;   // jammed or shorted: ignore it and carry on as normal

class HoldButton {
 public:
  enum class Event : uint8_t { None, Press, Restart, WifiSetup };

  // Turn on once the firmware has a Wi-Fi setup hotspot. Until then a hold of
  // any length from 3 s restarts, and the display doesn't mention Wi-Fi.
  bool wifiSetup = false;

  // Call often with the raw pin state. Returns an event once, on release.
  Event update(bool pressed, uint32_t now) {
    if (pressed == down_ || now - lastChange_ <= 30) return Event::None;  // 30 ms debounce
    lastChange_ = now;
    down_ = pressed;
    if (down_) {
      downAt_ = now;
      return Event::None;
    }
    uint32_t held = now - downAt_;
    if (held >= kHoldStuckMs) return Event::None;
    if (wifiSetup && held >= kHoldWifiMs) return Event::WifiSetup;
    if (held >= kHoldRestartMs) return Event::Restart;
    return Event::Press;
  }

  // How long it has been held (at least 1), or 0 if it's up or stuck.
  uint32_t heldMs(uint32_t now) const {
    if (!down_ || now - downAt_ >= kHoldStuckMs) return 0;
    return now == downAt_ ? 1 : now - downAt_;
  }

 private:
  bool down_ = false;
  uint32_t downAt_ = 0, lastChange_ = 0;
};

}  // namespace led
