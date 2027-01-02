#include "directory.h"
#include "lang.h"

#include <algorithm>
#include <cctype>
#include <cstdlib>
#include <set>

#include "net.h"

std::string Station::detail() const {
  std::string r = tr(country), q = codec == "UNKNOWN" ? "" : codec == "AAC+" ? "AAC" : codec;
  if (bitrate > 0 && bitrate <= 2000) q += strf("%s%d", q.empty() ? "" : " ", bitrate);
  return r + (r.empty() || q.empty() ? "" : "  \xC2\xB7  ") + q;
}
std::string Station::dump() const {
  std::string r;
  for (auto* s : {&uuid, &name, &url, &logo, &country, &codec}) r += url_encode(*s) + "|";
  return r + std::to_string(bitrate);
}
Station Station::load(const std::string& s) {
  Station t;
  auto p = split(s, '|');
  if (p.size() < 7) return t;
  int i = 0;
  for (auto* f : {&t.uuid, &t.name, &t.url, &t.logo, &t.country, &t.codec}) *f = url_decode(p[i++]);
  t.bitrate = atoi(p[6].c_str());
  return t;
}

bool Directory::query(Http& h, const std::string& path, Json& out, std::string* err) {
  if (const char* t = getenv("SBRADIO_DIRECTORY")) {  // tests bring their own
    std::string b;
    HttpOpts o;
    o.keep = true;
    return http_fetch(h, t + path, b, o, 3 << 20, err) && (out = Json::parse(b));
  }
  std::string first;
  { std::lock_guard<std::mutex> l(m_); first = host_; }
  // The service is a pool of volunteer servers. Ask for the list once, then stay with one that answers.
  std::vector<std::string> hosts;
  std::string body, e;
  if (first.empty() && http_fetch("https://all.api.radio-browser.info/json/servers", body)) {
    for (auto& s : Json::parse(body).arr) {
      std::string n = s["name"].s();
      if (!n.empty() && std::find(hosts.begin(), hosts.end(), n) == hosts.end()) hosts.push_back(n);
    }
    if (hosts.size() > 1) std::rotate(hosts.begin(), hosts.begin() + mono_ms() % hosts.size(), hosts.end());
  }
  if (!first.empty()) hosts.push_back(first);
  for (const char* h : {"de1.api.radio-browser.info", "de2.api.radio-browser.info", "fi1.api.radio-browser.info", "all.api.radio-browser.info"}) hosts.push_back(h);
  for (size_t i = 0; i < hosts.size() && i < 4; i++) {
    HttpOpts o;
    o.timeout_ms = 8000;
    o.keep = true;
    if (!http_fetch(h, "https://" + hosts[i] + path, body, o, 3 << 20, &e)) continue;
    out = Json::parse(body);
    if (!out) { e = "Unexpected answer"; continue; }
    std::lock_guard<std::mutex> l(m_);
    host_ = hosts[i];
    return true;
  }
  logf("directory: %s", e.c_str());
  if (err) *err = e == "No network" ? tr(e) : tr("The station directory does not answer");
  return false;
}

