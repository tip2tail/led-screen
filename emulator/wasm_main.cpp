// wasm_main.cpp - WebAssembly entry point for the browser emulator.
// Compiles the same LedScreens code the ESP32 runs, drawing into a plain
// 256 x 64 RGB framebuffer that the web page reads and paints as LEDs.
#include <stddef.h>
#include <stdint.h>

#include "Renderer.h"
#include "ScreenData.h"

using namespace led;

extern "C" {
// No C library in a freestanding wasm build: provide what the compiler may call.
void* memset(void* d, int v, size_t n) {
  uint8_t* p = (uint8_t*)d;
  while (n--) *p++ = (uint8_t)v;
  return d;
}
void* memcpy(void* d, const void* s, size_t n) {
  uint8_t* p = (uint8_t*)d;
  const uint8_t* q = (const uint8_t*)s;
  while (n--) *p++ = *q++;
  return d;
}
void __cxa_pure_virtual() {}
// Globals with destructors register here; a web page never exits.
int __cxa_atexit(void (*)(void*), void*, void*) { return 0; }
void* __dso_handle = nullptr;
}
void operator delete(void*) noexcept {}
void operator delete(void*, size_t) noexcept {}

static uint8_t fb[kWidth * kHeight * 3];

class FramebufferCanvas : public Canvas {
 public:
  void setPixel(int16_t x, int16_t y, uint8_t r, uint8_t g, uint8_t b) override {
    if (x < 0 || x >= kWidth || y < 0 || y >= kHeight) return;
    uint8_t* p = fb + (y * kWidth + x) * 3;
    p[0] = r, p[1] = g, p[2] = b;
  }
  void clear() override { memset(fb, 0, sizeof fb); }
};

static FramebufferCanvas canvas;
static ScreenData screen;
static Renderer renderer;
static char keyBuf[64];
static char valBuf[512];

#define EXPORT(name) __attribute__((export_name(#name))) name

extern "C" {
uint8_t* EXPORT(emu_framebuffer)() { return fb; }
char* EXPORT(emu_key_buffer)() { return keyBuf; }
char* EXPORT(emu_value_buffer)() { return valBuf; }
int EXPORT(emu_key_capacity)() { return sizeof keyBuf; }
int EXPORT(emu_value_capacity)() { return sizeof valBuf; }

void EXPORT(emu_reset)() { resetScreen(screen); }
int EXPORT(emu_apply)() { return applyField(screen, keyBuf, valBuf) ? 1 : 0; }
// Sets the clock without restarting the scroll animation.
void EXPORT(emu_set_clock)() {
  uint32_t gen = screen.generation;
  applyField(screen, "clock", valBuf);
  screen.generation = gen;
}
void EXPORT(emu_set_scroll)(int speed, int holdMs) {
  renderer.scrollSpeed = (uint16_t)(speed > 0 ? speed : 1);
  renderer.scrollHoldMs = (uint16_t)holdMs;
}
void EXPORT(emu_render)(uint32_t nowMs) { renderer.render(canvas, screen, nowMs); }
// The case button's hold screen, heldMs into the hold.
void EXPORT(emu_render_hold)(uint32_t heldMs, int wifi) { renderer.renderHold(canvas, heldMs, wifi != 0); }
void EXPORT(emu_render_test)(uint32_t nowMs) { renderer.renderTest(canvas, nowMs); }
}
