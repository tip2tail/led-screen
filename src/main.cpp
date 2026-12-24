// ESP32-S3 firmware: join Wi-Fi, poll the Pi's JSON feed, draw it on the
// two chained HUB75 panels with the shared LedScreens renderer.
//
// The emulator (emulator/dist/index.html) runs the exact same Renderer, so
// anything that looks right there looks the same on the panels.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <ESP32-HUB75-MatrixPanel-I2S-DMA.h>
#include <HTTPClient.h>
#include <HTTPUpdate.h>
#include <Wire.h>
#include <WiFi.h>
#include <time.h>

#include "HoldButton.h"
#include "Renderer.h"
#include "ScreenData.h"
#include "secrets.h"
#include "wifi_setup.h"

// ---- panel setup (pin map from the build plan) ----------------------------
#define PANEL_RES_X 128
#define PANEL_RES_Y 64
#define PANEL_CHAIN 2
#define BRIGHTNESS_MAX 128  // 0-255. ~50% keeps both panels inside the charger's 36 W.
                            // The Pi sends the brightness to use (night mode); this caps it.

#ifndef FW_VERSION
#define FW_VERSION "dev"
#endif
// HLK-LD2410C presence sensor OUT pin (high = someone there). -1 = not fitted.
#ifndef PRESENCE_PIN
#define PRESENCE_PIN -1
#endif
// Optional LD2410C UART (256000 baud) for link status, firmware, distance.
// RX = the ESP32 pin wired to the sensor's TX. -1 = not wired.
#ifndef PRESENCE_UART_RX
#define PRESENCE_UART_RX -1
#endif
#ifndef PRESENCE_UART_TX
#define PRESENCE_UART_TX -1
#endif
// Optional case button (momentary, between this pin and GND; internal pull-up).
// Short press: next screen (and wakes night mode). Hold 3 s, then let go: restart;
// 10 s: Wi-Fi setup (src/wifi_setup.h).
// -1 = not fitted.
#ifndef BUTTON_PIN
#define BUTTON_PIN -1
#endif
// The board's own RGB light (WS2812), lit while the button is held. -1 = off.
#ifndef STATUS_LED_PIN
#define STATUS_LED_PIN -1
#endif
// Optional INA226 power monitor (I2C) in the 5 V feed to the panels: voltage and
// current. Current is the real proof the panels are lit. -1 = not fitted.
#ifndef INA226_SDA
#define INA226_SDA -1
#endif
#ifndef INA226_SCL
#define INA226_SCL -1
#endif
#ifndef INA226_SHUNT_MOHM
#define INA226_SHUNT_MOHM 2  // R002 shunt: reads up to 40.96 A, in steps of 1.25 mA
#endif
#ifndef DEVICE_TOKEN
#error "Add DEVICE_TOKEN to include/secrets.h (on the Pi: led-display device-token)"
#endif

static const uint32_t kPollMs = 3000;
static const uint32_t kOfflineMs = 30000;  // show the fallback screen after this long without the feed

// {R1, G1, B1, R2, G2, B2, A, B, C, D, E, LAT, OE, CLK}
static HUB75_I2S_CFG::i2s_pins kPins = {4, 5, 6, 7, 15, 16, 18, 8, 9, 10, 11, 13, 14, 12};

static MatrixPanel_I2S_DMA* panel = nullptr;
static volatile bool presenceSeen = false;  // latched until the next poll
static bool panelOk = false;      // begin() succeeded: DMA buffers allocated, output running
static uint16_t buttonPresses = 0;  // short presses since boot, sent to the Pi
static uint32_t frames = 0;       // frames drawn and flipped since boot
static uint8_t brightnessNow = BRIGHTNESS_MAX;

static void setBrightness(uint8_t b) {
  brightnessNow = b;
  if (panelOk) panel->setBrightness8(b);
}

