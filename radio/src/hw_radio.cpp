// The Radio's board: panel light, and the small controller that looks after light sensor and battery.
#include <algorithm>
#include <cstdlib>
#include <fcntl.h>
#include <unistd.h>

#include "hw.h"

static const char* kBl = "/sys/class/backlight/mxc_lcdc_bl.0/";
static void put(const std::string& path, long long v) {
  int fd = open(path.c_str(), O_WRONLY | O_CLOEXEC);
  if (fd < 0) return;
  std::string s = std::to_string(v) + "\n";
  if (write(fd, s.data(), s.size()) < 0) logf("board: cannot write %s", path.c_str());
  close(fd);
}
Board::Board() {
  std::string cpu = read_file("/proc/cpuinfo");
  size_t p = cpu.find("Revision");
  if (p != std::string::npos) rev_ = (int)strtol(cpu.c_str() + cpu.find(':', p) + 1, nullptr, 16) & 0xFFFF;
  for (const char* d : {"/sys/bus/i2c/devices/1-0010/", "/sys/devices/platform/i2c-adapter:i2c-1/1-0010/"})
    if (access((std::string(d) + "charger_state").c_str(), R_OK) == 0) { msp_ = d; break; }
  // The panel's light grows with the logarithm of these values; steps of 10 % look even. Boards from
  // revision 3 have a second, darker range for the night.
  table_.push_back({0, 0});
  for (int range = rev_ >= 3 || !rev_ ? 1 : 0; range >= 0; range--)
    for (int v = range ? 1 : rev_ >= 3 || !rev_ ? 33 : 1, at = v; v <= 256; v++)
      if (v == at || (v - at) * 10 >= at) { table_.push_back({range, v}); at = v; }
}
void Board::backlight(int level) {
  if (level < 0) level = 0;
  if (level > 100) level = 100;
  size_t i = level ? 1 + (level - 1) * (table_.size() - 2) / 99 : 0;
  if ((int)i == last_) return;
  last_ = (int)i;
  put(std::string(kBl) + "brightness", table_[i].second);
  put(std::string(kBl) + "bl_power", table_[i].first);
}
long Board::num(const char* n, long def) {
  if (msp_.empty()) return def;
  std::string s = trim(read_file(msp_ + n, 64));
  return s.empty() ? def : strtol(s.c_str(), nullptr, 10);
}
int Board::room_light() {
  long v = num("ambient", -1);
  if (v < 0) return -1;
  long dark = rev_ >= 7 ? 5000 : 90000;  // sensor from LiteOn or Toshiba; both count up in the dark
  return v >= dark ? 0 : (int)((dark - v) * 100 / dark);
}
Battery Board::battery() {
  Battery b;
  long s = num("charger_state", -1);
  if (s < 0 || s == 1) return b;
  b.present = true;
  b.on_battery = (s & 3) == 3;
  b.charging = s & 8;
  long c = num("battery_charge", 0), cap = num("battery_capacity", 0);
  if (cap > 0) b.percent = (int)std::min(100L, std::max(0L, c * 100 / cap));
  if (s == 2) b.percent = 100;
  b.low = b.on_battery && ((s & 32) || (b.percent >= 0 && b.percent < 10));
  return b;
}
void Board::set_wake_alarm(time_t t) {
  if (!msp_.empty()) put(msp_ + "alarm_time", t ? (long long)t : 4294967295ll);
}
