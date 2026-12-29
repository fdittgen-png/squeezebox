#include "airplay.h"

#include <algorithm>
#include <arpa/inet.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>

static std::string unbase64(const std::string& s) {
  std::string r;
  uint32_t v = 0;
  int n = 0;
  for (char c : s) {
    int d = c >= 'A' && c <= 'Z' ? c - 'A' : c >= 'a' && c <= 'z' ? c - 'a' + 26 : c >= '0' && c <= '9' ? c - '0' + 52 : c == '+' ? 62 : c == '/' ? 63 : -1;
    if (d < 0) continue;
    v = v << 6 | d;
    if ((n += 6) >= 8) { n -= 8; r += (char)(v >> n); }
  }
  return r;
}
std::vector<AirMeta::Item> AirMeta::feed(const char* p, size_t n) {
  std::vector<Item> out;
  b_.append(p, n);
  size_t e;
  while ((e = b_.find("</item>")) != std::string::npos) {
    std::string x = b_.substr(0, e);
    b_.erase(0, e + 7);
    auto tag = [&](const std::string& t) {
      size_t a = x.find("<" + t), c = x.find("</" + t + ">");
      if (a == std::string::npos || c == std::string::npos || (a = x.find('>', a)) == std::string::npos || a + 1 > c) return std::string();
      return x.substr(a + 1, c - a - 1);
    };
    auto word = [&](const std::string& h) { std::string w; for (size_t i = 0; i + 1 < h.size(); i += 2) w += (char)strtol(h.substr(i, 2).c_str(), nullptr, 16); return w; };
    out.push_back({word(tag("type")), word(tag("code")), unbase64(tag("data"))});
  }
  if (b_.size() > (6 << 20)) b_.clear();
  return out;
}

bool AirPlay::available() const { return access(prog_.c_str(), X_OK) == 0; }
void AirPlay::start(const std::string& name) {
  if (!available()) return;
  stop();
  name_ = name;
  stop_ = kick_ = false;
  snd_ = std::thread([this] { sound(); });
  met_ = std::thread([this] { meta(); });
}
void AirPlay::stop() {
  if (stop_.exchange(true)) return;
  snd_.join();
  met_.join();
}
AirInfo AirPlay::info() { std::lock_guard<std::mutex> l(m_); return i_; }

