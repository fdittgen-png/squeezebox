#include "app.h"

#include <algorithm>
#include <arpa/inet.h>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <netdb.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

#include "process.h"
#if !SB_TOUCH
#include "clock_radio.h"
#endif
#if SB_TOUCH
#include "sink_touch.h"
#endif

constexpr int kIdleMenuMs = 30000;  // menus give way to what is playing
std::shared_ptr<Screen> make_now_screen();  // screens.cpp
std::shared_ptr<Screen> make_ring_screen();

int64_t sntp_time(const std::string& host, int timeout) {
  addrinfo h{}, *r = nullptr;
  h.ai_family = AF_INET;
  h.ai_socktype = SOCK_DGRAM;
  if (getaddrinfo(host.c_str(), "123", &h, &r) || !r) return 0;
  int fd = udp_socket(0, false);
  int64_t out = 0;
  uint8_t b[48] = {0x23};
  uint8_t cookie[8];
  int64_t t0 = mono_ms();
  for (int i = 0; i < 8; i++) b[40 + i] = cookie[i] = (uint8_t)(t0 * 2654435761u >> (i * 4));
  if (fd >= 0 && sendto(fd, b, 48, 0, r->ai_addr, r->ai_addrlen) == 48) {
    pollfd p{fd, POLLIN, 0};
    if (poll(&p, 1, timeout) > 0 && recv(fd, b, 48, 0) == 48 && (b[0] & 7) == 4 && b[1] && b[1] < 16 && !memcmp(b + 24, cookie, 8)) {
      auto be = [&](int o) { return (uint32_t)b[o] << 24 | b[o + 1] << 16 | b[o + 2] << 8 | b[o + 3]; };
      int64_t s = (int64_t)be(40) - 2208988800ll;
      if (s < 0) s += 1ll << 32;
      out = s * 1000 + ((int64_t)be(44) * 1000 >> 32) + (mono_ms() - t0) / 2;
    }
  }
  if (fd >= 0) close(fd);
  freeaddrinfo(r);
  return out;
}

// ---- Start and stop ----
App::App(const AppConfig& c) : cfg_(c), st_(c.data + "/settings"), audio_(c.audio) {
  g_ca_file = cfg_.share + "/ca-bundle.crt";
  setenv("TZ", st_.get("tz", "UTC0").c_str(), 1);
  tzset();
  set_language(st_.get("lang", "en"));
  apply_theme();
  if (!cv_.load_fonts(cfg_.share + "/fonts")) logf("ui: fonts missing in %s", cfg_.share.c_str());
  last_input_ = mono_ms();
  clock_.load(st_.get("alarms"));
  audio_.sink().bass = st_.geti("bass", 0);
  audio_.sink().mid = st_.geti("mid", 0);
  audio_.sink().treble = st_.geti("treble", 0);
  ring_ = make_ring_screen();
  online_ = network();
#if SB_TOUCH
  setup_outputs();
  audio_.on_jack = [this] {
    post([this] {
      std::string u = usb_output(audio_.sink());
      toast(u.empty() ? tr("Sound goes to the built-in outputs") : tr("Sound goes to ") + u, u.empty() ? Icon::Speaker : Icon::Usb);
    });
  };
#else
  audio_.on_jack = [this] {
    post([this] {
      bool h = audio_.headphones();
      if (h != hp_) {
        // Each output keeps its own volume: what is right for the room is too loud for the ears.
        st_.seti(hp_ ? "vol_hp" : "vol", vol_);
        hp_ = h;
        vol_ = st_.geti(h ? "vol_hp" : "vol", h ? 20 : 30);
        apply_volume();
        toast(h ? tr("Headphones") : tr("Loudspeaker"), h ? Icon::Headphone : Icon::Speaker);
      } else if (audio_.line_in()) toast(tr("Line in connected: choose it on the home screen"), Icon::LineIn);
      else if (mode_ == Mode::LineIn) stop();
      publish();
      dirty_ = true;
      refresh_home();
    });
  };
#endif
  audio_.start();
  hp_ = audio_.headphones();
  vol_ = st_.geti(hp_ ? "vol_hp" : "vol", hp_ ? 20 : 30);
  apply_volume();
  radio_.station = Station::load(st_.get("last"));
  if (cfg_.hardware) {
    disp_.open();
    in_.start([this](const Event& e) { post([this, e] { input(e); }); });
    bat_ = board_.battery();
  }
  if (cfg_.services) {
    server_.start();
    air_.start();
    BluSelf s;
    s.name = name();
    s.mac = mac();
    s.status = [this] { std::lock_guard<std::mutex> l(snap_m_); return snap_; };
    s.presets = [this] { std::lock_guard<std::mutex> l(snap_m_); return snap_presets_; };
    s.command = [this](const std::string& c, const std::string& v) {
      post([this, c, v] {
        if (clock_.ringing()) return;  // an alarm is answered at the device
        if (c == "volume") set_volume(atoi(v.c_str()));
        else if (c == "mute") set_mute(v == "1");
        else if (c == "preset") recall(atoi(v.c_str()));
        else if (c == "url") play_url(v, "");
        else if (c == "play") { if (!now().playing) toggle(); }
        else if (c == "pause") { if (now().playing) toggle(); }
        else if (c == "toggle") toggle();
        else if (c == "stop") stop();
        else if (c == "skip" || c == "back") input({Event::Click, c == "skip" ? Key::Next : Key::Prev});
      });
    };
    bluos_.reset(new Bluos);
    bluos_->on_players = [this] { post([this] { dirty_ = true; refresh_home(); }); };
    bluos_->start(s, true);
  }
#if SB_TOUCH
  start_library();
#endif
  publish();
  home();
  if (st_.get("country").empty()) first_run();
}
App::~App() {
  st_.seti(hp_ ? "vol_hp" : "vol", vol_);
  st_.flush();
  quit_ = true;
#if SB_TOUCH
  local_.leave();
  beeper_.reset();
  if (lib_) lib_->stop();
#endif
  blu_.leave();
  server_.end();
  air_.end();
  bluos_.reset();
  radio_.leave();
  linein_.leave();
  tone_.reset();
  jobs_.close();
  pictures_.close();
  while (trash_) sleep_ms(10);
  audio_.stop();
}
std::string App::name() { return st_.get("name", device::kName); }
std::string App::mac() {
  for (auto& f : {std::string("/sys/class/net/eth0/address"), strf("/sys/class/net/%s/address", device::kWifi)}) {
    std::string m = trim(read_file(f, 64));
    if (m.size() == 17 && m != "00:00:00:00:00:00") return m;
  }
  return "02:00:00:00:00:01";
}

