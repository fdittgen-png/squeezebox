#include "sources.h"

#include <algorithm>
#include <cstdlib>

#include "app.h"

static std::string quality(const TrackInfo& i) {
  return i.codec.empty() ? "" : i.codec + (i.bitrate ? strf(" %d", i.bitrate) : "") + strf("  \xC2\xB7  %g kHz", i.rate / 1000.0);
}

void Source::stop() { a_.take(Mode::None); }

// ---- Internet radio ----
void RadioSource::drop() {
  if (play_) a_.trash(play_);
  play_.reset();
}
void RadioSource::tune(const Station& s) {
  drop();
  station = s;
  error_.clear();
  waits_ = false;
  play_ = std::make_shared<Play>(s.url);
  Play* p = play_.get();
  Track::Opts o;
  // After a drop-out start again with more in reserve, a little more every time.
  auto drops = std::make_shared<int>(0);
  o.on_dry = [p, drops] {
    int want = std::min(4, ++*drops) * 2000, rate = std::max(64, p->track ? p->track->info().bitrate : 128);
    int64_t end = mono_ms() + 12000;
    while (mono_ms() < end && p->stream.state() != NetStream::Ended && !p->stream.full() && (int64_t)p->stream.buffered() * 8 / rate < want) sleep_ms(50);
  };
  p->track.reset(new Track(a_.audio(), [p]() -> std::unique_ptr<Decoder> { std::string h = p->stream.hint(); return p->stream.state() == NetStream::Failed ? nullptr : make_decoder(p->stream, h); }, o));
  a_.publish();
  a_.redraw();
}
void RadioSource::toggle() {
  if (play_) { drop(); a_.publish(); }  // live radio cannot wait; Play tunes in again
  else tune(station);
}
void RadioSource::tick() {
  if (!play_) return;
  int s = (int)play_->stream.state() * 4 + (play_->track && play_->track->sounding()) * 2 + a_.audio().waiting();
  std::string t = play_->stream.title();
  if (s != seen_ || t != title_) { seen_ = s; title_ = t; a_.redraw(); a_.publish(); }
  if (!play_->track || !play_->track->finished()) return;
  std::string e = play_->stream.error();
  if (!e.empty()) {
    logf("radio: %s: %s", station.url.c_str(), e.c_str());
    waits_ = !a_.network();
    error_ = waits_ ? tr("No network. The station starts when it is back") : stream_error(e);
  } else if (play_->track->failed()) error_ = tr("This station's format is not supported");
  drop();
  if (error_.empty()) a_.finished(mode);
  a_.redraw();
  a_.publish();
}
void RadioSource::network() { if (waits_) tune(station); }
std::vector<Station> RadioSource::neighbours() {
  // The favourites, or the presets when there are none
  std::vector<Station> v = a_.stations("favs");
  if (v.empty()) for (int i = 1; i <= 6; i++) { std::string p = a_.store().get("preset" + std::to_string(i)); if (starts_with(p, "radio|")) v.push_back(Station::load(p.substr(6))); }
  return v;
}
bool RadioSource::can_skip() { return a_.stations("favs").size() > 1 || neighbours().size() > 1; }
void RadioSource::skip(bool next) {
  auto v = neighbours();
  if (v.empty()) { a_.toast(device::kTouch ? tr("Add favourites with the star to skip between them") : tr("Add favourites with + to skip between them"), Icon::Star); return; }
  int at = -1, n = (int)v.size();
  for (int i = 0; i < n; i++) if (v[i].url == station.url) at = i;
  a_.play_station(v[at < 0 ? 0 : (at + (next ? 1 : n - 1)) % n]);
}
void RadioSource::recall(const std::string& b) { a_.play_station(Station::load(b)); }
void RadioSource::now(NowPlaying& n) {
  n.title = station.name;
  n.source = tr("Internet radio");
  n.image = station.logo;
  n.error = error_;
  if (!play_) return;
  n.playing = true;
  auto st = play_->stream.state();
  bool sound = play_->track && play_->track->sounding();
  n.waiting = !sound || a_.audio().waiting();
  if (n.waiting) n.line3 = st == NetStream::Connecting ? tr("Connecting") : st == NetStream::Reconnecting ? tr("Reconnecting") : tr("Buffering");
  TrackInfo i = play_->track ? play_->track->info() : TrackInfo();
  n.line2 = i.title.empty() ? play_->stream.title() : i.title;
  n.quality = quality(i);
}

