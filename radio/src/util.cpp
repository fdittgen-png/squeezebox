#include "util.h"

#include <cctype>
#include <cstdarg>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <syslog.h>
#include <unistd.h>

bool g_syslog = false;
void logf(const char* fmt, ...) {
  static std::mutex m;
  std::lock_guard<std::mutex> l(m);
  va_list ap;
  va_start(ap, fmt);
  if (g_syslog) {
    vsyslog(LOG_DAEMON | LOG_NOTICE, fmt, ap);
    va_end(ap);
    return;
  }
  fprintf(stderr, "[%lld.%03d] ", (long long)(mono_ms() / 1000), (int)(mono_ms() % 1000));
  vfprintf(stderr, fmt, ap);
  fputc('\n', stderr);
  va_end(ap);
}

int64_t mono_ms() {
  timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

void sleep_ms(int ms) {
  timespec t{ms / 1000, (ms % 1000) * 1000000L};
  nanosleep(&t, nullptr);
}

std::string trim(std::string s) {
  size_t a = s.find_first_not_of(" \t\r\n"), b = s.find_last_not_of(" \t\r\n");
  return a == std::string::npos ? "" : s.substr(a, b - a + 1);
}
std::string lower(std::string s) {
  for (auto& c : s) c = (char)tolower((unsigned char)c);
  return s;
}
bool starts_with(const std::string& s, const std::string& p) { return s.compare(0, p.size(), p) == 0; }
bool ends_with(const std::string& s, const std::string& p) {
  return s.size() >= p.size() && s.compare(s.size() - p.size(), p.size(), p) == 0;
}
bool icontains(const std::string& h, const std::string& n) { return lower(h).find(lower(n)) != std::string::npos; }

std::vector<std::string> split(const std::string& s, char sep) {
  std::vector<std::string> r;
  size_t p = 0;
  for (;;) {
    size_t q = s.find(sep, p);
    r.push_back(s.substr(p, q == std::string::npos ? q : q - p));
    if (q == std::string::npos) return r;
    p = q + 1;
  }
}

std::string url_encode(const std::string& s) {
  static const char* hex = "0123456789ABCDEF";
  std::string r;
  for (unsigned char c : s) {
    if (isalnum(c) || strchr("-_.~", c)) r += (char)c;
    else { r += '%'; r += hex[c >> 4]; r += hex[c & 15]; }
  }
  return r;
}
std::string url_decode(const std::string& s) {
  std::string r;
  for (size_t i = 0; i < s.size(); i++) {
    if (s[i] == '%' && i + 2 < s.size() && isxdigit((unsigned char)s[i + 1]) && isxdigit((unsigned char)s[i + 2])) {
      r += (char)strtol(s.substr(i + 1, 2).c_str(), nullptr, 16);
      i += 2;
    } else r += s[i] == '+' ? ' ' : s[i];
  }
  return r;
}

std::string strf(const char* fmt, ...) {
  va_list ap, aq;
  va_start(ap, fmt);
  va_copy(aq, ap);
  int n = vsnprintf(nullptr, 0, fmt, ap);
  va_end(ap);
  std::string r(n > 0 ? n : 0, 0);
  if (n > 0) vsnprintf(&r[0], n + 1, fmt, aq);
  va_end(aq);
  return r;
}

static bool valid_utf8(const std::string& s) {
  for (size_t i = 0; i < s.size();) {
    unsigned char c = s[i];
    int n = c < 0x80 ? 0 : c >= 0xC2 && c < 0xE0 ? 1 : (c & 0xF0) == 0xE0 ? 2 : c >= 0xF0 && c < 0xF5 ? 3 : -1;
    if (n < 0 || i + n >= s.size() + (n == 0)) return false;
    for (int k = 1; k <= n; k++)
      if (((unsigned char)s[i + k] & 0xC0) != 0x80) return false;
    i += n + 1;
  }
  return true;
}
std::string to_utf8(const std::string& s) {
  if (valid_utf8(s)) return s;
  std::string r;
  for (unsigned char c : s) {
    if (c < 0x80) r += (char)c;
    else if (c == 0x92 || c == 0x91) r += '\'';  // Windows-1252 quotes
    else if (c == 0x96 || c == 0x97) r += '-';
    else if (c >= 0xA0) { r += (char)(0xC0 | c >> 6); r += (char)(0x80 | (c & 63)); }
  }
  return r;
}

std::string read_file(const std::string& path, size_t max) {
  int fd = open(path.c_str(), O_RDONLY);
  if (fd < 0) return "";
  std::string r;
  char b[4096];
  ssize_t n;
  while (r.size() < max && (n = read(fd, b, sizeof b)) > 0) r.append(b, n);
  close(fd);
  return r;
}
bool write_file_atomic(const std::string& path, const std::string& data) {
  std::string tmp = path + ".new";
  int fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC, 0600);
  if (fd < 0) return false;
  bool ok = write(fd, data.data(), data.size()) == (ssize_t)data.size() && fsync(fd) == 0;
  close(fd);
  if (ok) ok = rename(tmp.c_str(), path.c_str()) == 0;
  if (!ok) unlink(tmp.c_str());
  return ok;
}