// ---- Main loop ----
void App::post(std::function<void()> f) {
  std::lock_guard<std::mutex> l(qm_);
  q_.push_back(std::move(f));
  qcv_.notify_one();
}
void App::on(Pool& p, std::function<std::function<void()>()> w) {
  p.add([this, w] { auto then = w(); if (then) post(std::move(then)); });
}
void App::trash(std::shared_ptr<void> p) {
  // Stopping a stream waits for the network, a name lookup may take seconds. Never on this thread.
  if (!p) return;
  trash_++;
  std::thread([this, p]() mutable { p.reset(); trash_--; }).detach();
}
int App::run() {
  while (!quit_) step(200);
  return code_;
}
void App::step(int max_wait) {
  std::deque<std::function<void()>> q;
  {
    std::unique_lock<std::mutex> l(qm_);
    if (top() && top()->animated()) max_wait = (int)std::min<int64_t>(max_wait, std::max<int64_t>(0, last_frame_ + device::kFrameMs - mono_ms()));
    if (q_.empty()) qcv_.wait_for(l, std::chrono::milliseconds(max_wait), [&] { return !q_.empty(); });
    q.swap(q_);
  }
  for (auto& f : q) f();
  int64_t now = mono_ms();
  if (now - last_tick_ >= 200) { last_tick_ = now; tick(); }
  bool moving = top() && top()->animated();
  if ((toast_until_ && now > toast_until_) || (vol_until_ && now > vol_until_)) { toast_until_ = now > toast_until_ ? 0 : toast_until_; vol_until_ = now > vol_until_ ? 0 : vol_until_; dirty_ = true; }
  if (dirty_ || (moving && now - last_frame_ >= device::kFrameMs)) {
    dirty_ = false;
    last_frame_ = now;
    render();
  }
}
void App::tick() {
  int64_t now = mono_ms();
  time_t t = time(nullptr);
  if (t / 60 != last_minute_) { last_minute_ = t / 60; dirty_ = true; }
  AlarmEntry due;
  if (clock_.due(t, due)) { save_alarms(); ring(due); }
  if (clock_.ringing()) { save_alarms(); silence_check(); }  // one set for once may have passed meanwhile
  if (sleep_.over(now)) switch_off();
  if (clock_.ringing() || sleep_.on()) apply_volume();  // both change it as time goes by
  // Tell the source about the knob, but not for every click of it.
  if (vol_tell_ && now - vol_sent_ > 200) {
    vol_tell_ = false;
    vol_sent_ = now;
    if (source()) source()->set_volume(vol_);
  }
  if (source()) source()->tick();
#if SB_TOUCH
  local_.background();
#endif
  server_.background();
  if (top() && (top()->is_now() || (device::kTouch && stack_.size() == 1))) {  // the seconds go by
    NowPlaying n = this->now();
    if (n.total && n.secs != seconds_) { seconds_ = n.secs; dirty_ = true; }
  }
  if (!device::kTouch && stack_.size() == 1) {  // the home screen names what is playing
    NowPlaying n = this->now();
    std::string k = strf("%d %d ", (int)n.mode, n.playing) + n.title;
    if (k != home_now_) { home_now_ = k; refresh_home(); }
  }
  if (now - last_input_ > kIdleMenuMs && top() && !top()->keep()) {
    if (!st_.get("country").empty()) { stack_.resize(1); refresh_home(); show_now(); }
  }
  light();
  if (now - last_slow_ > 5000) { last_slow_ = now; slow_tick(); }
}
void App::slow_tick() {
  write_file_atomic(cfg_.tmp + "/" + device::kProgram + ".alive", std::to_string(mono_ms()));  // the supervisor restarts us when this stops
  st_.flush();
  if (top() && top()->animated()) dirty_ = true;
  bool was = online_;
  online_ = network();
  if (was != online_) {
    dirty_ = true;
    refresh_home();
    if (online_) { radio_.network(); clock_try_ = 0; server_.look_now(); }
  }
  if (cfg_.hardware) {
    if (!looking_) looking_ = true, async([this]() -> std::function<void()> {
      int s = wifi_.signal();
      Battery b = board_.battery();
      return [this, s, b] {
        looking_ = false;
        if (s / 25 != wifi_signal_ / 25 || b.percent / 25 != bat_.percent / 25 || b.charging != bat_.charging || b.on_battery != bat_.on_battery) dirty_ = true;
        wifi_signal_ = s;
        bat_ = b;
        if (b.low && !bat_warned_) toast(tr("Battery low: please connect the power supply"), Icon::Battery);
        bat_warned_ = b.low;
      };
    });
    // On battery and switched off for an hour: really off. The clock chip switches on for the next alarm.
    if (!power_ && bat_.on_battery && off_since_ && mono_ms() - off_since_ > 3600000) {
      logf("power: switching off to save the battery");
      run_program({"/sbin/poweroff"}, 5000);
      off_since_ = 0;
    }
    time_t nx = clock_.next(time(nullptr));
    if (nx) nx -= 90;  // starting takes about a minute
    if (nx != wake_set_) { wake_set_ = nx; board_.set_wake_alarm(nx); }
  }
  if (cfg_.services && online_) {
    if (mono_ms() > clock_try_) check_clock();
    server_.look();
  }
}
bool App::network() const {
  if (cfg_.network) return cfg_.network();
  auto ifs = interfaces();
  return std::any_of(ifs.begin(), ifs.end(), [](const Iface& i) { return i.addr >> 16 != 0xA9FE; });
}
void App::check_clock() {
  clock_try_ = mono_ms() + 60000;
  async([this]() -> std::function<void()> {
    int64_t t = sntp_time("pool.ntp.org", 4000);
    if (!t) return nullptr;
    timespec n;
    clock_gettime(CLOCK_REALTIME, &n);
    int64_t diff = t - ((int64_t)n.tv_sec * 1000 + n.tv_nsec / 1000000);
    if (std::llabs(diff) > 500 && cfg_.hardware) { logf("clock: corrected by %lld ms", (long long)diff); Board::set_clock(t); }
    return [this] { clock_try_ = mono_ms() + 6 * 3600000; dirty_ = true; };
  });
}
void App::light() {
  if (!cfg_.hardware) return;
  int room = board_.room_light();
  if (room >= 0) room_ = room_ < 0 ? room : room_ + (room - room_) * 0.15;
  int mode = st_.geti("brightness", 0);  // 0 automatic, else 1..5
  double base = mode ? mode * 20 : room_ < 0 ? 80 : 25 + room_ * 0.75;
  int64_t idle = mono_ms() - last_input_;
  bool playing = mode_ != Mode::None;
  if (!power_ || !playing) { if (idle > 20000) base = st_.geti("clock_off", 0) && !power_ ? 0 : mode ? base * 0.4 : 6 + room_ * 0.5; }
  else if (idle > 30000) base *= 0.75;
  if (clock_.ringing()) base = 100;
  int want = (int)base;
  if (light_now_ == want) return;
  int step = idle < 1000 ? 100 : 3;
  light_now_ += std::max(-step, std::min(step, want - light_now_));
  board_.backlight(light_now_);
}

