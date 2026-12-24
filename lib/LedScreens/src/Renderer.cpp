#include "Renderer.h"
#include "Font5x7.h"
#include "HoldButton.h"
#include "Text.h"

namespace led {

// ---------------------------------------------------------------- primitives

void fillRect(Canvas& c, int16_t x, int16_t y, int16_t w, int16_t h, Rgb col) {
  for (int16_t j = y; j < y + h; j++)
    for (int16_t i = x; i < x + w; i++)
      if (i >= 0 && i < kWidth && j >= 0 && j < kHeight) c.setPixel(i, j, col.r, col.g, col.b);
}

int16_t textWidth(const char* s, uint8_t scale) {
  int n = txt::len(s);
  return n ? int16_t(n * 6 * scale - scale) : 0;
}

void drawText(Canvas& c, int16_t x, int16_t y, const char* s, uint8_t scale, Rgb col,
              int16_t clipX0, int16_t clipX1) {
  if (!s) return;
  for (; *s; s++, x += 6 * scale) {
    if (x > clipX1) break;
    if (x + 5 * scale < clipX0) continue;
    unsigned char ch = (unsigned char)*s;
    if (ch < 0x20 || ch > 0x7E) ch = '?';
    const uint8_t* g = kFont5x7[ch - 0x20];
    for (int16_t cx = 0; cx < 5; cx++) {
      uint8_t bits = g[cx];
      for (int16_t cy = 0; cy < 8; cy++) {
        if (!(bits & (1 << cy))) continue;
        for (int16_t sy = 0; sy < scale; sy++)
          for (int16_t sx = 0; sx < scale; sx++) {
            int16_t px = x + cx * scale + sx, py = y + cy * scale + sy;
            if (px >= clipX0 && px <= clipX1 && px >= 0 && px < kWidth && py >= 0 && py < kHeight)
              c.setPixel(px, py, col.r, col.g, col.b);
          }
      }
    }
  }
}

// 7x7 icons, '#' = lit.
static const char* const kIconPlane[7] = {"...#...", "...##..", "#..###.", "#######",
                                          "#..###.", "...##..", "...#..."};
static const char* const kIconTrain[7] = {".#####.", "#.#.#.#", "#######", "#######",
                                          "#.###.#", ".#####.", "#.....#"};
static const char* const kIconFlag[7] = {"#.#.#.#", "##.#.#.", "#.#.#.#", "##.#.#.",
                                         "#......", "#......", "#......"};
static const char* const kIconClock[7] = {"..###..", ".#.#.#.", "#..#..#", "#..##.#",
                                          "#.....#", ".#...#.", "..###.."};
static const char* const kIconBin[7] = {"..###..", "#######", ".......", ".#####.",
                                        ".#.#.#.", ".#####.", ".#...#."};
static const char* const kIconBeach[7] = {"..###..", ".#####.", "#..#..#", "...#...",
                                          "...#...", "...#...", "#######"};  // parasol on sand
static const char* const kIconShip[7] = {"...#...", "...##..", "...#...", ".#####.",
                                         "#######", ".#####.", "#.#.#.#"};   // ship on waves
static const char* const kIconCity[7] = {"....#..", ".#..#..", ".#.###.", "##.###.",
                                         "##.####", "#######", "#######"};   // skyline
static const char* const kIconHome[7] = {"...#...", "..###..", ".#####.", "#######",
                                         ".##.##.", ".##.##.", ".#####."};   // house
static const char* const kIconSnow[7] = {"...#...", "#.#.#.#", ".#####.", "###.###",
                                         ".#####.", "#.#.#.#", "...#..."};   // snowflake
static const char* const kIconTent[7] = {"...#...", "..#.#..", "..#.#..", ".#.#.#.",
                                         ".#.#.#.", "#..#..#", "#######"};   // tent
static const char* const kIconBr[7] = {"..#....", "#######", "..#.#..", "...#...",
                                       "..#.#..", "#######", "....#.."};  // double arrow
// The BR double arrow, 34 x 21, traced from the real logo; drawn white on BR red in the "train" layout
static const char* const kBrLogo[21] = {
    "........########..................",
    "..........#######.................",
    "............########..............",
    "...............#######............",
    ".................#######..........",
    "##################################",
    "##################################",
    "##################################",
    ".................#######..........",
    "................######............",
    "..............######..............",
    "............######................",
    "..........#######.................",
    "##################################",
    "##################################",
    "##################################",
    "..........#######.................",
    "............#######...............",
    "..............########............",
    ".................#######..........",
    "..................########........"};
struct NamedIcon { const char* name; const char* const* rows; };
// Wheelie bin, front view, 12 x 14 dots; drawn at double size on bin day.
static const char* const kWheelieBin[14] = {
    "..########..", "############", "............", ".##########.", ".##.####.##.",
    ".##.####.##.", ".##.####.##.", ".##.####.##.", "..#.####.#..", "..########..",
    "..########..", "..########..", ".##......##.", ".##......##."};
static const char* const kArrowN[7] = {"...#...", "..###..", ".#.#.#.", "#..#..#",
                                       "...#...", "...#...", "...#..."};
static const char* const kArrowNE[7] = {"..#####", ".....##", "....#.#", "...#..#",
                                        "..#....", ".#.....", "#......"};

// rot = number of quarter turns clockwise
static void drawIcon(Canvas& c, int16_t x, int16_t y, const char* const* rows, Rgb col, int rot = 0) {
  for (int16_t r = 0; r < 7; r++)
    for (int16_t q = 0; q < 7; q++) {
      if (rows[r][q] != '#') continue;
      int16_t px = q, py = r;
      for (int i = 0; i < rot; i++) {
        int16_t t = px;
        px = 6 - py;
        py = t;
      }
      c.setPixel(x + px, y + py, col.r, col.g, col.b);
    }
}

static void drawBitmap(Canvas& c, int16_t x, int16_t y, const char* const* rows, int16_t h, Rgb col,
                       uint8_t scale) {
  for (int16_t r = 0; r < h; r++)
    for (int16_t q = 0; rows[r][q]; q++)
      if (rows[r][q] == '#')
        for (int16_t sy = 0; sy < scale; sy++)
          for (int16_t sx = 0; sx < scale; sx++) {
            int16_t px = x + q * scale + sx, py = y + r * scale + sy;
            if (px >= 0 && px < kWidth && py >= 0 && py < kHeight) c.setPixel(px, py, col.r, col.g, col.b);
          }
}

static void drawHeadingArrow(Canvas& c, int16_t x, int16_t y, int16_t deg, Rgb col) {
  int sector = ((deg % 360 + 360 + 22) % 360) / 45;  // 0 = N, 1 = NE, ...
  drawIcon(c, x, y, (sector & 1) ? kArrowNE : kArrowN, col, sector / 2);
}

// Draws text that holds still if it fits between x0 and x1, otherwise
// pauses, then scrolls left as a seamless loop.
static void drawScrolling(Canvas& c, int16_t x0, int16_t x1, int16_t y, const char* s, uint8_t scale,
                          Rgb col, uint32_t t, uint16_t speed, uint16_t holdMs) {
  int16_t w = textWidth(s, scale);
  if (w <= x1 - x0 + 1) {
    drawText(c, x0, y, s, scale, col, x0, x1);
    return;
  }
  int32_t gap = 24 * scale;
  int32_t loop = w + gap;
  uint32_t scrollMs = uint32_t(loop) * 1000u / speed;
  uint32_t phase = t % (holdMs + scrollMs);
  int32_t off = phase < holdMs ? 0 : int32_t((phase - holdMs) * speed / 1000u);
  drawText(c, int16_t(x0 - off), y, s, scale, col, x0, x1);
  drawText(c, int16_t(x0 - off + loop), y, s, scale, col, x0, x1);
}

// ---------------------------------------------------------------- screens

static const Rgb kWhite = {255, 255, 255};
static const Rgb kDivider = {35, 35, 35};

static const char* const* iconByName(const char* n) {
  static const NamedIcon icons[] = {
      {"beach", kIconBeach}, {"ship", kIconShip}, {"city", kIconCity}, {"home", kIconHome},
      {"snow", kIconSnow},   {"tent", kIconTent}, {"plane", kIconPlane}, {"train", kIconTrain},
      {"flag", kIconFlag},   {"clock", kIconClock}, {"bin", kIconBin},  {"br", kIconBr}};
  for (const auto& i : icons)
    if (txt::eq(n, i.name)) return i.rows;
  return nullptr;
}

static void drawStatusBar(Canvas& c, const ScreenData& d) {
  fillRect(c, 0, 0, kWidth, 9, d.accent);
  int16_t x = 2;
  const char* const* icon = nullptr;
  switch (d.mode) {
    case Mode::F1: icon = kIconFlag; break;
    case Mode::Plane: icon = kIconPlane; break;
    case Mode::Train: icon = kIconTrain; break;
    case Mode::Idle: icon = kIconClock; break;
    case Mode::Bin: icon = kIconBin; break;
  }
  if (d.icon[0]) {
    const char* const* named = iconByName(d.icon);
    if (named) icon = named;
  }
  if (icon) {
    // the BR double arrow always sits on its own red square, whatever the bar colour
    if (icon == kIconBr) fillRect(c, x - 1, 0, 9, 9, Rgb{200, 16, 46});
    drawIcon(c, x, 1, icon, kWhite);
    x += 10;
  }
  int16_t clockW = textWidth(d.clock, 1);
  int16_t clockX = kWidth - 2 - clockW;
  drawText(c, x, 1, d.label, 1, kWhite, 0, clockX - 4);
  x += textWidth(d.label, 1) + 5;
  if (d.heading >= 0 && x + 7 < clockX - 4) drawHeadingArrow(c, x, 1, d.heading, kWhite);
  drawText(c, clockX, 1, d.clock, 1, kWhite);
}

void Renderer::render(Canvas& c, const ScreenData& d, uint32_t nowMs) {
  if (d.generation != lastGen_) {
    lastGen_ = d.generation;
    startMs_ = nowMs;
  }
  uint32_t t = nowMs - startMs_;
  const uint16_t sp = scrollSpeed, hold = scrollHoldMs;

  c.clear();
  drawStatusBar(c, d);

  switch (d.layout) {
    case Layout::Standard: {
      drawScrolling(c, 2, kWidth - 3, 19, d.headline, 2, d.headlineColor, t, sp, hold);
      fillRect(c, 2, 42, kWidth - 4, 1, kDivider);
      drawScrolling(c, 2, kWidth - 3, 46, d.lines[0], 1, d.lineColor[0], t, sp, hold);
      drawScrolling(c, 2, kWidth - 3, 56, d.lines[1], 1, d.lineColor[1], t, sp, hold);
      break;
    }
    case Layout::Train: {
      // Big BR double arrow on its red square at the left; the headline beside it
      fillRect(c, 2, 12, 40, 28, Rgb{255, 66, 0});
      drawBitmap(c, 5, 15, kBrLogo, 21, kWhite, 1);
      drawScrolling(c, 47, kWidth - 3, 18, d.headline, 2, d.headlineColor, t, sp, hold);
      fillRect(c, 2, 42, kWidth - 4, 1, kDivider);
      drawScrolling(c, 2, kWidth - 3, 46, d.lines[0], 1, d.lineColor[0], t, sp, hold);
      drawScrolling(c, 2, kWidth - 3, 56, d.lines[1], 1, d.lineColor[1], t, sp, hold);
      break;
    }
    case Layout::Split: {
      // The divider sits on the seam between the two physical panels.
      fillRect(c, 127, 12, 2, 50, kDivider);
      const Half* halves[2] = {&d.left, &d.right};
      for (int i = 0; i < 2; i++) {
        const Half& h = *halves[i];
        int16_t x0 = i == 0 ? 2 : 131, x1 = i == 0 ? 124 : kWidth - 3;
        drawScrolling(c, x0, x1, 12, h.title, 1, h.titleColor, t, sp, hold);
        drawScrolling(c, x0, x1, 22, h.big, 2, h.bigColor, t, sp, hold);
        drawScrolling(c, x0, x1, 42, h.sub[0], 1, h.subColor, t, sp, hold);
        drawScrolling(c, x0, x1, 52, h.sub[1], 1, h.subColor, t, sp, hold);
      }
      break;
    }
    case Layout::Grid: {
      // Running order: two columns of three, P1-P3 left, P4-P6 right.
      fillRect(c, 127, 12, 2, 50, kDivider);
      for (int i = 0; i < d.gridCount && i < 6; i++) {
        const GridCell& g = d.grid[i];
        int16_t x0 = i < 3 ? 0 : 131;
        int16_t y = int16_t(12 + (i % 3) * 18);
        int16_t x1 = i < 3 ? 124 : kWidth - 2;
        fillRect(c, x0, y, 3, 14, g.color);
        int16_t ew = textWidth(g.extra, 1);
        drawText(c, x0 + 6, y, g.text, 2, g.color, x0 + 6, x1 - ew - 3);
        drawText(c, x1 - ew + 1, y + 7, g.extra, 1, {170, 170, 170}, x0, x1);
      }
      break;
    }
    case Layout::Bins: {
      // The wheelie bin in each bin's colour with its name beside it. One or two
      // bins: one row, big. Three or four: a 2 x 2 grid. All names share one text
      // size (the biggest that fits the longest), so the screen looks even.
      int n = d.binCount;
      bool grid = n >= 3;
      int16_t cellW = grid ? kWidth / 2 : (n ? kWidth / n : kWidth);
      uint8_t is = grid ? 1 : 2;
      uint8_t ns = grid ? 2 : 3;
      for (; ns > 1; ns--) {
        bool fits = true;
        for (int i = 0; i < n; i++)
          if (12 * is + 4 + textWidth(d.bins[i].name, ns) > cellW - 6) fits = false;
        if (fits) break;
      }
      for (int i = 0; i < n; i++) {
        const BinSlot& b = d.bins[i];
        int16_t cx = int16_t(grid ? (i % 2) * cellW : i * cellW);
        int16_t cy = grid ? int16_t(12 + (i / 2) * 19) : 12;
        int16_t cellH = grid ? 19 : 38;
        int16_t iconH = int16_t(14 * is);
        int16_t w = int16_t(12 * is + 4 + textWidth(b.name, ns));
        int16_t x0 = grid ? int16_t(cx + 6) : int16_t(cx + (cellW - w) / 2);
        if (x0 < cx + 2) x0 = int16_t(cx + 2);
        int16_t iy = int16_t(cy + (cellH - iconH) / 2);
        drawBitmap(c, x0, iy, kWheelieBin, 14, b.color, is);
        int16_t tx = int16_t(x0 + 12 * is + 4);
        int16_t ty = int16_t(iy + (iconH - 7 * ns) / 2);
        drawText(c, tx, ty, b.name, ns, b.color, tx, int16_t(cx + cellW - 2));
      }
      fillRect(c, 2, 51, kWidth - 4, 1, kDivider);
      int16_t lw = textWidth(d.lines[0], 1);
      drawScrolling(c, int16_t(lw < kWidth - 4 ? (kWidth - lw) / 2 : 2), kWidth - 3, 55, d.lines[0], 1,
                    d.lineColor[0], t, sp, hold);
      break;
    }
  }
}

void Renderer::renderTest(Canvas& c, uint32_t nowMs) {
  static const Rgb bars[8] = {{255, 255, 255}, {255, 255, 0}, {0, 255, 255}, {0, 255, 0},
                              {255, 0, 255},   {255, 0, 0},   {0, 0, 255},   {40, 40, 40}};
  const int16_t panelW = kWidth / 2;
  const int16_t sweep = int16_t((nowMs / 20) % kWidth);
  for (int16_t x = 0; x < kWidth; x++) {
    const int16_t p = x / panelW, lx = x % panelW;
    for (int16_t y = 0; y < kHeight; y++) {
      Rgb col = bars[lx * 8 / panelW];
      if (lx == 0 || lx == panelW - 1 || y == 0 || y == kHeight - 1) col = p ? Rgb{0, 255, 0} : Rgb{255, 0, 0};
      else if (x == sweep) col = kWhite;
      else if (lx >= 3 && lx < 3 + 4 * (p + 1) && (lx - 3) % 4 < 2 && y >= 3 && y < 5) col = kWhite;
      c.setPixel(x, y, col.r, col.g, col.b);
    }
  }
}

static void drawCentred(Canvas& c, int16_t y, const char* s, uint8_t scale, Rgb col) {
  drawText(c, int16_t((kWidth - textWidth(s, scale)) / 2), y, s, scale, col);
}

// before + whole seconds left (rounded up) + after
static void drawCountdown(Canvas& c, int16_t y, const char* before, uint32_t msLeft, const char* after,
                          uint8_t scale, Rgb col) {
  char s[48];
  int n = 0;
  for (; *before && n < 40; before++) s[n++] = *before;
  uint32_t secs = (msLeft + 999) / 1000;
  if (secs >= 10) s[n++] = char('0' + secs / 10 % 10);
  s[n++] = char('0' + secs % 10);
  for (; *after && n < 47; after++) s[n++] = *after;
  s[n] = 0;
  drawCentred(c, y, s, scale, col);
}

void Renderer::renderHold(Canvas& c, uint32_t heldMs, bool wifi) {
  static const Rgb kGrey = {170, 170, 170}, kTrack = {45, 45, 45};
  static const Rgb kNext = {60, 140, 255}, kRestart = {255, 150, 0}, kWifi = {200, 80, 255};
  const bool restart = heldMs >= kHoldRestartMs;
  const bool setup = wifi && heldMs >= kHoldWifiMs;
  const Rgb col = setup ? kWifi : restart ? kRestart : kNext;

  c.clear();
  fillRect(c, 0, 0, kWidth, 9, Rgb{60, 60, 60});
  drawCentred(c, 1, "BUTTON HELD", 1, kWhite);

  if (setup) {
    drawCentred(c, 15, "LET GO: WI-FI SETUP", 2, col);
  } else if (restart) {
    drawCentred(c, 15, "LET GO TO RESTART", 2, col);
    if (wifi) drawCountdown(c, 35, "or keep holding: Wi-Fi setup in ", kHoldWifiMs - heldMs, " s", 1, kGrey);
  } else {
    drawCountdown(c, 15, "Restart in ", kHoldRestartMs - heldMs, "", 2, kWhite);
    drawCentred(c, 35, "Let go now for the next screen", 1, kGrey);
  }

  // Progress bar, in the colour of each stage it has passed through, with a
  // gap where one stage ends and the next begins.
  const int16_t x0 = 4, w = kWidth - 8, y = 50, h = 8;
  const uint32_t total = wifi ? kHoldWifiMs : kHoldRestartMs;
  const uint32_t done = heldMs < total ? heldMs : total;
  const int16_t fill = int16_t(done * uint32_t(w) / total);
  const int16_t mark = int16_t(kHoldRestartMs * uint32_t(w) / total);
  for (int16_t x = 0; x < w; x++) {
    if (wifi && (x == mark || x == mark - 1)) continue;
    Rgb p = x >= fill ? kTrack : setup || (restart && !wifi) ? col : x < mark ? kNext : kRestart;
    fillRect(c, int16_t(x0 + x), y, 1, h, p);
  }
}

}  // namespace led
