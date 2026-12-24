// Renderer.h - draws a ScreenData onto any Canvas.
//
// Layout on 256 x 64 (see the build plan):
//   rows  0-8   status bar: mode icon + label on the left, clock on the right
//   rows 12-40  headline in the 14-dot font (21 chars before it scrolls)
//   rows 46-63  two detail lines in the 7-dot font (42 chars each)
// plus a split idle board (F1 left, trains right) and a 2 x 3 race grid.
#pragma once
#include "Canvas.h"
#include "ScreenData.h"

namespace led {

class Renderer {
 public:
  // Draw one frame. nowMs is any free-running millisecond counter (millis()
  // on the ESP32, performance.now() in the emulator); it drives scrolling.
  void render(Canvas& c, const ScreenData& d, uint32_t nowMs);

  // The case button is being held: say what letting go now will do, and count
  // down to the next stage. wifi adds the 10 s Wi-Fi setup stage.
  void renderHold(Canvas& c, uint32_t heldMs, bool wifi);

  // Test pattern, per panel: a coloured border (left panel red, right green), eight
  // colour bars, a sweeping white line, and 1 or 2 dots top-left to tell them apart.
  void renderTest(Canvas& c, uint32_t nowMs);

  // Scroll speed in dots per second and the pause before scrolling starts.
  uint16_t scrollSpeed = 32;
  uint16_t scrollHoldMs = 2000;

 private:
  uint32_t lastGen_ = 0xFFFFFFFF;
  uint32_t startMs_ = 0;
};

// Lower-level helpers, public so custom screens can use them.
int16_t textWidth(const char* s, uint8_t scale);
void drawText(Canvas& c, int16_t x, int16_t y, const char* s, uint8_t scale, Rgb col,
              int16_t clipX0 = 0, int16_t clipX1 = kWidth - 1);
void fillRect(Canvas& c, int16_t x, int16_t y, int16_t w, int16_t h, Rgb col);

}  // namespace led