// ---- JSON ----
namespace {
void put_utf8(std::string& r, unsigned c) {
  if (c < 0x80) r += (char)c;
  else if (c < 0x800) { r += (char)(0xC0 | c >> 6); r += (char)(0x80 | (c & 63)); }
  else if (c < 0x10000) { r += (char)(0xE0 | c >> 12); r += (char)(0x80 | (c >> 6 & 63)); r += (char)(0x80 | (c & 63)); }
  else { r += (char)(0xF0 | c >> 18); r += (char)(0x80 | (c >> 12 & 63)); r += (char)(0x80 | (c >> 6 & 63)); r += (char)(0x80 | (c & 63)); }
}
struct JsonParser {
  const char *p, *e;
  int depth = 0;
  void ws() { while (p < e && isspace((unsigned char)*p)) p++; }
  bool lit(const char* s) {
    size_t n = strlen(s);
    if ((size_t)(e - p) < n || memcmp(p, s, n)) return false;
    p += n;
    return true;
  }
  bool hex4(unsigned& v) {
    if (e - p < 4) return false;
    v = 0;
    for (int i = 0; i < 4; i++, p++) {
      if (!isxdigit((unsigned char)*p)) return false;
      v = v * 16 + (isdigit((unsigned char)*p) ? *p - '0' : (tolower(*p) - 'a' + 10));
    }
    return true;
  }
  bool string(std::string& r) {
    if (p >= e || *p != '"') return false;
    for (p++; p < e && *p != '"';) {
      if (*p != '\\') { r += *p++; continue; }
      if (++p >= e) return false;
      char c = *p++;
      unsigned v, w;
      switch (c) {
        case 'n': r += '\n'; break;
        case 't': r += '\t'; break;
        case 'r': r += '\r'; break;
        case 'b': case 'f': break;
        case 'u':
          if (!hex4(v)) return false;
          if (v >= 0xD800 && v < 0xDC00 && e - p > 6 && p[0] == '\\' && p[1] == 'u') {
            p += 2;
            if (!hex4(w)) return false;
            v = 0x10000 + ((v - 0xD800) << 10) + (w - 0xDC00);
          }
          put_utf8(r, v & 0x1FFFFF);
          break;
        default: r += c;
      }
    }
    if (p >= e) return false;
    p++;
    return true;
  }
  bool value(Json& j) {
    ws();
    if (p >= e || depth > 40) return false;
    if (*p == '"') { j.type = Json::Str; return string(j.str); }
    if (lit("true")) { j.type = Json::Bool; j.b = true; return true; }
    if (lit("false")) { j.type = Json::Bool; return true; }
    if (lit("null")) return true;
    if (*p == '[' || *p == '{') {
      bool o = *p++ == '{';
      j.type = o ? Json::Obj : Json::Arr;
      depth++;
      ws();
      char close = o ? '}' : ']';
      if (p < e && *p == close) { p++; depth--; return true; }
      for (;;) {
        std::string k;
        if (o) {
          ws();
          if (!string(k)) return false;
          ws();
          if (p >= e || *p++ != ':') return false;
          j.obj.emplace_back(std::move(k), Json());
          if (!value(j.obj.back().second)) return false;
        } else {
          j.arr.emplace_back();
          if (!value(j.arr.back())) return false;
        }
        ws();
        if (p >= e) return false;
        if (*p == ',') { p++; continue; }
        if (*p++ != close) return false;
        depth--;
        return true;
      }
    }
    char buf[40];
    size_t n = 0;
    while (p < e && n < sizeof buf - 1 && (isdigit((unsigned char)*p) || strchr("+-.eE", *p))) buf[n++] = *p++;
    buf[n] = 0;
    if (!n) return false;
    j.type = Json::Num;
    j.num = strtod(buf, nullptr);
    return true;
  }
};
const Json kNull;
}  // namespace

