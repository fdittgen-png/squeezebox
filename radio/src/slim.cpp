#include "slim.h"

#include <algorithm>
#include <arpa/inet.h>
#include <cmath>
#include <cstring>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include "device.h"

// ---- Discovery ----
SlimServer slim_parse_reply(const std::string& p, const std::string& ip) {
  SlimServer s;
  if (p.empty() || p[0] != 'E') return s;
  s.ip = ip;
  for (size_t i = 1; i + 5 <= p.size();) {
    std::string t = p.substr(i, 4);
    size_t n = (uint8_t)p[i + 4];
    std::string v = p.substr(i + 5, n);
    if (t == "NAME") s.name = to_utf8(v);
    if (t == "IPAD" && !v.empty()) s.ip = v;
    if (t == "JSON") s.port = atoi(v.c_str());
    if (t == "VERS") s.version = v;
    if (t == "UUID") s.uuid = v;
    i += 5 + n;
  }
  if (s.port <= 0) s.port = 9000;
  if (s.name.empty()) s.name = s.ip;
  return s;
}
std::vector<SlimServer> slim_discover(int wait_ms) {
  std::vector<SlimServer> out;
  int fd = udp_socket(0, true);
  if (fd < 0) return out;
  std::string q = "e";
  for (const char* t : {"IPAD", "NAME", "JSON", "VERS", "UUID"}) { q += t; q += '\0'; }
  for (auto& f : interfaces()) {
    sockaddr_in a{};
    a.sin_family = AF_INET;
    a.sin_port = htons(3483);
    a.sin_addr.s_addr = inet_addr(f.bcast.c_str());
    for (int k = 0; k < 2; k++) sendto(fd, q.data(), q.size(), 0, (sockaddr*)&a, sizeof a);
  }
  int64_t end = mono_ms() + wait_ms;
  for (int left; (left = (int)(end - mono_ms())) > 0;) {
    pollfd p{fd, POLLIN, 0};
    if (poll(&p, 1, left) <= 0) break;
    char b[1500];
    sockaddr_in a{};
    socklen_t l = sizeof a;
    ssize_t n = recvfrom(fd, b, sizeof b, 0, (sockaddr*)&a, &l);
    if (n <= 0) continue;
    SlimServer s = slim_parse_reply(std::string(b, n), inet_ntoa(a.sin_addr));
    if (!s.ip.empty() && std::find(out.begin(), out.end(), s) == out.end()) out.push_back(s);
  }
  close(fd);
  return out;
}

// ---- Stream data ----
static void be(std::string& s, uint64_t v, int n) { while (n--) s += (char)(v >> (8 * n)); }
static uint32_t rd(const std::string& d, size_t o, int n) { uint32_t v = 0; for (int i = 0; i < n; i++) v = v << 8 | (o + i < d.size() ? (uint8_t)d[o + i] : 0); return v; }

class SlimPlayer::Source : public ByteSource {
 public:
  Source(const std::string& ip, int port, const std::string& request, bool wait_cont, uint64_t& total)
      : ring_(2 << 20), hold_(wait_cont), total_(total) {
    th_ = std::thread([=, this] { run(ip, port, request); });
  }
  ~Source() override {
    cancel();
    th_.join();
  }
  void cancel() {
    cancel_ = true;
    std::lock_guard<std::mutex> l(m_);
    cv_.notify_all();
  }
  int read(uint8_t* b, int n) override {
    std::unique_lock<std::mutex> l(m_);
    cv_.wait(l, [&] { return cancel_ || (!hold_ && (fill_ || done_)); });
    if (cancel_ || !fill_) return 0;
    size_t k = std::min({(size_t)n, fill_, ring_.size() - head_});
    memcpy(b, &ring_[head_], k);
    head_ = (head_ + k) % ring_.size();
    fill_ -= k;
    cv_.notify_all();
    return (int)k;
  }
  void go(int meta) {
    std::lock_guard<std::mutex> l(m_);
    meta_ = left_ = meta;
    hold_ = false;
    cv_.notify_all();
  }
  size_t fill() { std::lock_guard<std::mutex> l(m_); return fill_; }
  size_t size() const { return ring_.size(); }
  bool done() { std::lock_guard<std::mutex> l(m_); return done_; }
  uint64_t received() { std::lock_guard<std::mutex> l(m_); return total_; }
  // Events and packets for the server, collected by the protocol thread.
  std::vector<std::string> events() { std::lock_guard<std::mutex> l(m_); return std::move(ev_); }
  std::string take_headers() { std::lock_guard<std::mutex> l(m_); return std::move(resp_); }
  std::string take_meta() { std::lock_guard<std::mutex> l(m_); return std::move(metaq_); }