// ---- Music server ----
void ServerSource::start() {
  SlimPlayer::Hooks h;
  h.may_play = [this] {
    if (mono_ms() < block_) return false;
    a_.post([this] { a_.take(mode); });
    return true;
  };
  h.volume_db = [this](double db) { int v = volume_from_db(db); a_.post([this, v] { if (a_.mode() == mode) a_.fade_volume(v); }); };
  h.changed = [this] { a_.post([this] { at_ = 0; a_.redraw(); }); };
  h.signal = [this] { return a_.signal() < 0 ? 0xFFFF : a_.signal(); };
  std::string m = a_.mac(), id;
  for (auto& p : split(m, ':')) id += p;
  slim_.reset(new SlimPlayer(a_.audio(), m, id + id + id.substr(0, 8), h));
  slim_->set_name(a_.name());
}
void ServerSource::connect(const std::string& to, int p, const std::string& nm) {
  ip = to;
  port = p;
  name = nm;
  state_ = NowPlaying();
  missed_ = 0;
  if (slim_) slim_->connect(ip);
  a_.refresh_home();
}
void ServerSource::forget() { connect("", 9000, ""); }
void ServerSource::look() {
  if (known()) return;
  std::string want = a_.store().get("server", "auto");
  if (want == "auto") {
    if (finding_ || mono_ms() <= find_at_) return;
    finding_ = true;
    a_.async([this]() -> std::function<void()> {
      auto v = slim_discover();
      return [this, v] {
        finding_ = false;
        find_at_ = mono_ms() + (mono_ms() < 300000 || a_.mode() == mode ? 8000 : 30000);
        if (!v.empty() && !known() && a_.store().get("server", "auto") == "auto") connect(v[0].ip, v[0].port, v[0].name);
      };
    });
  } else if (want != "off") {
    auto p = split(want, ' ');
    if (p.size() > 1) connect(p[0], atoi(p[1].c_str()), p.size() > 2 ? want.substr(p[0].size() + p[1].size() + 2) : "");
  }
}
void ServerSource::background() {
  if (jump_until_ && mono_ms() > jump_until_) { jump_until_ = 0; a_.redraw(); }
  if (known() && mono_ms() - at_ > (a_.mode() == mode ? 1500 : 15000)) poll();
}
void ServerSource::cmd(std::vector<std::string> c) {
  if (!known()) return;
  std::string to = ip, id = a_.mac();
  int p = port;
  a_.ordered([=, this] { Lms(to, p, id).request(c); a_.post([this] { at_ = 0; }); });
}
void ServerSource::toggle() {
  if (!known()) { find_at_ = 0; a_.toast(tr("Looking for the music server"), Icon::Search); return; }
  cmd({"pause"});
}
void ServerSource::leave() {
  block_ = mono_ms() + 4000;  // until the server has understood that it should stop
  cmd({"stop"});
  if (slim_) slim_->stop_local();
}
void ServerSource::take() { block_ = 0; a_.take(mode); }
void ServerSource::skip(bool next) {
  if (int by = next ? state_.forward : -state_.back) {
    int64_t t = mono_ms();
    if (state_.playing) state_.secs += (int)((t - since_) / 1000);
    state_.secs = std::clamp(state_.secs + by, 0, std::max(0, state_.total - 5));  // the plugin stops there as well
    jumped_ = (t < jump_until_ && (jumped_ > 0) == next ? jumped_ : 0) + by;
    since_ = t;
    jump_until_ = t + 2500;
    a_.redraw();
  }
  cmd({"button", next ? "jump_fwd" : "jump_rew"});
}
bool ServerSource::hold_skip(bool next) {
  if (!state_.back && !state_.forward) return false;
  jump_until_ = 0;
  if (state_.has_order) cmd({"playlist", "index", next ? "+1" : "-1"});
  else if (next) a_.toast(tr("No other episode in the queue"));
  else seek(0);
  return true;
}
void ServerSource::seek(int s) { cmd({"time", std::to_string(s)}); state_.secs = s; at_ = since_ = mono_ms(); }
std::string ServerSource::bookmark(std::string& nm) {
  if (url.empty()) return "";
  nm = state_.title;
  return "server|" + url_encode(nm) + "|" + url_encode(url);
}
void ServerSource::recall(const std::string& b) {
  auto f = split(b, '|');
  if (!known()) { a_.toast(tr("The music server is not there")); return; }
  if (f.size() > 1) { take(); cmd({"playlist", "play", url_decode(f[1]), url_decode(f[0])}); }
}
void ServerSource::favourite() {
  if (url.empty()) return;
  cmd({"favorites", "add", "url:" + url, "title:" + state_.title});
  a_.toast(tr("Added to the server's favourites"), Icon::StarFull);
}
void ServerSource::set_order(int shuffle, int repeat) {
  if (shuffle != state_.shuffle) cmd({"playlist", "shuffle", std::to_string(shuffle)});
  if (repeat != state_.repeat) cmd({"playlist", "repeat", std::to_string(repeat)});
  state_.shuffle = shuffle;
  state_.repeat = repeat;
  a_.redraw();
}
void ServerSource::poll() {
  if (busy_) return;
  busy_ = true;
  std::string from = ip, id = a_.mac();
  int p = port;
  a_.async([=, this]() -> std::function<void()> {
    Lms l(from, p, id);
    Json j = l.request({"status", "-", "1", "tags:aABlcdJKNuxo"});
    return [=, this] {
      busy_ = false;
      at_ = mono_ms();
      if (from != ip) return;
      if (!j) {
        missed_++;
        if (lost()) a_.redraw();
        // Gone, and perhaps back somewhere else: look for it again
        if (missed_ > 1 && slim_ && !slim_->connected() && a_.store().get("server", "auto") == "auto") forget();
        return;
      }
      missed_ = 0;
      const Json& t = j["playlist_loop"][0];
      NowPlaying n;
      n.playing = j["mode"].s() == "play";
      n.title = t["title"].s();
      std::string remote = j["current_title"].s();
      n.line2 = t["artist"].s();
      n.line3 = t["album"].s(t["remote_title"].s());
      if (n.title.empty()) n.title = remote;
      n.secs = (int)j["time"].i();
      if (at_ < jump_until_ && t["url"].s() == url) n.secs = state_.secs; else since_ = at_;
      n.total = (int)j["duration"].i();
      n.can_seek = n.total > 0;
      n.can_skip = j["playlist_tracks"].i() > 1 || j["remote"].i();
      // One song alone has no order. That is also what comes from the Spotify app, which keeps the queue to itself.
      n.has_order = j["playlist_tracks"].i() > 1;
      n.shuffle = (int)j["playlist shuffle"].i();
      n.repeat = (int)j["playlist repeat"].i();
      std::string art = t["artwork_url"].s();
      if (art.empty() && !t["coverid"].s().empty()) art = "/music/" + t["coverid"].s() + "/cover";
      if (art.empty() && !t["artwork_track_id"].s().empty()) art = "/music/" + t["artwork_track_id"].s() + "/cover";
      n.image = l.art_url(art, device::kTouch ? 148 : 140);
      url = t["url"].s();
      index = (int)j["playlist_cur_index"].i();
      if (starts_with(url, "applepodcast:")) { n.back = (int)t["buttons"]["rew"].i(); n.forward = (int)t["buttons"]["fwd"].i(); }
      // Where the song comes from. The logos lie on the server, with the Apple Podcasts plugin; without them an icon is shown.
      auto from_app = [&](const char* name, const char* file) { n.source = name; n.logo = l.art_url(strf("/plugins/ApplePodcasts/html/images/%s.png", file), 18); };
      if (starts_with(url, "spoton:") || starts_with(url, "spotify:")) from_app("Spotify", "spotify");
      else if (starts_with(url, "applepodcast:")) from_app("Apple Podcasts", "podcasts");
      else if (j["remote"].i() && starts_with(url, "http")) n.source = tr("Internet radio");
      else if (!url.empty()) n.source = tr("Lyrion library");
      if (n.title != state_.title || n.playing != state_.playing || n.secs != state_.secs || n.image != state_.image ||
          n.has_order != state_.has_order || n.shuffle != state_.shuffle || n.repeat != state_.repeat) a_.redraw();
      state_ = n;
      if (a_.mode() == mode) {
        // What is set there. The gain it sends also moves when it fades around a pause.
        if (const Json& v = j["mixer volume"]) a_.follow_volume(std::max(0, (int)v.i()));
        a_.publish();
      }
    };
  });
}
bool ServerSource::lost() const { return !known() || (missed_ > 2 && !(slim_ && slim_->connected())); }
void ServerSource::now(NowPlaying& n) {
  n = state_;
  n.mode = mode;
  if (n.source.empty()) n.source = label();
  if (lost()) { n.playing = false; n.error = tr("The music server does not answer"); return; }
  if (n.playing) n.secs += (int)((mono_ms() - since_) / 1000);
  if (mono_ms() < jump_until_) n.jumped = jumped_;
  n.quality = quality(slim_ ? slim_->info() : TrackInfo());
}

