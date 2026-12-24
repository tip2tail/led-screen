// Wi-Fi settings saved on the board, and the setup hotspot for changing them.
//
// Holding the case button for 10 s restarts the board into setup mode: it opens
// its own hotspot with a page to pick a network. Nothing saved is touched until
// the new network has actually been joined, so cancelling, a wrong password, a
// timeout or a power cut all leave the board on the network it had.
#pragma once
#include <Arduino.h>

namespace wifisetup {

// ---- normal running
String ssid();        // the network in use: the saved one, else WIFI_SSID from secrets.h
void join();          // start joining it
void watch(uint32_t now);  // call often: tries again if the board has been off Wi-Fi for a while
enum class Problem : uint8_t { None, NotFound, Password };
Problem problem();    // why it isn't connected, if the router or the search said so
String hotspotPassword();  // made up once per board, then kept, so phones can remember it
extern const char* const kHotspot;

// ---- setup mode
void requestAtNextBoot();
bool requested();     // true once after requestAtNextBoot(): call at boot, before the panel starts
void begin(const String& piOrigin);  // open the hotspot (before the panel: both want internal RAM)

enum class Stage : uint8_t { Waiting, PhoneJoined, Trying, Failed, Saved };
Stage loop(uint32_t now);  // serve the page; restarts the board when finished or timed out
String tryingSsid();

}  // namespace wifisetup
