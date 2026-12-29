#include "stream.h"
#include "lang.h"

#include <algorithm>
#include <cstdlib>
#include <cstring>

#include "mbedtls/aes.h"

static std::string attr(const std::string& line, const std::string& key) {
  size_t p = line.find(key + "=");
  while (p != std::string::npos && p > 0 && line[p - 1] != ',' && line[p - 1] != ':') p = line.find(key + "=", p + 1);
  if (p == std::string::npos) return "";
  p += key.size() + 1;
  if (p < line.size() && line[p] == '"') return line.substr(p + 1, line.find('"', p + 1) - p - 1);
  return line.substr(p, line.find(',', p) - p);
}
static void byterange(const std::string& s, int64_t& from, int64_t& len, int64_t next) {
  len = strtoll(s.c_str(), nullptr, 10);
  size_t at = s.find('@');
  from = at == std::string::npos ? next : strtoll(s.c_str() + at + 1, nullptr, 10);
}

HlsPlaylist parse_hls(const std::string& url, const std::string& body) {
  HlsPlaylist pl;
  int64_t seq = 0, range_next = 0;
  int best = -1;
  std::string key, iv, title;
  double dur = 0;
  int64_t from = -1, len = 0;
  bool variant = false;
  int score = 0;
  std::string audio_group;
  std::map<std::string, std::string> groups;
  for (auto& raw : split(body, '\n')) {
    std::string l = trim(raw);
    if (l.empty()) continue;
    if (starts_with(l, "#EXT-X-STREAM-INF:")) {
      // Prefer pure audio, then the highest rate up to 330 kbit/s. Video variants only as a last resort,
      // the smallest one, since the picture is thrown away.
      int bw = atoi(attr(l, "BANDWIDTH").c_str()) / 1000;
      std::string c = attr(l, "CODECS");
      bool video = !attr(l, "RESOLUTION").empty() || c.find("avc") != std::string::npos || c.find("hvc") != std::string::npos;
      bool bad = c.find("ec-3") != std::string::npos || c.find("ac-3") != std::string::npos || c.find("fLaC") != std::string::npos;
      score = bad ? 1 : video ? 200000 - std::min(bw, 100000) : bw <= 330 ? 1000000 + bw : 500000 - std::min(bw, 100000);
      variant = true;
      audio_group = attr(l, "AUDIO");
    } else if (starts_with(l, "#EXT-X-MEDIA:")) {
      if (attr(l, "TYPE") == "AUDIO" && !attr(l, "URI").empty() && (!groups.count(attr(l, "GROUP-ID")) || attr(l, "DEFAULT") == "YES"))
        groups[attr(l, "GROUP-ID")] = attr(l, "URI");
    } else if (starts_with(l, "#EXT-X-MEDIA-SEQUENCE:")) seq = strtoll(l.c_str() + 22, nullptr, 10);
    else if (starts_with(l, "#EXT-X-TARGETDURATION:")) pl.target = std::max(1.0, atof(l.c_str() + 22));
    else if (starts_with(l, "#EXT-X-ENDLIST")) pl.ended = true;
    else if (starts_with(l, "#EXT-X-KEY:")) {
      key = attr(l, "METHOD") == "AES-128" ? Url::resolve(url, attr(l, "URI")) : attr(l, "METHOD") == "NONE" ? "" : "unsupported";
      iv = attr(l, "IV");
    } else if (starts_with(l, "#EXT-X-MAP:")) {
      pl.map_url = Url::resolve(url, attr(l, "URI"));
      if (!attr(l, "BYTERANGE").empty()) byterange(attr(l, "BYTERANGE"), pl.map_from, pl.map_len, 0);
    } else if (starts_with(l, "#EXT-X-BYTERANGE:")) byterange(l.substr(17), from, len, range_next);
    else if (starts_with(l, "#EXTINF:")) {
      dur = atof(l.c_str() + 8);
      size_t c = l.find(',');
      title = c == std::string::npos ? "" : trim(l.substr(c + 1));
      std::string t = attr("," + title, "title"), a = attr("," + title, "artist");
      if (!t.empty()) title = a.empty() ? t : a + " - " + t;
      else if (title.find(" - ") == std::string::npos) title.clear();  // often just "no desc"
    } else if (l[0] != '#') {
      if (variant) {
        if (score > best) { best = score; pl.variant = Url::resolve(url, l); if (groups.count(audio_group)) pl.variant = Url::resolve(url, groups[audio_group]); }
        variant = false;
        continue;
      }
      HlsSegment s;
      s.url = Url::resolve(url, l);
      s.key_url = key;
      s.iv = iv;
      s.seq = seq++;
      s.dur = dur;
      s.title = title;
      s.from = from;
      s.len = len;
      if (from >= 0) range_next = from + len;
      from = -1;
      pl.seg.push_back(s);
    }
  }
  return pl;
}