// ---- AirPlay ----
void AirPlaySource::start() {
  AirPlay::Hooks h;
  h.may_play = [this] { a_.post([this] { a_.take(mode); }); return true; };
  h.volume = [this](int v) { a_.post([this, v] { if (a_.mode() != mode) return; a_.set_mute(v < 0); if (v >= 0) a_.set_volume(v, true, false); }); };
  h.changed = [this] { a_.post([this] { if (!air_->info().active) a_.finished(mode); a_.redraw(); }); };
  air_.reset(new AirPlay(a_.audio(), a_.config().airplay, a_.config().tmp, h));
  if (a_.store().geti("airplay", 1)) air_->start(a_.name());
}
void AirPlaySource::enable(bool on) {
  if (!air_) return;
  std::string n = a_.name();
  a_.async([this, on, n]() -> std::function<void()> { air_->stop(); if (on) air_->start(n); return nullptr; });
}
void AirPlaySource::remote_key(const std::string& k) { a_.async([this, k]() -> std::function<void()> { air_->remote(k); return nullptr; }); }
void AirPlaySource::now(NowPlaying& n) {
  AirInfo i = air_->info();
  n.title = i.title.empty() ? "AirPlay" : i.title;
  n.line2 = i.artist;
  n.line3 = i.album;
  n.playing = i.playing;
  n.source = i.client.empty() ? "AirPlay" : i.client;
  n.quality = "AirPlay";
  if (!i.art.empty()) n.image = "airplay:" + i.title + i.album + std::to_string(i.art.size());
  n.can_skip = true;
}

