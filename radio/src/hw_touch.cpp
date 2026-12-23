// The Touch's board: panel light, light sensor, proximity sensor. It has no battery.
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fcntl.h>
#include <unistd.h>

#include "hw.h"

static const char* kLight = "/sys/bus/i2c/devices/0-0039/";
static const char* kNear = "/sys/bus/i2c/devices/0-0047/";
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
  // As the original sets them
  put(std::string(kLight) + "gain", 1);
  put(std::string(kLight) + "factor", 40);
  put(std::string(kNear) + "proximity_control", 1);
}
void Board::backlight(int level) {
  level = std::min(100, std::max(0, level));
  int v = (int)ceil(pow(level / 100.0, 1.38) * 255);
  if (v == last_) return;
  last_ = v;
  put("/sys/class/backlight/mxc_ipu_bl.0/brightness", v);
}
int Board::room_light() {
  std::string s = trim(read_file(std::string(kLight) + "lux", 64));
  if (s.empty()) return -1;
  double lux = atof(s.c_str());
  // In bright light the sensor's first channel is at its limit and the calculated value falls again.
  if (atoi(read_file(std::string(kLight) + "adc", 64).c_str()) >= 65535) lux = 500;
  // The eye judges light by its logarithm: 500 lux is a well lit room, 1 lux a candle.
  lux_ = std::min(500.0, std::max(0.0, lux));
  return (int)lrint(100 * log1p(lux_) / log1p(500));
}
Battery Board::battery() { return Battery(); }
void Board::set_wake_alarm(time_t) {}  // never off