// ---- test pattern (started from the admin) -----------------------------------
static String testId = "";
static uint32_t testUntil = 0;

// ---- INA226 power monitor ------------------------------------------------------
#if INA226_SDA >= 0
static bool inaOk = false;
static uint8_t inaAddr = 0x40;

static bool inaWrite(uint8_t reg, uint16_t v) {
  Wire.beginTransmission(inaAddr);
  Wire.write(reg); Wire.write(v >> 8); Wire.write(v & 0xFF);
  return Wire.endTransmission() == 0;
}

static bool inaRead(uint8_t reg, int16_t& v) {
  Wire.beginTransmission(inaAddr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(inaAddr, uint8_t(2)) != 2) return false;
  v = int16_t(Wire.read() << 8 | Wire.read());
  return true;
}

static void inaBegin() {
  static bool started = false;
  static uint32_t lastLook = 0;
  if (started && millis() - lastLook < 30000) return;  // a bus with nothing on it is slow to search
  lastLook = millis();
  if (!started) {
    started = Wire.begin(INA226_SDA, INA226_SCL, 100000);
    Wire.setTimeOut(20);
  }
  // Its address depends on the A0/A1 solder pads: look for the chip's maker ID ("TI").
  for (uint8_t a = 0x40; a <= 0x4F && !inaOk; a++) {
    int16_t id;
    inaAddr = a;
    // average 16 samples, 1.1 ms conversions, shunt and bus continuous
    inaOk = inaRead(0xFE, id) && id == 0x5449 && inaWrite(0x00, 0x4527);
  }
  if (inaOk) Serial.printf("ina226: found at 0x%02X\n", inaAddr);
  delay(inaOk ? 40 : 0);  // first averaged reading takes 35 ms
}

// "5.03V 2.41A", or "" if the chip doesn't answer
static String inaReading() {
  int16_t bus, shunt;
  if (!inaOk) inaBegin();
  if (!inaOk || !inaRead(0x02, bus) || !inaRead(0x01, shunt)) { inaOk = false; return ""; }
  float volts = uint16_t(bus) * 0.00125f;                       // 1.25 mV per bit
  float amps = shunt * 2.5e-6f / (INA226_SHUNT_MOHM / 1000.0f);  // 2.5 uV per bit
  char s[24];
  snprintf(s, sizeof s, "%.2fV %.2fA", volts, amps);
  return s;
}
#endif

// ---- LD2410C over UART ---------------------------------------------------------
#if PRESENCE_UART_RX >= 0
struct Radar {
  uint32_t lastFrame = 0;   // millis() of the last valid report frame
  uint8_t state = 0;        // 0 none, 1 moving, 2 still, 3 both
  uint16_t moveCm = 0, stillCm = 0;
  uint8_t moveEnergy = 0, stillEnergy = 0;
  String fw = "";
  uint8_t buf[64];
  uint8_t len = 0;
} radar;

static void radarSend(const uint8_t* cmd, size_t n) {
  static const uint8_t head[4] = {0xFD, 0xFC, 0xFB, 0xFA}, tail[4] = {0x04, 0x03, 0x02, 0x01};
  uint8_t l[2] = {uint8_t(n), 0};
  Serial1.write(head, 4); Serial1.write(l, 2); Serial1.write(cmd, n); Serial1.write(tail, 4);
}

static void radarAskFirmware() {
  static const uint8_t enable[] = {0xFF, 0x00, 0x01, 0x00}, readFw[] = {0xA0, 0x00}, end[] = {0xFE, 0x00};
  radarSend(enable, sizeof enable); delay(50);
  radarSend(readFw, sizeof readFw); delay(50);
  radarSend(end, sizeof end);
}