// ---- Screens ----
void App::push(std::shared_ptr<Screen> s) {
  forget_touch();
  s->shown = mono_ms();
  stack_.push_back(std::move(s));
  dirty_ = true;
}
void App::back() {
  forget_touch();
  if (stack_.size() > 1) stack_.pop_back();
  else { show_now(); return; }
  refresh_home();
  if (top()) top()->shown = mono_ms();
  dirty_ = true;
}
void App::home() {
  stack_.clear();
  push(home_menu());
}
void App::show_now() {
  if (!stack_.empty() && stack_.back()->is_now()) return;
  for (size_t i = 0; i < stack_.size(); i++) if (stack_[i]->is_now()) stack_.erase(stack_.begin() + i--);
  push(make_now_screen());
}
void App::refresh_home() {
  if (stack_.size() != 1) return;
  auto old = std::dynamic_pointer_cast<ListScreen>(stack_[0]);
  auto s = home_menu();
  if (old && old->sel < (int)old->rows.size())
    for (size_t i = 0; i < s->rows.size(); i++) if (s->rows[i].text == old->rows[old->sel].text) s->select((int)i);
  s->shown = mono_ms();
  stack_[0] = s;
  dirty_ = true;
}
void App::toast(const std::string& s, Icon i) {
  toast_ = s;
  toast_icon_ = i;
  toast_since_ = mono_ms();
  toast_until_ = toast_since_ + 2600;
  dirty_ = true;
}
const Image* App::image(const std::string& url, int size) {
  if (url.empty()) return nullptr;
  std::string key = std::to_string(size) + url;
  auto i = std::find_if(pics_.begin(), pics_.end(), [&](const Pic& p) { return p.key == key; });
  if (i != pics_.end()) {
    pics_.splice(pics_.begin(), pics_, i);
    if (!i->done) return nullptr;
    // One that did not come is asked for again, a few times: the server or the network may have been busy.
    if (i->im || i->tries > 3 || mono_ms() < i->again || !starts_with(url, "http")) return &i->im;
    i->done = false;
  } else pics_.push_front({key, Image(), false, std::make_shared<std::atomic<bool>>(true)});
  auto wanted = pics_.front().wanted;
  while (pics_.size() > (device::kTouch ? 80 : 40)) { *pics_.back().wanted = false; pics_.pop_back(); }  // scrolled past: not worth loading
  std::string air = starts_with(url, "airplay:") ? air_.picture() : "";
  on(pictures_, [this, url, key, size, air, wanted]() -> std::function<void()> {
    if (!*wanted) return nullptr;
    std::string b = air;
    HttpOpts o;
    o.verify = false;
    o.timeout_ms = 8000;
#if SB_TOUCH
    if (starts_with(url, "cover:")) b = cover_data(url);
    else if (b.empty() && !http_fetch(url, b, o, 6 << 20)) b.clear();
    Image im = decode_picture(b, size, size);
#else
    if (b.empty() && !http_fetch(url, b, o, 3 << 20)) b.clear();
    Image im = Image::decode(b, size);
#endif
    return [this, key, im] { for (auto& p : pics_) if (p.key == key) { p.im = im; p.done = true; p.again = mono_ms() + 3000 * ++p.tries; dirty_ = true; } };
  });
  return nullptr;
}
void App::render() {
  audio_.sink().watch_spectrum = power_ && top() && top()->watches_spectrum();  // only while the equaliser is the screen shown
  cv_.no_clip();
  cv_.clear(theme::bg);
#if SB_TOUCH
  hots_.clear();
  if (top()) top()->draw(cv_, *this);
  draw_overlay();
  if (cfg_.hardware) disp_.show(cv_.pixels());
#else
  if (top()) top()->draw(cv_, *this);
  int64_t now = mono_ms();
  if (vol_until_ > now) {
    bool own = !source() || !source()->remote();
    int v = level().volume;
    bool m = level().mute;
    cv_.round_rect(20, 176, 280, 52, 12, theme::panel);
    cv_.icon(m ? Icon::Mute : hp_ && own ? Icon::Headphone : Icon::Speaker, 32, 190, 24, m ? theme::bad : theme::text);
    cv_.round_rect(68, 198, 172, 8, 4, theme::line);
    if (v > 0) cv_.round_rect(68, 198, std::max(8, 172 * v / 100), 8, 4, m ? theme::faint : theme::accent);
    cv_.text(244, 210, std::to_string(std::max(0, v)), 20, theme::text, true, 46, Align::Right);
  } else if (toast_until_ > now) {
    auto l = cv_.wrap(toast_, 16, true, 220, 3);
    int h = 20 + 20 * (int)l.size();
    cv_.round_rect(16, 230 - h, 288, h, 12, theme::panel);
    cv_.icon(toast_icon_, 28, 230 - h / 2 - 12, 24, theme::accent);
    for (size_t i = 0; i < l.size(); i++) cv_.text(66, 230 - h + 26 + 20 * (int)i, l[i], 16, theme::text, true, 228);
  }
  if (cfg_.hardware) disp_.show(cv_.pixels());
#endif
}

