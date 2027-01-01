#include "bluos.h"

#include <algorithm>
#include <arpa/inet.h>
#include <cstring>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include "device.h"

// ---- LSDP: BluOS discovery by UDP broadcast on port 11430 ----
namespace lsdp {
static const std::string kHeader("\x06LSDP\x01", 6);
namespace {
struct In {
  const uint8_t *p, *e;
  bool bad = false;
  int u8() { if (p >= e) { bad = true; return 0; } return *p++; }
  int u16() { int h = u8(); return h << 8 | u8(); }
  std::string str() {
    int n = u8();
    if (e - p < n) { bad = true; return ""; }
    std::string s((const char*)p, n);
    p += n;
    return s;
  }
};
std::string len8(const std::string& s) { return std::string(1, (char)std::min<size_t>(s.size(), 255)) + s.substr(0, 255); }
void u16(std::string& s, int v) { s += (char)(v >> 8); s += (char)v; }
std::string wrap(const std::string& m) { return kHeader + (char)(m.size() + 1) + m; }
}  // namespace
bool parse(const std::string& d, Packet& out) {
  if (d.size() < 6 || d.compare(1, 4, "LSDP") || (uint8_t)d[0] < 6 || (uint8_t)d[0] > d.size()) return false;
  size_t i = (uint8_t)d[0];
  while (i < d.size()) {
    size_t n = (uint8_t)d[i];
    if (n < 2 || i + n > d.size()) return false;
    In r{(const uint8_t*)d.data() + i + 1, (const uint8_t*)d.data() + i + n};
    int type = r.u8();
    if (type == 'A') {
      Announce a;
      a.id = r.str();
      std::string ip = r.str();
      if (ip.size() == 4) a.ip = strf("%d.%d.%d.%d", (uint8_t)ip[0], (uint8_t)ip[1], (uint8_t)ip[2], (uint8_t)ip[3]);
      for (int c = r.u8(); c > 0 && !r.bad; c--) {
        Record k;
        k.cls = (uint16_t)r.u16();
        for (int t = r.u8(); t > 0 && !r.bad; t--) { std::string key = r.str(); k.txt[key] = r.str(); }
        a.rec.push_back(k);
      }
      if (r.bad) return false;
      out.announce.push_back(a);
    } else if (type == 'D') {
      std::string id = r.str();
      std::vector<uint16_t> c;
      for (int k = r.u8(); k > 0 && !r.bad; k--) c.push_back((uint16_t)r.u16());
      if (r.bad) return false;
      out.gone.emplace_back(id, c);
    } else if (type == 'Q' || type == 'R') {
      for (int k = r.u8(); k > 0 && !r.bad; k--) out.query.push_back((uint16_t)r.u16());
      if (r.bad) return false;
      out.query_unicast |= type == 'R';
    }
    i += n;
  }
  return true;
}
std::string make_query(const std::vector<uint16_t>& cls, bool uni) {
  std::string m = uni ? "R" : "Q";
  m += (char)cls.size();
  for (int c : cls) u16(m, c);
  return wrap(m);
}
std::string make_announce(const Announce& a) {
  in_addr ip;
  std::string m = "A" + len8(a.id), raw;
  if (inet_aton(a.ip.c_str(), &ip)) raw.assign((const char*)&ip.s_addr, 4);
  m += len8(raw);
  m += (char)a.rec.size();
  for (auto& r : a.rec) {
    u16(m, r.cls);
    m += (char)r.txt.size();
    for (auto& t : r.txt) m += len8(t.first) + len8(t.second);
  }
  return wrap(m);
}
std::string make_delete(const std::string& id, const std::vector<uint16_t>& cls) {
  std::string m = "D" + len8(id);
  m += (char)cls.size();
  for (int c : cls) u16(m, c);
  return wrap(m);
}
}  // namespace lsdp

