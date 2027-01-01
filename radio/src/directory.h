// Internet radio directory. Uses radio-browser.info, a community directory with an open interface.
#pragma once
#include "net.h"

struct Station {
  std::string uuid, name, url, logo, country, codec, tags;
  int bitrate = 0;
  std::string detail() const;  // "Germany · AAC 128"
  std::string dump() const;    // one line for the settings file
  static Station load(const std::string& s);
};
class Directory {
 public:
  static std::vector<std::string> spellings(const std::string& text);
  std::vector<Station> search(const std::string& text, std::string* err);
  std::vector<Station> top(const std::string& country_code, std::string* err);  // empty: world wide
  std::vector<Station> genre(const std::string& tag, std::string* err);
  void clicked(const std::string& uuid);  // tells the directory that a station was played, as it asks for
  static std::vector<Station> parse(const Json& list);
 private:
  bool query(Http& h, const std::string& path, Json& out, std::string* err);
  std::mutex m_;
  std::string host_;
};
struct Country { const char *code, *name, *tz; };  // time zone in POSIX form, so that no tables are needed
const std::vector<Country>& countries();
const std::vector<std::pair<const char*, const char*>>& genres();  // label, tag
