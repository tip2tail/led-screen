#include "ScreenData.h"
#include "Text.h"

namespace led {

static const Rgb kWhite = {255, 255, 255};
static const Rgb kAmber = {255, 170, 0};
static const Rgb kGrey = {150, 150, 150};

static void resetHalf(Half& h) {
  h.title[0] = h.big[0] = h.sub[0][0] = h.sub[1][0] = 0;
  h.titleColor = kGrey;
  h.bigColor = kWhite;
  h.subColor = kAmber;
}

void resetScreen(ScreenData& d) {
  uint32_t gen = d.generation;
  d.layout = Layout::Standard;
  d.mode = Mode::Idle;
  d.label[0] = 0;
  d.icon[0] = 0;
  // the clock is owned by the host, keep it
  d.accent = {40, 40, 160};
  d.heading = -1;
  d.headline[0] = 0;
  d.headlineColor = kWhite;
  d.lines[0][0] = d.lines[1][0] = 0;
  d.lineColor[0] = kAmber;
  d.lineColor[1] = kGrey;
  resetHalf(d.left);
  resetHalf(d.right);
  for (auto& g : d.grid) {
    g.text[0] = g.extra[0] = 0;
    g.color = kWhite;
  }
  d.gridCount = 0;
  for (auto& b : d.bins) {
    b.name[0] = 0;
    b.color = kWhite;
  }
  d.binCount = 0;
  d.generation = gen + 1;
}

static int hexval(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

bool parseColor(const char* s, Rgb& out) {
  if (!s) return false;
  if (*s == '#') s++;
  int n = txt::len(s);
  int v[6];
  if (n != 6 && n != 3) return false;
  for (int i = 0; i < n; i++)
    if ((v[i] = hexval(s[i])) < 0) return false;
  if (n == 3) {
    out = {uint8_t(v[0] * 17), uint8_t(v[1] * 17), uint8_t(v[2] * 17)};
  } else {
    out = {uint8_t(v[0] * 16 + v[1]), uint8_t(v[2] * 16 + v[3]), uint8_t(v[4] * 16 + v[5])};
  }
  return true;
}

template <int N>
static void set(char (&dst)[N], const char* v) {
  txt::copy(dst, N, v);
}

static bool applyHalf(Half& h, const char* k, const char* v) {
  if (txt::eq(k, "title")) return set(h.title, v), true;
  if (txt::eq(k, "big")) return set(h.big, v), true;
  if (txt::eq(k, "sub.0")) return set(h.sub[0], v), true;
  if (txt::eq(k, "sub.1")) return set(h.sub[1], v), true;
  if (txt::eq(k, "title_color")) return parseColor(v, h.titleColor);
  if (txt::eq(k, "big_color")) return parseColor(v, h.bigColor);
  if (txt::eq(k, "sub_color")) return parseColor(v, h.subColor);
  return false;
}

bool applyField(ScreenData& d, const char* k, const char* v) {
  d.generation++;
  if (txt::eq(k, "layout")) {
    d.layout = txt::eq(v, "split") ? Layout::Split : txt::eq(v, "grid") ? Layout::Grid
             : txt::eq(v, "bins") ? Layout::Bins : txt::eq(v, "train") ? Layout::Train : Layout::Standard;
    return true;
  }
  if (txt::eq(k, "mode")) {
    d.mode = txt::eq(v, "f1") ? Mode::F1 : txt::eq(v, "plane") ? Mode::Plane
           : txt::eq(v, "train") ? Mode::Train : txt::eq(v, "bin") ? Mode::Bin : Mode::Idle;
    return true;
  }
  if (txt::eq(k, "label")) return set(d.label, v), true;
  if (txt::eq(k, "icon")) return set(d.icon, v), true;
  if (txt::eq(k, "clock")) return set(d.clock, v), true;
  if (txt::eq(k, "accent")) return parseColor(v, d.accent);
  if (txt::eq(k, "heading")) {
    d.heading = (v && *v) ? int16_t(txt::toInt(v)) : -1;
    return true;
  }
  if (txt::eq(k, "headline")) return set(d.headline, v), true;
  if (txt::eq(k, "headline_color")) return parseColor(v, d.headlineColor);
  if (txt::eq(k, "lines.0")) return set(d.lines[0], v), true;
  if (txt::eq(k, "lines.1")) return set(d.lines[1], v), true;
  if (txt::eq(k, "line_colors.0")) return parseColor(v, d.lineColor[0]);
  if (txt::eq(k, "line_colors.1")) return parseColor(v, d.lineColor[1]);
  if (txt::startsWith(k, "left.")) return applyHalf(d.left, k + 5, v);
  if (txt::startsWith(k, "right.")) return applyHalf(d.right, k + 6, v);
  if (txt::startsWith(k, "grid.")) {
    // grid.N.text / grid.N.extra / grid.N.color
    const char* p = k + 5;
    int i = txt::toInt(p);
    while (*p >= '0' && *p <= '9') p++;
    if (i < 0 || i >= 6 || *p != '.') return false;
    p++;
    GridCell& g = d.grid[i];
    if (i + 1 > d.gridCount) d.gridCount = uint8_t(i + 1);
    if (txt::eq(p, "text")) return set(g.text, v), true;
    if (txt::eq(p, "extra")) return set(g.extra, v), true;
    if (txt::eq(p, "color")) return parseColor(v, g.color);
    return false;
  }
  if (txt::startsWith(k, "bins.")) {
    // bins.N.name / bins.N.color
    const char* p = k + 5;
    int i = txt::toInt(p);
    while (*p >= '0' && *p <= '9') p++;
    if (i < 0 || i >= 4 || *p != '.') return false;
    p++;
    BinSlot& b = d.bins[i];
    if (i + 1 > d.binCount) d.binCount = uint8_t(i + 1);
    if (txt::eq(p, "name")) return set(b.name, v), true;
    if (txt::eq(p, "color")) return parseColor(v, b.color);
    return false;
  }
  return false;
}

}  // namespace led
