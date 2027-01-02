// The Touch: what is playing, the clock, the ringing alarm, the bar on top, the volume.
#include <algorithm>
#include <cmath>
#include <ctime>

#include "app.h"
#include "sink_touch.h"

namespace {
constexpr int W = Canvas::W, H = Canvas::H, kBar = 44;
std::string clock_text(time_t t) {
  tm m;
  localtime_r(&t, &m);
  return strf("%d:%02d", m.tm_hour, m.tm_min);
}
bool clock_set() { return time(nullptr) > kClockValid; }
std::string mmss(int s) { return s >= 3600 ? strf("%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : strf("%d:%02d", s / 60, s % 60); }
}  // namespace

void App::draw_bar(Canvas& c, const std::string& title, Icon, const std::string&) {
  // Left: the way back, on the home screen the switch. Right: volume, what is playing, time.
  int x0 = 12;
  if (st_.get("country").empty()) {}  // the first questions need an answer
  else if (stack_.size() > 1) {
    button(Icon::Back, 0, 0, 56, kBar, 24, theme::text, [this] { back(); });
    x0 = 60;
    if (stack_.size() > 2 && !remote_) { button(Icon::Home, 56, 0, 48, kBar, 22, theme::dim, [this] { home(); }); x0 = 108; }
  } else {
    auto l = dynamic_cast<ListScreen*>(top());
    if (l && l->tiles) { button(Icon::Power, 0, 0, 56, kBar, 22, theme::dim, [this] { set_power(false); }); x0 = 60; }
  }
  int x = W;
  if (!sink_fixed_ || (source() && source()->remote())) {
    x -= 52;
    bool m = level().mute;
    button(m ? Icon::Mute : Icon::Volume, x, 0, 52, kBar, 22, m ? theme::bad : theme::text, [this] { show_volume(); });
  }
  if (mode_ != Mode::None && top() && !top()->is_now() && stack_.size() > 1) {
    x -= 48;
    button(now().playing ? Icon::Play : Icon::Pause, x, 0, 48, kBar, 20, theme::accent, [this] { show_now(); });
  }
  if (x == W) x -= 14; else x -= 4;
  if (clock_set()) { std::string t = clock_text(time(nullptr)); x -= c.text_width(t, 18, true); c.text(x, 29, t, 18, theme::text, true); x -= 10; }
  if (!online_) { x -= 20; c.icon(Icon::Wifi, x, 12, 20, theme::bad); x -= 8; }
  if (sleep_.on()) { x -= 20; c.icon(Icon::Moon, x, 12, 20, theme::dim); x -= 8; }
  if (clock_.set()) { x -= 20; c.icon(Icon::Alarm, x, 12, 20, theme::dim); x -= 8; }
  c.text(x0, 30, title, 20, theme::dim, true, x - x0 - 6);
}

namespace {
class NowTouch : public Screen {
 public:
  bool is_now() override { return true; }
  bool keep() override { return true; }
  bool animated() override { return moving_; }
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override {
    if (e.touch()) return true;
    if (e.type != Event::Click) return false;
    if (e.key == Key::Ok || e.key == Key::Right) { if (a.mode() == Mode::None) a.home(); else a.now_menu(); return true; }
    return false;
  }

 private:
  void clock(Canvas& c, App& a);
  bool moving_ = false;
  std::string key_;
  int64_t since_ = 0, idle_ = 0;
  double seek_ = -1;
};

void NowTouch::draw(Canvas& c, App& a) {
  moving_ = false;
  NowPlaying n = a.now();
  std::string key = n.title + "\n" + n.line2;
  if (key != key_) { key_ = key; since_ = mono_ms(); }
  if (n.playing) idle_ = mono_ms();
  if (!a.power() || n.mode == Mode::None || (!n.playing && mono_ms() - std::max(idle_, a.last_input()) > 300000)) { clock(c, a); return; }
  a.draw_bar(c, n.source);

  // Picture
  const int px = 16, py = 52, ps = 148;
  const Image* im = a.image(n.image, ps);
  if (im && *im) c.image(*im, px + (ps - im->w) / 2, py + (ps - im->h) / 2, 8);
  else {
    c.round_rect(px, py, ps, ps, 10, theme::panel);
    Icon i = n.mode == Mode::Radio ? Icon::Radio : n.mode == Mode::AirPlay ? Icon::AirPlay : n.mode == Mode::Blu ? Icon::Speaker : Icon::Disc;
    c.icon(i, px + 38, py + 38, 72, theme::faint);
  }

  // Words
  const int x = 184, w = W - 16 - x;
  std::string big = n.title, mid = n.line2, small = n.line3;
  int y = 78;
  if (n.mode == Mode::Radio) {
    moving_ |= c.marquee(x, y, big, 24, theme::text, true, w, mono_ms() - since_, Align::Left);
    // Artist and song, if the station sends them in the usual form
    size_t d = n.line2.find(" - ");
    std::string who = d == std::string::npos ? "" : n.line2.substr(0, d), what = d == std::string::npos ? n.line2 : n.line2.substr(d + 3);
    if (!n.error.empty()) {
      y = 114;
      for (auto& l : c.wrap(n.error, 17, false, w, 3)) { c.text(x, y, l, 17, theme::bad, false, w); y += 23; }
    } else if (n.waiting && n.playing) { draw_spinner(c, x + 12, 124, 11); c.text(x + 36, 130, n.line3, 18, theme::dim); moving_ = true; }
    else if (!n.playing) c.text(x, 118, "Paused", 18, theme::dim);
    else {
      auto l = c.wrap(what, 20, true, w, 2);
      y = 116;
      for (auto& s : l) { c.text(x, y, s, 20, theme::accent, true, w); y += 26; }
      if (!who.empty()) moving_ |= c.marquee(x, y + 2, who, 18, theme::dim, false, w, mono_ms() - since_, Align::Left);
    }
  } else {
    for (auto& l : c.wrap(big, 23, true, w, 2)) { c.text(x, y, l, 23, theme::text, true, w); y += 28; }
    y += 2;
    if (!n.error.empty()) for (auto& l : c.wrap(n.error, 17, false, w, 2)) { c.text(x, y, l, 17, theme::bad, false, w); y += 23; }
    else {
      moving_ |= c.marquee(x, y, mid, 19, theme::accent, false, w, mono_ms() - since_, Align::Left);
      moving_ |= c.marquee(x, y + 26, small, 16, theme::dim, false, w, mono_ms() - since_, Align::Left);
    }
  }
  if (!n.quality.empty()) c.text(n.total > 0 ? x + 44 : x, n.total > 0 ? 208 : 198, n.quality, 13, theme::faint, false, n.total > 0 ? w - 88 : w, n.total > 0 ? Align::Center : Align::Left);

  // Place in the song. Where the source allows it, the line can be pulled.
  if (n.total > 0) {
    int sx = x, sw = w, secs = seek_ >= 0 ? (int)(seek_ * n.total) : n.secs, at = (int)((int64_t)sw * secs / n.total);
    c.round_rect(sx, 186, sw, 5, 2, theme::line);
    c.round_rect(sx, 186, std::max(5, at), 5, 2, theme::accent);
    if (n.can_seek) {
      c.circle(sx + at, 188, seek_ >= 0 ? 10 : 6, theme::accent);
      a.hot_drag(sx - 14, 172, sw + 28, 34, [this, sx, sw, &a](const Event& e) {
        double p = std::max(0.0, std::min(1.0, (double)(e.x - sx) / sw));
        if (e.type == Event::Up) { seek_ = -1; a.seek(p); }
        else seek_ = p;
      });
    } else seek_ = -1;
    c.text(sx, 208, mmss(secs), 13, theme::dim);
    c.text(sx, 208, "-" + mmss(n.total - secs), 13, theme::dim, false, sw, Align::Right);
  }
  if (n.waiting && n.mode != Mode::Radio) { draw_spinner(c, px + ps / 2, py + ps / 2, 18); moving_ = true; }

  // Controls. The places reach down to the edge, the pictures stay above it.
  const int cy = 238, top = 212, h = H - top;
  auto ctl = [&](Icon i, int cx, int cw, int size, Color col, std::function<void()> f) { a.button(i, cx - cw / 2, top, cw, h, size, col, std::move(f), cy); };
  if (a.can_step()) {
    ctl(Icon::Prev, 160, 72, 28, theme::text, [&a] { a.press_key(Key::Prev); });
    ctl(Icon::Next, 320, 72, 28, theme::text, [&a] { a.press_key(Key::Next); });
  }
  bool down = a.pressed(204, top, 72, h);
  c.circle(240, cy, 28, down ? theme::text : theme::accent);
  c.icon(n.playing ? Icon::Pause : Icon::Play, 240 - (n.playing ? 13 : 11), cy - 13, 26, theme::on_accent);
  a.hot(200, top, 80, h, [&a] { a.toggle(); });
  a.now_controls(c, ctl);
  ctl(Icon::More, 444, 64, 26, theme::text, [&a] { a.now_menu(); });
}

void NowTouch::clock(Canvas& c, App& a) {
  a.hot(0, 0, W, H, [&a] { if (a.power()) a.home(); else a.set_power(true); });
  time_t t = time(nullptr);
  if (!clock_set()) {
    c.text(0, 146, a.online() ? "Setting the clock" : "No network", 24, theme::dim, false, W, Align::Center);
    return;
  }
  tm m;
  localtime_r(&t, &m);
  c.text(0, 156, clock_text(t), 144, theme::text, true, W, Align::Center);
  static const char* days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
  static const char* months[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
  c.text(0, 202, strf("%s, %d %s", days[m.tm_wday % 7], m.tm_mday, months[m.tm_mon % 12]), 24, theme::dim, false, W, Align::Center);
  if (time_t nx = a.next_alarm(t)) {
    std::string s = clock_text(nx);
    int w = c.text_width(s, 20, true) + 30, x = (W - w) / 2;
    c.icon(Icon::Alarm, x, 224, 22, theme::accent);
    c.text(x + 30, 242, s, 20, theme::accent, true);
    if (a.snoozed()) {
      c.round_rect(328, 218, 136, 42, 12, a.pressed(312, 208, W - 312, H - 208) ? theme::text : theme::line);
      c.text(328, 246, "Alarm off", 18, a.pressed(312, 208, W - 312, H - 208) ? theme::on_accent : theme::text, true, 136, Align::Center);
      a.hot(312, 208, W - 312, H - 208, [&a] { a.end_snooze(); });
    }
  }
}

class RingTouch : public Screen {
 public:
  void draw(Canvas& c, App& a) override {
    NowPlaying n = a.now();
    a.hot(0, 0, W, 196, [&a] { a.answer_ring(true); });
    c.icon(Icon::Alarm, 30, 34, 44, theme::accent);
    c.text(0, 98, clock_text(time(nullptr)), 100, theme::text, true, W, Align::Center);
    c.text(30, 126, n.mode == Mode::None ? "Alarm" : n.title, 20, theme::dim, false, W - 60, Align::Center);
    bool s = a.pressed(16, 142, W - 32, 56), o = a.pressed(16, 204, W - 32, 68);
    c.round_rect(16, 142, W - 32, 54, 12, s ? theme::text : theme::accent);
    c.text(16, 176, "9 more minutes", 22, theme::on_accent, true, W - 32, Align::Center);
    c.round_rect(140, 208, 200, 46, 12, o ? theme::text : theme::line);
    c.text(140, 238, "Alarm off", 20, o ? theme::on_accent : theme::text, true, 200, Align::Center);
    a.hot(16, 200, W - 32, 72, [&a] { a.answer_ring(false); });
  }
  bool event(const Event&, App&) override { return true; }
  bool keep() override { return true; }
};
}  // namespace
std::shared_ptr<Screen> make_now_screen() { return std::make_shared<NowTouch>(); }
std::shared_ptr<Screen> make_ring_screen() { return std::make_shared<RingTouch>(); }

// ---- Finger and overlay ----
void App::hot(int x, int y, int w, int h, std::function<void()> f) { hots_.push_back({x, y, w, h, std::move(f), nullptr}); }
void App::hot_drag(int x, int y, int w, int h, std::function<void(const Event&)> f) { hots_.push_back({x, y, w, h, nullptr, std::move(f)}); }
bool App::pressed(int x, int y, int w, int h) const { return finger_ && held_.tap && held_.x == x && held_.y == y && held_.w == w && held_.h == h && held_.in(fx_, fy_); }
void App::button(Icon i, int x, int y, int w, int h, int size, Color c, std::function<void()> f, int cy) {
  if (cy < 0) cy = y + h / 2;
  if (pressed(x, y, w, h)) cv_.circle(x + w / 2, cy, std::min(w, 48) / 2, theme::line);
  cv_.icon(i, x + (w - size) / 2, cy - size / 2, size, c);
  hot(x, y, w, h, std::move(f));
}
bool App::before_input(const Event& e) {
  dirty_ = true;
  if (e.type == Event::Near) { last_input_ = std::max(last_input_, mono_ms() - 19000); return true; }  // light up for a moment
  if (!e.touch()) {
    bool arrow = e.key == Key::Up || e.key == Key::Down || e.key == Key::Right || e.key == Key::Left;
    if (e.remote && arrow && !remote_ && power_ && !clock_.ringing()) {
      // The first arrow only brings the marked line and the large letters, so that nothing is chosen unseen.
      remote_ = true;
      last_input_ = mono_ms();
      auto l = dynamic_cast<ListScreen*>(top());
      if (e.type != Event::Hold && l && !l->rows.empty()) { swallow_ = true; return true; }
    }
    if (swallow_ && arrow) { if (e.type == Event::Click) swallow_ = false; return true; }  // the rest of the same key press
    swallow_ = false;
    if (e.remote && e.key >= Key::D0 && e.key <= Key::D9 && (dynamic_cast<TextScreen*>(top()) || dynamic_cast<TimeScreen*>(top()))) remote_ = true;
    // Number keys call the presets, as the six buttons on the Radio do, unless something is being typed.
    if (e.key >= Key::D1 && e.key <= Key::D6 && power_ && !clock_.ringing() && !dynamic_cast<TextScreen*>(top()) && !dynamic_cast<TimeScreen*>(top())) {
      Event p = e;
      p.key = (Key)((int)Key::Preset1 + (int)e.key - (int)Key::D1);
      last_input_ = mono_ms();
      if (e.type != Event::Press) transport(p);
      return true;
    }
    if (e.key == Key::Size && e.type == Event::Click) { show_now(); return true; }
    if ((e.key == Key::Shuffle || e.key == Key::Repeat) && !dynamic_cast<TextScreen*>(top())) { if (e.type == Event::Click) cycle(e.key == Key::Shuffle); return true; }
    return false;
  }
  int64_t before = mono_ms() - last_input_;
  if (e.type == Event::Down && toast_until_ && mono_ms() - toast_since_ > 500) toast_until_ = 0;
  last_input_ = mono_ms();
  fx_ = e.x;
  fy_ = e.y;
  auto keep = top_screen();
  if (e.type == Event::Down) {
    finger_ = true;
    swallow_ = false;
    held_ = Hot();
    if (remote_) { remote_ = false; swallow_ = true; }                          // the layout changes under the finger
    if (light_now_ < 8 && before > 20000 && cfg_.hardware) swallow_ = true;     // it was dark: nobody could see what is there
    if (swallow_) { hots_.clear(); return true; }
    for (auto h = hots_.rbegin(); h != hots_.rend(); ++h) if (h->in(e.x, e.y)) { held_ = *h; break; }
  }
  if (e.type == Event::Up) finger_ = false;
  if (swallow_) { if (e.type == Event::Up) swallow_ = false; return true; }
  if (held_.drag) { auto f = held_.drag; if (e.type != Event::Tap && e.type != Event::Long) f(e); if (e.type == Event::Up) held_ = Hot(); return true; }
  if (held_.tap) {
    if (e.type != Event::Up) { if (e.type == Event::Long && top()) top()->event(e, *this); return true; }
    auto f = held_.tap;
    bool in = held_.in(e.x, e.y);
    held_ = Hot();
    if (in) f();
    return true;
  }
  if (top()) top()->event(e, *this);
  return true;
}
void App::row_menu(const Row& r) {
  auto s = std::make_shared<ListScreen>(r.text);
  auto add = [&](Icon i, const std::string& t, std::function<void()> f) {
    Row x;
    x.icon = i;
    x.text = t;
    x.ok = [this, f] { back(); f(); };
    s->rows.push_back(x);
  };
  if (r.play) add(Icon::Play, "Play", r.play);
  else if (r.ok && !r.arrow) add(Icon::Play, "Play", r.ok);
  if (r.ok && r.arrow) add(Icon::Folder, "Open", r.ok);
  if (r.add) add(Icon::Plus, r.add_text.empty() ? "Add" : r.add_text, r.add);
  for (auto& x : r.acts) add(x.icon, x.text, x.run);
  s->select(0);
  push(s);
}
void App::show_volume() {
  if (sink_fixed_ && !(source() && source()->remote())) { toast("The volume is fixed. Settings, Sound changes that.", Icon::Speaker); return; }
  vol_until_ = mono_ms() + 4000;
  dirty_ = true;
}
void App::draw_overlay() {
  int64_t now = mono_ms();
  if (vol_until_ > now && !clock_.ringing()) {
    int v = std::max(0, level().volume);
    bool m = level().mute;
    const int y = 196, h = H - y, cy = 232, sx = 134, sw = 208;
    cv_.round_rect(8, y, W - 16, 70, 14, theme::panel);
    cv_.round_rect(8, y, W - 16, 1, 0, theme::faint);
    hot(0, y, W, h, [] {});  // nothing below reacts
    auto stay = [this] { vol_until_ = mono_ms() + 3000; };
    button(m ? Icon::Mute : Icon::Volume, 8, y, 64, h, 28, m ? theme::bad : theme::text, [this, stay] { set_mute(!level().mute); stay(); }, cy);
    button(Icon::Minus, 72, y, 56, h, 26, theme::text, [this, stay] { turn(-2); stay(); }, cy);
    button(Icon::Plus, 348, y, 56, h, 26, theme::text, [this, stay] { turn(2); stay(); }, cy);
    cv_.round_rect(sx, cy - 5, sw, 10, 5, theme::line);
    if (v > 0) cv_.round_rect(sx, cy - 5, std::max(10, sw * v / 100), 10, 5, m ? theme::faint : theme::accent);
    cv_.circle(sx + sw * v / 100, cy, 13, m ? theme::faint : theme::text);
    cv_.text(404, cy + 9, std::to_string(v), 26, theme::text, true, 56, Align::Center);
    // The volume moves with the finger from where it is. It never jumps to the finger, which could be very loud.
    hot_drag(128, y, 220, h, [this, stay, sw, v](const Event& e) {
      if (e.type == Event::Down) vol_drag_ = v;
      if (e.type == Event::Drag) {
        int old = (int)lrint(vol_drag_);
        vol_drag_ = std::max(0.0, std::min(100.0, vol_drag_ + e.dx * 100.0 / sw));
        int d = (int)lrint(vol_drag_) - old;
        if (d) turn(d);
      }
      stay();
    });
    return;
  }
  if (toast_until_ > now) {
    auto l = cv_.wrap(toast_, 18, true, 380, 2);
    // At the bottom of a list, but above the buttons of what is playing. Touching it only puts it away.
    int h = 24 + 24 * (int)l.size(), y = (top() && top()->is_now() && mode_ != Mode::None ? 204 : 256) - h;
    hot(20, y, W - 40, h, [this] { toast_until_ = 0; });
    cv_.round_rect(20, y, W - 40, h, 14, theme::line);
    cv_.icon(toast_icon_, 34, y + h / 2 - 14, 28, theme::accent);
    for (size_t i = 0; i < l.size(); i++) cv_.text(76, y + 30 + 24 * (int)i, l[i], 18, theme::text, true, 374);
  }
}