 private:
  void event(const char* e) { std::lock_guard<std::mutex> l(m_); ev_.push_back(e); }
  bool put(const uint8_t* b, size_t n) {
    std::unique_lock<std::mutex> l(m_);
    cv_.wait(l, [&] { return cancel_ || !hold_; });  // icy data can only be told apart after "cont"
    total_ += n;
    while (n && !cancel_) {
      if (meta_ && need_) {
        size_t k = std::min(n, (size_t)need_);
        mbuf_.append((const char*)b, k);
        b += k; n -= k; need_ -= (int)k;
        if (!need_) { metaq_ = mbuf_; mbuf_.clear(); }
        continue;
      }
      if (meta_ && !left_) { need_ = *b++ * 16; n--; left_ = meta_; continue; }
      cv_.wait(l, [&] { return cancel_ || fill_ < ring_.size(); });
      size_t w = (head_ + fill_) % ring_.size(), k = std::min({n, ring_.size() - fill_, ring_.size() - w});
      if (meta_) k = std::min(k, (size_t)left_);
      memcpy(&ring_[w], b, k);
      fill_ += k; b += k; n -= k;
      if (meta_) left_ -= (int)k;
      cv_.notify_all();
    }
    return !cancel_;
  }
  void run(const std::string& ip, int port, const std::string& request) {
    Conn c(&cancel_);
    bool ok = c.connect(ip, port, port == 443, 10000, false) && c.write(request);
    if (ok) {
      event("STMc");
      event("STMe");
      std::string h;
      char b[8192];
      int n;
      size_t e = std::string::npos;
      while (e == std::string::npos && h.size() < 65536 && (n = c.read(b, sizeof b, 30000)) > 0) { h.append(b, n); e = h.find("\r\n\r\n"); }
      if (e != std::string::npos) {
        { std::lock_guard<std::mutex> l(m_); resp_ = h.substr(0, e + 4); ev_.push_back("STMh"); }
        ok = put((const uint8_t*)h.data() + e + 4, h.size() - e - 4);
        while (ok && (n = c.read(b, sizeof b, 60000)) > 0) ok = put((const uint8_t*)b, n);
      }
    }
    std::lock_guard<std::mutex> l(m_);
    done_ = true;
    if (!ok && !cancel_) ev_.push_back("STMn");
    cv_.notify_all();
  }
  Cancel cancel_{false};
  std::mutex m_;
  std::condition_variable cv_;
  std::vector<uint8_t> ring_;
  size_t head_ = 0, fill_ = 0;
  bool hold_, done_ = false;
  int meta_ = 0, left_ = 0, need_ = 0;
  uint64_t& total_;
  std::string mbuf_, metaq_, resp_;
  std::vector<std::string> ev_;
  std::thread th_;
};