static void radarFrame(const uint8_t* f, uint8_t n) {
  if (n >= 4 + 2 + 13 && f[0] == 0xF4 && f[6] == 0x02 && f[7] == 0xAA) {  // basic report
    const uint8_t* d = f + 8;
    radar.state = d[0];
    radar.moveCm = d[1] | d[2] << 8; radar.moveEnergy = d[3];
    radar.stillCm = d[4] | d[5] << 8; radar.stillEnergy = d[6];
    radar.lastFrame = millis();
    if (radar.state) presenceSeen = true;
  } else if (n >= 22 && f[0] == 0xFD && f[6] == 0xA0 && f[7] == 0x01 && f[8] == 0 && f[9] == 0) {
    // ack for "read firmware": type(2) major(2) minor(4)
    char v[24];
    snprintf(v, sizeof v, "V%u.%02u.%08lX", f[13], f[12], (unsigned long)(f[14] | f[15] << 8 | f[16] << 16 | (uint32_t)f[17] << 24));
    radar.fw = v;
  }
}

static void radarPoll() {
  while (Serial1.available()) {
    uint8_t b = Serial1.read();
    if (radar.len == 0 && b != 0xF4 && b != 0xFD) continue;  // wait for a frame header
    if (radar.len < sizeof radar.buf) radar.buf[radar.len++] = b;
    if (radar.len >= 2 && radar.len <= 4 && b != radar.buf[0] - (radar.len - 1)) {
      radar.len = 0;  // headers count down (F4 F3 F2 F1, FD FC FB FA): this was data, not a header
      if (b == 0xF4 || b == 0xFD) radar.buf[radar.len++] = b;
      continue;
    }
    if (radar.len == 6) {  // header + length known
      uint16_t l = radar.buf[4] | radar.buf[5] << 8;
      if (l + 10 > sizeof radar.buf) { radar.len = 0; continue; }
    }
    if (radar.len >= 6) {
      uint16_t total = (radar.buf[4] | radar.buf[5] << 8) + 10;
      if (radar.len >= total) { radarFrame(radar.buf, radar.len); radar.len = 0; }
    }
  }
}
#endif

class PanelCanvas : public led::Canvas {
 public:
  void setPixel(int16_t x, int16_t y, uint8_t r, uint8_t g, uint8_t b) override {
    panel->drawPixelRGB888(x, y, r, g, b);
  }
  void clear() override { panel->clearScreen(); }
};

static PanelCanvas canvas;
static led::ScreenData screen;
static led::Renderer renderer;

// ---- feed --------------------------------------------------------------------
// Flatten nested JSON into "a.b.0" keys, exactly as the emulator does.
static void applyJson(JsonVariantConst v, String key) {
  if (v.is<JsonObjectConst>()) {
    for (JsonPairConst kv : v.as<JsonObjectConst>())
      applyJson(kv.value(), key.length() ? key + "." + kv.key().c_str() : String(kv.key().c_str()));
  } else if (v.is<JsonArrayConst>()) {
    int i = 0;
    for (JsonVariantConst e : v.as<JsonArrayConst>()) applyJson(e, key + "." + String(i++));
  } else {
    String s = v.isNull() ? String() : v.as<String>();
    led::applyField(screen, key.c_str(), s.c_str());
  }
}

static String lastBody;
static bool feedHasClock = false;
static uint32_t lastFeedOk = 0;     // millis() of the last good poll
static bool offline = false;        // showing the local fallback screen
static String otaStatus = "";       // reported to the Pi as X-Device-Ota
static String otaFailedVersion = "";
static uint32_t otaFailedAt = 0;

// "http://192.168.1.3:8000/screen" -> "http://192.168.1.3:8000"
static String feedOrigin() {
  String u = FEED_URL;
  int s = u.indexOf("//");
  int p = u.indexOf('/', s < 0 ? 0 : s + 2);
  return p < 0 ? u : u.substring(0, p);
}

static int lastHttpCode = 0;        // of the last poll: an HTTP status, or negative if there was no answer
static bool outageWifi = false;     // this outage was (at some point) missing Wi-Fi, not just the Pi