std::vector<std::string> parse_playlist(const std::string& base, const std::string& body) {
  std::vector<std::string> out;
  auto add = [&](std::string u) {
    u = trim(u);
    if (starts_with(lower(u), "mms://")) u = "http" + u.substr(3);
    u = Url::resolve(base, u);
    if (starts_with(u, "http") && std::find(out.begin(), out.end(), u) == out.end()) out.push_back(u);
  };
  std::string low = lower(body.substr(0, 4096));
  if (low.find("<asx") != std::string::npos || low.find("<playlist") != std::string::npos) {
    std::string all = lower(body);
    for (size_t p = 0; (p = all.find("href", p)) != std::string::npos; p++) {
      size_t q = body.find_first_of("\"'", p), e = q == std::string::npos ? q : body.find(body[q], q + 1);
      if (e != std::string::npos) add(body.substr(q + 1, e - q - 1));
    }
    for (size_t p = 0; (p = body.find("<location>", p)) != std::string::npos; p += 10) add(body.substr(p + 10, body.find('<', p + 10) - p - 10));
    return out;
  }
  for (auto& raw : split(body, '\n')) {
    std::string l = trim(raw);
    if (l.empty() || l[0] == '#' || l[0] == '[') continue;
    std::string k = lower(l.substr(0, 4));
    size_t eq = l.find('=');
    if (k == "file" && eq != std::string::npos && eq < 9) add(l.substr(eq + 1));
    else if (l.find("://") != std::string::npos && (eq == std::string::npos || l.find("://") < eq)) add(l);
    else if (eq == std::string::npos && low.find("[playlist]") == std::string::npos && l.size() < 300) add(l);
  }
  return out;
}

std::string icy_title(const std::string& m) {
  size_t p = m.find("StreamTitle='");
  if (p == std::string::npos) return "";
  p += 13;
  size_t e = m.find("';", p);
  if (e == std::string::npos) e = m.rfind('\'');
  if (e == std::string::npos || e < p) e = m.size();
  std::string t = trim(to_utf8(m.substr(p, e - p)));
  // iHeart and others put attributes behind the text: Artist - text="Song" ...
  size_t x = t.find("text=\"");
  if (x != std::string::npos) t = t.substr(0, x) + t.substr(x + 6, t.find('"', x + 6) - x - 6);
  if (t == "-" || t == " - ") t.clear();
  return t;
}

// ---- MPEG-TS ----
void TsDemux::feed(const uint8_t* p, size_t n, std::string& out) {
  rest_.append((const char*)p, n);
  size_t i = 0;
  while (i + 188 <= rest_.size()) {
    if (rest_[i] != 0x47) { i++; continue; }
    packet((const uint8_t*)rest_.data() + i, out);
    i += 188;
  }
  rest_.erase(0, i);
}
void TsDemux::packet(const uint8_t* p, std::string& out) {
  int pid = (p[1] & 31) << 8 | p[2];
  bool start = p[1] & 64;
  size_t o = 4;
  if (!(p[3] & 16)) return;
  if (p[3] & 32) o += 1 + p[4];
  if (o >= 188) return;
  auto section = [&](size_t& a, size_t& e) {
    if (!start) return false;
    a = o + 1 + p[o];
    if (a + 8 > 188) return false;
    e = std::min<size_t>(188, a + 3 + ((p[a + 1] & 15) << 8 | p[a + 2]) - 4);
    return true;
  };
  size_t a, e;
  if (pid == 0) {
    if (section(a, e))
      for (a += 8; a + 4 <= e; a += 4) if (p[a] << 8 | p[a + 1]) { pmt_ = (p[a + 2] & 31) << 8 | p[a + 3]; break; }
  } else if (pid == pmt_) {
    if (!section(a, e) || a + 12 > 188) return;
    a += 12 + ((p[a + 10] & 15) << 8 | p[a + 11]);
    for (; a + 5 <= e; a += 5 + ((p[a + 3] & 15) << 8 | p[a + 4])) {
      std::string k = p[a] == 0x0F ? "aac" : p[a] == 3 || p[a] == 4 ? "mp3" : p[a] == 0x11 ? "latm" : "";
      if (k.empty()) continue;
      kind = k;
      audio_ = (p[a + 1] & 31) << 8 | p[a + 2];
      break;
    }
  } else if (pid == audio_) {
    if (start) {
      if (o + 9 > 188 || p[o] || p[o + 1] || p[o + 2] != 1) return;
      skip_ = 9 + p[o + 8];
    }
    size_t k = std::min(skip_, 188 - o);
    skip_ -= k;
    o += k;
    out.append((const char*)p + o, 188 - o);
  }
}