static std::string norm(const std::string& s) {
  std::string r;
  for (unsigned char c : s) if (isalnum(c) || c >= 128) r += (char)tolower(c);
  return r;
}
std::vector<Station> Directory::parse(const Json& list) {
  std::vector<Station> out;
  std::map<std::string, size_t> by_name;
  for (auto& j : list.arr) {
    Station s;
    s.uuid = j["stationuuid"].s();
    s.name = trim(j["name"].s());
    for (auto& c : s.name) if (c == '\t' || c == '\n') c = ' ';
    s.url = j["url_resolved"].s();
    if (s.url.empty()) s.url = j["url"].s();
    s.logo = j["favicon"].s();
    s.country = j["country"].s();
    for (auto& c : countries()) if (j["countrycode"].s() == c.code) s.country = c.name;
    s.codec = j["codec"].s();
    s.tags = j["tags"].s();
    s.bitrate = (int)j["bitrate"].i();
    if (s.name.empty() || !starts_with(s.url, "http") || s.codec.find("H.26") != std::string::npos) continue;
    // Many stations are listed once per quality. Show each once, in its best quality.
    std::string k = norm(s.name) + j["countrycode"].s();
    auto i = by_name.find(k);
    if (i == by_name.end()) { by_name[k] = out.size(); out.push_back(s); continue; }
    Station& o = out[i->second];
    auto value = [](const Station& x) { return x.codec == "FLAC" ? 1000 : x.codec.find("AAC") == 0 || x.codec == "OGG" ? x.bitrate * 14 / 10 : x.bitrate; };
    if (value(s) > value(o)) { if (s.logo.empty()) s.logo = o.logo; o = s; }
    else if (o.logo.empty()) o.logo = s.logo;
  }
  return out;
}
static const char* kTail = "&order=clickcount&reverse=true&hidebroken=true&limit=150";
// The directory compares letter by letter, and people do not write names as it does. "radio grand sud" has to find
// "Grand Sud FM", and "rtl2" also "RTL 2".
std::vector<std::string> Directory::spellings(const std::string& t) {
  std::vector<std::string> words, out;
  for (auto& w : split(t, ' ')) if (!w.empty()) words.push_back(w);
  auto add = [&](const std::string& s) { if (!s.empty() && std::find(out.begin(), out.end(), s) == out.end()) out.push_back(s); };
  auto join = [](const std::vector<std::string>& v) { std::string r; for (auto& w : v) r += (r.empty() ? "" : " ") + w; return r; };
  auto digit = [](char c) { return c >= '0' && c <= '9'; };
  auto letter = [](char c) { return isalpha((unsigned char)c) || (c & 128); };
  add(join(words));
  std::vector<std::string> core;
  for (auto& w : words) { std::string n = norm(w); if (n != "radio" && n != "fm" && n != "webradio" && n != "live") core.push_back(w); }
  std::string c = join(core), apart, together;
  add(c);
  for (size_t i = 0; i < c.size(); i++) {
    if (i && ((letter(c[i - 1]) && digit(c[i])) || (digit(c[i - 1]) && letter(c[i])))) apart += ' ';
    apart += c[i];
    bool gap = c[i] == ' ' && i && i + 1 < c.size() && ((letter(c[i - 1]) && digit(c[i + 1])) || (digit(c[i - 1]) && letter(c[i + 1])));
    if (!gap) together += c[i];
  }
  add(apart);
  add(together);
  return out;
}
std::vector<Station> Directory::search(const std::string& t, std::string* err) {
  Json all;
  all.type = Json::Arr;
  std::set<std::string> have;
  std::string e;
  bool any = false;
  Http h;  // one connection for all the questions
  auto take = [&](const std::string& what, const std::string& text) {
    Json j;
    if (!query(h, "/json/stations/search?" + what + "=" + url_encode(text) + kTail, j, &e)) return;
    any = true;
    for (auto& x : j.arr) if (have.insert(x["stationuuid"].s()).second) all.arr.push_back(x);
  };
  auto names = spellings(t);
  for (auto& n : names) take("name", n);
  // Most listened to first, whatever the spelling was
  std::stable_sort(all.arr.begin(), all.arr.end(), [](const Json& a, const Json& b) { return a["clickcount"].i() > b["clickcount"].i(); });
  if (!names.empty()) {  // then a genre or a city
    std::string w = names.back();
    for (auto& c : w) if (c >= 'A' && c <= 'Z') c += 32;
    take("tag", w);
    take("state", w);
  }
  if (!any && err) *err = e;
  return parse(all);
}
std::vector<Station> Directory::top(const std::string& cc, std::string* err) { Json j; Http h; return query(h, "/json/stations/search?" + (cc.empty() ? "" : "countrycode=" + cc) + kTail, j, err) ? parse(j) : std::vector<Station>(); }
std::vector<Station> Directory::genre(const std::string& t, std::string* err) { Json j; Http h; return query(h, "/json/stations/search?tag=" + url_encode(t) + kTail, j, err) ? parse(j) : std::vector<Station>(); }
void Directory::clicked(const std::string& uuid) { Json j; Http h; if (!uuid.empty()) query(h, "/json/url/" + url_encode(uuid), j, nullptr); }