// Call on every failed cycle: the reason can change while it's off (Wi-Fi comes
// back but the Pi hasn't), and the screen has to follow it.
static void showOffline() {
  String head, l0, l1;
  if (WiFi.status() == WL_CONNECTED) {
    head = lastHttpCode > 0 ? "Pi has a problem" : "Can't reach the Pi";
    l0 = lastHttpCode > 0 ? feedOrigin().substring(7) + " answered error " + String(lastHttpCode)
                          : "No answer from " + feedOrigin().substring(7);
    l1 = "Wi-Fi is OK. Board " + WiFi.localIP().toString();
  } else {
    outageWifi = true;
    head = "No Wi-Fi";
    switch (wifisetup::problem()) {
      case wifisetup::Problem::NotFound: l0 = "Can't find " + wifisetup::ssid(); break;
      case wifisetup::Problem::Password: l0 = "Password refused by " + wifisetup::ssid(); break;
      default: l0 = "Trying " + wifisetup::ssid();
    }
#if BUTTON_PIN >= 0
    l1 = "Hold the button 10 s to change Wi-Fi";
#endif
  }
  static String shown;
  String all = head + l0 + l1;
  if (offline && all == shown) return;  // don't restart the scrolling
  shown = all;
  offline = true;
  lastBody = "";  // force a full redraw when the feed comes back
  feedHasClock = false;
  led::resetScreen(screen);
  led::applyField(screen, "label", "OFFLINE");
  led::applyField(screen, "accent", "#5a5a5a");
  led::applyField(screen, "headline", head.c_str());
  led::applyField(screen, "lines.0", l0.c_str());
  led::applyField(screen, "lines.1", l1.c_str());
  setBrightness(BRIGHTNESS_MAX / 4);
}

static void doOta(const String& version, const String& path) {
  if (version == otaFailedVersion && millis() - otaFailedAt < 10 * 60 * 1000) return;  // back off
  Serial.printf("ota: %s -> %s\n", FW_VERSION, version.c_str());
  led::resetScreen(screen);
  led::applyField(screen, "label", "UPDATING");
  led::applyField(screen, "headline", ("Firmware " + version).c_str());
  led::applyField(screen, "lines.0", "Please wait, don't unplug");
  if (panelOk) {
    renderer.render(canvas, screen, millis());
    panel->flipDMABuffer();
  }

  WiFiClient client;
  httpUpdate.rebootOnUpdate(true);
  String url = feedOrigin() + path + "?token=" DEVICE_TOKEN;
  httpUpdate.update(client, url);  // reboots on success, returns only on failure
  otaFailedVersion = version;
  otaFailedAt = millis();
  otaStatus = "failed " + version + ": " + httpUpdate.getLastErrorString();
  Serial.printf("ota: %s\n", otaStatus.c_str());
  lastBody = "";
}

