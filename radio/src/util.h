// Small shared helpers: logging, time, strings, JSON, XML and a persistent key/value store.
#pragma once
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <string>
#include <utility>
#include <vector>

extern bool g_syslog;  // log to syslog instead of standard error
void logf(const char* fmt, ...) __attribute__((format(printf, 1, 2)));

int64_t mono_ms();
void sleep_ms(int ms);

std::string trim(std::string s);
std::string lower(std::string s);
bool starts_with(const std::string& s, const std::string& p);
bool ends_with(const std::string& s, const std::string& p);
bool icontains(const std::string& hay, const std::string& needle);
std::vector<std::string> split(const std::string& s, char sep);
std::string url_encode(const std::string& s);
std::string url_decode(const std::string& s);
std::string strf(const char* fmt, ...) __attribute__((format(printf, 1, 2)));
// Stations send titles in Latin-1 as often as in UTF-8. Returns valid UTF-8 either way.
std::string to_utf8(const std::string& s);
std::string read_file(const std::string& path, size_t max = 1 << 20);
// Write through a temporary file and rename, so that a power cut never leaves half a file.
bool write_file_atomic(const std::string& path, const std::string& data);

class Json {
 public:
  enum Type { Null, Bool, Num, Str, Arr, Obj };
  Type type = Null;
  bool b = false;
  double num = 0;
  std::string str;
  std::vector<Json> arr;
  std::vector<std::pair<std::string, Json>> obj;

  static Json parse(const std::string& text);  // Null on malformed input
  static std::string quote(const std::string& s);
  std::string dump() const;
  const Json& operator[](const std::string& key) const;
  const Json& operator[](size_t i) const;
  size_t size() const { return type == Obj ? obj.size() : arr.size(); }
  explicit operator bool() const { return type != Null; }
  std::string s(const std::string& def = "") const;  // numbers are converted: LMS mixes both
  int64_t i(int64_t def = 0) const;
};

struct Xml {
  std::string name, text;
  std::map<std::string, std::string> attr;
  std::vector<Xml> kids;
  static bool parse(const std::string& in, Xml& out);
  static std::string esc(const std::string& s);
  const Xml* find(const std::string& name) const;  // direct child
  std::string child(const std::string& name) const;
  std::string a(const std::string& key) const;
};

// Settings that survive a reboot. Flash is written at most once per flush().
class Store {
 public:
  explicit Store(std::string path);
  std::string get(const std::string& k, const std::string& def = "") const;
  int geti(const std::string& k, int def) const;
  void set(const std::string& k, const std::string& v);
  void seti(const std::string& k, int v) { set(k, std::to_string(v)); }
  void flush();

 private:
  mutable std::mutex m_;
  std::string path_;
  std::map<std::string, std::string> kv_;
  bool dirty_ = false;
};
