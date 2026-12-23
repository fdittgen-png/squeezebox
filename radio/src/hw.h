// The Radio's own hardware: buttons, knobs, remote control, light sensor, backlight, battery, clock chip.
#pragma once
#include <thread>

#include "util.h"

enum class Key {
  None, Play, Pause, Prev, Next, Back, Home, Add, Alarm, Power, Mute, Ok,
  Preset1, Preset2, Preset3, Preset4, Preset5, Preset6,
  Up, Down, Left, Right, VolUp, VolDown,             // remote control only
  D0, D1, D2, D3, D4, D5, D6, D7, D8, D9,
  Search, Favorites, NowPlaying, Browse, Sleep, Shuffle, Repeat, Brightness, Size
};
struct Event {
  enum Type { Press, Click, Hold, Turn, Volume } type;  // Click: released before it became a Hold
  Key key = Key::None;
  int delta = 0;       // Turn: + is clockwise. Volume: + is louder.
  bool remote = false;
};

// Turns raw kernel events into the above. No device access, so it can be tested.
class InputLogic {
 public:
  void raw(int type, int code, int value, int64_t now);
  void tick(int64_t now);  // call at least every 50 ms while busy()
  bool busy() const { return key_ != Key::None || ir_ != Key::None; }
  std::vector<Event> out;
  static Key from_code(int code);
  static Key from_ir(uint32_t code);

 private:
  Key key_ = Key::None, ir_ = Key::None;
  int64_t down_ = 0, ir_down_ = 0, ir_last_ = 0, ir_rep_ = 0;
  bool held_ = false, ir_held_ = false;
};

class Input {
 public:
  using Fn = std::function<void(const Event&)>;
  ~Input();
  void start(Fn fn, const std::string& dir = "/dev/input");
 private:
  void run(std::vector<int> fds);
  Fn fn_;
  std::atomic<bool> stop_{false};
  std::thread th_;
};

struct Battery {
  bool present = false, on_battery = false, charging = false, low = false;
  int percent = -1;
};

class Board {
 public:
  Board();
  int revision() const { return rev_; }
  int wifi_iface_rev9() const { return rev_ >= 9; }
  // 0 dark .. 100. Smooth ramps are the caller's business, the scale itself is perceptually even.
  void backlight(int level);
  int room_light();  // 0 dark .. 100 bright, -1 without a sensor
  Battery battery();
  void set_wake_alarm(time_t t);  // 0 clears it; the clock chip then switches a sleeping Radio on
  static void set_clock(int64_t epoch_ms);  // system clock and clock chip
 private:
  long num(const char* name, long def);
  std::string msp_;
  int rev_ = 0, last_ = -1;
  std::vector<std::pair<int, int>> table_;  // bl_power, brightness
};