static void pollFeed() {
  if (WiFi.status() != WL_CONNECTED) return;
  static bool announced = false;
  if (!announced) {
    announced = true;
    Serial.printf("wifi: connected, IP %s, gateway %s, feed %s\n",
                  WiFi.localIP().toString().c_str(),
                  WiFi.gatewayIP().toString().c_str(), FEED_URL);
  }
  HTTPClient http;
  http.setTimeout(3000);
  http.setConnectTimeout(1500);  // the button waits while this blocks
  if (!http.begin(FEED_URL)) return;
  http.addHeader("Authorization", "Bearer " DEVICE_TOKEN);
  http.addHeader("X-Device-Fw", FW_VERSION);
  http.addHeader("X-Device-Rssi", String(WiFi.RSSI()));
  http.addHeader("X-Device-Uptime", String(millis() / 1000));
  http.addHeader("X-Device-Heap", String(ESP.getFreeHeap()));
  if (otaStatus.length()) http.addHeader("X-Device-Ota", otaStatus);
  // Panel health: what the board can know. It can't see light, so "ok" means the
  // driver started and frames are being sent to the panels.
  http.addHeader("X-Device-Panel", panelOk ? "ok" : "failed");
  http.addHeader("X-Device-Panel-Size", String(PANEL_RES_X * PANEL_CHAIN) + "x" + String(PANEL_RES_Y) + " (" + String(PANEL_CHAIN) + " panels)");
  http.addHeader("X-Device-Frames", String(frames));
  http.addHeader("X-Device-Brightness", String(brightnessNow));
  http.addHeader("X-Device-Psram", String(ESP.getFreePsram()));
  if (testUntil) http.addHeader("X-Device-Test", "on");
#if BUTTON_PIN >= 0
  http.addHeader("X-Device-Button", String(buttonPresses));
#endif
#if INA226_SDA >= 0
  String power = inaReading();
  http.addHeader("X-Device-Power", power.length() ? power : String("no answer"));
#endif
#if PRESENCE_UART_RX >= 0
  bool linked = radar.lastFrame && millis() - radar.lastFrame < 5000;
  http.addHeader("X-Device-Sensor", linked ? "uart ok" : "uart no data");
  if (radar.fw.length()) http.addHeader("X-Device-Sensor-Fw", radar.fw);
  if (linked) {
    http.addHeader("X-Device-Target", String(radar.state));
    http.addHeader("X-Device-Target-Cm", String(radar.moveCm) + "," + String(radar.stillCm));
    http.addHeader("X-Device-Target-Energy", String(radar.moveEnergy) + "," + String(radar.stillEnergy));
  }
  http.addHeader("X-Device-Presence", presenceSeen ? "1" : "0");
#elif PRESENCE_PIN >= 0
  http.addHeader("X-Device-Sensor", "gpio");
  http.addHeader("X-Device-Presence", presenceSeen ? "1" : "0");
#else
  http.addHeader("X-Device-Sensor", "none");
#endif
  // Tell the Pi about the outage that just ended, so the admin's log can say what it was.
  if (offline) http.addHeader("X-Device-Outage", String(outageWifi ? "wifi " : "pi ") + String((millis() - lastFeedOk) / 1000));
  int code = http.GET();
  lastHttpCode = code;
  if (code == 200) {
    presenceSeen = false;
    lastFeedOk = millis();
    offline = false;
    outageWifi = false;
    String body = http.getString();
    if (body != lastBody) {  // only reset scrolling when the screen changes
      JsonDocument doc;
      if (!deserializeJson(doc, body)) {
        lastBody = body;
        led::resetScreen(screen);
        applyJson(doc.as<JsonVariantConst>(), "");
        feedHasClock = doc["clock"].is<const char*>();
        JsonVariantConst dev = doc["device"];
        int b = dev["brightness"] | int(BRIGHTNESS_MAX);
        setBrightness(uint8_t(constrain(b, 0, BRIGHTNESS_MAX)));
        const char* tid = dev["test_id"] | "";
        if (*tid && testId != tid) {  // the admin pressed "Show test pattern"
          testId = tid;
          int secs = dev["test_seconds"] | 15;
          testUntil = millis() + uint32_t(constrain(secs, 1, 120)) * 1000;
          if (!testUntil) testUntil = 1;
        }
        const char* fw = dev["fw_version"] | "";
        const char* fwUrl = dev["fw_url"] | "";
        if (*fw && *fwUrl && strcmp(fw, FW_VERSION) != 0) {
          http.end();
          doOta(fw, fwUrl);
          return;
        }
      }
    }
  } else {
    Serial.printf("feed: HTTP %d\n", code);
  }
  http.end();
}

static void updateClock() {
  if (feedHasClock) return;
  struct tm t;
  if (!getLocalTime(&t, 0)) return;
  char buf[8];
  snprintf(buf, sizeof buf, "%02d:%02d", t.tm_hour, t.tm_min);
  if (strcmp(buf, screen.clock) != 0) {
    uint32_t gen = screen.generation;  // a new minute shouldn't restart scrolling
    led::applyField(screen, "clock", buf);
    screen.generation = gen;
  }
}