// ---- Player protocol ----
SlimPlayer::SlimPlayer(Audio& a, const std::string& mac, const std::string& uuid, Hooks h) : a_(a), mac_(mac), uuid_(uuid), h_(std::move(h)) {
  th_ = std::thread([this] { run(); });
}
SlimPlayer::~SlimPlayer() {
  stop_ = cancel_ = true;
  th_.join();
}
void SlimPlayer::connect(const std::string& ip) {
  std::lock_guard<std::mutex> l(m_);
  if (ip == next_ip_) return;
  next_ip_ = ip;
  change_ = true;
}
std::string SlimPlayer::server() const { std::lock_guard<std::mutex> l(m_); return next_ip_; }
void SlimPlayer::set_name(const std::string& n) { std::lock_guard<std::mutex> l(m_); if (n != name_) { name_ = n; dirty_name_ = true; } }
bool SlimPlayer::active() { std::lock_guard<std::mutex> l(m_); return cur_ && cur_->track && !cur_->under; }
TrackInfo SlimPlayer::info() { std::lock_guard<std::mutex> l(m_); return cur_ && cur_->track ? cur_->track->info() : TrackInfo(); }
void SlimPlayer::stop_local() {
  std::lock_guard<std::mutex> l(m_);
  if (cur_ && cur_->src) cur_->src->cancel();
  if (old_ && old_->src) old_->src->cancel();
}

