// ScreenData.h - everything one screen needs, filled from the Pi's JSON feed.
//
// The feed is flattened into key/value string pairs ("headline",
// "lines.0", "grid.3.color", ...) and each pair goes through applyField().
// Both the ESP32 firmware and the emulator use this, so the JSON -> screen
// mapping lives in exactly one place.
#pragma once
#include <stdint.h>
#include "Canvas.h"

namespace led {

enum class Layout : uint8_t { Standard, Split, Grid, Bins, Train };
enum class Mode : uint8_t { Idle, F1, Plane, Train, Bin };

struct Half {  // one side of the split idle board
  char title[24];
  char big[16];      // drawn in the 14-dot font, ~10 chars fit in 128 dots
  char sub[2][24];   // 7-dot font, 21 chars fit
  Rgb titleColor, bigColor, subColor;
};

struct GridCell {  // one driver in the race running order
  char text[12];   // big font, e.g. "1 VER"
  char extra[12];  // small font, e.g. "+1.234"
  Rgb color;       // team colour
};

struct BinSlot {   // one wheelie bin on the bin day screen
  char name[16];   // small font under the bin, ~10 chars fit
  Rgb color;
};

struct ScreenData {
  Layout layout;
  Mode mode;
  char icon[8];     // status bar icon by name (beach, ship, city, home, snow, tent, plane...); empty = by mode
  char label[24];   // status bar label, e.g. "PLANE OVERHEAD"
  char clock[8];    // "18:42"; the host sets this every second
  Rgb accent;       // status bar colour
  int16_t heading;  // plane track in degrees, -1 = no arrow

  char headline[96];
  Rgb headlineColor;
  char lines[2][96];
  Rgb lineColor[2];

  Half left, right;
  GridCell grid[6];
  uint8_t gridCount;

  BinSlot bins[4];  // layout "bins": up to four bins side by side
  uint8_t binCount;

  uint32_t generation;  // bumped on every change so scrolling restarts
};

// Defaults for a fresh screen (call before applying a new feed).
void resetScreen(ScreenData& d);

// Apply one flattened JSON field. Unknown keys are ignored.
// Returns true if the key was recognised.
bool applyField(ScreenData& d, const char* key, const char* value);

// "#ff8800" / "ff8800" / "#f80" -> Rgb. Returns false if not a colour.
bool parseColor(const char* s, Rgb& out);

}  // namespace led
