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
#include <WiFi.h>
#include <time.h>

#include "Renderer.h"
#include "ScreenData.h"
#include "secrets.h"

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
#ifndef DEVICE_TOKEN
#error "Add DEVICE_TOKEN to include/secrets.h (on the Pi: led-display device-token)"
#endif

static const uint32_t kPollMs = 3000;
static const uint32_t kOfflineMs = 30000;  // show the fallback screen after this long without the feed

// {R1, G1, B1, R2, G2, B2, A, B, C, D, E, LAT, OE, CLK}
static HUB75_I2S_CFG::i2s_pins kPins = {4, 5, 6, 7, 15, 16, 18, 8, 9, 10, 11, 13, 14, 12};

static MatrixPanel_I2S_DMA* panel = nullptr;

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
static volatile bool presenceSeen = false;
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

static void showOffline() {
  offline = true;
  lastBody = "";  // force a full redraw when the feed comes back
  feedHasClock = false;
  led::resetScreen(screen);
  led::applyField(screen, "label", "OFFLINE");
  led::applyField(screen, "accent", "#5a5a5a");
  if (WiFi.status() == WL_CONNECTED) {
    led::applyField(screen, "headline", "Feed offline");
    String l0 = String("Can't reach ") + feedOrigin().substring(7);
    String l1 = String("Board ") + WiFi.localIP().toString() + "  fw " FW_VERSION;
    led::applyField(screen, "lines.0", l0.c_str());
    led::applyField(screen, "lines.1", l1.c_str());
  } else {
    led::applyField(screen, "headline", "No Wi-Fi");
    led::applyField(screen, "lines.0", "Trying " WIFI_SSID);
  }
  panel->setBrightness8(BRIGHTNESS_MAX / 4);
}

static void doOta(const String& version, const String& path) {
  if (version == otaFailedVersion && millis() - otaFailedAt < 10 * 60 * 1000) return;  // back off
  Serial.printf("ota: %s -> %s\n", FW_VERSION, version.c_str());
  led::resetScreen(screen);
  led::applyField(screen, "label", "UPDATING");
  led::applyField(screen, "headline", ("Firmware " + version).c_str());
  led::applyField(screen, "lines.0", "Please wait, don't unplug");
  renderer.render(canvas, screen, millis());
  panel->flipDMABuffer();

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
  if (!http.begin(FEED_URL)) return;
  http.addHeader("Authorization", "Bearer " DEVICE_TOKEN);
  http.addHeader("X-Device-Fw", FW_VERSION);
  http.addHeader("X-Device-Rssi", String(WiFi.RSSI()));
  http.addHeader("X-Device-Uptime", String(millis() / 1000));
  http.addHeader("X-Device-Heap", String(ESP.getFreeHeap()));
  if (otaStatus.length()) http.addHeader("X-Device-Ota", otaStatus);
#if PRESENCE_PIN >= 0
  http.addHeader("X-Device-Presence", presenceSeen ? "1" : "0");
#endif
  int code = http.GET();
  if (code == 200) {
    presenceSeen = false;
    lastFeedOk = millis();
    offline = false;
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
        panel->setBrightness8(uint8_t(constrain(b, 0, BRIGHTNESS_MAX)));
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

// ---- setup / loop -------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  Serial.printf("led-display firmware %s\n", FW_VERSION);

  // Start Wi-Fi before the panel: the panel's DMA buffers take most of the
  // internal RAM, and Wi-Fi fails to start if it comes second.
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

#if PRESENCE_PIN >= 0
  pinMode(PRESENCE_PIN, INPUT_PULLDOWN);
#endif

  HUB75_I2S_CFG cfg(PANEL_RES_X, PANEL_RES_Y, PANEL_CHAIN, kPins);
  cfg.double_buff = true;  // draw off-screen, then flip: no tearing while scrolling
  cfg.clkphase = false;
  panel = new MatrixPanel_I2S_DMA(cfg);
  if (!panel->begin()) Serial.println("panel: begin() failed (check PSRAM / pins)");
  panel->setBrightness8(BRIGHTNESS_MAX);
  panel->clearScreen();

  led::resetScreen(screen);
  led::applyField(screen, "label", "CONNECTING");
  led::applyField(screen, "headline", "Hello Fauldhouse");
  led::applyField(screen, "lines.0", WIFI_SSID);
  led::applyField(screen, "lines.1", "fw " FW_VERSION);

  // UK time with daylight saving
  configTzTime("GMT0BST,M3.5.0/1,M10.5.0", "pool.ntp.org", "time.google.com");
}

void loop() {
  static uint32_t lastPoll = 0, lastFrame = 0;
  uint32_t now = millis();

#if PRESENCE_PIN >= 0
  if (digitalRead(PRESENCE_PIN)) presenceSeen = true;  // latched until the next poll
#endif

  if (now - lastPoll > kPollMs || lastPoll == 0) {
    lastPoll = now;
    pollFeed();
    if (!offline && now > kOfflineMs && millis() - lastFeedOk > kOfflineMs) showOffline();
  }
  if (now - lastFrame >= 33) {  // ~30 fps
    lastFrame = now;
    updateClock();
    renderer.render(canvas, screen, now);
    panel->flipDMABuffer();
  }
}