// ---- Remote control ----
BluStatus BluStatus::parse(const std::string& xml) {
  BluStatus s;
  Xml x;
  if (!Xml::parse(xml, x) || x.name != "status") return s;
  s.ok = true;
  s.etag = x.a("etag");
  s.state = x.child("state");
  s.title1 = x.child("title1");
  s.title2 = x.child("title2");
  s.title3 = x.child("title3");
  s.image = x.child("image");
  s.service = x.child("serviceName");
  if (s.service.empty()) s.service = x.child("service");
  s.format = x.child("streamFormat");
  s.prid = x.child("prid");
  s.volume = x.find("volume") ? atoi(x.child("volume").c_str()) : -1;
  s.mute = x.child("mute") == "1";
  s.secs = atoi(x.child("secs").c_str());
  s.total = atoi(x.child("totlen").c_str());
  return s;
}
BluPage BluPage::parse(const std::string& xml) {
  BluPage p;
  Xml x;
  if (!Xml::parse(xml, x)) { p.error = "The player does not answer"; return p; }
  if (x.name == "error") { p.error = x.child("message").empty() ? "The player reports an error" : x.child("message"); return p; }
  p.title = x.a("serviceName");
  p.next = x.a("nextKey");
  p.search = x.a("searchKey");
  std::function<void(const Xml&)> walk = [&](const Xml& n) {
    for (auto& k : n.kids) {
      if (k.name == "item") {
        BluItem i;
        i.text = k.a("text"); i.text2 = k.a("text2"); i.image = k.a("image"); i.browse = k.a("browseKey");
        i.play = k.a("playURL").empty() ? k.a("autoplayURL") : k.a("playURL");
        i.action = k.a("actionURL"); i.type = k.a("type");
        if (!i.text.empty()) p.items.push_back(i);
      } else if (k.name == "category") {
        BluItem h;
        h.text = k.a("text");
        h.heading = true;
        h.browse = k.a("nextKey");
        if (!h.text.empty()) p.items.push_back(h);
        walk(k);
      } else if (k.name == "preset") {
        BluItem i;
        i.text = k.a("name"); i.image = k.a("image"); i.play = "/Preset?id=" + url_encode(k.a("id"));
        p.items.push_back(i);
      }
    }
  };
  walk(x);
  return p;
}
bool BluClient::get(const std::string& path, std::string* out, const Cancel* c, int timeout) {
  std::string b;
  HttpOpts o;
  o.timeout_ms = timeout;
  return http_fetch(base_ + (path.empty() || path[0] != '/' ? "/" : "") + path, out ? *out : b, o, 2 << 20, c);
}
BluStatus BluClient::status(const std::string& etag, int wait, const Cancel* c) {
  std::string b, p = "/Status";
  if (!etag.empty()) p += strf("?timeout=%d&etag=", wait) + url_encode(etag);
  return get(p, &b, c, (wait + 10) * 1000) ? BluStatus::parse(b) : BluStatus();
}
BluPage BluClient::presets() { std::string b; get("/Presets", &b); return BluPage::parse(b); }
BluPage BluClient::browse(const std::string& key, const std::string& q) {
  std::string b, p = "/Browse";
  if (!key.empty()) p += "?key=" + url_encode(key);
  if (!q.empty()) p += "&q=" + url_encode(q);
  get(p, &b, nullptr, 20000);
  return BluPage::parse(b);
}

