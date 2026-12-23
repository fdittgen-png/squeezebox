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
#if SB_TOUCH
#include "sink_touch.h"
#endif

namespace {
constexpr int kIdleMenuMs = 30000;      // menus give way to what is playing
constexpr int kRingMinutes = 60, kSnoozeMinutes = 9;
constexpr time_t kClockValid = 1735689600;  // 2025: before that the clock has not been set
}  // namespace
std::shared_ptr<Screen> make_now_screen();  // screens.cpp
std::shared_ptr<Screen> make_ring_screen();

// ---- Alarm times ----
AlarmEntry AlarmEntry::load(const std::string& s) {
  AlarmEntry a;
  int on = 0;
  if (sscanf(s.c_str(), "%d|%d|%d|%d", &on, &a.minutes, &a.repeat, &a.preset) != 4) return a;
  a.on = on;
  a.minutes = std::min(1439, std::max(0, a.minutes));
  return a;
}
time_t AlarmEntry::next(time_t now) const {
  if (!on) return 0;
  for (int d = 0; d < 9; d++) {
    tm t;
    localtime_r(&now, &t);
    t.tm_mday += d;
    t.tm_hour = minutes / 60;
    t.tm_min = minutes % 60;
    t.tm_sec = 0;
    t.tm_isdst = -1;
    time_t w = mktime(&t);
    if (w <= now) continue;
    bool weekend = t.tm_wday == 0 || t.tm_wday == 6;
    if ((repeat == 1 && weekend) || (repeat == 2 && !weekend)) continue;
    return w;
  }
  return 0;
}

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
  if (!cv_.load_fonts(cfg_.share + "/fonts")) logf("ui: fonts missing in %s", cfg_.share.c_str());
  last_input_ = mono_ms();
  load_alarms();
#if SB_TOUCH
  setup_outputs();
  audio_.on_jack = [this] {
    post([this] {
      std::string u = usb_output(audio_.sink());
      toast(u.empty() ? "Sound goes to the built-in outputs" : "Sound goes to " + u, u.empty() ? Icon::Speaker : Icon::Usb);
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
        toast(h ? "Headphones" : "Loudspeaker", h ? Icon::Headphone : Icon::Speaker);
      } else if (audio_.line_in()) toast("Line in connected: choose it on the home screen", Icon::LineIn);
      else if (mode_ == Mode::LineIn) stop();
      dirty_ = true;
      refresh_home();
    });
  };