// ---- NetStream ----
NetStream::NetStream(const std::string& url, size_t buffer) : url_(url), ring_(buffer) { th_ = std::thread([this] { run(); }); }
NetStream::~NetStream() {
  cancel();
  th_.join();
}
void NetStream::cancel() {
  cancel_ = true;
  std::lock_guard<std::mutex> l(m_);
  cv_.notify_all();
}
int NetStream::read(uint8_t* b, int n) {
  std::unique_lock<std::mutex> l(m_);
  cv_.wait(l, [&] { return fill_ || done_ || cancel_; });
  if (cancel_ || !fill_) return 0;
  size_t k = std::min({(size_t)n, fill_, ring_.size() - head_});
  memcpy(b, &ring_[head_], k);
  head_ = (head_ + k) % ring_.size();
  fill_ -= k;
  out_ += k;
  while (!titles_.empty() && titles_.front().at <= out_) { title_ = titles_.front().text; titles_.pop_front(); }
  cv_.notify_all();
  return (int)k;
}
std::string NetStream::hint() {
  std::unique_lock<std::mutex> l(m_);
  cv_.wait(l, [&] { return ready_ || done_ || cancel_; });
  return hint_;
}
std::string NetStream::error() { std::lock_guard<std::mutex> l(m_); return error_; }
std::string NetStream::title() { std::lock_guard<std::mutex> l(m_); return title_; }
std::string NetStream::station() { std::lock_guard<std::mutex> l(m_); return station_; }
size_t NetStream::buffered() { std::lock_guard<std::mutex> l(m_); return fill_; }
bool NetStream::full() { std::lock_guard<std::mutex> l(m_); return fill_ + 16384 >= ring_.size(); }
void NetStream::ready(const std::string& h) {
  std::lock_guard<std::mutex> l(m_);
  if (!ready_) hint_ = h;
  ready_ = true;
  st_ = Streaming;
  error_.clear();
  cv_.notify_all();
}
void NetStream::fail(const std::string& e) { std::lock_guard<std::mutex> l(m_); error_ = e; }
bool NetStream::put(const uint8_t* b, size_t n) {
  std::unique_lock<std::mutex> l(m_);
  while (n) {
    cv_.wait(l, [&] { return cancel_ || fill_ < ring_.size(); });
    if (cancel_) return false;
    size_t w = (head_ + fill_) % ring_.size(), k = std::min({n, ring_.size() - fill_, ring_.size() - w});
    memcpy(&ring_[w], b, k);
    fill_ += k;
    in_ += k;
    b += k;
    n -= k;
    cv_.notify_all();
  }
  return true;
}
void NetStream::put_title(const std::string& t) {
  std::lock_guard<std::mutex> l(m_);
  if (t == last_title_) return;
  last_title_ = t;
  titles_.push_back({in_, t});
}
bool NetStream::pause_ms(int ms) {
  std::unique_lock<std::mutex> l(m_);
  cv_.wait_for(l, std::chrono::milliseconds(ms), [&] { return (bool)cancel_; });
  return !cancel_;
}

void NetStream::run() {
  int wait = 500;
  while (!cancel_) {
    uint64_t before = in_;
    bool again = http(url_, 0);
    if (cancel_ || !again) break;
    if (in_ > before + 32768) wait = 500;
    // A station that has never played gets three attempts; one that was playing is retried for as long as
    // the listener leaves it on.
    if (!in_ && wait > 2000) break;
    st_ = Reconnecting;
    if (!pause_ms(wait)) break;
    wait = std::min(wait * 2, 15000);
  }
  std::lock_guard<std::mutex> l(m_);
  st_ = in_ ? Ended : Failed;
  done_ = true;
  cv_.notify_all();
}

