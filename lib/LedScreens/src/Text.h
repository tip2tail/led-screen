// Text.h - tiny string helpers so the drawing code needs no C library.
#pragma once
#include <stdint.h>

namespace led {
namespace txt {

inline int len(const char* s) {
  int n = 0;
  if (s)
    while (s[n]) n++;
  return n;
}

inline bool eq(const char* a, const char* b) {
  if (!a || !b) return false;
  while (*a && *a == *b) a++, b++;
  return *a == *b;
}

inline bool startsWith(const char* s, const char* prefix) {
  if (!s) return false;
  while (*prefix)
    if (*s++ != *prefix++) return false;
  return true;
}

// Copies at most cap-1 bytes and always terminates. Non-ASCII bytes
// (the font has no glyphs for them) become '?'; UTF-8 sequences collapse
// to a single '?'.
inline void copy(char* dst, int cap, const char* src) {
  int n = 0;
  if (src) {
    while (*src && n < cap - 1) {
      unsigned char c = (unsigned char)*src++;
      if (c >= 0x80) {
        while (((unsigned char)*src & 0xC0) == 0x80) src++;
        c = '?';
      }
      dst[n++] = char(c);
    }
  }
  dst[n] = 0;
}

inline int toInt(const char* s) {
  if (!s) return 0;
  bool neg = false;
  if (*s == '-') neg = true, s++;
  int v = 0;
  while (*s >= '0' && *s <= '9') v = v * 10 + (*s++ - '0');
  return neg ? -v : v;
}

}  // namespace txt
}  // namespace led