// ---- Buttons ----
void App::input(const Event& e0) {
  Event e = e0;
#if SB_TOUCH
  if (before_input(e)) return;
#endif
  last_input_ = mono_ms();
  dirty_ = true;
  if (e.type == Event::Click && (e.key == Key::VolUp || e.key == Key::VolDown)) { e.type = Event::Volume; e.delta = e.key == Key::VolUp ? 1 : -1; }
  if (toast_until_ && mono_ms() - toast_since_ > 500) toast_until_ = 0;  // read, and in the way of what comes next
  if (clock_.ringing()) {
    if (e.type == Event::Volume) turn(e.delta);
    else if (e.type == Event::Click) answer_ring(e.key != Key::Power && e.key != Key::Pause);
    return;
  }
#if !SB_TOUCH
  // The clock's knob: another face per turn, wrapping round. Only where the clock is what shows.
  if (e.type == Event::Turn && e.delta && top() && top()->is_now() && (!power_ || mode_ == Mode::None)) {
    const auto& faces = clock_faces();
    size_t k = 0;
    std::string cur = st_.get("clock_face", "digital");
    for (size_t i = 0; i < faces.size(); i++) if (cur == faces[i].code) k = i;
    k = (k + (e.delta > 0 ? 1 : faces.size() - 1)) % faces.size();
    st_.set("clock_face", faces[k].code);
    return;
  }
#endif
  // Held long enough: really off, also without battery. Power switches on again. The Touch has no button that
  // could do that.
  if (!device::kTouch && e.type == Event::Hold && e.key == Key::Power && cfg_.hardware) {
    push(std::make_shared<NoteScreen>(tr("Switching off"), tr("The Radio shuts down. Press the power button to start it again."), Icon::Bolt));
    render();
    st_.flush();
    ordered([] { run_program({"/sbin/poweroff"}, 10000); });
    return;
  }
  if (e.type == Event::Click && e.key == Key::Power) {
    if (power_) set_power(false);
    else if (clock_.snoozed()) end_snooze();
    else { bool again = resume_; set_power(true); if (again) resume(); }
    return;
  }
  if (!power_) {
    // Anything that means "play something" also switches on. Everything else only wakes the light.
    bool play = (e.type == Event::Click && (e.key == Key::Play || e.key == Key::Pause)) || (e.type == Event::Click && e.key >= Key::Preset1 && e.key <= Key::Preset6);
    if (e.type == Event::Click && e.key == Key::Alarm) { wake(); open_alarms(); return; }
    if (!play && !(e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Home))) return;
    set_power(true);
    if (!play) return;
  }
  if (e.type == Event::Volume) {
    static int64_t last = 0;
    int64_t dt = mono_ms() - last;
    last = mono_ms();
    turn(e.delta * (dt < 60 ? 2 : 1));  // quick turns cover more
    return;
  }
  if (e.type == Event::Click && e.key == Key::Mute) { set_mute(!level().mute); return; }
  if (top() && top()->event(e, *this)) return;
  if (transport(e)) return;
  if (e.type != Event::Turn) return;
  if (!device::kTouch && top() && top()->is_now()) open_next();
  else back();
}
bool App::transport(const Event& e) {
  if (e.key >= Key::Preset1 && e.key <= Key::Preset6) {
    int n = (int)e.key - (int)Key::Preset1 + 1;
    if (e.type == Event::Click) recall(n);
    if (e.type == Event::Hold) save_preset(n);
    return true;
  }
  if (e.type == Event::Hold && e.key == Key::Pause) { stop(); return true; }
  if (e.type == Event::Hold && e.key == Key::Back) { home(); return true; }
  if (e.type == Event::Hold && (e.key == Key::Next || e.key == Key::Prev)) return source() && source()->hold_skip(e.key == Key::Next);
  if (e.type != Event::Click) return false;
  switch (e.key) {
    case Key::Back: case Key::Left: back(); return true;
    case Key::Home: case Key::Browse:
      // Home on the home screen shows what is playing, so the button toggles between the two.
      if (stack_.size() == 1 && mode_ != Mode::None) show_now(); else home();
      return true;
    case Key::NowPlaying: show_now(); return true;
    case Key::Alarm: open_alarms(); return true;
    case Key::Sleep: open_sleep(); return true;
    case Key::Search: open_search(); return true;
    case Key::Favorites: open_local(tr("Favourites"), "favs"); return true;
    case Key::Brightness: open_brightness(); return true;
    case Key::Play: if (!now().playing) toggle(); show_now(); return true;
    case Key::Pause: toggle(); return true;
    case Key::Add:
      if (mode_ == Mode::Radio) add_favorite(radio_.station);
      else if (mode_ == Mode::Server) server_.favourite();
      else toast(tr("Play a station first, then + keeps it"));
      return true;
    case Key::Next: case Key::Prev:
      (source() ? source() : &radio_)->skip(e.key == Key::Next);
      return true;
    default: return false;
  }
}