bool NetStream::http(const std::string& url, int depth) {
  if (depth > 4) { fail("Playlist loop"); return false; }
  Http h(&cancel_);
  HttpOpts o;
  o.verify = false;  // public audio, no secrets: an expired certificate should not silence a station
  o.timeout_ms = 15000;
  o.headers.push_back("Icy-MetaData: 1");
  if (got_ > 0) o.headers.push_back(strf("Range: bytes=%lld-", (long long)got_));
  if (!h.open(url, o)) {
    fail(h.error);
    // A station that was playing may answer "not found" for a while, until its studio is connected again.
    bool no = h.status == 401 || h.status == 403 || h.status == 404 || h.status == 410 || h.status == 416;
    return !no || (in_ && live_);
  }
  std::string type = lower(h.header("content-type")), path = lower(h.url.substr(0, h.url.find('?')));
  bool list = type.find("mpegurl") != std::string::npos || type.find("scpls") != std::string::npos || type.find("xspf") != std::string::npos ||
              type.find("ms-asf") != std::string::npos || type.find("asx") != std::string::npos ||
              ((type.empty() || type.find("text/") == 0 || type.find("octet-stream") != std::string::npos) &&
               (ends_with(path, ".m3u") || ends_with(path, ".m3u8") || ends_with(path, ".pls") || ends_with(path, ".asx") || ends_with(path, ".xspf")));
  std::string first;
  if (!list && (type.find("text/") == 0 || type.empty())) {
    // Look before deciding: some servers label everything as text.
    uint8_t b[512];
    int n = h.read(b, sizeof b);
    if (n > 0) first.assign((char*)b, n);
    std::string t = lower(first);
    list = starts_with(t, "#extm3u") || starts_with(t, "[playlist]") || starts_with(t, "http") || t.find("<asx") != std::string::npos;
    if (!list && t.find("<html") != std::string::npos) { fail("Not a radio stream"); return false; }
  }
  if (!list) return copy(h, first);

  char b[4096];
  int n;
  while (first.size() < (1 << 20) && (n = h.read(b, sizeof b)) > 0) first.append(b, n);
  if (first.find("#EXT-X-") != std::string::npos) return hls(h.url, first);
  auto urls = parse_playlist(h.url, first);
  if (urls.empty()) { fail("Empty playlist"); return false; }
  h.close();  // give the connection back before opening the next
  bool again = false;
  for (auto& u : urls) {
    uint64_t before = in_;
    again |= http(u, depth + 1);
    if (cancel_ || in_ > before) return again;
  }
  return again;
}

bool NetStream::copy(Http& h, const std::string& first) {
  {
    std::lock_guard<std::mutex> l(m_);
    std::string n = trim(to_utf8(h.header("icy-name")));
    if (!n.empty()) station_ = n;
  }
  bool finite = h.length > 0;
  live_ = !finite;
  if (finite && got_ > 0 && h.status != 206) { fail("Cannot resume"); return false; }
  std::string type = h.header("content-type");
  ready(codec_from_hint(type).empty() ? h.url.substr(0, h.url.find('?')) : type);
  int meta = atoi(h.header("icy-metaint").c_str()), left = meta;
  std::string mbuf;
  int mneed = 0;
  auto feed = [&](const uint8_t* p, int n) {
    if (!meta) { got_ += finite ? n : 0; return put(p, n); }
    while (n > 0) {
      if (mneed) {
        int k = std::min(n, mneed);
        mbuf.append((const char*)p, k);
        p += k; n -= k; mneed -= k;
        if (!mneed) { if (mbuf.find("StreamTitle") != std::string::npos) put_title(icy_title(mbuf)); mbuf.clear(); }
      } else if (left) {
        int k = std::min(n, left);
        if (!put(p, k)) return false;
        p += k; n -= k; left -= k;
      } else { mneed = *p++ * 16; n--; left = meta; }
    }
    return true;
  };
  if (!first.empty() && !feed((const uint8_t*)first.data(), (int)first.size())) return false;
  uint8_t b[8192];
  int n;
  while ((n = h.read(b, sizeof b)) > 0) if (!feed(b, n)) return false;
  if (finite && n == 0) return false;  // the whole file has arrived
  fail("Connection lost");
  return true;
}