void AirPlay::sound() {
  std::string conf = dir_ + "/shairport.conf", pipe = dir_ + "/airplay-meta", q;
  for (char c : name_) if (c != '"' && c != '\\' && c != '%') q += c;
  mkfifo(pipe.c_str(), 0600);
  write_file_atomic(conf, "general = { name = \"" + q + "\"; interpolation = \"basic\"; output_backend = \"stdout\"; mdns_backend = \"tinysvcmdns\"; "
                          "ignore_volume_control = \"yes\"; audio_backend_buffer_desired_length_in_seconds = 0.2; };\n"
                          "metadata = { enabled = \"yes\"; include_cover_art = \"yes\"; pipe_name = \"" + pipe + "\"; pipe_timeout = 2000; };\n"
                          "sessioncontrol = { allow_session_interruption = \"yes\"; session_timeout = 30; };\n");
  uint32_t own = 0;
  int64_t last = 0, retry = 0;
  std::vector<int32_t> pcm;
  std::string rest;
  int avg = 0, tick = 0, level = 0;
  auto finish = [&] {
    if (!own) return;
    a_.end(own);
    own = 0;
    { std::lock_guard<std::mutex> l(m_); i_ = AirInfo(); }
    sounding_ = false;
    h_.changed();
  };
  while (!stop_) {
    if (kick_.exchange(false)) { child_.stop(); finish(); }
    if (!child_.running()) {
      finish();
      if (mono_ms() < retry) { sleep_ms(200); continue; }
      retry = mono_ms() + 5000;
      // It loses packets when drawing or pictures hold it up. It inherits this thread's priority, all its threads do.
      int nice = getpriority(PRIO_PROCESS, 0);
      setpriority(PRIO_PROCESS, 0, -10);
      bool ok = child_.start({prog_, "-c", conf});
      setpriority(PRIO_PROCESS, 0, nice);
      if (!ok) { logf("airplay: cannot start"); continue; }
    }
    pollfd p{child_.fd(), POLLIN, 0};
    int r = poll(&p, 1, 200);
    if (own && mono_ms() - last > 2500) finish();
    if (r <= 0) continue;
    char b[1408 * 4];
    ssize_t n = read(child_.fd(), b, sizeof b);
    if (n <= 0) { child_.stop(); continue; }
    if (!own) {
      // shairport-sync writes silence around songs; only real sound takes the output over.
      if (std::all_of(b, b + n, [](char c) { return c == 0; })) continue;
      if (!h_.may_play()) { kick_ = true; continue; }
      own = a_.begin(44100, false, 300);
      { std::lock_guard<std::mutex> l(m_); i_.active = i_.playing = true; i_.start_ms = mono_ms(); }
      sounding_ = true;
      rest.clear();
      avg = tick = 0;
      h_.changed();
    }
    last = mono_ms();
    rest.append(b, n);
    size_t f = rest.size() / 4;
    pcm.resize(f * 2);
    for (size_t i = 0; i < f * 2; i++) pcm[i] = (int16_t)((uint8_t)rest[2 * i] | (uint8_t)rest[2 * i + 1] << 8) * 4096;
    rest.erase(0, f * 4);
    // The phone's clock and the codec's are never quite the same. Once the queue has settled, keep it
    // there by making some blocks one sample shorter or longer.
    int ms = a_.queued_ms();
    avg = avg ? avg + (ms - avg) / 16 : ms;
    if (++tick == 250) level = std::min(500, std::max(150, avg));
    if (tick > 250 && tick % 4 == 0 && f > 1) {
      // The step of one sample is spread over the whole block, so that it cannot click.
      int step = avg > level + 40 ? -1 : avg < level - 40 ? 1 : 0;
      if (step) {
        size_t n = f + step;
        std::vector<int32_t> r(n * 2);
        for (size_t i = 0; i < n; i++) {
          uint64_t at = n > 1 ? (uint64_t)i * (f - 1) * 65536 / (n - 1) : 0;
          size_t k = std::min((size_t)(at >> 16), f - 2);
          int w = (int)(at - ((uint64_t)k << 16));
          for (int c = 0; c < 2; c++) r[2 * i + c] = pcm[2 * k + c] + (int32_t)(((int64_t)pcm[2 * k + 2 + c] - pcm[2 * k + c]) * w >> 16);
        }
        pcm.swap(r);
      }
    }
    if (!a_.write(own, pcm.data(), (int)pcm.size() / 2)) { own = 0; sounding_ = false; { std::lock_guard<std::mutex> l(m_); i_ = AirInfo(); } kick_ = true; h_.changed(); }
  }
  finish();
  child_.stop();
}

