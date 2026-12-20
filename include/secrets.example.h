// Copy this file to secrets.h (which git ignores) and fill it in.
#pragma once
#define WIFI_SSID "your-wifi"
#define WIFI_PASSWORD "your-wifi-password"
// The Pi's JSON feed, and the device token the Pi gives you:
//   ssh pihole 'sudo led-display device-token'
#define FEED_URL "http://192.168.1.3:8000/screen"
#define DEVICE_TOKEN "paste-the-device-token-here"