bool NetStream::hls(const std::string& first_url, const std::string& body) {
  std::string url = first_url, text = body;
  HlsPlaylist pl = parse_hls(url, text);
  HttpOpts o;
  o.verify = false;
  std::string err;
  for (int i = 0; !pl.variant.empty(); i++) {
    if (i > 2) { fail("Playlist loop"); return false; }
    url = pl.variant;
    if (!http_fetch(url, text, o, 1 << 20, &cancel_, &err)) { fail(err); return true; }
    pl = parse_hls(url, text);
  }
  live_ = !pl.ended;
  int64_t next = -1;
  std::string map_done, key_url, key;
  TsDemux ts;
  int stale = 0;
  while (!cancel_) {
    if (pl.seg.empty()) { fail("Empty playlist"); return true; }
    // Start three segments before the live edge, which is as close as players may go.
    if (next < 0) next = pl.ended ? pl.seg[0].seq : pl.seg[pl.seg.size() > 3 ? pl.seg.size() - 3 : 0].seq;
    if (next < pl.seg[0].seq || next > pl.seg.back().seq + 50) next = pl.seg[0].seq;
    bool any = false;
    for (auto& s : pl.seg) {
      if (s.seq < next) continue;
      if (s.key_url == "unsupported") { fail("Protected stream"); return false; }
      auto fetch = [&](const std::string& u, int64_t from, int64_t len, std::string& out) {
        HttpOpts q = o;
        q.timeout_ms = 15000;
        if (from >= 0) q.headers.push_back(strf("Range: bytes=%lld-%lld", (long long)from, (long long)(from + len - 1)));
        for (int t = 0; t < 3 && !cancel_; t++) {
          if (http_fetch(u, out, q, 8 << 20, &cancel_, &err)) return true;
          pause_ms(300);
        }
        fail(err);
        return false;
      };
      std::string d, out;
      if (!pl.map_url.empty() && pl.map_url != map_done) {
        if (!fetch(pl.map_url, pl.map_from, pl.map_len, d)) return true;
        ready("mp4");
        if (!put((const uint8_t*)d.data(), d.size())) return false;
        map_done = pl.map_url;
      }
      if (!fetch(s.url, s.from, s.len, d)) { if (cancel_) return false; next = s.seq + 1; if (++stale > 5) return true; continue; }
      next = s.seq + 1;
      any = true;
      stale = 0;
      if (!s.key_url.empty()) {
        if (s.key_url != key_url) { if (!fetch(s.key_url, -1, 0, key) || key.size() != 16) { fail("Protected stream"); return false; } key_url = s.key_url; }
        uint8_t iv[16] = {};
        if (s.iv.size() >= 34) for (int i = 0; i < 16; i++) iv[i] = (uint8_t)strtol(s.iv.substr(2 + 2 * i, 2).c_str(), nullptr, 16);
        else for (int i = 0; i < 8; i++) iv[15 - i] = (uint8_t)(s.seq >> (8 * i));
        mbedtls_aes_context a;
        mbedtls_aes_init(&a);
        mbedtls_aes_setkey_dec(&a, (const uint8_t*)key.data(), 128);
        d.resize(d.size() & ~(size_t)15);
        mbedtls_aes_crypt_cbc(&a, MBEDTLS_AES_DECRYPT, d.size(), iv, (const uint8_t*)d.data(), (uint8_t*)&d[0]);
        mbedtls_aes_free(&a);
        if (!d.empty() && d.back() > 0 && d.back() <= 16) d.resize(d.size() - d.back());
      }
      put_title(s.title);
      if (map_done.empty() && !d.empty() && d[0] == 0x47) {
        ts.feed((const uint8_t*)d.data(), d.size(), out);
        ts.reset();
        if (ts.kind.empty() || out.empty()) { fail("No sound in this stream"); return false; }
        ready(ts.kind);
        if (!put((const uint8_t*)out.data(), out.size())) return false;
      } else {
        ready(map_done.empty() ? s.url : "mp4");
        if (!put((const uint8_t*)d.data(), d.size())) return false;
      }
    }
    if (pl.ended) return false;
    if (!any && ++stale > 10) { fail("Stream stopped"); return true; }
    if (!pause_ms((int)(pl.target * (any ? 700 : 400)))) return false;
    if (!http_fetch(url, text, o, 1 << 20, &cancel_, &err)) { fail(err); if (++stale > 5) return true; continue; }
    pl = parse_hls(url, text);
  }
  return false;
}

std::string stream_error(const std::string& e) {
  auto is = [&](std::initializer_list<const char*> l) { return std::any_of(l.begin(), l.end(), [&](const char* x) { return e == x; }); };
  if (e == "No network") return e;
  if (e == "Protected stream") return tr("This station can only be heard in its own app");
  if (is({"Not found", "Server not found", "Server error 410"})) return tr("The station is no longer at this address");
  if (is({"Not a radio stream", "Empty playlist", "Playlist loop", "Invalid address", "Unsupported address", "No sound in this stream", "Too many redirects"})) return tr("There is no radio station at this address");
  if (starts_with(e, "Server error 4")) return tr("The station does not let this device in");
  if (is({"Connection lost", "Stream stopped", "Cannot resume"})) return tr("The station has stopped sending");
  return tr("The station does not answer");
}