Json Json::parse(const std::string& t) {
  JsonParser ps{t.data(), t.data() + t.size()};
  Json j;
  return ps.value(j) ? j : Json();
}
const Json& Json::operator[](const std::string& key) const {
  for (auto& kv : obj) if (kv.first == key) return kv.second;
  return kNull;
}
const Json& Json::operator[](size_t i) const { return i < arr.size() ? arr[i] : kNull; }
std::string Json::s(const std::string& def) const {
  if (type == Str) return str;
  if (type == Num) return num == (int64_t)num ? strf("%lld", (long long)num) : strf("%g", num);
  if (type == Bool) return b ? "1" : "0";
  return def;
}
int64_t Json::i(int64_t def) const {
  if (type == Num) return (int64_t)num;
  if (type == Bool) return b;
  if (type == Str && !str.empty()) return strtoll(str.c_str(), nullptr, 10);
  return def;
}
std::string Json::quote(const std::string& s) {
  std::string r = "\"";
  for (unsigned char c : s) {
    if (c == '"' || c == '\\') { r += '\\'; r += (char)c; }
    else if (c < 32) r += strf("\\u%04x", c);
    else r += (char)c;
  }
  return r + '"';
}
std::string Json::dump() const {
  std::string r;
  switch (type) {
    case Null: return "null";
    case Bool: return b ? "true" : "false";
    case Num: return s();
    case Str: return quote(str);
    case Arr:
      for (auto& v : arr) r += (r.empty() ? "" : ",") + v.dump();
      return "[" + r + "]";
    case Obj:
      for (auto& kv : obj) r += (r.empty() ? "" : ",") + quote(kv.first) + ":" + kv.second.dump();
      return "{" + r + "}";
  }
  return r;
}

