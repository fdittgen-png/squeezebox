#include "hw.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>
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
  else if (type == EV_SW && code == SW_TABLET_MODE) {
    // The Radio reports its remote control's lid here, the Touch its proximity sensor.
    if (!device::kTouch) out.push_back({Event::Click, Key::Power, 0, true});
    else if (value) out.push_back({Event::Near});
  }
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

// ---- Touch ----
void TouchLogic::raw(int type, int code, int value, int64_t now) {
  if (type == EV_ABS && code == ABS_X) ax_ = value;
  else if (type == EV_ABS && code == ABS_Y) ay_ = value;
  else if (type == EV_ABS && code == ABS_MISC) fingers_ = value;
  else if (type == EV_SYN && code == SYN_REPORT) sync(now);
}
void TouchLogic::sync(int64_t now) {
  // The panel is mounted upside down against the controller.
  auto px = [](int v, int max, int size) { return std::min(size - 1, std::max(0, size - 1 - (int)((int64_t)v * size / (max + 1)))); };
  if (fingers_ <= 0) {
    if (!down_) return;
    down_ = false;
    Event u{Event::Up};
    u.x = x_; u.y = y_;
    if (!moved_ && !long_) { Event t = u; t.type = Event::Tap; out.push_back(t); }
    // The speed at the end comes from the last tenth of a second, a finger that rested first has none.
    if (moved_ && trail_.size() > 1 && now - trail_.back().t < 60) {
      int64_t dt = trail_.back().t - trail_.front().t;
      if (dt > 0) { u.dx = (int)((trail_.back().x - trail_.front().x) * 1000 / dt); u.dy = (int)((trail_.back().y - trail_.front().y) * 1000 / dt); }
    }
    out.push_back(u);
    return;
  }
  int x = px(ax_, mx_, w_), y = px(ay_, my_, h_);
  if (!down_) {
    down_ = true;
    moved_ = long_ = false;
    x_ = x0_ = x; y_ = y0_ = y;
    lx_ = ax_; ly_ = ay_;
    t0_ = now;
    trail_.assign(1, {now, x, y});
    Event e{Event::Down};
    e.x = x; e.y = y;
    out.push_back(e);
    return;
  }
  // The reported position trembles by about a pixel.
  if (std::abs(ax_ - lx_) * (int64_t)w_ * 10 < 7 * (int64_t)mx_ && std::abs(ay_ - ly_) * (int64_t)h_ * 10 < 7 * (int64_t)my_) return;
  lx_ = ax_; ly_ = ay_;
  while (trail_.size() > 1 && now - trail_.front().t > 100) trail_.erase(trail_.begin());
  trail_.push_back({now, x, y});
  if (!moved_) {
    if (std::abs(x - x0_) < 9 && std::abs(y - y0_) < 9) return;  // a tap may slip a little
    moved_ = true;
  }
  if (x == x_ && y == y_) return;
  Event e{Event::Drag};
  e.x = x; e.y = y;
  e.dx = x - x_; e.dy = y - y_;
  x_ = x; y_ = y;
  out.push_back(e);
}
void TouchLogic::tick(int64_t now) {
  if (!down_ || moved_ || long_ || now - t0_ < 700) return;
  long_ = true;
  Event e{Event::Long};
  e.x = x_; e.y = y_;
  out.push_back(e);
}

Input::~Input() {
  stop_ = true;
  if (th_.joinable()) th_.join();
}
void Input::start(Fn fn, const std::string& dir) {
  fn_ = std::move(fn);
  std::vector<int> fds;
  int touch = -1, max_x = 1, max_y = 1;
  for (int i = 0; i < 8; i++) {
    int fd = open((dir + "/event" + std::to_string(i)).c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) continue;
    char name[64] = "";
    ioctl(fd, EVIOCGNAME(sizeof name), name);
    logf("input: event%d is \"%s\"", i, name);
    fds.push_back(fd);
    if (device::kTouch && strstr(name, "ClearPad")) {
      input_absinfo x{}, y{};
      if (ioctl(fd, EVIOCGABS(ABS_X), &x) >= 0 && ioctl(fd, EVIOCGABS(ABS_Y), &y) >= 0 && x.maximum > 0 && y.maximum > 0) { touch = fd; max_x = x.maximum; max_y = y.maximum; }
    }
  }
  if (device::kTouch && touch < 0) logf("input: no touch screen");
  th_ = std::thread([=, this] { run(fds, touch, max_x, max_y); });
}
void Input::run(std::vector<int> fds, int touch, int max_x, int max_y) {
  // The kernel's event has a time stamp of two machine words in front, whatever this C library thinks.
  struct Raw { long t[2]; uint16_t type, code; int32_t value; } e[16];
  InputLogic lg;
  TouchLogic tl(max_x, max_y, device::kWidth, device::kHeight);
  std::vector<pollfd> p;
  for (int f : fds) p.push_back({f, POLLIN, 0});
  while (!stop_) {
    poll(p.data(), p.size(), lg.busy() || tl.busy() ? 30 : 500);
    for (auto& q : p) {
      ssize_t n;
      while ((q.revents & POLLIN) && (n = read(q.fd, e, sizeof e)) > 0)
        for (int i = 0; i < n / (int)sizeof e[0]; i++) {
          if (q.fd == touch) tl.raw(e[i].type, e[i].code, e[i].value, mono_ms());
          else lg.raw(e[i].type, e[i].code, e[i].value, mono_ms());
        }
      if (q.revents & (POLLERR | POLLHUP | POLLNVAL)) q.fd = -1;
    }
    lg.tick(mono_ms());
    tl.tick(mono_ms());
    for (auto* o : {&lg.out, &tl.out}) {
      for (auto& ev : *o) fn_(ev);
      o->clear();
    }
  }
  for (int f : fds) close(f);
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