void App::ordered(std::function<void()> f) {
  ord_.push_back(std::move(f));
  if (!ord_busy_) next_ordered();
}
void App::next_ordered() {
  ord_busy_ = !ord_.empty();
  if (!ord_busy_) return;
  auto f = std::move(ord_.front());
  ord_.pop_front();
  async([this, f]() -> std::function<void()> { f(); return [this] { next_ordered(); }; });
}

// ---- Volume ----
Level App::level() const {
  if (clock_.ringing()) return {clock_.volume(mono_ms()), false};
  if (source() && source()->remote()) return source()->level();
  return {vol_, mute_};
}
void App::apply_volume() {
  int64_t ms = mono_ms();
  audio_.set_volume(clock_.ringing() ? clock_.volume(ms) : sleep_.volume(vol_, ms));
  audio_.set_mute(mute_ && !clock_.ringing());
}
void App::turn(int d) {
  dirty_ = true;
  vol_until_ = mono_ms() + 1500;
  if (clock_.ringing()) { clock_.turn(d, mono_ms()); apply_volume(); return; }
  if (source() && source()->remote()) {
    int v = source()->level().volume;
    if (v < 0) { vol_until_ = 0; toast(tr("This player has a fixed volume")); return; }
    source()->set_volume(v + d);
    return;
  }
  if (mute_ && d > 0) set_mute(false);
  set_volume(vol_ + d);
}
void App::set_volume(int v, bool show, bool tell) {
  vol_ = std::min(100, std::max(0, v));
  if (sleep_.fading(mono_ms())) { sleep_.off(); toast(tr("Sleep timer off"), Icon::Moon); }  // somebody is still awake
  st_.seti(hp_ ? "vol_hp" : "vol", vol_);
  apply_volume();
  if (tell) { vol_input_ = mono_ms(); vol_tell_ = true; }
  if (show) vol_until_ = mono_ms() + 1500;
  dirty_ = true;
  publish();
}
void App::follow_volume(int v) {
  if (!clock_.ringing() && mono_ms() - vol_input_ > 2000 && std::abs(v - vol_) > 1) set_volume(v, true, false);
}
void App::fade_volume(int v) {
  if (!clock_.ringing() && !sleep_.on() && mono_ms() - vol_input_ > 2000) audio_.set_volume(std::abs(v - vol_) > 1 ? v : vol_);
}
void App::set_mute(bool m) {
  if (!source() || !source()->remote()) { mute_ = m; apply_volume(); }
  if (source()) source()->set_mute(m);
  vol_until_ = mono_ms() + 1500;
  dirty_ = true;
  publish();
}