// ---- Discovery and being discovered ----
Bluos::~Bluos() {
  stop_ = true;
  cv_.notify_all();
  if (disc_.joinable()) disc_.join();
  if (srv_.joinable()) srv_.join();
  for (int i = 0; clients_ && i < 100; i++) sleep_ms(20);
}
void Bluos::start(const BluSelf& self, bool announce) {
  self_ = self;
  announce_ = announce;
  disc_ = std::thread([this] { discover(); });
  if (announce) srv_ = std::thread([this] { serve(); });
}
std::vector<BluPlayer> Bluos::players() {
  std::lock_guard<std::mutex> l(m_);
  std::vector<BluPlayer> v;
  for (auto& p : players_) v.push_back(p.second);
  std::sort(v.begin(), v.end(), [](const BluPlayer& a, const BluPlayer& b) { return lower(a.name) < lower(b.name); });
  return v;
}
void Bluos::changed() {
  std::lock_guard<std::mutex> l(m_);
  gen_++;
  cv_.notify_all();
}
void Bluos::discover() {
  int fd = -1;
  unsigned seed = (unsigned)mono_ms();
  auto jitter = [&](int ms) { return (int)(rand_r(&seed) % (ms + 1)); };
  std::vector<int64_t> starts;
  for (int s : {0, 1, 2, 3, 5, 7, 10}) starts.push_back(mono_ms() + s * 1000 + jitter(250));
  int64_t next = mono_ms() + 57000 + jitter(6000), reply = 0;
  std::string net;
  while (!stop_) {
    if (fd < 0 && (fd = udp_socket(11430, true)) < 0) { sleep_ms(1000); continue; }
    auto ifs = interfaces();
    std::string now_net;
    for (auto& i : ifs) now_net += i.ip + " ";
    if (now_net != net) {  // new address: start over, as after switching on
      net = now_net;
      starts.clear();
      for (int s : {0, 1, 2, 3, 5, 7, 10}) starts.push_back(mono_ms() + s * 1000 + jitter(250));
    }
    int64_t now = mono_ms();
    bool ann = false, ask = false;
    if (!starts.empty() && now >= starts[0]) { starts.erase(starts.begin()); ann = ask = true; }
    if (now >= next) { next = now + 57000 + jitter(6000); ann = ask = true; }
    if (reply && now >= reply) { reply = 0; ann = true; }
    for (auto& i : ifs) {
      sockaddr_in a{};
      a.sin_family = AF_INET;
      a.sin_port = htons(11430);
      a.sin_addr.s_addr = inet_addr(i.bcast.c_str());
      auto tx = [&](const std::string& s) { sendto(fd, s.data(), s.size(), 0, (sockaddr*)&a, sizeof a); };
      if (ann && announce_) {
        lsdp::Announce n;
        for (auto& h : split(i.mac, ':')) n.id += (char)strtol(h.c_str(), nullptr, 16);
        n.ip = i.ip;
        n.rec.push_back({1, {{"name", self_.name}, {"port", "11000"}, {"model", device::kShort}, {"version", "4.0.0"}}});
        tx(lsdp::make_announce(n));
      }
      if (ask) tx(lsdp::make_query({1}));
    }
    pollfd p{fd, POLLIN, 0};
    if (poll(&p, 1, 200) > 0) {
      char b[2048];
      sockaddr_in a{};
      socklen_t l = sizeof a;
      ssize_t n = recvfrom(fd, b, sizeof b, 0, (sockaddr*)&a, &l);
      lsdp::Packet k;
      std::string from = inet_ntoa(a.sin_addr);
      bool own = std::any_of(ifs.begin(), ifs.end(), [&](const Iface& i) { return i.ip == from; });
      if (n > 0 && !own && lsdp::parse(std::string(b, n), k)) {
        for (int c : k.query) if ((c == 1 || c == 0xFFFF) && !reply) reply = mono_ms() + jitter(750);
        bool news = false;
        std::lock_guard<std::mutex> g(m_);
        for (auto& an : k.announce)
          for (auto& r : an.rec) {
            if (r.cls != 1 && r.cls != 3) continue;
            auto get = [&](const char* key) { auto i = r.txt.find(key); return i == r.txt.end() ? std::string() : i->second; };
            BluPlayer& q = players_[an.id + (char)r.cls];
            BluPlayer old = q;
            q.id = an.id;
            q.ip = an.ip.empty() ? from : an.ip;
            q.name = to_utf8(get("name"));
            if (q.name.empty()) q.name = q.ip;
            q.model = get("model");
            if (atoi(get("port").c_str()) > 0) q.port = atoi(get("port").c_str());
            q.seen = mono_ms();
            news |= old.ip != q.ip || old.name != q.name;
          }
        for (auto& d : k.gone) for (int c : d.second) news |= players_.erase(d.first + (char)c) > 0;
        if (news && on_players) on_players();
      }
    }
    std::lock_guard<std::mutex> g(m_);
    for (auto i = players_.begin(); i != players_.end();) i = mono_ms() - i->second.seen > 200000 ? players_.erase(i) : std::next(i);
  }
  if (fd >= 0) close(fd);
}

