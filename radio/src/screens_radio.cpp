// What is playing, the clock, the ringing alarm, and the bar on top of every menu.
#include <algorithm>
#include <ctime>

#include "app.h"

static std::string clock_text(time_t t) {
  tm m;
  localtime_r(&t, &m);
  return strf("%d:%02d", m.tm_hour, m.tm_min);
}
static bool clock_set() { return time(nullptr) > kClockValid; }
static std::string mmss(int s) { return s >= 3600 ? strf("%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : strf("%d:%02d", s / 60, s % 60); }

void App::draw_bar(Canvas& c, const std::string& title, Icon icon, const std::string& logo) {
  int x = 308;
  if (clock_set()) { std::string t = clock_text(time(nullptr)); x -= c.text_width(t, 15, true); c.text(x, 23, t, 15, theme::text, true); x -= 8; }
  if (bat_.present && bat_.on_battery) { x -= 18; c.icon(Icon::Battery, x, 9, 16, bat_.low ? theme::bad : theme::dim); x -= 6; if (bat_.percent >= 0) { std::string p = strf("%d%%", bat_.percent); x -= c.text_width(p, 12); c.text(x, 22, p, 12, theme::dim); x -= 6; } }
  if (!online_) { x -= 18; c.icon(Icon::Wifi, x, 9, 16, theme::bad); x -= 6; }
  if (sleep_.on()) { x -= 18; c.icon(Icon::Moon, x, 9, 16, theme::dim); x -= 6; }
  if (clock_.set()) { x -= 18; c.icon(Icon::Alarm, x, 9, 16, theme::dim); x -= 6; }
  int left = icon == Icon::Count ? 12 : 36;
  const Image* im = logo.empty() ? nullptr : image(logo, 18);
  if (im && *im) c.image(*im, 12, 8, 4);
  else if (left > 12) c.icon(icon, 12, 8, 18, theme::dim);
  c.text(left, 23, title, 16, theme::dim, true, x - left - 6);
}

class NowScreen : public Screen {
 public:
  bool is_now() override { return true; }
  bool keep() override { return true; }
  bool animated() override { return moving_; }
  void draw(Canvas& c, App& a) override {
    moving_ = false;
    NowPlaying n = a.now();
    if (n.playing) idle_ = mono_ms();
    if (!a.power() || n.mode == Mode::None || (!n.playing && mono_ms() - std::max(idle_, a.last_input()) > 300000)) { clock(c, a); return; }
    Icon i = n.mode == Mode::Radio ? Icon::Radio : n.mode == Mode::AirPlay ? Icon::AirPlay : n.mode == Mode::LineIn ? Icon::LineIn : n.mode == Mode::Blu ? Icon::Speaker : Icon::Music;
    // A station: its name goes to the bar, and the song has the place beside the picture.
    const bool radio = n.mode == Mode::Radio && n.error.empty();
    const std::string state = n.line3;
    if (radio) {
      if (n.playing && !n.waiting && !n.line2.empty()) {
        size_t d = n.line2.find(" - ");  // artist and song, if the station sends them in the usual form
        n.source = n.title;
        n.title = d == std::string::npos ? n.line2 : n.line2.substr(d + 3);
        n.line2 = d == std::string::npos ? "" : n.line2.substr(0, d);
      } else n.line2 = "";
      n.line3 = "";
    }
    a.draw_bar(c, n.source, i, n.logo);
    // The line with the format can be left out. The song then gets its room: a larger picture, and the bar further down.
    if (!a.store().geti("format", 0) || n.mode == Mode::AirPlay) n.quality.clear();
    const int size = !radio && (!n.quality.empty() || !n.error.empty()) ? 120 : 140, tx = size + 24, tw = 308 - tx - 2, bar = size == 140 ? 206 : 184;
    const Image* im = a.image(n.image, size);
    if (im && *im && im->w != im->h) c.round_rect(12, 44, size, size, 8, theme::panel);  // a wide logo stands on a square
    if (im && *im) c.image(*im, 12 + (size - im->w) / 2, 44 + (size - im->h) / 2, 8);
    else {
      c.round_rect(12, 44, size, size, 8, theme::panel);
      c.icon(i, 12 + size / 2 - 30, 14 + size / 2, 60, theme::faint);
    }
    // Title and artist share the space beside the picture. A long title or word gets smaller letters and a fourth line.
    int y = 62, px = 20;
    auto title = c.wrap(n.title, px, true, tw, 9);
    bool wide = std::any_of(title.begin(), title.end(), [&](const std::string& l) { return c.text_width(l, px, true) > tw; });
    if (wide || title.size() > 3) title = c.wrap(n.title, px = 17, true, tw, 4);
    for (auto& l : title) { c.text(tx, y, l, px, theme::text, true, tw + 2); y += px + 4; }
    for (auto& l : c.wrap(n.line2, 16, false, tw, 2)) { c.text(tx, y + 2, l, 16, theme::dim, false, tw + 2); y += 20; }
    if (y < size + 30 && !n.line3.empty()) c.text(tx, y + 6, n.line3, 15, theme::dim, false, tw + 2);
    if (!n.error.empty()) {
      y = 188;
      for (auto& l : c.wrap(tr(n.error), 15, false, 296, 2)) { c.text(12, y, l, 15, theme::bad, false, 296); y += 19; }
      c.text(12, 230, tr("Play tries again"), 14, theme::dim);
      return;
    }
    if (radio) {
      if (n.waiting && n.playing) { draw_spinner(c, 26, 212, 9); c.text(48, 218, state, 16, theme::dim); moving_ = true; }
      else if (!n.playing) { c.icon(Icon::Pause, 14, 202, 20, theme::dim); c.text(44, 218, tr("Paused"), 16, theme::dim); }
      else { c.circle(18, 213, 4, theme::accent); c.text(30, 218, tr("Live"), 15, theme::dim); }
      if (!n.quality.empty() && !n.waiting) c.text(160, 218, n.quality, 13, theme::dim, false, 148, Align::Right);
      return;
    }
    if (n.total > 0) {
      c.round_rect(12, bar, 296, 5, 2, theme::line);
      c.round_rect(12, bar, std::max(5, (int)(296ll * n.secs / n.total)), 5, 2, theme::accent);
      c.text(12, bar + 24, mmss(n.secs), 14, theme::dim);
      c.text(208, bar + 24, mmss(n.total), 14, theme::dim, false, 100, Align::Right);
    }
    if (n.jumped) c.text(110, bar + 24, strf("%s%d s", n.jumped > 0 ? "+" : "−", std::abs(n.jumped)), 16, theme::accent, true, 100, Align::Center);
    else if (n.waiting) { draw_spinner(c, 160, bar + 20, 8); moving_ = true; }
    else if (!n.playing) c.icon(Icon::Pause, 150, bar + 9, 20, theme::text);
    if (n.has_order && n.shuffle) c.icon(Icon::Shuffle, 107, bar + 8, 22, theme::accent);
    if (n.has_order && n.repeat) c.icon(Icon::Repeat, 191, bar + 8, 22, theme::accent);
    if (n.has_order && n.repeat == 1) c.text(216, bar + 24, "1", 15, theme::accent, true);
    if (!n.quality.empty()) c.text(12, 230, n.quality, 13, theme::faint, false, 296, Align::Center);
  }
  bool event(const Event& e, App& a) override {
    if (e.type != Event::Click) return false;
    if (e.key == Key::Ok) { if (a.mode() == Mode::None) a.home(); else a.now_menu(); return true; }
    return false;
  }

 private:
  void clock(Canvas& c, App& a) {
    time_t t = time(nullptr);
    if (!clock_set()) {
      c.text(0, 130, a.online() ? tr("Setting the clock") : tr("No network"), 20, theme::dim, false, 320, Align::Center);
      return;
    }
    tm m;
    localtime_r(&t, &m);
    c.text(0, 136, clock_text(t), 104, theme::text, true, 320, Align::Center);
    static const char* days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
    static const char* months[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
    c.text(0, 174, strf(tr("%s, %d %s"), tr(days[m.tm_wday % 7]), m.tm_mday, tr(months[m.tm_mon % 12])), 19, theme::dim, false, 320, Align::Center);
    if (time_t nx = a.next_alarm(t)) {
      std::string s = clock_text(nx);
      int w = c.text_width(s, 16, true) + 24, x = 160 - w / 2;
      c.icon(Icon::Alarm, x, 199, 17, theme::accent);
      c.text(x + 24, 213, s, 16, theme::accent, true);
      if (a.snoozed()) c.text(0, 234, tr("Power button: alarm off"), 14, theme::dim, false, 320, Align::Center);
    }
    if (a.battery_low()) c.icon(Icon::Battery, 290, 12, 18, theme::bad);
  }
  bool moving_ = false;
  int64_t idle_ = 0;
};
std::shared_ptr<Screen> make_now_screen() { return std::make_shared<NowScreen>(); }

class RingScreen : public Screen {
 public:
  void draw(Canvas& c, App& a) override {
    NowPlaying n = a.now();
    c.icon(Icon::Alarm, 146, 8, 28, theme::accent);
    c.text(0, 112, clock_text(time(nullptr)), 84, theme::text, true, 320, Align::Center);
    c.text(16, 142, n.mode == Mode::None ? tr("Alarm") : n.title, 18, theme::dim, false, 288, Align::Center);
    c.round_rect(16, 160, 288, 40, 10, theme::accent);
    c.text(16, 186, tr("Any button: 9 more minutes"), 17, theme::on_accent, true, 288, Align::Center);
    c.text(0, 224, tr("Power button: off"), 16, theme::text, false, 320, Align::Center);
  }
  bool event(const Event&, App&) override { return true; }
  bool keep() override { return true; }
};
std::shared_ptr<Screen> make_ring_screen() { return std::make_shared<RingScreen>(); }