#endif
  audio_.start();
  hp_ = audio_.headphones();
  vol_ = st_.geti(hp_ ? "vol_hp" : "vol", hp_ ? 20 : 30);
  apply_volume();
  station_ = Station::load(st_.get("last"));
  for (int i = 0; i < 3; i++)
    workers_.emplace_back([this] {
      for (;;) {
        std::function<std::function<void()>()> j;
        {
          std::unique_lock<std::mutex> l(qm_);
          jcv_.wait(l, [&] { return quit_ || !jobs_.empty(); });
          if (quit_) return;
          j = std::move(jobs_.front());
          jobs_.pop_front();
        }
        auto then = j();
        j = nullptr;
        if (then) post(std::move(then));
      }
    });
  if (cfg_.hardware) {
    disp_.open();
    in_.start([this](const Event& e) { post([this, e] { input(e); }); });
    bat_ = board_.battery();
  }
  if (cfg_.services) {
    SlimPlayer::Hooks h;
    h.may_play = [this] {
      if (mono_ms() < server_block_) return false;
      post([this] { take(Mode::Server); });
      return true;
    };
    h.volume_db = [this](double db) {
      int v = volume_from_db(db);
      post([this, v] { if (mode_ == Mode::Server && mono_ms() - vol_input_ > 2000 && std::abs(v - vol_) > 1) set_volume(v, true, false); });
    };
    h.changed = [this] { post([this] { lms_at_ = 0; dirty_ = true; }); };
    h.signal = [this] { return wifi_signal_ < 0 ? 0xFFFF : wifi_signal_; };
    std::string m = mac(), id;
    for (auto& p : split(m, ':')) id += p;
    slim_.reset(new SlimPlayer(audio_, m, id + id + id.substr(0, 8), h));
    slim_->set_name(name());
    AirPlay::Hooks ah;
    ah.may_play = [this] { post([this] { take(Mode::AirPlay); }); return true; };
    ah.volume = [this](int v) { post([this, v] { if (mode_ != Mode::AirPlay) return; set_mute(v < 0); if (v >= 0) set_volume(v, true, false); }); };
    ah.changed = [this] {
      post([this] {
        AirInfo i = air_->info();
        if (mode_ == Mode::AirPlay && !i.active) { mode_ = Mode::None; publish(); }
        dirty_ = true;
      });
    };
    air_.reset(new AirPlay(audio_, cfg_.airplay, cfg_.tmp, ah));
    if (st_.geti("airplay", 1)) air_->start(name());
    BluSelf s;
    s.name = name();
    s.mac = m;
    s.status = [this] { std::lock_guard<std::mutex> l(snap_m_); return snap_; };
    s.presets = [this] { std::lock_guard<std::mutex> l(snap_m_); return snap_presets_; };
    s.command = [this](const std::string& c, const std::string& v) {
      post([this, c, v] {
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
    blu_.reset(new Bluos);
    blu_->on_players = [this] { post([this] { dirty_ = true; refresh_home(); }); };
    blu_->start(s, true);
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
  {
    std::lock_guard<std::mutex> l(qm_);
    jobs_.clear();
  }
  jcv_.notify_all();
#if SB_TOUCH
  save_queue();
  beeper_.reset();
  local_.reset();
  if (lib_) lib_->stop();
#endif
  follow_.reset();
  slim_.reset();
  if (air_) air_->stop();
  blu_.reset();
  radio_.reset();
  linein_.reset();
  tone_.reset();
  for (auto& t : workers_) t.join();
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
void App::async(std::function<std::function<void()>()> w) {
  std::lock_guard<std::mutex> l(qm_);
  jobs_.push_back(std::move(w));
  jcv_.notify_one();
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
  if (t / 60 != last_minute_) {
    last_minute_ = t / 60;
    dirty_ = true;
    if (t > kClockValid && !ringing_)
      for (auto& a : alarms_) {
        time_t n = a.next(t - t % 60 - 1);
        if (n && n / 60 == t / 60) { AlarmEntry r = a; if (a.repeat == 3) { a.on = false; save_alarms(); } ring(r); break; }
      }
  }
  if (snooze_at_ && t >= snooze_at_) { snooze_at_ = 0; AlarmEntry a = AlarmEntry::load(st_.get("ring")); ring(a); }
  if (ringing_) silence_check();
  if (sleep_at_) {
    int64_t left = sleep_at_ - now;
    if (left <= 0) { sleep_at_ = 0; int v = sleep_volume_; sleep_volume_ = -1; set_power(false); if (v >= 0) { vol_ = v; apply_volume(); } }
    else if (left < 30000) { if (sleep_volume_ < 0) sleep_volume_ = vol_; vol_ = std::max(1, (int)(sleep_volume_ * left / 30000)); apply_volume(); }
  }
  // Tell the server or the BluOS player about the knob, but not for every click of it.
  if (vol_tell_ && now - vol_sent_ > 200) {
    vol_tell_ = false;
    vol_sent_ = now;
    if (mode_ == Mode::Server) server_cmd({"mixer", "volume", std::to_string(vol_)});
    if (mode_ == Mode::Blu) blu_cmd(strf("/Volume?level=%d&tell_slaves=1", blu_st_.volume));
  }
  if (mode_ == Mode::Radio && radio_) {
    int s = (int)radio_->stream.state() * 4 + (radio_->track && radio_->track->sounding()) * 2 + audio_.waiting();
    std::string title = radio_->stream.title();
    if (s != radio_seen_ || title != radio_title_) { radio_seen_ = s; radio_title_ = title; dirty_ = true; publish(); }
    if (radio_->track && radio_->track->finished()) {
      radio_error_ = radio_->stream.error();
      if (radio_->track->failed() && radio_error_.empty()) radio_error_ = "This station's format is not supported";
      trash(radio_);
      radio_.reset();
      if (radio_error_.empty()) { mode_ = Mode::None; }
      dirty_ = true;
      publish();
    }
  }
#if SB_TOUCH
  local_tick();
#endif
  if (lms_ip_.size() && now - lms_at_ > (mode_ == Mode::Server ? 1500 : 15000)) poll_server();
  if (now - last_input_ > kIdleMenuMs && top() && !top()->keep() && !ringing_) {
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
  auto ifs = interfaces();
  online_ = false;
  for (auto& i : ifs) online_ |= i.addr >> 16 != 0xA9FE;
  if (was != online_) dirty_ = true;
  if (cfg_.hardware) {
    async([this]() -> std::function<void()> {
      int s = wifi_.signal();
      Battery b = board_.battery();
      return [this, s, b] {
        if (s / 25 != wifi_signal_ / 25 || b.percent / 25 != bat_.percent / 25 || b.charging != bat_.charging || b.on_battery != bat_.on_battery) dirty_ = true;
        wifi_signal_ = s;
        bat_ = b;
        if (b.low && !bat_warned_) toast("Battery low: please connect the power supply", Icon::Battery);
        bat_warned_ = b.low;
      };
    });
    // On battery and switched off for an hour: really off. The clock chip switches on for the next alarm.
    if (!power_ && bat_.on_battery && off_since_ && mono_ms() - off_since_ > 3600000) {
      logf("power: switching off to save the battery");
      run_program({"/sbin/poweroff"}, 5000);
      off_since_ = 0;
    }
    time_t nx = snooze_at_;
    for (auto& a : alarms_) { time_t n = a.next(time(nullptr)); if (n && (!nx || n < nx)) nx = n; }
    if (nx) nx -= 90;  // starting takes about a minute
    if (nx != wake_set_) { wake_set_ = nx; board_.set_wake_alarm(nx); }
  }
  if (cfg_.services && online_) {
    if (mono_ms() > clock_try_) check_clock();
    std::string want = st_.get("server", "auto");
    if (want == "auto" && lms_ip_.empty() && !finding_ && mono_ms() > find_at_) {
      finding_ = true;
      async([this]() -> std::function<void()> {
        auto v = slim_discover();
        return [this, v] { finding_ = false; find_at_ = mono_ms() + (mono_ms() < 300000 ? 8000 : 30000); if (!v.empty() && lms_ip_.empty() && st_.get("server", "auto") == "auto") { lms_name_ = v[0].name; connect_server(v[0].ip, v[0].port); } };
      });
    } else if (want != "auto" && want != "off" && lms_ip_.empty()) {
      auto p = split(want, ' ');
      if (p.size() > 2) lms_name_ = want.substr(p[0].size() + p[1].size() + 2);
      if (p.size() > 1) connect_server(p[0], atoi(p[1].c_str()));
    }
  }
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
  if (ringing_) base = 100;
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
  if (top() && top()->is_now()) return;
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
  toast_until_ = mono_ms() + 2600;
  dirty_ = true;
}
const Image* App::image(const std::string& url, int size) {
  if (url.empty()) return nullptr;
  std::string key = std::to_string(size) + url;
  for (auto i = pics_.begin(); i != pics_.end(); ++i)
    if (i->key == key) { pics_.splice(pics_.begin(), pics_, i); return i->done ? &pics_.front().im : nullptr; }
  auto wanted = std::make_shared<std::atomic<bool>>(true);
  pics_.push_front({key, Image(), false, wanted});
  while (pics_.size() > (device::kTouch ? 80 : 40)) { *pics_.back().wanted = false; pics_.pop_back(); }  // scrolled past: not worth loading
  std::string air = starts_with(url, "airplay:") ? air_->info().art : "";
  async([this, url, key, size, air, wanted]() -> std::function<void()> {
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
    return [this, key, im] { for (auto& p : pics_) if (p.key == key) { p.im = im; p.done = true; dirty_ = true; } };
  });
  return nullptr;
}
void App::render() {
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
    bool blu = mode_ == Mode::Blu;
    int v = blu ? blu_st_.volume : vol_;
    bool m = blu ? blu_st_.mute : mute_;
    cv_.round_rect(20, 176, 280, 52, 12, theme::panel);
    cv_.icon(m ? Icon::Mute : hp_ && !blu ? Icon::Headphone : Icon::Speaker, 32, 190, 24, m ? theme::bad : theme::text);
    cv_.round_rect(68, 198, 172, 8, 4, theme::line);
    if (v > 0) cv_.round_rect(68, 198, std::max(8, 172 * v / 100), 8, 4, m ? theme::faint : theme::accent);
    cv_.text(244, 210, std::to_string(std::max(0, v)), 20, theme::text, true, 46, Align::Right);
  } else if (toast_until_ > now) {
    auto l = cv_.wrap(toast_, 16, true, 220, 2);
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
  if (ringing_) {
    if (e.type == Event::Volume) { set_volume(vol_ + e.delta); ring_volume_ = 0; return; }
    if (e.type != Event::Click) return;
    if (e.key == Key::Power || e.key == Key::Pause) end_ring();
    else snooze();
    return;
  }
  if (e.type == Event::Click && e.key == Key::Power) { set_power(!power_); return; }
  if (!power_) {
    // Anything that means "play something" also switches on. Everything else only wakes the light.
    bool play = (e.type == Event::Click && (e.key == Key::Play || e.key == Key::Pause)) || (e.type == Event::Click && e.key >= Key::Preset1 && e.key <= Key::Preset6);
    if (e.type == Event::Click && e.key == Key::Alarm) { power_ = true; open_alarms(); return; }
    if (!play && !(e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Home))) return;
    set_power(true);
    if (!play) return;
  }
  if (e.type == Event::Volume) {
    static int64_t last = 0;
    int64_t dt = mono_ms() - last;
    last = mono_ms();
    int d = e.delta * (dt < 60 ? 2 : 1);  // quick turns cover more
    if (mode_ == Mode::Blu) {
      if (blu_st_.volume < 0) { toast("This player has a fixed volume"); return; }
      blu_st_.volume = std::min(100, std::max(0, blu_st_.volume + d));
      blu_at_ = mono_ms();
      vol_input_ = mono_ms();
      vol_tell_ = true;
      vol_until_ = mono_ms() + 1500;
    } else { if (mute_ && d > 0) set_mute(false); set_volume(vol_ + d); }
    return;
  }
  if (e.type == Event::Click && e.key == Key::Mute) { set_mute(mode_ == Mode::Blu ? !blu_st_.mute : !mute_); return; }
  if (top() && top()->event(e, *this)) return;
  if (transport(e)) return;
  if (e.type == Event::Turn) { back(); return; }
  // Held long enough: really off, also without battery. Power switches on again. The Touch has no button that
  // could do that.
  if (!device::kTouch && e.type == Event::Hold && e.key == Key::Power && cfg_.hardware) {
    push(std::make_shared<NoteScreen>("Switching off", "The Radio shuts down. Press the power button to start it again.", Icon::Bolt));
    render();
    st_.flush();
    ordered([] { run_program({"/sbin/poweroff"}, 10000); });
  }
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
    case Key::Favorites: open_local("Favourites", "favs"); return true;
    case Key::Brightness: open_brightness(); return true;
    case Key::Play: if (!now().playing) toggle(); show_now(); return true;
    case Key::Pause: toggle(); return true;
    case Key::Add:
      if (mode_ == Mode::Radio) add_favorite(station_);
      else if (mode_ == Mode::Server && !lms_url_.empty()) { server_cmd({"favorites", "add", "url:" + lms_url_, "title:" + lms_now_.title}); toast("Added to the server's favourites", Icon::StarFull); }
      else toast("Play a station first, then + keeps it");
      return true;
    case Key::Next: case Key::Prev: {
      bool nx = e.key == Key::Next;
      if (mode_ == Mode::Server) server_cmd({"button", nx ? "jump_fwd" : "jump_rew"});
      else if (mode_ == Mode::Blu) blu_cmd(nx ? "/Skip" : "/Back");
#if SB_TOUCH
      else if (mode_ == Mode::Local) { local_->step(nx ? 1 : -1); publish(); }
#endif
      else if (mode_ == Mode::AirPlay) async([this, nx]() -> std::function<void()> { air_->remote(nx ? "nextitem" : "previtem"); return nullptr; });
      else {
        // For radio: step through the favourites, or the presets when there are none.
        auto v = stations("favs");
        if (v.empty()) for (int i = 1; i <= 6; i++) { std::string p = st_.get("preset" + std::to_string(i)); if (starts_with(p, "radio|")) v.push_back(Station::load(p.substr(6))); }
        if (v.empty()) { toast("Add favourites with + to skip between them", Icon::Star); return true; }
        int at = -1;
        for (size_t i = 0; i < v.size(); i++) if (v[i].url == station_.url) at = (int)i;
        play_station(v[at < 0 ? 0 : (at + (nx ? 1 : (int)v.size() - 1)) % v.size()]);
      }
      return true;
    }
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
void App::apply_volume() {
  audio_.set_volume(vol_);
  audio_.set_mute(mute_);
}
void App::set_volume(int v, bool show, bool tell) {
  vol_ = std::min(100, std::max(0, v));
  if (sleep_volume_ >= 0) { sleep_volume_ = -1; sleep_at_ = 0; toast("Sleep timer off", Icon::Moon); }
  st_.seti(hp_ ? "vol_hp" : "vol", vol_);
  apply_volume();
  if (tell) { vol_input_ = mono_ms(); vol_tell_ = mode_ == Mode::Server; }
  if (show) vol_until_ = mono_ms() + 1500;
  dirty_ = true;
  publish();
}
void App::set_mute(bool m) {
  if (mode_ == Mode::Blu) { blu_st_.mute = m; blu_cmd(strf("/Volume?mute=%d", (int)m)); }
  else { mute_ = m; apply_volume(); if (mode_ == Mode::Server) server_cmd({"mixer", "muting", m ? "1" : "0"}); }
  vol_until_ = mono_ms() + 1500;
  dirty_ = true;
  publish();
}
void App::set_power(bool on) {
  power_ = on;
  off_since_ = on ? 0 : mono_ms();
  if (!on) {
    sleep_at_ = 0;
    if (mode_ == Mode::Blu) { mode_ = Mode::None; trash(follow_); follow_.reset(); }  // the other player keeps playing
    else stop();
    if (!lms_ip_.empty()) server_cmd({"power", "0"});
    show_now();
  } else {
    if (!lms_ip_.empty()) server_cmd({"power", "1"});
    home();
  }
  dirty_ = true;
}

// ---- Playing ----
// Makes `m` the source and silences all others.
void App::take(Mode m) {
  if (mode_ == m && m != Mode::Radio && m != Mode::LineIn) return;
  Mode old = mode_;
  mode_ = m;
  if (radio_) { trash(radio_); radio_.reset(); }
  if (linein_) { trash(linein_); linein_.reset(); }
  if (tone_) { trash(tone_); tone_.reset(); }
#if SB_TOUCH
  if (old == Mode::Local && m != Mode::Local) { save_queue(); local_->stop(); }
#endif
  if (m != Mode::Blu && follow_) { trash(follow_); follow_.reset(); }
  if (old == Mode::Server && m != Mode::Server) {
    server_block_ = mono_ms() + 4000;  // until the server has understood that it should stop
    server_cmd({"stop"});
    slim_->stop_local();
  }
  if (old == Mode::AirPlay && m != Mode::AirPlay) air_->kick();
  if (m != Mode::Server && m != Mode::Blu) { audio_.set_track_gain_db(0); audio_.pause(false); }
  if (m != Mode::None && !power_) { power_ = true; off_since_ = 0; }
  if (m != Mode::None && old != m && !dynamic_cast<TextScreen*>(top())) show_now();
  radio_error_.clear();
  dirty_ = true;
  publish();
}
void App::play_station(const Station& s) {
  if (s.url.empty()) return;
  if (mode_ != Mode::Radio) take(Mode::Radio);
  else if (radio_) { trash(radio_); radio_.reset(); }
  station_ = s;
  radio_error_.clear();
  radio_since_ = mono_ms();
  radio_ = std::make_shared<RadioPlay>(s.url);
  RadioPlay* p = radio_.get();
  Track::Opts o;
  // After a drop-out start again with more in reserve, a little more every time.
  auto drops = std::make_shared<int>(0);
  o.on_dry = [p, drops] {
    int want = std::min(4, ++*drops) * 2000, rate = std::max(64, p->track ? p->track->info().bitrate : 128);
    int64_t end = mono_ms() + 12000;
    while (mono_ms() < end && p->stream.state() != NetStream::Ended && !p->stream.full() && (int64_t)p->stream.buffered() * 8 / rate < want) sleep_ms(50);
  };
  p->track.reset(new Track(audio_, [p]() -> std::unique_ptr<Decoder> { std::string h = p->stream.hint(); return p->stream.state() == NetStream::Failed ? nullptr : make_decoder(p->stream, h); }, o));
  st_.set("last", s.dump());
  if (device::kTouch) st_.set("source", "radio");
  remember(s);
  if (!s.uuid.empty()) async([this, s]() -> std::function<void()> { dir_.clicked(s.uuid); return nullptr; });
  show_now();
  publish();
}
void App::play_url(const std::string& url, const std::string& nm) {
  Station s;
  s.url = url;
  Url u;
  s.name = !nm.empty() ? nm : Url::parse(url, u) ? u.host : url;
  play_station(s);
}
void App::stop() {
  if (mode_ == Mode::Server) { server_cmd({"stop"}); return; }
  if (mode_ == Mode::Blu) { blu_cmd("/Stop"); return; }
  take(Mode::None);
}
void App::toggle() {
  switch (mode_) {
    case Mode::Radio:
      if (radio_) { trash(radio_); radio_.reset(); publish(); }  // live radio cannot wait; Play tunes in again
      else play_station(station_);
      break;
    case Mode::Server: server_cmd({"pause"}); break;
    case Mode::Blu: blu_cmd(blu_st_.playing() ? "/Pause" : "/Play"); break;
    case Mode::AirPlay: async([this]() -> std::function<void()> { air_->remote("playpause"); return nullptr; }); break;
    case Mode::LineIn: stop(); break;
    case Mode::Local:
#if SB_TOUCH
      local_toggle();
#endif
      break;
    case Mode::None:
#if SB_TOUCH
      if (st_.get("source") == "local" && local_ && local_->song()) { take(Mode::Local); local_toggle(); break; }
#endif
      if (!station_.url.empty()) play_station(station_);
      else home();
  }
  dirty_ = true;
}
void App::recall(int n) {
  std::string p = st_.get("preset" + std::to_string(n));
  size_t bar = p.find('|');
  if (p.empty()) { toast(device::kTouch ? strf("Key %d is free. Hold it to save what is playing.", n) : strf("Preset %d is free. Hold the button to save what is playing.", n), Icon::Star); return; }
  std::string kind = p.substr(0, bar), v = p.substr(bar + 1);
  if (kind == "radio") play_station(Station::load(v));
  else if (kind == "server") {
    auto f = split(v, '|');
    if (lms_ip_.empty()) { toast("The music server is not there"); return; }
    if (f.size() > 1) { server_block_ = 0; take(Mode::Server); server_cmd({"playlist", "play", url_decode(f[1]), url_decode(f[0])}); }
#if SB_TOUCH
  } else if (kind == "local") {
    auto f = split(v, '|');
    if (f.size() > 1) play_preset_local(url_decode(f[1]));
#endif
  } else if (kind == "blu") {
    auto f = split(v, '|');
    if (f.size() < 4) return;
    if (blu_)
      for (auto& pl : blu_->players())
        if (pl.name == url_decode(f[1]) || pl.ip == url_decode(f[2])) { blu_player_ = pl; take(Mode::Blu); follow_blu(); blu_cmd(url_decode(f[3])); return; }
    toast("The BluOS player is not there");
  }
}
void App::save_preset(int n) {
  std::string v, nm;
  if (mode_ == Mode::Radio) { v = "radio|" + station_.dump(); nm = station_.name; }
  else if (mode_ == Mode::Server && !lms_url_.empty()) { nm = lms_now_.title; v = "server|" + url_encode(nm) + "|" + url_encode(lms_url_); }
#if SB_TOUCH
  else if (mode_ == Mode::Local && local_->song()) { const Song& s = *local_->song(); nm = s.album.empty() ? s.title : s.album; v = "local|" + url_encode(nm) + "|" + url_encode(s.path); }
#endif
  if (v.empty()) { toast("Play a station first, then hold the button"); return; }
  st_.set("preset" + std::to_string(n), v);
  st_.flush();
  toast(strf("Preset %d: ", n) + nm, Icon::Check);
  publish();
}
std::vector<Station> App::stations(const std::string& key) {
  std::vector<Station> v;
  for (auto& l : split(st_.get(key), '\n')) { Station s = Station::load(l); if (!s.url.empty()) v.push_back(s); }
  return v;
}
void App::save_stations(const std::string& key, const std::vector<Station>& v) {
  std::string s;
  for (auto& x : v) s += x.dump() + "\n";
  st_.set(key, s);
}
void App::add_favorite(const Station& s) {
  auto v = stations("favs");
  auto i = std::find_if(v.begin(), v.end(), [&](const Station& x) { return x.url == s.url; });
  if (i != v.end()) { v.erase(i); toast("Removed from favourites", Icon::Star); }
  else { v.push_back(s); toast("Added to favourites", Icon::StarFull); }
  save_stations("favs", v);
}
void App::remember(const Station& s) {
  auto v = stations("recent");
  v.erase(std::remove_if(v.begin(), v.end(), [&](const Station& x) { return x.url == s.url; }), v.end());
  v.insert(v.begin(), s);
  if (v.size() > 20) v.resize(20);
  save_stations("recent", v);
}
void App::line_in() {
  take(Mode::LineIn);
  linein_ = std::make_shared<LineIn>();
  LineIn* p = linein_.get();
  p->th = std::thread([this, p] {
    Mixer m;
    Pcm in;
    std::vector<int32_t> b(256 * 2);
    if (m.open(cfg_.audio.ctl.c_str())) { m.set("PGA Capture Switch", 1); m.set("PGA Capture Volume", 0); }
    int bits = audio_.bits();
    if (!in.open(cfg_.audio.capture.c_str(), true, 44100, bits, 256, 2048)) { post([this] { radio_error_ = "Line in is not available"; dirty_ = true; }); return; }
    uint32_t own = audio_.begin(44100, false, 20);
    while (!p->stop) {
      int n = in.read(b.data(), 256);
      if (n <= 0) break;
      if (bits == 16) { auto* s = (int16_t*)b.data(); for (int i = n * 2 - 1; i >= 0; i--) b[i] = s[i] * 4096; }
      else for (int i = 0; i < n * 2; i++) b[i] = (int32_t)((uint32_t)b[i] << 8) >> 4;
      if (!audio_.write(own, b.data(), n)) break;
    }
    audio_.end(own);
  });
}

// ---- Alarm ----
void App::load_alarms() {
  alarms_.clear();
  for (auto& l : split(st_.get("alarms"), '\n')) if (!l.empty()) alarms_.push_back(AlarmEntry::load(l));
}
void App::save_alarms() {
  std::string s;
  for (auto& a : alarms_) s += a.dump() + "\n";
  st_.set("alarms", s);
  st_.flush();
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
  st_.set("ring", a.dump());
  if (!power_) { power_ = true; off_since_ = 0; }
  sleep_at_ = 0;
  if (!ringing_) vol_before_ring_ = vol_;
  ring_volume_ = st_.geti("alarm_volume", 40);
  ring_since_ = ring_heard_ = mono_ms();
  set_mute(false);
  vol_ = std::max(5, ring_volume_ / 4);
  apply_volume();
  std::string p = a.preset ? st_.get("preset" + std::to_string(a.preset)) : "";
#if SB_TOUCH
  ring_preset_ = a.preset;
#endif
  if (a.preset < 0) take(Mode::None);  // only the beep
  else if (a.preset && !p.empty() && !starts_with(p, "blu|")) recall(a.preset);  // the alarm has to sound here, not in another room
  else if (!station_.url.empty()) play_station(station_);
  ringing_ = true;
  push(make_ring_screen());
}
// Raises the volume slowly, and makes sure that something is heard even without a network.
void App::silence_check() {
  int64_t now = mono_ms();
  if (ring_volume_ && vol_ < ring_volume_ && now - ring_since_ > (int64_t)(vol_ - ring_volume_ / 4) * 1500) { vol_++; apply_volume(); dirty_ = true; }
  if (audio_.level() > 40) ring_heard_ = now;
#if SB_TOUCH
  speaker_alarm();
  if (ring_preset_ < 0) ring_heard_ = now;
#endif
  if (!tone_ && now - ring_heard_ > 12000) {
    logf("alarm: no sound from the station, using the tone");
    take(Mode::None);
    tone_ = std::make_shared<Tone>();
    Tone* t = tone_.get();
    t->th = std::thread([this, t] { beep(audio_, t->stop); });
  }
  if (now - ring_since_ > kRingMinutes * 60000) end_ring();
}
void App::snooze() {
  snooze_at_ = time(nullptr) + kSnoozeMinutes * 60;
  end_ring();
  snooze_at_ = time(nullptr) + kSnoozeMinutes * 60;
  toast(strf("Again in %d minutes. Power button: off", kSnoozeMinutes), Icon::Alarm);
}
void App::end_ring() {
  ringing_ = false;
  snooze_at_ = 0;
#if SB_TOUCH
  if (beeper_) { trash(beeper_); beeper_.reset(); }
#endif
  if (tone_) { trash(tone_); tone_.reset(); }
  int v = vol_before_ring_;
  set_power(false);
  vol_ = v;
  st_.seti(hp_ ? "vol_hp" : "vol", vol_);
  apply_volume();
}
void App::set_sleep(int minutes) {
  sleep_at_ = minutes ? mono_ms() + minutes * 60000ll : 0;
  toast(minutes ? strf("Off in %d minutes", minutes) : "Sleep timer off", Icon::Moon);
}

// ---- Server ----
void App::connect_server(const std::string& ip, int port) {
  lms_ip_ = ip;
  lms_port_ = port;
  lms_now_ = NowPlaying();
  if (slim_) slim_->connect(ip);
  refresh_home();
}
void App::server_cmd(std::vector<std::string> cmd) {
  if (lms_ip_.empty()) return;
  std::string ip = lms_ip_, id = mac();
  int port = lms_port_;
  ordered([=, this] { Lms(ip, port, id).request(cmd); post([this] { lms_at_ = 0; }); });
}
void App::poll_server() {
  if (lms_busy_) return;
  lms_busy_ = true;
  std::string ip = lms_ip_, id = mac();
  int port = lms_port_;
  async([=, this]() -> std::function<void()> {
    Lms l(ip, port, id);
    Json j = l.request({"status", "-", "1", "tags:aAlcdJKNuxo"});
    return [=, this] {
      lms_busy_ = false;
      lms_at_ = mono_ms();
      if (!j || ip != lms_ip_) { if (!j && slim_ && !slim_->connected() && st_.get("server", "auto") == "auto") { lms_ip_.clear(); slim_->connect(""); } return; }
      const Json& t = j["playlist_loop"][0];
      NowPlaying n;
      n.mode = Mode::Server;
      n.playing = j["mode"].s() == "play";
      n.title = t["title"].s();
      std::string remote = j["current_title"].s();
      n.line2 = t["artist"].s();
      n.line3 = t["album"].s(t["remote_title"].s());
      if (n.title.empty()) n.title = remote;
      n.source = lms_name_.empty() ? "Music server" : lms_name_;
      n.secs = (int)j["time"].i();
      n.total = (int)j["duration"].i();
      n.can_seek = n.total > 0;
      n.can_skip = j["playlist_tracks"].i() > 1 || j["remote"].i();
      std::string art = t["artwork_url"].s();
      if (art.empty() && !t["coverid"].s().empty()) art = "/music/" + t["coverid"].s() + "/cover";
      if (art.empty() && !t["artwork_track_id"].s().empty()) art = "/music/" + t["artwork_track_id"].s() + "/cover";
      n.image = l.art_url(art, device::kTouch ? 148 : 120);
      lms_url_ = t["url"].s();
      if (n.title != lms_now_.title || n.playing != lms_now_.playing || n.secs != lms_now_.secs || n.image != lms_now_.image) { dirty_ = true; }
      lms_now_ = n;
      if (mode_ == Mode::Server) publish();
    };
  });
}

// ---- BluOS player in another room ----
void App::blu_cmd(const std::string& path) {
  BluPlayer p = blu_player_;
  ordered([p, path] { BluClient(p.ip, p.port).get(path, nullptr, nullptr, 20000); });
}
void App::follow_blu() {
  if (follow_) trash(follow_);
  follow_ = std::make_shared<Follow>();
  blu_st_ = BluStatus();
  Follow* f = follow_.get();
  BluPlayer p = blu_player_;
  f->th = std::thread([this, f, p] {
    BluClient c(p.ip, p.port);
    std::string etag;
    while (!f->stop) {
      int64_t t = mono_ms();
      BluStatus s = c.status(etag, 60, &f->stop);
      if (f->stop) return;
      if (s.ok) s.image = c.image_url(s.image);
      etag = s.ok ? s.etag : "";
      post([this, s, p] {
        if (mode_ != Mode::Blu || p.ip != blu_player_.ip) return;
        int v = blu_st_.volume;
        blu_st_ = s;
        if (mono_ms() - vol_input_ < 2000) blu_st_.volume = v;  // the knob is still moving
        blu_at_ = mono_ms();
        dirty_ = true;
      });
      // The interface asks for at least a second between requests, longer when there is no answer.
      for (int64_t end = t + (s.ok ? 1000 : 5000); mono_ms() < end && !f->stop;) sleep_ms(50);
    }
  });
}

// ---- State ----
NowPlaying App::now() {
  NowPlaying n;
  n.mode = mode_;
  switch (mode_) {
    case Mode::Radio: {
      n.title = station_.name;
      n.source = "Radio";
      n.image = station_.logo;
      n.error = radio_error_;
      if (!radio_) break;
      n.playing = true;
      auto st = radio_->stream.state();
      bool sound = radio_->track && radio_->track->sounding();
      n.waiting = !sound || audio_.waiting();
      if (n.waiting) n.line3 = st == NetStream::Connecting ? "Connecting" : st == NetStream::Reconnecting ? "Reconnecting" : "Buffering";
      TrackInfo i = radio_->track ? radio_->track->info() : TrackInfo();
      n.line2 = i.title.empty() ? radio_->stream.title() : i.title;
      if (!i.codec.empty()) n.quality = i.codec + (i.bitrate ? strf(" %d", i.bitrate) : "") + strf("  \xC2\xB7  %g kHz", i.rate / 1000.0);
      break;
    }
    case Mode::Server: {
      n = lms_now_;
      n.error.clear();
      n.mode = Mode::Server;
      if (n.playing) n.secs += (int)((mono_ms() - lms_at_) / 1000);
      TrackInfo i = slim_ ? slim_->info() : TrackInfo();
      if (!i.codec.empty()) n.quality = i.codec + (i.bitrate ? strf(" %d", i.bitrate) : "") + strf("  \xC2\xB7  %g kHz", i.rate / 1000.0);
      break;
    }
    case Mode::AirPlay: {
      AirInfo i = air_->info();
      n.title = i.title.empty() ? "AirPlay" : i.title;
      n.line2 = i.artist;
      n.line3 = i.album;
      n.playing = i.playing;
      n.source = i.client.empty() ? "AirPlay" : i.client;
      n.quality = "AirPlay";
      if (!i.art.empty()) n.image = "airplay:" + i.title + i.album + std::to_string(i.art.size());
      n.can_skip = true;
      break;
    }
    case Mode::LineIn: n.title = "Line in"; n.playing = radio_error_.empty(); n.source = "Line in"; n.error = radio_error_; break;
    case Mode::Blu:
      n.title = blu_st_.title1.empty() ? blu_player_.name : blu_st_.title1;
      n.line2 = blu_st_.title2;
      n.line3 = blu_st_.title3;
      n.playing = blu_st_.playing();
      n.waiting = blu_st_.state == "connecting";
      n.source = blu_player_.name;
      n.quality = blu_st_.service + (blu_st_.format.empty() ? "" : "  \xC2\xB7  " + blu_st_.format);
      n.image = blu_st_.image;
      n.secs = blu_st_.secs + (n.playing ? (int)((mono_ms() - blu_at_) / 1000) : 0);
      n.total = blu_st_.total;
      n.can_seek = n.total > 0;
      n.can_skip = true;
      if (!blu_st_.ok && blu_at_) n.error = "The player does not answer";
      break;
    case Mode::Local:
#if SB_TOUCH
      local_now(n);
#endif
      break;
    case Mode::None: break;
  }
  if (n.total) n.secs = std::min(n.secs, n.total);
  return n;
}
void App::publish() {
  NowPlaying n = mode_ == Mode::Blu ? NowPlaying() : now();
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
  if (blu_) blu_->changed();
}
