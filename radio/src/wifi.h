// Network set-up. Works through the wpa_supplicant and the configuration files of the original firmware, so
// that a network entered here also works there, and the other way round.
#pragma once
#include "util.h"

struct Network { std::string ssid; int signal = 0; bool secure = false, wep = false, wpa3_only = false, known = false; };

class Wifi {
 public:
  bool available();
  std::vector<Network> scan();
  // Blocks for up to 40 seconds. Returns an empty string, or what went wrong in words for the user.
  std::string join(const Network& n, const std::string& password);
  std::string use_cable();
  std::string current();  // SSID, "" when not connected
  int signal();           // 0..100, -1 when not on Wi-Fi
  static std::vector<Network> parse_scan(const std::string& results);
  // The interfaces file with `name` as the only network that starts on its own.
  static std::string edit_interfaces(const std::string& file, const std::string& iface, const std::string& name);
 private:
  std::string ask(const std::string& cmd, int timeout_ms = 3000);
};