void SlimPlayer::run() {
  int wait = 1000;
  while (!stop_) {
    std::string ip;
    { std::lock_guard<std::mutex> l(m_); ip = next_ip_; ip_ = ip; change_ = false; }
    if (ip.empty()) { sleep_ms(300); continue; }
    Conn c(&cancel_);
    if (c.connect(ip, 3483, false, 5000)) {
      wait = 1000;
      session(c);
      connected_ = false;
      quit();
      h_.changed();
    }
    for (int t = 0; t < wait && !stop_ && !change_; t += 200) sleep_ms(200);
    wait = std::min(wait * 2, 30000);
  }
  quit();
}
void SlimPlayer::send(Conn& c, const std::string& op, const std::string& body) {
  std::string s = op;
  be(s, body.size(), 4);
  c.write(s + body);
}
void SlimPlayer::session(Conn& c) {
  std::string b;
  b += (char)12;  // "squeezeplay" family; the model name below tells the server which one
  b += (char)0;
  for (int i = 0; i < 6; i++) b += (char)strtol(mac_.substr(i * 3, 2).c_str(), nullptr, 16);
  for (int i = 0; i < 16; i++) b += (char)strtol(uuid_.substr(i * 2, 2).c_str(), nullptr, 16);
  be(b, 0, 2);
  be(b, bytes_, 8);
  b += "EN";
  b += strf("Model=%s,ModelName=%s,", device::kSlimModel, device::kName);
  b += "Firmware=8.0.1-sbradio,Balance=0,ImmediateCrossfade,test,AccuratePlayPoints=1,"
       "MaxSampleRate=" + std::to_string(device::kMaxRate) + ",flc,ogg,ops,aac,mp3,pcm";
  send(c, "HELO", b);
  int64_t heard = mono_ms();
  std::string buf;
  while (!stop_ && !change_) {
    char t[4096];
    int n = c.read(t, sizeof t, 50);
    if (n == 0 || n == -1) return;
    if (n > 0) { buf.append(t, n); heard = mono_ms(); }
    if (mono_ms() - heard > 40000) return;
    while (buf.size() >= 2) {
      size_t len = rd(buf, 0, 2);
      if (len < 4 || buf.size() < len + 2) break;
      std::string p = buf.substr(2, len);
      buf.erase(0, len + 2);
      if (!connected_) { connected_ = true; { std::lock_guard<std::mutex> l(m_); dirty_name_ = !name_.empty(); } h_.changed(); }
      packet(c, p.substr(0, 4), p.substr(4));
      if (change_) return;
    }
    timer(c);
  }
}
void SlimPlayer::packet(Conn& c, const std::string& op, const std::string& d) {
  if (op == "strm" && d.size() >= 24) return strm(c, d);
  if (op == "cont") {
    std::lock_guard<std::mutex> l(m_);
    if (cur_ && cur_->src) { cur_->src->go((int)rd(d, 0, 4)); cur_->autostart = cur_->autostart == '2' ? '0' : '1'; }
  } else if (op == "audg" && d.size() >= 18) {
    double g = rd(d, 10, 4) / 65536.0;  // the sixteen bit fields in front are for older hardware
    h_.volume_db(g > 0 ? 20 * log10(g) : -120);
  } else if (op == "grfb" && d.size() >= 2) {
    if (h_.brightness) h_.brightness((int16_t)rd(d, 0, 2));
  } else if (op == "setd" && !d.empty() && d[0] == 0) {
    if (d.size() > 1) { std::lock_guard<std::mutex> l(m_); name_ = d.substr(1, d.find('\0', 1) - 1); }
    else { std::lock_guard<std::mutex> l(m_); dirty_name_ = !name_.empty(); }
  } else if (op == "serv" && d.size() >= 4) {
    // The server hands this player over to another one.
    uint32_t v = rd(d, 0, 4);
    if (v > 0xFFFFFF) connect(strf("%u.%u.%u.%u", v >> 24, v >> 16 & 255, v >> 8 & 255, v & 255));
  }
}
void SlimPlayer::quit() {
  std::unique_ptr<Play> a, b;
  { std::lock_guard<std::mutex> l(m_); a = std::move(old_); b = std::move(cur_); }
  for (auto* p : {&a, &b}) {
    if (!*p) continue;
    if ((*p)->src) (*p)->src->cancel();
    if ((*p)->track) (*p)->track->stop();
    p->reset();
  }
}
void SlimPlayer::strm(Conn& c, const std::string& d) {
  char cmd = d[0];
  uint32_t arg = rd(d, 14, 4);
  if (cmd == 's') {
    if (!h_.may_play()) { stat(c, "STMn"); return; }
    std::unique_ptr<Play> p(new Play), gone;
    p->autostart = d[1];
    p->format = d[2];
    p->threshold = (uint8_t)d[7] * 1024;
    int port = (int)rd(d, 18, 2);
    uint32_t ip = rd(d, 20, 4);
    std::string host = ip ? strf("%u.%u.%u.%u", ip >> 24, ip >> 16 & 255, ip >> 8 & 255, ip & 255) : ip_;
    bool gapless;
    {
      std::lock_guard<std::mutex> l(m_);
      gone = std::move(old_);
      if (cur_ && cur_->decoded && !cur_->under) old_ = std::move(cur_);  // still sounding: continue behind it
      else if (cur_) { gone = std::move(cur_); }
      gapless = (bool)old_;
      bytes_ = 0;
    }
    if (gone) { if (gone->src) gone->src->cancel(); gone->track.reset(); gone.reset(); }
    p->src.reset(new Source(host, port, d.substr(24), p->autostart >= '2', bytes_));
    if (p->format == 'n') { std::lock_guard<std::mutex> l(m_); cur_ = std::move(p); return; }
    a_.set_track_gain_db(arg ? 20 * log10(arg / 65536.0) : 0);
    if (!gapless) a_.pause(true);
    else p->resumed = true;
    Track::Opts o;
    o.gapless = gapless;
    o.prebuffer_ms = 250;
    Source* s = p->src.get();
    char f = p->format, size = d[3], rate = d[4], ch = d[5], endian = d[6];
    p->dry_mark = a_.underruns();
    p->track.reset(new Track(a_, [=]() -> std::unique_ptr<Decoder> {
      if (f == 'p' && size != '?') {
        static const int rates[] = {11025, 22050, 32000, 44100, 48000, 8000, 12000, 16000, 24000, 96000, 88200, 176400, 192000, 352800, 384000};
        RawPcm r;
        r.bits = size >= '0' && size <= '3' ? 8 * (size - '0' + 1) : 16;
        int i = rate - '0';
        r.rate = i >= 0 && i < 15 ? rates[i] : 44100;
        r.channels = ch == '1' ? 1 : 2;
        r.big_endian = endian == '0';
        return make_pcm_decoder(*s, r);
      }
      const char* h = f == 'm' ? "mp3" : f == 'f' ? "flac" : f == 'o' || f == 'u' ? "ogg" : f == 'a' ? (size == '5' ? "mp4" : "aac") : "";
      return make_decoder(*s, h);
    }, o));
    { std::lock_guard<std::mutex> l(m_); cur_ = std::move(p); }
    h_.changed();
  } else if (cmd == 'q' || cmd == 'f') {
    if (cmd == 'q' || cur_) { quit(); stat(c, "STMf"); h_.changed(); }
  } else if (cmd == 'p') {
    if (arg) a_.shift_ms((int)arg);
    else { a_.pause(true); stat(c, "STMp"); h_.changed(); }
  } else if (cmd == 'a') a_.shift_ms(-(int)arg);
  else if (cmd == 'u') {
    if (arg) a_.resume_at(mono_ms() + (int32_t)(arg - (uint32_t)mono_ms()));
    else a_.pause(false);
    { std::lock_guard<std::mutex> l(m_); if (cur_) cur_->resumed = cur_->full = true; }
    stat(c, "STMr");
    h_.changed();
  } else if (cmd == 't') stat(c, "STMt", arg);
}
void SlimPlayer::stat(Conn& c, const char* ev, uint32_t ts) {
  std::string b = ev;
  size_t fill = 0, size = 2 << 20;
  int64_t el = 0;
  uint64_t got = 0;
  {
    std::lock_guard<std::mutex> l(m_);
    Play* p = cur_ && !cur_->started && old_ && old_->track ? old_.get() : cur_.get();
    if (cur_ && cur_->src) { fill = cur_->src->fill(); got = cur_->src->received(); }
    if (p && p->track) el = p->track->played_ms();
  }
  uint32_t out = (uint32_t)a_.queued_ms() * 353;  // bytes at 44.1 kHz, 32 bit stereo: only the ratio matters
  be(b, 0, 3);
  be(b, size, 4);
  be(b, fill, 4);
  be(b, got, 8);
  be(b, h_.signal ? h_.signal() & 0xFFFF : 0xFFFF, 2);
  be(b, (uint32_t)mono_ms(), 4);
  be(b, 705600, 4);
  be(b, out, 4);
  be(b, el / 1000, 4);
  be(b, 0, 2);
  be(b, el, 4);
  be(b, ts, 4);
  be(b, 0, 2);
  send(c, "STAT", b);
  last_stat_ = mono_ms();
}
void SlimPlayer::timer(Conn& c) {
  std::string name;
  { std::lock_guard<std::mutex> l(m_); if (dirty_name_) { name = name_; dirty_name_ = false; } }
  if (!name.empty()) send(c, "SETD", std::string(1, '\0') + name + '\0');
  Play* p = cur_.get();  // only this thread replaces it
  if (p && p->src) {
    for (auto& e : p->src->events()) stat(c, e.c_str());
    std::string h = p->src->take_headers(), m = p->src->take_meta();
    if (!h.empty()) send(c, "RESP", h);
    if (!m.empty()) send(c, "META", m);
  }
  if (p && p->track) {
    Track& t = *p->track;
    if (!p->full && (p->src->received() >= (uint64_t)p->threshold || p->src->done()) && (a_.queued_ms() > 200 || t.decoded())) {
      p->full = true;
      if (p->autostart == '1' && !p->resumed) { a_.pause(false); p->resumed = true; }
      else if (!p->resumed) stat(c, "STMl");
    }
    if (!p->started && p->resumed && t.sounding()) {
      p->started = true;
      std::unique_ptr<Play> gone;
      { std::lock_guard<std::mutex> l(m_); gone = std::move(old_); }
      if (gone) { gone->src->cancel(); gone->track.reset(); }
      stat(c, "STMs");
      h_.changed();
    }
    if (!p->decoded && t.decoded()) {
      if (t.failed()) stat(c, "STMn");
      p->decoded = true;
      stat(c, "STMd");
    }
    if (!p->under && p->decoded && t.finished()) { p->under = true; stat(c, "STMu"); h_.changed(); }
    if (!p->decoded && p->started && a_.underruns() != p->dry_mark) { p->dry_mark = a_.underruns(); stat(c, "STMo"); }
    if (p->started && !p->under && mono_ms() - last_stat_ > 1000) stat(c, "STMt");
  }
}