// ---- XML ----
static std::string xml_unescape(const std::string& s) {
  std::string r;
  for (size_t i = 0; i < s.size(); i++) {
    size_t e;
    if (s[i] != '&' || (e = s.find(';', i)) == std::string::npos || e - i > 10) { r += s[i]; continue; }
    std::string n = s.substr(i + 1, e - i - 1);
    if (n == "amp") r += '&';
    else if (n == "lt") r += '<';
    else if (n == "gt") r += '>';
    else if (n == "quot") r += '"';
    else if (n == "apos") r += '\'';
    else if (n.size() > 1 && n[0] == '#') put_utf8(r, (unsigned)strtoul(n.c_str() + (n[1] == 'x' ? 2 : 1), nullptr, n[1] == 'x' ? 16 : 10) & 0x1FFFFF);
    else { r += '&'; continue; }
    i = e;
  }
  return r;
}
static bool xml_node(const std::string& s, size_t& p, Xml& n, int depth) {
  if (depth > 40) return false;
  size_t q = p + 1;
  while (q < s.size() && !strchr(" \t\r\n/>", s[q])) q++;
  n.name = s.substr(p + 1, q - p - 1);
  for (;;) {
    while (q < s.size() && isspace((unsigned char)s[q])) q++;
    if (q >= s.size()) return false;
    if (s[q] == '/') { p = s.find('>', q); if (p == std::string::npos) return false; p++; return true; }
    if (s[q] == '>') { q++; break; }
    size_t eq = s.find('=', q);
    if (eq == std::string::npos || eq + 1 >= s.size()) return false;
    char c = s[eq + 1];
    if (c != '"' && c != '\'') return false;
    size_t end = s.find(c, eq + 2);
    if (end == std::string::npos) return false;
    n.attr[trim(s.substr(q, eq - q))] = xml_unescape(s.substr(eq + 2, end - eq - 2));
    q = end + 1;
  }
  for (;;) {
    size_t lt = s.find('<', q);
    if (lt == std::string::npos) return false;
    n.text += xml_unescape(s.substr(q, lt - q));
    if (s.compare(lt, 9, "<![CDATA[") == 0) {
      size_t e = s.find("]]>", lt);
      if (e == std::string::npos) return false;
      n.text += s.substr(lt + 9, e - lt - 9);
      q = e + 3;
    } else if (s.compare(lt, 4, "<!--") == 0) {
      size_t e = s.find("-->", lt);
      if (e == std::string::npos) return false;
      q = e + 3;
    } else if (s[lt + 1] == '/') {
      size_t e = s.find('>', lt);
      if (e == std::string::npos) return false;
      p = e + 1;
      return true;
    } else {
      n.kids.emplace_back();
      if (!xml_node(s, lt, n.kids.back(), depth + 1)) return false;
      q = lt;
    }
  }
}
bool Xml::parse(const std::string& in, Xml& out) {
  size_t p = 0;
  for (;;) {
    p = in.find('<', p);
    if (p == std::string::npos || p + 1 >= in.size()) return false;
    if (in[p + 1] == '?' || in[p + 1] == '!') { p = in.find('>', p); if (p == std::string::npos) return false; continue; }
    return xml_node(in, p, out, 0);
  }
}
std::string Xml::esc(const std::string& s) {
  std::string r;
  for (char c : s) switch (c) {
    case '&': r += "&amp;"; break;
    case '<': r += "&lt;"; break;
    case '>': r += "&gt;"; break;
    case '"': r += "&quot;"; break;
    default: if ((unsigned char)c >= 32 || c == '\n') r += c;
  }
  return r;
}
const Xml* Xml::find(const std::string& n) const {
  for (auto& k : kids) if (k.name == n) return &k;
  return nullptr;
}
std::string Xml::child(const std::string& n) const { auto* k = find(n); return k ? trim(k->text) : ""; }
std::string Xml::a(const std::string& k) const { auto i = attr.find(k); return i == attr.end() ? "" : i->second; }

// ---- Settings ----
Store::Store(std::string path) : path_(std::move(path)) {
  for (auto& line : split(read_file(path_), '\n')) {
    size_t t = line.find('\t');
    if (t != std::string::npos) kv_[line.substr(0, t)] = url_decode(line.substr(t + 1));
  }
}
std::string Store::get(const std::string& k, const std::string& def) const {
  std::lock_guard<std::mutex> l(m_);
  auto i = kv_.find(k);
  return i == kv_.end() ? def : i->second;
}
int Store::geti(const std::string& k, int def) const {
  std::string v = get(k);
  return v.empty() ? def : atoi(v.c_str());
}
void Store::set(const std::string& k, const std::string& v) {
  std::lock_guard<std::mutex> l(m_);
  auto i = kv_.find(k);
  if (i != kv_.end() && i->second == v) return;
  kv_[k] = v;
  dirty_ = true;
}
void Store::flush() {
  std::string out;
  {
    std::lock_guard<std::mutex> l(m_);
    if (!dirty_) return;
    dirty_ = false;
    for (auto& kv : kv_) out += kv.first + "\t" + url_encode(kv.second) + "\n";
  }
  if (!write_file_atomic(path_, out)) logf("settings: could not write %s", path_.c_str());
}