// ---- case button -----------------------------------------------------------------
#if BUTTON_PIN >= 0
static uint32_t lastPoll = 0;  // shared with loop(): a press polls the Pi straight away
static led::HoldButton button;
static bool holdShown = false;       // the hold screen is up
static uint8_t holdBrightness = 0;   // what to go back to afterwards

// The board's own RGB light follows the hold too: blue = next screen,
// amber = let go to restart, purple = let go for Wi-Fi setup.
static void holdLight(uint32_t held) {
#if STATUS_LED_PIN >= 0
  static uint8_t last = 0;
  uint8_t stage = !held ? 0 : button.wifiSetup && held >= led::kHoldWifiMs ? 3 : held >= led::kHoldRestartMs ? 2 : 1;
  if (stage == last) return;
  last = stage;
  static const uint8_t rgb[4][3] = {{0, 0, 0}, {0, 0, 40}, {50, 20, 0}, {35, 0, 45}};
  neopixelWrite(STATUS_LED_PIN, rgb[stage][0], rgb[stage][1], rgb[stage][2]);
#endif
}

// Tells the Pi what the button is doing, so the admin's live view can show the
// same countdown. Sent from its own task: a slow network must not freeze the display.
struct HoldNote { const char* state; uint32_t heldMs; };
static QueueHandle_t holdNotes = nullptr;

static void holdNoteTask(void*) {
  HoldNote n;
  for (;;) {
    if (xQueueReceive(holdNotes, &n, portMAX_DELAY) != pdTRUE || WiFi.status() != WL_CONNECTED) continue;
    HTTPClient http;
    http.setConnectTimeout(1000);
    http.setTimeout(1000);
    if (!http.begin(feedOrigin() + "/device/button")) continue;
    http.addHeader("Authorization", "Bearer " DEVICE_TOKEN);
    http.addHeader("X-Device-Hold", n.state);
    http.addHeader("X-Device-Held-Ms", String(n.heldMs));
    http.addHeader("X-Device-Wifi-Setup", button.wifiSetup ? "1" : "0");
    if (!strcmp(n.state, "setup")) http.addHeader("X-Device-Hotspot-Password", wifisetup::hotspotPassword());
    http.POST("");
    http.end();
  }
}

static void tellPi(const char* state, uint32_t heldMs) {
  HoldNote n = {state, heldMs};
  if (holdNotes) xQueueSend(holdNotes, &n, 0);
}

// wifi: come back up in Wi-Fi setup. A restart gives the hotspot a clean start
// with the RAM it needs, ahead of the panel's buffers.
static void restartFromButton(uint32_t now, bool wifi) {
  Serial.printf("button: let go, %s\n", wifi ? "Wi-Fi setup" : "restarting");
  tellPi(wifi ? "setup" : "restart", 0);
  if (wifi) wifisetup::requestAtNextBoot();
  led::resetScreen(screen);
  led::applyField(screen, "label", wifi ? "WI-FI SETUP" : "RESTARTING");
  led::applyField(screen, "headline", wifi ? "Starting setup..." : "Restarting...");
  if (panelOk) {
    setBrightness(BRIGHTNESS_MAX / 2);
    renderer.render(canvas, screen, now);
    panel->flipDMABuffer();
  }
  delay(800);
  ESP.restart();
}

