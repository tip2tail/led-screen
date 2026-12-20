// Canvas.h - the only thing the drawing code needs from a display.
// The ESP32 firmware wraps the HUB75 DMA panel in this; the emulator wraps a
// plain RGB framebuffer. Keep this file free of Arduino / std headers so it
// compiles freestanding for WebAssembly.
#pragma once
#include <stdint.h>

namespace led {

constexpr int16_t kWidth = 256;  // two 128x64 panels chained
constexpr int16_t kHeight = 64;

struct Rgb {
  uint8_t r, g, b;
};

class Canvas {
 public:
  virtual ~Canvas() {}
  virtual void setPixel(int16_t x, int16_t y, uint8_t r, uint8_t g, uint8_t b) = 0;
  virtual void clear() = 0;
};

}  // namespace led
