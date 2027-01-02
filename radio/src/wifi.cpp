#include "wifi.h"
#include "lang.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#include "device.h"
#include "net.h"
#include "process.h"

static const char* kIf = device::kWifi;
static const std::string kCtrl = std::string("/var/run/wpa_supplicant/") + device::kWifi;

std::string Wifi::ask(const std::string& cmd, int timeout) {
  int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
  if (fd < 0) fd = socket(AF_UNIX, SOCK_DGRAM, 0);
  if (fd < 0) return "";
  static std::atomic<int> serial{0};
  sockaddr_un me{}, to{};
  me.sun_family = to.sun_family = AF_UNIX;
  snprintf(me.sun_path, sizeof me.sun_path, "/tmp/sbradio-wpa-%d-%d", (int)getpid(), serial++);
  strncpy(to.sun_path, kCtrl.c_str(), sizeof to.sun_path - 1);
  std::string r;
  unlink(me.sun_path);
  if (!bind(fd, (sockaddr*)&me, sizeof me) && !connect(fd, (sockaddr*)&to, sizeof to) && send(fd, cmd.data(), cmd.size(), 0) == (ssize_t)cmd.size()) {
    pollfd p{fd, POLLIN, 0};
    std::vector<char> b(16384);
    ssize_t n;
    if (poll(&p, 1, timeout) > 0 && (n = recv(fd, b.data(), b.size(), 0)) > 0) r.assign(b.data(), n);
  }
  close(fd);
  unlink(me.sun_path);
  return r;
}
bool Wifi::available() { return starts_with(ask("PING"), "PONG"); }

static std::string unescape(const std::string& s) {
  std::string r;
  for (size_t i = 0; i < s.size(); i++) {
    if (s[i] != '\\' || i + 1 >= s.size()) { r += s[i]; continue; }
    char c = s[++i];
    if (c == 'x' && i + 2 < s.size()) { r += (char)strtol(s.substr(i + 1, 2).c_str(), nullptr, 16); i += 2; }
    else if (c == 'n') r += '\n';
    else if (c == 't') r += '\t';
    else if (c == 'e') r += '\033';
    else r += c;
  }
  return r;
}
std::vector<Network> Wifi::parse_scan(const std::string& res) {
  std::vector<Network> v;
  for (auto& l : split(res, '\n')) {
    auto f = split(l, '\t');
    if (f.size() < 5 || f[0].find(':') == std::string::npos) continue;
    Network n;
    n.ssid = unescape(f[4]);
    if (n.ssid.empty() || n.ssid[0] == '\0') continue;
    int lv = atoi(f[2].c_str());
    // This driver reports a signal-to-noise ratio, others dBm.
    n.signal = std::min(100, std::max(0, lv < 0 ? 2 * (lv + 100) : lv * 2));
    n.wep = f[3].find("WEP") != std::string::npos;
    n.secure = n.wep || f[3].find("WPA") != std::string::npos;
    n.wpa3_only = f[3].find("SAE") != std::string::npos && f[3].find("PSK") == std::string::npos;
    auto o = std::find_if(v.begin(), v.end(), [&](const Network& x) { return x.ssid == n.ssid; });
    if (o == v.end()) v.push_back(n);
    else if (o->signal < n.signal) *o = n;
  }
  std::stable_sort(v.begin(), v.end(), [](const Network& a, const Network& b) { return a.signal > b.signal; });
  return v;
}
std::vector<Network> Wifi::scan() {
  ask("SCAN");
  std::vector<Network> v;
  for (int i = 0; i < 6; i++) {
    sleep_ms(1000);
    v = parse_scan(ask("SCAN_RESULTS"));
    if (!v.empty() && i >= 2) break;
  }
  std::string known = ask("LIST_NETWORKS");
  for (auto& l : split(known, '\n')) {
    auto f = split(l, '\t');
    if (f.size() > 1) for (auto& n : v) if (n.ssid == unescape(f[1])) n.known = true;
  }
  return v;
}
std::string Wifi::current() {
  std::string s = ask("STATUS"), ssid;
  bool done = s.find("wpa_state=COMPLETED") != std::string::npos;
  for (auto& l : split(s, '\n')) if (starts_with(l, "ssid=")) ssid = unescape(l.substr(5));
  return done ? ssid : "";
}
int Wifi::signal() {
  for (auto& l : split(read_file("/proc/net/wireless", 4096), '\n')) {
    std::string t = trim(l);
    if (!starts_with(t, std::string(kIf) + ":")) continue;
    int st = 0;
    float link = 0;
    if (sscanf(t.c_str() + strlen(kIf) + 1, "%x %f", (unsigned*)&st, &link) == 2) return std::min(100, std::max(0, (int)(link * 2)));
  }
  return -1;
}
static std::string plain(std::string s) {
  for (auto& c : s) if (c == ' ' || c == '\t' || c == '\n') c = '_';
  return s;
}
std::string Wifi::edit_interfaces(const std::string& file, const std::string& iface, const std::string& name) {
  std::string out, section, net = plain(name), want = name.empty() ? iface : net;
  bool have = false;
  auto lines = split(file, '\n');
  while (!lines.empty() && trim(lines.back()).empty()) lines.pop_back();
  for (auto& l : lines) {
    auto w = split(l, ' ');
    if (w[0] == "auto" && w.size() > 1 && w[1] != "lo") continue;
    if (w[0] == "iface" && w.size() > 1 && w[1] == want) { have = true; out += "auto " + (name.empty() ? iface : iface + "=" + net) + "\n"; }
    out += l + "\n";
  }
  if (!have) out += "\nauto " + (name.empty() ? iface : iface + "=" + net) + "\niface " + want + " inet dhcp\n\tscript /etc/network/udhcpc_action\n";
  return out;
}
static std::string hex(const std::string& s) { std::string r; for (unsigned char c : s) r += strf("%02x", c); return r; }

