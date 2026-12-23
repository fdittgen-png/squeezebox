#include "hw.h"

#include <algorithm>
#include <cstdlib>
#include <dirent.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/rtc.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/time.h>
#include <unistd.h>

namespace {
constexpr int kHoldMs = 800, kIrHoldMs = 900, kIrUpMs = 160, kIrRepeatMs = 250;
}

Key InputLogic::from_code(int c) {
  switch (c) {
    case KEY_PLAY: return Key::Play;
    case KEY_PLAYPAUSE: return Key::Pause;
    case KEY_PREVIOUSSONG: return Key::Prev;
    case KEY_NEXTSONG: return Key::Next;
    case KEY_LEFT: return Key::Back;
    case KEY_HOME: return Key::Home;
    case KEY_KPPLUS: return Key::Add;
    case KEY_SLEEP: return Key::Alarm;
    case KEY_POWER: return Key::Power;
    case KEY_MUTE: return Key::Mute;    // volume knob pushed
    case KEY_RIGHT: return Key::Ok;     // navigation knob pushed
  }
  if (c >= KEY_F1 && c <= KEY_F6) return (Key)((int)Key::Preset1 + c - KEY_F1);
  return Key::None;
}
Key InputLogic::from_ir(uint32_t c) {
  if (c >> 16 != 0x7689) return Key::None;
  static const struct { uint16_t c; Key k; } t[] = {
      {0xe01f, Key::Up}, {0xb04f, Key::Down}, {0x906f, Key::Left}, {0xd02f, Key::Right}, {0x22dd, Key::Home}, {0x10ef, Key::Play},
      {0x20df, Key::Pause}, {0x609f, Key::Add}, {0xc03f, Key::Prev}, {0xa05f, Key::Next}, {0x807f, Key::VolUp}, {0x00ff, Key::VolDown},
      {0xc43b, Key::Mute}, {0x9867, Key::D0}, {0xf00f, Key::D1}, {0x08f7, Key::D2}, {0x8877, Key::D3}, {0x48b7, Key::D4}, {0xc837, Key::D5},
      {0x28d7, Key::D6}, {0xa857, Key::D7}, {0x6897, Key::D8}, {0xe817, Key::D9}, {0xb847, Key::Sleep}, {0x40bf, Key::Power},
      {0x58a7, Key::Search}, {0x708f, Key::Browse}, {0xd827, Key::Shuffle}, {0x38c7, Key::Repeat}, {0x18e7, Key::Favorites},
      {0x7887, Key::NowPlaying}, {0xf807, Key::Size}, {0x04fb, Key::Brightness}};
  for (auto& e : t) if (e.c == (c & 0xFFFF)) return e.k;
  return Key::None;
}
static bool repeats(Key k) { return k == Key::Up || k == Key::Down || k == Key::VolUp || k == Key::VolDown; }

void InputLogic::raw(int type, int code, int value, int64_t now) {
  if (type == EV_KEY && value != 2) {
    Key k = from_code(code);
    if (k == Key::None) return;
    if (value) {
      key_ = k; down_ = now; held_ = false;
      out.push_back({Event::Press, k});
    } else if (k == key_) {
      if (!held_) out.push_back({Event::Click, k});
      key_ = Key::None;
    }
  } else if (type == EV_REL && code == REL_WHEEL) out.push_back({Event::Turn, Key::None, -value});
  else if (type == EV_REL && code == REL_MISC) out.push_back({Event::Volume, Key::None, -value});
  else if (type == EV_SW && code == 1) out.push_back({Event::Click, Key::Power, 0, true});
  else if (type == EV_MSC && code == MSC_RAW) {
    if (value == 0) {  // repeat code
      if (ir_ != Key::None) ir_last_ = now;
      return;
    }
    Key k = from_ir((uint32_t)value);
    if (k != Key::None && k == ir_ && now - ir_last_ < kIrUpMs) { ir_last_ = now; return; }
    if (ir_ != Key::None && !ir_held_ && !repeats(ir_)) out.push_back({Event::Click, ir_, 0, true});
    ir_ = k;
    ir_down_ = ir_last_ = ir_rep_ = now;
    ir_held_ = false;
    if (k != Key::None) out.push_back({repeats(k) ? Event::Click : Event::Press, k, 0, true});
  }
}
void InputLogic::tick(int64_t now) {
  if (key_ != Key::None && !held_ && now - down_ >= kHoldMs) { held_ = true; out.push_back({Event::Hold, key_}); }
  if (ir_ == Key::None) return;
  if (now - ir_last_ >= kIrUpMs) {
    if (!ir_held_ && !repeats(ir_)) out.push_back({Event::Click, ir_, 0, true});
    ir_ = Key::None;
  } else if (repeats(ir_)) {
    int64_t gap = now - ir_down_ > 2500 ? kIrRepeatMs / 4 : kIrRepeatMs / 2;
    if (now - ir_down_ > 400 && now - ir_rep_ >= gap) { ir_rep_ = now; out.push_back({Event::Click, ir_, 0, true}); }
  } else if (!ir_held_ && now - ir_down_ >= kIrHoldMs) { ir_held_ = true; out.push_back({Event::Hold, ir_, 0, true}); }
}

Input::~Input() {
  stop_ = true;
  if (th_.joinable()) th_.join();
}
void Input::start(Fn fn, const std::string& dir) {
  fn_ = std::move(fn);
  std::vector<int> fds;
  for (int i = 0; i < 8; i++) {
    int fd = open((dir + "/event" + std::to_string(i)).c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) continue;
    char name[64] = "";
    ioctl(fd, EVIOCGNAME(sizeof name), name);
    logf("input: event%d is \"%s\"", i, name);
    fds.push_back(fd);
  }
  th_ = std::thread([this, fds] { run(fds); });
}
void Input::run(std::vector<int> fds) {
  // The kernel's event has a time stamp of two machine words in front, whatever this C library thinks.
  struct Raw { long t[2]; uint16_t type, code; int32_t value; } e[16];
  InputLogic lg;
  std::vector<pollfd> p;
  for (int f : fds) p.push_back({f, POLLIN, 0});
  while (!stop_) {
    poll(p.data(), p.size(), lg.busy() ? 30 : 500);
    for (auto& q : p) {
      ssize_t n;
      while ((q.revents & POLLIN) && (n = read(q.fd, e, sizeof e)) > 0)
        for (int i = 0; i < n / (int)sizeof e[0]; i++) lg.raw(e[i].type, e[i].code, e[i].value, mono_ms());
    }
    lg.tick(mono_ms());
    for (auto& ev : lg.out) fn_(ev);
    lg.out.clear();
  }
  for (int f : fds) close(f);
}

// ---- Board ----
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
void Board::set_clock(int64_t ms) {
  timespec ts{(time_t)(ms / 1000), (long)(ms % 1000) * 1000000};
  if (clock_settime(CLOCK_REALTIME, &ts)) { logf("clock: cannot set"); return; }
  int fd = open("/dev/rtc0", O_WRONLY | O_CLOEXEC);
  if (fd < 0) fd = open("/dev/rtc", O_WRONLY | O_CLOEXEC);
  if (fd < 0) return;
  tm g;
  gmtime_r(&ts.tv_sec, &g);
  rtc_time r{g.tm_sec, g.tm_min, g.tm_hour, g.tm_mday, g.tm_mon, g.tm_year, 0, 0, 0};
  ioctl(fd, RTC_SET_TIME, &r);
  close(fd);
}
