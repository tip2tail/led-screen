#include "wifi_setup.h"

#include <ArduinoJson.h>
#include <DNSServer.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>

#include "secrets.h"
#include "setup_page.h"

namespace wifisetup {

const char* const kHotspot = "LED-Display";
static const IPAddress kAddress(192, 168, 4, 1);
static const uint32_t kIdleMs = 10 * 60 * 1000;  // nobody using the page: back to normal
static const uint32_t kTryMs = 20000;
static const uint32_t kGoodbyeMs = 10000;        // time for the page to show the result

// ---- saved settings (flash) ------------------------------------------------------
static void load(String& name, String& pass) {
  Preferences p;
  if (p.begin("wifi", true)) {
    String net = p.getString("net", "");
    p.end();
    int split = net.indexOf('\n');
    if (split > 0) {
      name = net.substring(0, split);
      pass = net.substring(split + 1);
      return;
    }
  }
  name = WIFI_SSID;
  pass = WIFI_PASSWORD;
}

static bool save(const String& name, const String& pass) {
  Preferences p;
  if (!p.begin("wifi", false)) return false;
  // One entry, so a power cut can't leave the new name with the old password.
  String net = name + "\n" + pass;
  bool ok = p.putString("net", net) == net.length();
  p.end();
  return ok;
}

String ssid() {
  String name, pass;
  load(name, pass);
  return name;
}

void join() {
  String name, pass;
  load(name, pass);
  WiFi.begin(name.c_str(), pass.length() ? pass.c_str() : nullptr);
}

String hotspotPassword() {
  Preferences p;
  p.begin("wifi", false);
  String s = p.getString("hotspot", "");
  if (s.length() != 8) {
    char b[9];
    snprintf(b, sizeof b, "%08lu", (unsigned long)(esp_random() % 100000000UL));
    s = b;
    p.putString("hotspot", s);
  }
  p.end();
  return s;
}

void requestAtNextBoot() {
  Preferences p;
  p.begin("wifi", false);
  p.putBool("setup", true);
  p.end();
}

bool requested() {
  Preferences p;
  if (!p.begin("wifi", false)) return false;
  bool on = p.getBool("setup", false);
  if (on) p.remove("setup");  // once only: the next restart is a normal one
  p.end();
  return on;
}

// ---- setup mode --------------------------------------------------------------------
static WebServer server(80);
static DNSServer dns;
static String origin;         // http://pi:8000, to check the new network reaches the Pi
static Stage stage = Stage::Waiting;
static String newSsid, newPass, message;
static uint32_t lastUse = 0, tryAt = 0, doneAt = 0;
static volatile uint8_t failReason = 0;
static String networks = "[]";
static bool scanning = false;

static void startScan() {
  if (scanning || stage == Stage::Trying) return;
  scanning = WiFi.scanNetworks(true) == WIFI_SCAN_RUNNING;
}

static void collectScan() {
  if (!scanning) return;
  int n = WiFi.scanComplete();
  if (n == WIFI_SCAN_RUNNING) return;
  scanning = false;
  if (n < 0) return;
  JsonDocument doc;
  JsonArray list = doc.to<JsonArray>();
  for (int i = 0; i < n; i++) {
    String name = WiFi.SSID(i);
    if (!name.length() || WiFi.encryptionType(i) == WIFI_AUTH_WPA2_ENTERPRISE) continue;
    bool seen = false;  // several access points, one network: keep the strongest
    for (JsonObject o : list)
      if (o["ssid"] == name) {
        seen = true;
        if (WiFi.RSSI(i) > o["rssi"].as<int>()) o["rssi"] = WiFi.RSSI(i);
      }
    if (seen) continue;
    JsonObject o = list.add<JsonObject>();
    o["ssid"] = name;
    o["rssi"] = WiFi.RSSI(i);
    o["open"] = WiFi.encryptionType(i) == WIFI_AUTH_OPEN;
  }
  networks = "";
  serializeJson(doc, networks);
  WiFi.scanDelete();
}

static void sendJson(int code, const String& body) {
  server.sendHeader("Cache-Control", "no-store");
  server.send(code, "application/json", body);
}

static void sendStatus() {
  static const char* const names[] = {"waiting", "waiting", "trying", "failed", "saved"};
  JsonDocument doc;
  doc["stage"] = names[int(stage)];
  doc["message"] = message;
  doc["current"] = ssid();
  doc["scanning"] = scanning;
  doc["networks"] = serialized(networks);
  String out;
  serializeJson(doc, out);
  sendJson(200, out);
}

static void startTrying() {
  String name = server.arg("ssid"), pass = server.arg("pass");
  if (stage == Stage::Trying || stage == Stage::Saved) return sendJson(409, "{\"error\":\"Already joining a network\"}");
  if (!name.length() || name.length() > 32 || name.indexOf('\n') >= 0) return sendJson(400, "{\"error\":\"Pick a network first\"}");
  if (pass.length() && (pass.length() < 8 || pass.length() > 63))
    return sendJson(400, "{\"error\":\"Wi-Fi passwords are 8 to 63 characters long\"}");
  newSsid = name;
  newPass = pass;
  message = "";
  failReason = 0;
  stage = Stage::Trying;
  tryAt = millis();
  sendJson(200, "{\"ok\":true}");  // answer first: joining can move the hotspot to another channel
}

static void finishTrying() {
  uint32_t now = millis();
  static bool started = false;
  if (!started) {
    if (scanning || now - tryAt < 300) return;  // finish looking, and let the answer reach the phone
    started = true;
    tryAt = now;
    failReason = 0;
    WiFi.begin(newSsid.c_str(), newPass.length() ? newPass.c_str() : nullptr);
    return;
  }
  if (WiFi.status() == WL_CONNECTED) {
    started = false;
    if (!save(newSsid, newPass)) {
      WiFi.disconnect();
      stage = Stage::Failed;
      message = "The board couldn't save it. Try again.";
      return;
    }
    HTTPClient http;  // is the Pi reachable from there?
    http.setConnectTimeout(3000);
    http.setTimeout(3000);
    bool pi = http.begin(origin + "/healthz") && http.GET() == 200;
    http.end();
    message = pi ? "Joined, and the Pi answers. The display is restarting."
                 : "Joined and saved, but the Pi at " + origin.substring(7) + " doesn't answer from this network.";
    stage = Stage::Saved;
    doneAt = millis();
    newPass = "";
    return;
  }
  uint8_t why = failReason;
  bool badPassword = why == WIFI_REASON_AUTH_FAIL || why == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT || why == WIFI_REASON_HANDSHAKE_TIMEOUT;
  if (now - tryAt > (badPassword ? 8000 : kTryMs)) {
    started = false;
    WiFi.disconnect();
    message = badPassword ? "The password doesn't look right."
              : why == WIFI_REASON_NO_AP_FOUND ? "That network can't be found. The board only uses 2.4 GHz Wi-Fi."
                                               : "Couldn't join that network.";
    message += " Nothing has been changed.";
    stage = Stage::Failed;
    newPass = "";
    lastUse = now;
  }
}

void begin(const String& piOrigin) {
  origin = piOrigin;
  WiFi.persistent(false);
  WiFi.mode(WIFI_AP_STA);
  WiFi.setAutoReconnect(false);
  WiFi.onEvent([](arduino_event_id_t, arduino_event_info_t info) { failReason = info.wifi_sta_disconnected.reason; },
               ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.softAPConfig(kAddress, kAddress, IPAddress(255, 255, 255, 0));
  bool up = WiFi.softAP(kHotspot, hotspotPassword().c_str(), 1, 0, 4);
  Serial.printf("wifi setup: hotspot %s %s, password %s, http://192.168.4.1/\n", kHotspot, up ? "up" : "FAILED",
                hotspotPassword().c_str());
  dns.start(53, "*", kAddress);  // every name leads here, so phones pop the page up by themselves

  server.on("/", HTTP_GET, [] {
    lastUse = millis();
    server.sendHeader("Cache-Control", "no-store");
    server.send_P(200, "text/html; charset=utf-8", kSetupPage);
  });
  server.on("/status", HTTP_GET, sendStatus);
  server.on("/scan", HTTP_POST, [] { lastUse = millis(); startScan(); sendJson(200, "{\"ok\":true}"); });
  server.on("/join", HTTP_POST, [] { lastUse = millis(); startTrying(); });
  server.on("/cancel", HTTP_POST, [] {
    if (stage == Stage::Trying || stage == Stage::Saved) return sendJson(409, "{\"error\":\"Already joining a network\"}");
    sendJson(200, "{\"ok\":true}");
    delay(500);
    ESP.restart();
  });
  server.onNotFound([] {
    server.sendHeader("Location", "http://192.168.4.1/");
    server.send(302, "text/plain", "");
  });
  server.begin();
  lastUse = millis();
  startScan();
}

Stage loop(uint32_t now) {
  dns.processNextRequest();
  server.handleClient();
  collectScan();
  if (stage == Stage::Trying) finishTrying();
  if (stage == Stage::Saved && millis() - doneAt > kGoodbyeMs) ESP.restart();
  if (stage != Stage::Trying && stage != Stage::Saved && int32_t(now - lastUse) > int32_t(kIdleMs)) {
    Serial.println("wifi setup: timed out, back to normal");
    ESP.restart();
  }
  if (stage == Stage::Waiting && WiFi.softAPgetStationNum()) return Stage::PhoneJoined;
  return stage;
}

String tryingSsid() { return newSsid; }

}  // namespace wifisetup