// ---- On and off ----
void App::wake() {
  power_ = true;
  off_since_ = 0;
  apply_theme();
}
void App::apply_theme() { theme::use(power_ ? st_.get("theme", "black") : "black"); }
void App::set_power(bool on) {
  dirty_ = true;
  if (on) {
    wake();
    if (clock_.snoozed()) end_snooze();  // who switches it on is up
    server_.cmd({"power", "1"});
    home();
    return;
  }
  power_ = false;
  apply_theme();
  off_since_ = mono_ms();
  resume_ = source() && source()->resumes();
  sleep_.off();
  take(Mode::None);  // a player in another room goes on playing
  apply_volume();
  server_.cmd({"power", "0"});
  show_now();
}
void App::switch_off() {  // the sleep timer
  if (source() && source()->remote()) source()->toggle();  // here it is meant to become quiet
  set_power(false);
}

// ---- Playing ----
void App::take(Mode m) {
  if (mode_ == m) return;
  Source* old = source();
  mode_ = m;
  if (old) old->leave();
  if (tone_) { trash(tone_); tone_.reset(); }
  apply_volume();  // the server may have faded to nothing
  if (m != Mode::Server && m != Mode::Blu) { audio_.set_track_gain_db(0); audio_.pause(false); }
  if (m != Mode::None) {
    if (!power_) wake();
    if (stack_.empty() || !dynamic_cast<TextScreen*>(stack_.back().get())) show_now();
  }
  dirty_ = true;
  publish();
}
void App::finished(Mode m) {
  if (mode_ != m) return;
  mode_ = Mode::None;
  dirty_ = true;
  publish();
}
void App::play_station(const Station& s) {
  if (s.url.empty()) return;
  take(Mode::Radio);
  radio_.tune(s);
  st_.set("last", s.dump());
  if (device::kTouch) st_.set("source", "radio");
  remember(s);
  if (!s.uuid.empty()) async([this, s]() -> std::function<void()> { dir_.clicked(s.uuid); return nullptr; });
  show_now();
}
void App::play_url(const std::string& url, const std::string& nm) {
  Station s;
  s.url = url;
  Url u;
  s.name = !nm.empty() ? nm : Url::parse(url, u) ? u.host : url;
  play_station(s);
}
void App::stop() { if (source()) source()->stop(); }
void App::toggle() {
  if (source()) source()->toggle(); else resume();
  dirty_ = true;
}
// Goes on with what this device has played last. The music server does that by itself.
void App::resume() {
#if SB_TOUCH
  if (st_.get("source") == "local" && local_.player.song()) { take(Mode::Local); local_.toggle(); return; }
#endif
  if (radio_.station.url.empty()) { home(); return; }
  take(Mode::Radio);
  radio_.tune(radio_.station);
}
void App::recall(int n) {
  std::string p = st_.get("preset" + std::to_string(n));
  if (p.empty()) { toast(device::kTouch ? strf(tr("Key %d is free. Hold it to save what is playing."), n) : strf(tr("Preset %d is free. Hold the button to save what is playing."), n), Icon::Star); return; }
  static const std::pair<const char*, Mode> kinds[] = {{"radio", Mode::Radio}, {"server", Mode::Server}, {"local", Mode::Local}, {"blu", Mode::Blu}};
  size_t bar = p.find('|');
  for (auto& k : kinds) if (p.compare(0, bar, k.first) == 0 && sources_[(int)k.second]) sources_[(int)k.second]->recall(p.substr(bar + 1));
}
void App::save_preset(int n) {
  std::string title, v = source() ? source()->bookmark(title) : "";
  if (v.empty()) {
    toast(mode_ == Mode::None ? tr("Play a station first, then hold the button") : mode_ == Mode::Blu ? tr("Choose the music here first, then hold the button") : tr("This cannot be saved on a button"));
    return;
  }
  st_.set("preset" + std::to_string(n), v);
  st_.flush();
  toast(strf(tr("Preset %d: "), n) + title, Icon::Check);
  publish();
}
std::string App::preset_name(int n) {
  std::string p = st_.get("preset" + std::to_string(n));
  if (starts_with(p, "radio|")) return Station::load(p.substr(6)).name;
  auto f = split(p, '|');
  return f.size() > 1 ? url_decode(f[1]) : "";
}
const std::vector<Station>& App::stations(const std::string& key) {
  std::string raw = st_.get(key);
  auto& c = station_lists_[key];
  if (c.first != raw) {
    c.second.clear();
    for (auto& l : split(raw, '\n')) { Station s = Station::load(l); if (!s.url.empty()) c.second.push_back(s); }
    c.first = raw;
  }
  return c.second;
}
bool App::is_favorite(const Station& s) {
  auto& v = stations("favs");
  return std::any_of(v.begin(), v.end(), [&](const Station& x) { return x.url == s.url; });
}
void App::save_stations(const std::string& key, const std::vector<Station>& v) {
  std::string s;
  for (auto& x : v) s += x.dump() + "\n";
  st_.set(key, s);
}
void App::add_favorite(const Station& s) {
  auto v = stations("favs");
  auto i = std::find_if(v.begin(), v.end(), [&](const Station& x) { return x.url == s.url; });
  if (i != v.end()) { v.erase(i); toast(tr("Removed from favourites"), Icon::Star); }
  else { v.push_back(s); toast(tr("Added to favourites"), Icon::StarFull); }
  save_stations("favs", v);
}
void App::remember(const Station& s) {
  auto v = stations("recent");
  v.erase(std::remove_if(v.begin(), v.end(), [&](const Station& x) { return x.url == s.url; }), v.end());
  v.insert(v.begin(), s);
  if (v.size() > 20) v.resize(20);
  save_stations("recent", v);
}