#define CET "CET-1CEST,M3.5.0,M10.5.0/3"
#define EET "EET-2EEST,M3.5.0/3,M10.5.0/4"
#define WET "WET0WEST,M3.5.0/1,M10.5.0"
#define US(z, o) z "ST" o z "DT,M3.2.0,M11.1.0"
const std::vector<Country>& countries() {
  static const std::vector<Country> c = {
      {"AR", "Argentina", "<-03>3"}, {"AU", "Australia", "AEST-10AEDT,M10.1.0,M4.1.0/3"}, {"AT", "Austria", CET}, {"BE", "Belgium", CET},
      {"BR", "Brazil", "<-03>3"}, {"BG", "Bulgaria", EET}, {"CA", "Canada", US("E", "5")}, {"CL", "Chile", "<-04>4<-03>,M9.1.6/24,M4.1.6/24"},
      {"CN", "China", "CST-8"}, {"CO", "Colombia", "<-05>5"}, {"HR", "Croatia", CET}, {"CZ", "Czechia", CET}, {"DK", "Denmark", CET},
      {"EE", "Estonia", EET}, {"FI", "Finland", EET}, {"FR", "France", CET}, {"DE", "Germany", CET}, {"GR", "Greece", EET},
      {"HU", "Hungary", CET}, {"IS", "Iceland", "GMT0"}, {"IN", "India", "IST-5:30"}, {"IE", "Ireland", "GMT0IST,M3.5.0/1,M10.5.0"},
      {"IL", "Israel", "IST-2IDT,M3.4.4/26,M10.5.0"}, {"IT", "Italy", CET}, {"JP", "Japan", "JST-9"}, {"LV", "Latvia", EET}, {"LT", "Lithuania", EET},
      {"LU", "Luxembourg", CET}, {"MT", "Malta", CET}, {"MX", "Mexico", "CST6"}, {"NL", "Netherlands", CET}, {"NZ", "New Zealand", "NZST-12NZDT,M9.5.0,M4.1.0/3"},
      {"NO", "Norway", CET}, {"PE", "Peru", "<-05>5"}, {"PH", "Philippines", "PST-8"}, {"PL", "Poland", CET}, {"PT", "Portugal", WET},
      {"RO", "Romania", EET}, {"RS", "Serbia", CET}, {"SG", "Singapore", "<+08>-8"}, {"SK", "Slovakia", CET}, {"SI", "Slovenia", CET},
      {"ZA", "South Africa", "SAST-2"}, {"KR", "South Korea", "KST-9"}, {"ES", "Spain", CET}, {"SE", "Sweden", CET}, {"CH", "Switzerland", CET},
      {"TR", "Turkey", "<+03>-3"}, {"UA", "Ukraine", EET}, {"GB", "United Kingdom", "GMT0BST,M3.5.0/1,M10.5.0"}, {"US", "United States", US("E", "5")}, {"UY", "Uruguay", "<-03>3"}};
  return c;
}
const std::vector<std::pair<const char*, const char*>>& genres() {
  static const std::vector<std::pair<const char*, const char*>> g = {
      {"News", "news"}, {"Talk", "talk"}, {"Pop", "pop"}, {"Rock", "rock"}, {"Classical", "classical"}, {"Jazz", "jazz"}, {"Blues", "blues"}, {"Country", "country"},
      {"Electronic", "electronic"}, {"Dance", "dance"}, {"House", "house"}, {"Techno", "techno"}, {"Chillout", "chillout"}, {"Ambient", "ambient"}, {"Lounge", "lounge"},
      {"Soul", "soul"}, {"Funk", "funk"}, {"Hip-Hop", "hiphop"}, {"Reggae", "reggae"}, {"Latin", "latin"}, {"World", "world music"}, {"Folk", "folk"}, {"Indie", "indie"},
      {"Metal", "metal"}, {"Punk", "punk"}, {"Oldies", "oldies"}, {"60s", "60s"}, {"70s", "70s"}, {"80s", "80s"}, {"90s", "90s"}, {"Schlager", "schlager"},
      {"Opera", "opera"}, {"Soundtracks", "soundtrack"}, {"Kids", "kids"}, {"Religious", "religious"}, {"Sports", "sports"}, {"Christmas", "christmas"}};
  return g;
}