std::string Wifi::join(const Network& n, const std::string& pw) {
  if (n.wpa3_only) return strf(tr("This network only accepts WPA3, which the %s's Wi-Fi hardware cannot do."), device::kShort);
  if (n.secure && !n.wep && !n.known && (pw.size() < 8 || pw.size() > 64)) return tr("A Wi-Fi password has at least 8 characters.");
  if (pw.find_first_of("\n\r") != std::string::npos) return tr("This password cannot be used.");
  std::string id, before;
  for (auto& l : split(ask("LIST_NETWORKS"), '\n')) {
    auto f = split(l, '\t');
    if (f.size() < 4) continue;
    if (f[3].find("CURRENT") != std::string::npos) before = f[0];
    if (unescape(f[1]) == n.ssid) id = f[0];
  }
  bool made = false;
  if (id.empty() || !pw.empty()) {
    id = trim(ask("ADD_NETWORK"));
    if (id.empty() || !isdigit((unsigned char)id[0])) return tr("The Wi-Fi hardware does not respond.");
    made = true;
    std::vector<std::string> set = {"ssid " + hex(n.ssid), "scan_ssid 1"};
    if (!n.secure) set.push_back("key_mgmt NONE");
    else if (n.wep) {
      bool h = (pw.size() == 10 || pw.size() == 26) && pw.find_first_not_of("0123456789abcdefABCDEF") == std::string::npos;
      set.insert(set.end(), {"key_mgmt NONE", "wep_key0 " + (h ? pw : "\"" + pw + "\"")});
    } else set.insert(set.end(), {"key_mgmt WPA-PSK", "psk " + (pw.size() == 64 ? pw : "\"" + pw + "\"")});
    for (auto& s : set)
      if (ask("SET_NETWORK " + id + " " + s) != "OK\n") { ask("REMOVE_NETWORK " + id); return tr("This password cannot be used."); }
  }
  ask("SELECT_NETWORK " + id);
  ask("REASSOCIATE");
  std::string fail;
  bool ok = false;
  for (int64_t end = mono_ms() + 20000; mono_ms() < end && !ok;) { sleep_ms(400); ok = current() == n.ssid; }
  if (!ok) fail = n.secure ? tr("Could not connect. Is the password right?") : tr("Could not connect.");
  else {
    // Forget older entries of the same network, then make it permanent.
    for (auto& l : split(ask("LIST_NETWORKS"), '\n')) {
      auto f = split(l, '\t');
      if (made && f.size() > 1 && f[0] != id && unescape(f[1]) == n.ssid) ask("REMOVE_NETWORK " + f[0]);
    }
    ask("ENABLE_NETWORK all");
    ask("SAVE_CONFIG");
    std::string file = read_file("/etc/network/interfaces");
    if (!file.empty()) write_file_atomic("/etc/network/interfaces", edit_interfaces(file, kIf, n.ssid));
    run_program({"/sbin/ifdown", "-f", "eth0"}, 8000);
    run_program({"/sbin/ifdown", "-f", kIf}, 8000);
    run_program({"/sbin/ifup", std::string(kIf) + "=" + plain(n.ssid)}, 20000);
    for (int64_t end = mono_ms() + 15000; mono_ms() < end;) {
      for (auto& i : interfaces()) if (i.name == kIf && i.addr && i.addr >> 16 != 0xA9FE) return "";
      sleep_ms(300);
    }
    return tr("Connected, but the router gave no address.");
  }
  if (made) ask("REMOVE_NETWORK " + id);
  if (!before.empty()) { ask("SELECT_NETWORK " + before); ask("ENABLE_NETWORK all"); }
  return fail;
}
std::string Wifi::use_cable() {
  std::string file = read_file("/etc/network/interfaces");
  if (!file.empty()) write_file_atomic("/etc/network/interfaces", edit_interfaces(file, "eth0", ""));
  run_program({"/sbin/ifdown", "-f", kIf}, 8000);
  ask("DISCONNECT");
  run_program({"/sbin/ifdown", "-f", "eth0"}, 8000);
  run_program({"/sbin/ifup", "eth0"}, 20000);
  for (int64_t end = mono_ms() + 12000; mono_ms() < end;) {
    for (auto& i : interfaces()) if (i.name == "eth0" && i.addr && i.addr >> 16 != 0xA9FE) return "";
    sleep_ms(300);
  }
  return tr("No network on the cable.");
}