static void pollButton(uint32_t now) {
  led::HoldButton::Event e = button.update(digitalRead(BUTTON_PIN) == LOW, now);
  uint32_t held = button.heldMs(now);
  holdLight(held);
  bool show = held >= led::kHoldShowMs;
  if (show != holdShown) {
    holdShown = show;
    if (show) tellPi("down", held);
    else if (e != led::HoldButton::Event::Restart && e != led::HoldButton::Event::WifiSetup) tellPi("up", 0);
    if (show) {  // night mode may have the panels dimmed or off
      holdBrightness = brightnessNow;
      if (brightnessNow < BRIGHTNESS_MAX / 2) setBrightness(BRIGHTNESS_MAX / 2);
    } else {
      setBrightness(holdBrightness);
    }
  }
  switch (e) {
    case led::HoldButton::Event::Press:
      buttonPresses++;
      presenceSeen = true;  // a press also wakes night mode
      lastPoll = 0;         // ask the Pi for the next screen now
      break;
    case led::HoldButton::Event::Restart:
      restartFromButton(now, false);
      break;
    case led::HoldButton::Event::WifiSetup:
      restartFromButton(now, true);
      break;
    case led::HoldButton::Event::None:
      break;
  }
}
#endif

// ---- Wi-Fi setup mode --------------------------------------------------------------
static bool inWifiSetup = false;

static void showWifiSetup(wifisetup::Stage s) {
  using Stage = wifisetup::Stage;
  String head, l0, l1;
  switch (s) {
    case Stage::Waiting:
      head = String("Join ") + wifisetup::kHotspot;
      l0 = "Wi-Fi password " + wifisetup::hotspotPassword();
      l1 = "then open 192.168.4.1  (button: cancel)";
      break;
    case Stage::PhoneJoined:
      head = "Pick your Wi-Fi";
      l0 = "on your phone, at 192.168.4.1";
      l1 = "Press the button to cancel";
      break;
    case Stage::Trying:
      head = "Joining...";
      l0 = wifisetup::tryingSsid();
      break;
    case Stage::Failed:
      head = "Couldn't join";
      l0 = "Nothing changed. Try again at 192.168.4.1";
      l1 = "Press the button to cancel";
      break;
    case Stage::Saved:
      head = "Wi-Fi saved";
      l0 = wifisetup::tryingSsid();
      l1 = "Restarting in a moment";
      break;
  }
  led::resetScreen(screen);
  led::applyField(screen, "label", "WI-FI SETUP");
  led::applyField(screen, "accent", "#7a2ea0");
  led::applyField(screen, "headline", head.c_str());
  led::applyField(screen, "lines.0", l0.c_str());
  led::applyField(screen, "lines.1", l1.c_str());
}

static void loopWifiSetup(uint32_t now) {
  static int shown = -1;
  static uint32_t lastFrame = 0;
  wifisetup::Stage s = wifisetup::loop(now);
#if BUTTON_PIN >= 0
  if (button.update(digitalRead(BUTTON_PIN) == LOW, now) != led::HoldButton::Event::None &&
      s != wifisetup::Stage::Trying) {
    Serial.println("wifi setup: button pressed, back to normal");
    ESP.restart();
  }
#endif
  if (int(s) != shown) {
    shown = int(s);
    showWifiSetup(s);
  }
  if (panelOk && now - lastFrame >= 33) {
    lastFrame = now;
    renderer.render(canvas, screen, now);
    panel->flipDMABuffer();
  }
}

// ---- setup / loop -------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  Serial.printf("led-display firmware %s\n", FW_VERSION);

  // Start Wi-Fi before the panel: the panel's DMA buffers take most of the
  // internal RAM, and Wi-Fi fails to start if it comes second.
  // Asked for with the button, or there is no network to join at all
  inWifiSetup = wifisetup::requested() || !wifisetup::ssid().length();
  if (inWifiSetup) {
    wifisetup::begin(feedOrigin());
  } else {
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    wifisetup::join();
  }

#if PRESENCE_PIN >= 0
  pinMode(PRESENCE_PIN, INPUT_PULLDOWN);
#endif
#if BUTTON_PIN >= 0
  pinMode(BUTTON_PIN, INPUT_PULLUP);