// ---- HTTP interface of a player ----
void Bluos::serve() {
  int fd = -1;
  while (!stop_ && (fd = tcp_listen(11000)) < 0) sleep_ms(1000);
  while (!stop_) {
    pollfd p{fd, POLLIN, 0};
    if (poll(&p, 1, 300) <= 0) continue;
    int c = accept_cloexec(fd);
    if (c < 0) continue;
    if (clients_ >= 12) { close(c); continue; }
    clients_++;
    std::thread([this, c] { client(c); clients_--; }).detach();
  }
  if (fd >= 0) close(fd);
}
void Bluos::client(int fd) {
  Conn c(&stop_);
  c.adopt(fd);
  std::string b;
  for (int k = 0; k < 200 && !stop_; k++) {
    size_t e;
    while ((e = b.find("\r\n\r\n")) == std::string::npos) {
      char t[2048];
      int n = b.size() < 16384 ? c.read(t, sizeof t, 30000) : 0;
      if (n <= 0) return;
      b.append(t, n);
    }
    std::string head = b.substr(0, e), first = head.substr(0, head.find("\r\n"));
    auto part = split(first, ' ');
    size_t cl = lower(head).find("content-length:");
    size_t body = cl == std::string::npos ? 0 : (size_t)atoi(head.c_str() + cl + 15);
    if (part.size() < 2 || body > 65536) return;
    while (b.size() < e + 4 + body) {
      char t[2048];
      int n = c.read(t, sizeof t, 10000);
      if (n <= 0) return;
      b.append(t, n);
    }
    std::string form = b.substr(e + 4, body), target = part[1];
    b.erase(0, e + 4 + body);
    if (!form.empty() && part[0] == "POST") target += (target.find('?') == std::string::npos ? "?" : "&") + form;
    std::string out = handle(part[0], target);
    std::string r = strf("HTTP/1.1 %s\r\nContent-Type: text/xml; charset=utf-8\r\nContent-Length: %zu\r\nConnection: keep-alive\r\n\r\n",
                         out.empty() ? "404 Not Found" : "200 OK", out.size());
    if (!c.write(r + out)) return;
  }
}
void Bluos::hold(const std::map<std::string, std::string>& q, const std::function<std::string()>& etag) {
  auto t = q.find("timeout"), e = q.find("etag");
  if (t == q.end() || e == q.end()) return;
  int64_t end = mono_ms() + std::min(120, std::max(0, atoi(t->second.c_str()))) * 1000LL;
  while (!stop_ && etag() == e->second && mono_ms() < end) {
    std::unique_lock<std::mutex> l(m_);
    cv_.wait_for(l, std::chrono::milliseconds(500));
  }
}
static std::string el(const std::string& n, const std::string& v) { return v.empty() ? "" : "<" + n + ">" + Xml::esc(v) + "</" + n + ">"; }
std::string Bluos::status_xml(const BluStatus& s, const std::string& etag) {
  return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<status etag=\"" + etag + "\">" + el("title1", s.title1) + el("title2", s.title2) +
         el("title3", s.title3) + el("name", s.title1) + el("artist", s.title2) + el("image", s.image) + el("service", s.service) + el("serviceName", s.service) +
         el("streamFormat", s.format) + el("state", s.state) + strf("<volume>%d</volume><mute>%d</mute><secs>%d</secs>", s.volume, (int)s.mute, s.secs) +
         (s.total ? strf("<totlen>%d</totlen>", s.total) : "") + strf("<prid>%s</prid>", s.prid.c_str()) +
         "<canMovePlayback>false</canMovePlayback><canSeek>0</canSeek><repeat>2</repeat><shuffle>0</shuffle><syncStat>1</syncStat></status>";
}
std::string Bluos::sync_xml(const BluStatus& s, const std::string& etag) {
  auto i = interfaces();
  std::string ip = i.empty() ? "127.0.0.1" : i[0].ip;
  return strf("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<SyncStatus volume=\"%d\" modelName=\"%s\" model=\"%s\" name=\"%s\" etag=\"%s\" "
              "schemaVersion=\"34\" initialized=\"true\" id=\"%s:11000\" syncStat=\"1\" mac=\"%s\" class=\"streamer\" brand=\"Squeezebox\"/>",
              s.volume, device::kShort, device::kShort, Xml::esc(self_.name).c_str(), etag.c_str(), ip.c_str(), self_.mac.c_str());
}
std::string Bluos::handle(const std::string&, const std::string& target) {
  size_t qm = target.find('?');
  std::string path = target.substr(0, qm);
  std::map<std::string, std::string> q;
  if (qm != std::string::npos)
    for (auto& kv : split(target.substr(qm + 1), '&')) { size_t e = kv.find('='); q[url_decode(kv.substr(0, e))] = e == std::string::npos ? "" : url_decode(kv.substr(e + 1)); }
  auto etag = [&] {
    BluStatus s = self_.status();
    std::string all = s.state + s.title1 + s.title2 + s.title3 + s.image + s.format + s.prid + std::to_string(s.volume) + (s.mute ? "m" : "");
    uint32_t h = 2166136261u;
    for (unsigned char c : all) h = (h ^ c) * 16777619u;
    return strf("%08x", h);
  };
  auto state = [&](const char* st) { return std::string("<state>") + st + "</state>"; };
  if (path == "/Status") { hold(q, etag); return status_xml(self_.status(), etag()); }
  if (path == "/SyncStatus") {
    auto vtag = [&] { BluStatus s = self_.status(); return strf("v%d%d", s.volume, (int)s.mute); };
    hold(q, vtag);
    return sync_xml(self_.status(), vtag());
  }
  if (path == "/Volume") {
    if (q.count("level")) self_.command("volume", q["level"]);
    if (q.count("db")) self_.command("volume", std::to_string(self_.status().volume + atoi(q["db"].c_str())));
    if (q.count("mute")) self_.command("mute", q["mute"]);
    BluStatus s = self_.status();
    if (q.count("level")) s.volume = std::min(100, std::max(0, atoi(q["level"].c_str())));  // the command is on its way
    return strf("<volume db=\"%.1f\" mute=\"%d\" offsetDb=\"0\" etag=\"%s\">%d</volume>", s.volume >= 25 ? -(100 - s.volume) * 37.0 / 75 : -37.0 - (25 - s.volume) * 37.0 / 24,
                (int)s.mute, etag().c_str(), s.volume);
  }
  if (path == "/Play") {
    if (!q["url"].empty()) self_.command("url", q["url"]);
    else self_.command("play", "");
    return state("play");
  }
  if (path == "/Pause") { self_.command(q["toggle"] == "1" ? "toggle" : "pause", ""); return state("pause"); }
  if (path == "/Stop") { self_.command("stop", ""); return state("stop"); }
  if (path == "/Skip" || path == "/Back") { self_.command(path == "/Skip" ? "skip" : "back", ""); return "<id>0</id>"; }
  if (path == "/Preset") { self_.command("preset", q["id"]); return state("stream"); }
  if (path == "/Presets" || path == "/Browse") {
    std::string r = path == "/Presets" ? "<presets prid=\"" + self_.status().prid + "\">" : "<browse sid=\"0\" type=\"menu\">";
    for (auto& p : self_.presets()) {
      if (path == "/Presets") r += strf("<preset id=\"%d\" name=\"%s\" url=\"%s\" image=\"%s\"/>", p.id, Xml::esc(p.name).c_str(), Xml::esc(p.url).c_str(), Xml::esc(p.image).c_str());
      else r += strf("<item text=\"%s\" type=\"audio\" image=\"%s\" playURL=\"/Preset?id=%d\"/>", Xml::esc(p.name).c_str(), Xml::esc(p.image).c_str(), p.id);
    }
    return r + (path == "/Presets" ? "</presets>" : "</browse>");
  }
  if (path == "/Playlist") return "<playlist length=\"0\" modified=\"0\"></playlist>";
  return "";
}