// ---- Line in ----
void LineInSource::start() {
  a_.take(mode);
  leave();
  run_ = std::make_shared<Run>();
  Run* p = run_.get();
  p->th = std::thread([this, p] {
    const AudioConfig& cfg = a_.audio().config();
    Mixer m;
    Pcm in;
    std::vector<int32_t> b(256 * 2);
    if (m.open(cfg.ctl.c_str())) { m.set("PGA Capture Switch", 1); m.set("PGA Capture Volume", 0); }
    int bits = a_.audio().bits();
    if (!in.open(cfg.capture.c_str(), true, 44100, bits, 256, 2048)) { a_.post([this] { error_ = tr("Line in is not available"); a_.redraw(); }); return; }
    uint32_t own = a_.audio().begin(44100, false, 20);
    while (!p->stop) {
      int n = in.read(b.data(), 256);
      if (n <= 0) break;
      if (bits == 16) { auto* s = (int16_t*)b.data(); for (int i = n * 2 - 1; i >= 0; i--) b[i] = s[i] * 4096; }
      else for (int i = 0; i < n * 2; i++) b[i] = (int32_t)((uint32_t)b[i] << 8) >> 4;
      if (!a_.audio().write(own, b.data(), n)) break;
    }
    a_.audio().end(own);
  });
}
void LineInSource::leave() {
  if (run_) a_.trash(run_);
  run_.reset();
  error_.clear();
}
void LineInSource::now(NowPlaying& n) { n.title = n.source = tr("Line in"); n.playing = error_.empty(); n.error = error_; }