// ---- JSON interface ----
Json Lms::request(const std::vector<std::string>& cmd, std::string* err) {
  std::string body = "{\"id\":1,\"method\":\"slim.request\",\"params\":[" + Json::quote(id_) + ",[";
  for (size_t i = 0; i < cmd.size(); i++) body += (i ? "," : "") + Json::quote(cmd[i]);
  body += "]]}";
  HttpOpts o;
  o.method = "POST";
  o.content_type = "application/json";
  o.body = body;
  o.timeout_ms = 20000;
  std::string out;
  if (!http_fetch(strf("http://%s:%d/jsonrpc.js", ip_.c_str(), port_), out, o, 4 << 20, nullptr, err)) return Json();
  return Json::parse(out)["result"];
}
std::string Lms::art_url(const std::string& r, int size) const {
  if (r.empty() || r.find("://") != std::string::npos) return r;
  std::string p = r[0] == '/' ? r : "/" + r;
  // Covers of the local library exist in any size: /music/1234/cover -> /music/1234/cover_150x150_o
  if (r.find('/') == std::string::npos) p = "/music/" + r + "/cover";
  size_t dot = p.rfind('.'), slash = p.rfind('/');
  std::string sfx = strf("_%dx%d_o", size, size);
  if (p.find("_o") == std::string::npos) p = dot != std::string::npos && dot > slash ? p.substr(0, dot) + sfx + p.substr(dot) : p + sfx;
  return strf("http://%s:%d", ip_.c_str(), port_) + p;
}
SlimPage Lms::parse(const Json& r) {
  SlimPage p;
  if (!r) { p.error = "The server does not answer"; return p; }
  p.base = r["base"];
  p.total = (int)r["count"].i();
  p.start = (int)r["offset"].i();
  p.title = r["title"].s();
  if (p.title.empty()) p.title = r["window"]["text"].s();
  for (auto& it : r["item_loop"].arr) {
    SlimItem m;
    m.raw = it;
    auto lines = split(to_utf8(it["text"].s()), '\n');
    m.text = trim(lines[0]);
    for (size_t i = 1; i < lines.size(); i++) m.sub += (i > 1 ? ", " : "") + trim(lines[i]);
    m.icon = it["icon-id"].s(it["icon"].s(it["window"]["icon-id"].s()));  // the top menu has it in "window"
    std::string style = it["style"].s();
    m.passive = style == "itemNoAction" || style == "itemNoActionPlay";
    m.input = (bool)it["input"];
    if (it["checkbox"]) m.check = it["checkbox"].i() != 0;
    if (it["radio"]) m.check = it["radio"].i() != 0;
    m.playable = !action(p, m, "play").empty();
    m.opens = !action(p, m, "go").empty() && style != "itemplay";
    // Songs in a list are "itemplay" too, the button of that style is a plain text.
    if (style == "item_add") m.order = "add";
    else if (style == "item_insert") m.order = "insert";
    else if (style == "item_play" || style == "item_playall" || (style == "itemplay" && it["type"].s() == "text")) m.order = "play";
    if (!m.order.empty()) { m.playable |= m.opens; m.opens = false; }
    if (!m.text.empty()) p.items.push_back(m);
  }
  // The choices for a song: first the one that goes on with the rest of the album or playlist, the others play one song.
  std::stable_partition(p.items.begin(), p.items.end(), [](const SlimItem& m) { return m.raw["style"].s() == "item_playall"; });
  return p;
}
SlimPage Lms::page(const std::vector<std::string>& cmd, int start) {
  std::vector<std::string> c = cmd;
  // Paging arguments go in front of the first tagged parameter.
  size_t at = 0;
  while (at < c.size() && c[at].find(':') == std::string::npos) at++;
  c.insert(c.begin() + at, {std::to_string(start), "100"});
  std::string err;
  SlimPage p = parse(request(c, &err));
  if (!err.empty()) p.error = err;
  p.cmd = cmd;
  p.start = start;
  return p;
}
SlimPage Lms::home(const std::string& folder) { return arrange(page({"menu", "direct:1"}), folder); }
SlimPage Lms::arrange(const SlimPage& all, const std::string& folder) {
  SlimPage p = all;
  p.items.clear();
  auto has = [&](const std::string& id, const char* key) { return std::any_of(all.items.begin(), all.items.end(), [&](const SlimItem& x) { return x.raw[key].s() == id; }); };
  std::vector<std::pair<double, SlimItem>> v;
  for (auto it : all.items) {
    std::string node = it.raw["node"].s(), id = it.raw["id"].s();
    bool group = it.raw["isANode"].i();
    if (group ? !has(id, "node") : !(it.opens || it.playable)) continue;
    // Things this radio does itself, or that make no sense here
    if (node == "settings" || node.find("Settings") != std::string::npos || node == "hidden" || id == "playerpower" || starts_with(id, "settings") || id == "opmlsounds") continue;
    double w = it.raw["weight"].i(100);
    // What belongs to an entry that is not there would be lost: it goes to the end of the top menu.
    bool lost = node != "home" && !node.empty() && !has(node, "id");
    if (folder != "home" ? node != folder : node != "home" && !node.empty() && !lost) {
      // Albums and artists are also one step nearer, right after the folder with the music.
      if (folder != "home" || node != "myMusic") continue;
      if (id == "myMusicAlbums") w = 12;
      else if (id == "myMusicArtists" || id == "myMusicArtistsAlbumArtists") w = 13;
      else continue;
    }
    if (group) it.opens = true;
    v.emplace_back(lost ? w + 400 : w, it);
  }
  std::stable_sort(v.begin(), v.end(), [](const auto& a, const auto& b) { return a.first < b.first; });
  for (auto& x : v) p.items.push_back(x.second);
  p.total = (int)p.items.size();
  return p;
}
std::vector<std::string> Lms::action(const SlimPage& p, const SlimItem& it, const std::string& verb, const std::string& typed) {
  std::vector<std::string> out;
  const Json* a = &it.raw["actions"][verb];
  const Json& base = p.base["actions"];
  std::string v = verb;
  // An item may say that "go" means one of the other base actions.
  if (!*a && verb == "go" && !it.raw["goAction"].s().empty()) v = it.raw["goAction"].s();
  bool from_base = false;
  if (!*a) { a = v != verb && it.raw["actions"][v] ? &it.raw["actions"][v] : &base[v]; from_base = !it.raw["actions"][v]; }
  if (!*a && verb == "go") { a = &it.raw["actions"]["do"]; from_base = false; if (!*a) { a = &base["do"]; from_base = true; } }
  if (!*a) return out;
  const Json& cmd = (*a)["cmd"];
  for (auto& c : cmd.arr) out.push_back(c.s());
  if (out.empty()) return out;
  auto put = [&](const Json& o) {
    for (auto& kv : o.obj) {
      if (kv.second.type == Json::Null || kv.second.type == Json::Obj || kv.second.type == Json::Arr) continue;
      std::string val = kv.second.s();
      for (const char* m : {"__TAGGEDINPUT__", "__INPUT__"}) { size_t q = val.find(m); if (q != std::string::npos) val.replace(q, strlen(m), typed); }
      out.push_back(kv.first + ":" + val);
    }
  };
  put((*a)["params"]);
  if (from_base) {
    std::string ip = (*a)["itemsParams"].s();
    if (!ip.empty()) {
      const Json& own = it.raw[ip];
      if (!own) { out.clear(); return out; }  // the action does not apply to this item
      put(own);
    }
  }
  return out;
}