// ---- Alarm ----
void App::save_alarms() {
  st_.set("alarms", clock_.dump());
  st_.flush();
}
time_t App::next_alarm(time_t t) const {
  time_t n = clock_.next(t);
  return n && n - t < 24 * 3600 ? n : 0;
}
static void beep(Audio& a, std::atomic<bool>& stop) {
  uint32_t own = a.begin(44100, false, 100);
  std::vector<int32_t> b(441 * 2);
  int amp = 0;
  for (int t = 0; !stop; t++) {  // two short notes a second, growing for a minute
    int in = t % 100;
    bool on = in < 12 || (in >= 20 && in < 32);
    amp = std::min(dsp::kFs / 2, dsp::kFs / 24 + t * (dsp::kFs / 12000));
    for (int i = 0; i < 441; i++) {
      double env = !on ? 0 : in == 0 || in == 20 ? i / 441.0 : in == 11 || in == 31 ? 1 - i / 441.0 : 1;
      double p = 2 * M_PI * (in < 16 ? 880 : 1108.7) * (t * 441 + i) / 44100;
      b[2 * i] = b[2 * i + 1] = env > 0 ? (int32_t)(amp * env * (sin(p) + 0.3 * sin(2 * p)) / 1.3) : 0;
    }
    if (!a.write(own, b.data(), 441)) return;
  }
  a.end(own);
}
void App::ring(const AlarmEntry& a) {
  logf("alarm: ringing");
  forget_touch();
  if (!power_) wake();
  sleep_.off();
  if (mute_ && mode_ == Mode::Server) source()->set_mute(false);
  mute_ = false;
  clock_.ring(a, st_.geti("alarm_volume", 40), mono_ms());
  apply_volume();
  std::string p = a.preset > 0 ? st_.get("preset" + std::to_string(a.preset)) : "";
  if (a.preset < 0) take(Mode::None);  // only the beep
  else if (!p.empty() && !starts_with(p, "blu|")) recall(a.preset);  // the alarm has to sound here, not in another room
  else if (!radio_.station.url.empty()) play_station(radio_.station);
  else take(Mode::None);
  dirty_ = true;
}
// Makes sure that something is heard, even without a network.
void App::silence_check() {
  int64_t now = mono_ms();
  if (audio_.level() > 40) clock_.heard(now);
#if SB_TOUCH
  speaker_alarm();
  if (clock_.entry().preset < 0) clock_.heard(now);
#endif
  if (!tone_ && clock_.unheard(now)) {
    logf("alarm: no sound from the station, using the tone");
    take(Mode::None);
    tone_ = std::make_shared<Tone>();
    Tone* t = tone_.get();
    t->th = std::thread([this, t] { beep(audio_, t->stop); });
  }
  if (clock_.given_up(now)) answer_ring(false);
}
void App::answer_ring(bool more) {
  if (more) clock_.snooze(time(nullptr)); else clock_.off();
  forget_touch();
  vol_until_ = 0;
#if SB_TOUCH
  if (beeper_) { trash(beeper_); beeper_.reset(); }
#endif
  if (tone_) { trash(tone_); tone_.reset(); }
  set_power(false);
  if (more) toast(strf(device::kTouch ? tr("Again in %d minutes") : tr("Again in %d minutes. Power button: off"), AlarmClock::kSnoozeMinutes), Icon::Alarm);
}
void App::end_snooze() {
  clock_.off();
  toast(tr("Alarm off"), Icon::Alarm);
}
void App::set_sleep(int minutes) {
  sleep_.set(minutes, mono_ms());
  apply_volume();
  toast(minutes ? strf(tr("Off in %d minutes"), minutes) : tr("Sleep timer off"), Icon::Moon);
}