#endif

  HUB75_I2S_CFG cfg(PANEL_RES_X, PANEL_RES_Y, PANEL_CHAIN, kPins);
  cfg.double_buff = true;  // draw off-screen, then flip: no tearing while scrolling
  cfg.clkphase = false;
  panel = new MatrixPanel_I2S_DMA(cfg);
  panelOk = panel->begin();
  if (!panelOk) Serial.println("panel: begin() failed (check PSRAM / pins)");
  setBrightness(BRIGHTNESS_MAX);
  if (panelOk) panel->clearScreen();

  if (inWifiSetup) {  // no feed, sensors or clock here: just the setup page
    setBrightness(BRIGHTNESS_MAX / 2);
#if STATUS_LED_PIN >= 0
    neopixelWrite(STATUS_LED_PIN, 35, 0, 45);  // purple, as at the end of the hold
#endif
    return;
  }

#if PRESENCE_UART_RX >= 0
  Serial1.setRxBufferSize(1024);  // about 4 s of reports: a slow poll mustn't lose any
  Serial1.begin(256000, SERIAL_8N1, PRESENCE_UART_RX, PRESENCE_UART_TX);
  delay(100);
  radarAskFirmware();
#endif
#if INA226_SDA >= 0
  inaBegin();
#endif

#if BUTTON_PIN >= 0
  button.wifiSetup = true;
  holdNotes = xQueueCreate(4, sizeof(HoldNote));
  if (holdNotes) xTaskCreatePinnedToCore(holdNoteTask, "hold", 6144, nullptr, 1, nullptr, 0);
#endif

  led::resetScreen(screen);
  led::applyField(screen, "label", "CONNECTING");
  led::applyField(screen, "headline", "Hello Fauldhouse");
  led::applyField(screen, "lines.0", wifisetup::ssid().c_str());
  led::applyField(screen, "lines.1", "fw " FW_VERSION);

  // UK time with daylight saving
  configTzTime("GMT0BST,M3.5.0/1,M10.5.0", "pool.ntp.org", "time.google.com");
}

void loop() {
#if BUTTON_PIN < 0
  static uint32_t lastPoll = 0;
#endif
  static uint32_t lastFrame = 0;
  uint32_t now = millis();
  if (inWifiSetup) return loopWifiSetup(now);
#if BUTTON_PIN >= 0
  pollButton(now);
#endif

#if PRESENCE_PIN >= 0
  if (digitalRead(PRESENCE_PIN)) presenceSeen = true;  // latched until the next poll
#endif
#if PRESENCE_UART_RX >= 0
  radarPoll();
  static uint32_t lastFwAsk = 0;
  if (!radar.fw.length() && now - lastFwAsk > 30000) { lastFwAsk = now; radarAskFirmware(); }
#endif

  // A poll can block for seconds, which would freeze the hold countdown, so wait
  // for the button to come up (a stuck one stops counting after 30 s).
#if BUTTON_PIN >= 0
  bool holding = button.heldMs(now) > 0;
#else
  const bool holding = false;
#endif
  wifisetup::watch(now);
  if (!holding && (now - lastPoll > (offline ? 5000 : kPollMs) || lastPoll == 0)) {
    lastPoll = now;
    pollFeed();
    if (now > kOfflineMs && millis() - lastFeedOk > kOfflineMs) showOffline();
  }
  if (now - lastFrame >= 33) {  // ~30 fps
    lastFrame = now;
    if (panelOk) {
      if (testUntil && int32_t(now - testUntil) >= 0) { testUntil = 0; lastBody = ""; }
#if BUTTON_PIN >= 0
      if (holdShown) {
        renderer.renderHold(canvas, button.heldMs(now), button.wifiSetup);
      } else
#endif
      if (testUntil) {
        renderer.renderTest(canvas, now);
      } else {
        updateClock();
        renderer.render(canvas, screen, now);
      }
      panel->flipDMABuffer();
      frames++;
    }
  }
}