void AirPlay::meta() {
  std::string pipe = dir_ + "/airplay-meta";
  int fd = -1;
  AirMeta mm;
  AirInfo next;
  while (!stop_) {
    if (fd < 0 && (fd = open(pipe.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC)) < 0) { sleep_ms(300); continue; }
    pollfd p{fd, POLLIN, 0};
    if (poll(&p, 1, 300) <= 0) continue;
    std::vector<char> b(16384);
    ssize_t n = read(fd, b.data(), b.size());
    if (n <= 0) continue;
    for (auto& it : mm.feed(b.data(), n)) {
      bool news = false;
      if (it.type == "core") {
        if (it.code == "minm") next.title = it.data;
        if (it.code == "asar") next.artist = it.data;
        if (it.code == "asal") next.album = it.data;
      } else if (it.type == "ssnc") {
        if (it.code == "mden") { std::lock_guard<std::mutex> l(m_); i_.title = next.title; i_.artist = next.artist; i_.album = next.album; news = true; }
        else if (it.code == "PICT") { std::lock_guard<std::mutex> l(m_); i_.art = it.data; news = true; }
        else if (it.code == "snam") { std::lock_guard<std::mutex> l(m_); i_.client = it.data; news = true; }
        else if (it.code == "daid") { std::lock_guard<std::mutex> l(m_); dacp_id_ = it.data; }
        else if (it.code == "acre") { std::lock_guard<std::mutex> l(m_); token_ = it.data; }
        else if (it.code == "clip") { std::lock_guard<std::mutex> l(m_); client_ip_ = it.data; }
        else if (it.code == "pfls" || it.code == "pend" || it.code == "prsm" || it.code == "pbeg") {
          std::lock_guard<std::mutex> l(m_);
          i_.playing = it.code[1] != 'f' && it.code != "pend";
          news = true;
        } else if (it.code == "pvol") {
          double v = atof(it.data.c_str());
          h_.volume(v < -100 ? -1 : (int)((v + 30) / 30 * 100 + 0.5));
        }
      }
      if (news && sounding_) h_.changed();
    }
  }
  if (fd >= 0) close(fd);
}
void AirPlay::remote(const std::string& cmd) {
  std::string id, tok, ip;
  { std::lock_guard<std::mutex> l(m_); id = dacp_id_; tok = token_; ip = client_ip_; }
  if (id.empty() || tok.empty() || ip.empty() || tok.find_first_of("\r\n") != std::string::npos) return;
  int port = mdns_srv_port("iTunes_Ctrl_" + id + "._dacp._tcp.local", 1500);
  if (!port) { logf("airplay: the sender offers no remote control"); return; }
  HttpOpts o;
  o.headers.push_back("Active-Remote: " + tok);
  o.timeout_ms = 3000;
  std::string b;
  http_fetch(strf("http://%s:%d/ctrl-int/1/%s", ip.c_str(), port, cmd.c_str()), b, o);
}

// ---- mDNS, just enough to find one port ----
std::string mdns_query(const std::string& name) {
  std::string q("\0\0\0\0\0\1\0\0\0\0\0\0", 12);
  for (auto& l : split(name, '.')) q += (char)l.size() + l;
  q += '\0';
  return q + std::string("\0\x21\x80\1", 4);  // SRV, please answer directly
}
int mdns_parse_srv(const std::string& d, const std::string& want) {
  if (d.size() < 12) return 0;
  auto u16 = [&](size_t o) { return o + 1 < d.size() ? (uint8_t)d[o] << 8 | (uint8_t)d[o + 1] : 0; };
  auto name = [&](size_t& o) {
    std::string r;
    size_t p = o;
    bool jumped = false;
    for (int k = 0; k < 60 && p < d.size(); k++) {
      int n = (uint8_t)d[p];
      if (!n) { if (!jumped) o = p + 1; break; }
      if (n >= 0xC0) { if (!jumped) o = p + 2; jumped = true; p = u16(p) & 0x3FFF; continue; }
      if (p + 1 + n > d.size()) { p = d.size(); break; }
      r += (r.empty() ? "" : ".") + d.substr(p + 1, n);
      p += n + 1;
      if (!jumped) o = p;
    }
    return r;
  };
  size_t o = 12;
  for (int i = 0, n = u16(4); i < n && o < d.size(); i++) { name(o); o += 4; }
  for (int i = 0, n = u16(6) + u16(8) + u16(10); i < n && o + 10 < d.size(); i++) {
    std::string nm = name(o);
    int type = u16(o), len = u16(o + 8);
    if (type == 33 && lower(nm) == lower(want)) return u16(o + 14);
    o += 10 + len;
  }
  return 0;
}
int mdns_srv_port(const std::string& inst, int timeout) {
  int fd = udp_socket(0, false);
  if (fd < 0) return 0;
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(5353);
  a.sin_addr.s_addr = inet_addr("224.0.0.251");
  std::string q = mdns_query(inst);
  int port = 0;
  for (int64_t end = mono_ms() + timeout, next = 0; !port && mono_ms() < end;) {
    if (mono_ms() >= next) { sendto(fd, q.data(), q.size(), 0, (sockaddr*)&a, sizeof a); next = mono_ms() + 500; }
    pollfd p{fd, POLLIN, 0};
    char b[4096];
    ssize_t n;
    if (poll(&p, 1, 100) > 0 && (n = recv(fd, b, sizeof b, 0)) > 0) port = mdns_parse_srv(std::string(b, n), inst);
  }
  close(fd);
  return port;
}