// ---- State ----
NowPlaying App::now() {
  NowPlaying n;
  n.mode = mode_;
  if (source()) source()->now(n);
  if (n.total) n.secs = std::min(n.secs, n.total);
  return n;
}
void App::publish() {
  NowPlaying n = source() && source()->remote() ? NowPlaying() : now();
  BluStatus s;
  s.ok = true;
  s.state = !n.playing ? (mode_ == Mode::None ? "stop" : "pause") : n.waiting ? "connecting" : mode_ == Mode::Radio ? "stream" : "play";
  s.title1 = n.title;
  s.title2 = n.line2;
  s.title3 = n.line3;
  s.image = starts_with(n.image, "http") ? n.image : "";
  s.service = n.source;
  s.format = n.quality;
  s.volume = vol_;
  s.mute = mute_;
  s.secs = n.secs;
  s.total = n.total;
  std::vector<BluSelf::Preset> p;
  uint32_t h = 7;
  for (int i = 1; i <= 6; i++) {
    std::string v = st_.get("preset" + std::to_string(i));
    if (!starts_with(v, "radio|")) continue;
    Station t = Station::load(v.substr(6));
    p.push_back({i, t.name, t.url, t.logo});
    for (char c : v) h = h * 31 + (uint8_t)c;
  }
  s.prid = std::to_string(h % 100000);
  {
    std::lock_guard<std::mutex> l(snap_m_);
    snap_ = s;
    snap_presets_ = p;
  }
  if (bluos_) bluos_->changed();
}