// ---- BluOS player in another room ----
void BluSource::cmd(const std::string& path) {
  BluPlayer p = player;
  a_.ordered([p, path] { BluClient(p.ip, p.port).get(path, nullptr, nullptr, 20000); });
}
void BluSource::leave() {
  if (follow_) a_.trash(follow_);
  follow_.reset();
  tell_ = false;
}
void BluSource::control(const BluPlayer& p) {
  if (follow_ && a_.mode() == mode && player.ip == p.ip) { a_.show_now(); return; }
  a_.take(mode);
  leave();
  player = p;
  st_ = BluStatus();
  at_ = 0;
  follow_ = std::make_shared<Follow>();
  Follow* f = follow_.get();
  f->th = std::thread([this, f, p] {
    BluClient c(p.ip, p.port);
    std::string etag;
    while (!f->stop) {
      int64_t t = mono_ms();
      BluStatus s = c.status(etag, 60, &f->stop);
      if (f->stop) return;
      if (s.ok) s.image = c.image_url(s.image);
      etag = s.ok ? s.etag : "";
      a_.post([this, s, p] {
        if (a_.mode() != mode || p.ip != player.ip) return;
        int v = st_.volume;
        st_ = s;
        if (turned_ && mono_ms() - turned_ < 2000) st_.volume = v;  // the knob is still moving
        at_ = mono_ms();
        a_.redraw();
      });
      // The interface asks for at least a second between requests, longer when there is no answer.
      for (int64_t end = t + (s.ok ? 1000 : 5000); mono_ms() < end && !f->stop;) sleep_ms(50);
    }
  });
  a_.show_now();
}
void BluSource::order(const BluPlayer& p, const std::string& path, const std::string& title) {
  control(p);
  cmd(path);
  order_ = path;
  order_name_ = title;
  order_ip_ = p.ip;
}
std::string BluSource::bookmark(std::string& nm) {
  // The interface does not say how to bring back what is playing, only what was started from here is known.
  if (order_.empty() || order_ip_ != player.ip) return "";
  nm = order_name_;
  return "blu|" + url_encode(nm) + "|" + url_encode(player.name) + "|" + url_encode(player.ip) + "|" + url_encode(order_);
}
void BluSource::recall(const std::string& b) {
  auto f = split(b, '|');
  if (f.size() < 4) return;
  std::string nm = url_decode(f[1]), addr = url_decode(f[2]);
  auto all = a_.blu_players();
  auto p = std::find_if(all.begin(), all.end(), [&](const BluPlayer& x) { return x.name == nm; });
  if (p == all.end()) p = std::find_if(all.begin(), all.end(), [&](const BluPlayer& x) { return x.ip == addr; });
  if (p == all.end()) { a_.toast(strf(tr("The BluOS player %s is not there"), nm.c_str())); return; }
  order(*p, url_decode(f[3]), url_decode(f[0]));
}
void BluSource::seek(int s) { cmd(strf("/Play?seek=%d", s)); st_.secs = s; at_ = mono_ms(); }
void BluSource::set_volume(int v) {
  st_.volume = std::min(100, std::max(0, v));
  turned_ = mono_ms();
  tell_ = true;
}
void BluSource::set_mute(bool m) { st_.mute = m; cmd(strf("/Volume?mute=%d", (int)m)); }
void BluSource::tick() {
  if (!tell_ || mono_ms() - sent_ < 200) return;  // not for every click of the knob
  tell_ = false;
  sent_ = mono_ms();
  cmd(strf("/Volume?level=%d&tell_slaves=1", st_.volume));
}
void BluSource::now(NowPlaying& n) {
  n.title = st_.title1.empty() ? player.name : st_.title1;
  n.line2 = st_.title2;
  n.line3 = st_.title3;
  n.playing = st_.playing();
  n.waiting = st_.state == "connecting";
  n.source = player.name;
  n.quality = st_.service + (st_.format.empty() ? "" : "  \xC2\xB7  " + st_.format);
  n.image = st_.image;
  n.secs = st_.secs + (n.playing ? (int)((mono_ms() - at_) / 1000) : 0);
  n.total = st_.total;
  n.can_seek = n.total > 0;
  n.can_skip = true;
  if (!st_.ok && at_) n.error = tr("The player does not answer");
}
