// What is playing, the clock, the ringing alarm, and the bar on top of every menu.
#include <algorithm>
#include <ctime>

#include "app.h"

static std::string clock_text(time_t t) {
  tm m;
  localtime_r(&t, &m);
  return strf("%d:%02d", m.tm_hour, m.tm_min);
}
static bool clock_set() { return time(nullptr) > 1735689600; }
static std::string mmss(int s) { return s >= 3600 ? strf("%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : strf("%d:%02d", s / 60, s % 60); }

void App::draw_bar(Canvas& c, const std::string& title) {
  int x = 308;
  if (clock_set()) { std::string t = clock_text(time(nullptr)); x -= c.text_width(t, 15, true); c.text(x, 23, t, 15, theme::text, true); x -= 8; }
  if (bat_.present && bat_.on_battery) { x -= 18; c.icon(Icon::Battery, x, 9, 16, bat_.low ? theme::bad : theme::dim); x -= 6; if (bat_.percent >= 0) { std::string p = strf("%d%%", bat_.percent); x -= c.text_width(p, 12); c.text(x, 22, p, 12, theme::dim); x -= 6; } }
  if (cfg_.hardware && !online_) { x -= 18; c.icon(Icon::Wifi, x, 9, 16, theme::bad); x -= 6; }
  if (sleep_at_) { x -= 18; c.icon(Icon::Moon, x, 9, 16, theme::dim); x -= 6; }
  bool al = snooze_at_;
  for (auto& a : alarms_) al |= a.on;
  if (al) { x -= 18; c.icon(Icon::Alarm, x, 9, 16, theme::dim); x -= 6; }
  c.text(12, 23, title, 16, theme::dim, true, x - 18);
}

class NowScreen : public Screen {
 public:
  bool is_now() override { return true; }
  bool keep() override { return true; }
  bool animated() override { return moving_; }
  void draw(Canvas& c, App& a) override {
    moving_ = false;
    NowPlaying n = a.now();
    std::string key = n.title + "\n" + n.line2;
    if (key != key_) { key_ = key; since_ = mono_ms(); }
    if (n.playing) idle_ = mono_ms();
    if (!a.power_ || n.mode == Mode::None || (!n.playing && mono_ms() - std::max(idle_, a.last_input_) > 300000)) { clock(c, a); return; }
    a.draw_bar(c, n.source);
    const Image* im = a.image(n.image, 120);
    if (im && *im) c.image(*im, 12 + (120 - im->w) / 2, 44 + (120 - im->h) / 2, 8);
    else {
      c.round_rect(12, 44, 120, 120, 8, theme::panel);
      Icon i = n.mode == Mode::Radio ? Icon::Radio : n.mode == Mode::AirPlay ? Icon::AirPlay : n.mode == Mode::LineIn ? Icon::LineIn : n.mode == Mode::Blu ? Icon::Speaker : Icon::Music;
      c.icon(i, 42, 74, 60, theme::faint);
    }
    // Title and artist share the space beside the picture. What does not fit there is cut, except the title of a
    // song on the radio, which gets its own sliding line below.
    int y = 62;
    for (auto& l : c.wrap(n.title, 20, true, 166, 3)) { c.text(144, y, l, 20, theme::text, true, 168); y += 24; }
    if (n.mode != Mode::Radio) {
      for (auto& l : c.wrap(n.line2, 16, false, 166, 2)) { c.text(144, y + 2, l, 16, theme::dim, false, 168); y += 20; }
      if (y < 150 && !n.line3.empty()) c.text(144, y + 6, n.line3, 14, theme::faint, false, 168);
    } else if (!n.quality.empty()) c.text(144, 160, n.quality, 13, theme::faint, false, 168);
    if (!n.error.empty()) {
      y = 188;
      for (auto& l : c.wrap(n.error, 15, false, 296, 2)) { c.text(12, y, l, 15, theme::bad, false, 296); y += 19; }
      c.text(12, 230, "Play tries again", 14, theme::dim);
      return;
    }
    if (n.mode == Mode::Radio) {
      if (n.waiting && n.playing) { draw_spinner(c, 26, 192, 9); c.text(48, 198, n.line3, 16, theme::dim); moving_ = true; }
      else if (!n.playing) { c.icon(Icon::Pause, 14, 182, 20, theme::dim); c.text(44, 198, "Paused", 16, theme::dim); }
      else {
        // Artist and song, if the station sends them in the usual form
        size_t d = n.line2.find(" - ");
        std::string who = d == std::string::npos ? "" : n.line2.substr(0, d), what = d == std::string::npos ? n.line2 : n.line2.substr(d + 3);
        moving_ |= c.marquee(12, 194, what, 18, theme::text, true, 296, mono_ms() - since_, Align::Left);
        moving_ |= c.marquee(12, 218, who, 16, theme::dim, false, 296, mono_ms() - since_, Align::Left);
      }
      return;
    }
    if (n.total > 0) {
      c.round_rect(12, 184, 296, 5, 2, theme::line);
      c.round_rect(12, 184, std::max(5, (int)(296ll * n.secs / n.total)), 5, 2, theme::accent);
      c.text(12, 208, mmss(n.secs), 14, theme::dim);
      c.text(208, 208, mmss(n.total), 14, theme::dim, false, 100, Align::Right);
    }
    if (n.waiting) { draw_spinner(c, 160, 204, 8); moving_ = true; }
    else if (!n.playing) c.icon(Icon::Pause, 150, 196, 20, theme::text);
    if (!n.quality.empty()) c.text(12, 230, n.quality, 13, theme::faint, false, 296, Align::Center);
  }
  bool event(const Event& e, App& a) override {
    if (e.type != Event::Click) return false;
    if (e.key == Key::Ok) { if (a.mode_ == Mode::None) a.home(); else a.open_now_menu(); return true; }
    return false;
  }

 private:
  void clock(Canvas& c, App& a) {
    time_t t = time(nullptr);
    if (!clock_set()) {
      c.text(0, 130, a.online_ ? "Setting the clock" : "No network", 20, theme::dim, false, 320, Align::Center);
      return;
    }
    tm m;
    localtime_r(&t, &m);
    c.text(0, 136, clock_text(t), 104, theme::text, true, 320, Align::Center);
    static const char* days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
    static const char* months[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
    c.text(0, 174, strf("%s, %d %s", days[m.tm_wday % 7], m.tm_mday, months[m.tm_mon % 12]), 19, theme::dim, false, 320, Align::Center);
    time_t nx = a.snooze_at_;
    for (auto& al : a.alarms_) { time_t n = al.next(t); if (n && (!nx || n < nx)) nx = n; }
    if (nx && nx - t < 24 * 3600) {
      std::string s = clock_text(nx);
      int w = c.text_width(s, 16, true) + 24, x = 160 - w / 2;
      c.icon(Icon::Alarm, x, 199, 17, theme::accent);
      c.text(x + 24, 213, s, 16, theme::accent, true);
    }
    if (a.bat_.low) c.icon(Icon::Battery, 290, 12, 18, theme::bad);
  }
  bool moving_ = false;
  std::string key_;
  int64_t since_ = 0, idle_ = 0;
};
std::shared_ptr<Screen> make_now_screen() { return std::make_shared<NowScreen>(); }

class RingScreen : public Screen {
 public:
  void draw(Canvas& c, App& a) override {
    NowPlaying n = a.now();
    c.icon(Icon::Alarm, 146, 8, 28, theme::accent);
    c.text(0, 112, clock_text(time(nullptr)), 84, theme::text, true, 320, Align::Center);
    c.text(16, 142, n.mode == Mode::None ? "Alarm" : n.title, 18, theme::dim, false, 288, Align::Center);
    c.round_rect(16, 160, 288, 40, 10, theme::accent);
    c.text(16, 186, "Any button: 9 more minutes", 17, theme::on_accent, true, 288, Align::Center);
    c.text(0, 224, "Power button: off", 16, theme::text, false, 320, Align::Center);
  }
  bool event(const Event&, App&) override { return true; }
  bool keep() override { return true; }
};
std::shared_ptr<Screen> make_ring_screen() { return std::make_shared<RingScreen>(); }
