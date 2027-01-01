// BluOS. The Radio plays two parts here:
//  - a remote control for BluOS players in the house, including the services set up on them, and
//  - a player that shows itself with the BluOS control protocol (discovery and HTTP interface), so that
//    controllers using the published interface can see and operate it.
// BluOS grouping uses a closed audio protocol; the Radio cannot be a member of a group.
#pragma once
#include <condition_variable>
#include <thread>

#include "net.h"

namespace lsdp {
struct Record { uint16_t cls = 0; std::map<std::string, std::string> txt; };
struct Announce { std::string id, ip; std::vector<Record> rec; };
struct Packet {
  std::vector<Announce> announce;
  std::vector<std::pair<std::string, std::vector<uint16_t>>> gone;  // node id, classes
  std::vector<uint16_t> query;
  bool query_unicast = false;
};
bool parse(const std::string& data, Packet& out);
std::string make_query(const std::vector<uint16_t>& cls, bool unicast = false);
std::string make_announce(const Announce& a);
std::string make_delete(const std::string& id, const std::vector<uint16_t>& cls);
}  // namespace lsdp

struct BluPlayer {
  std::string id, name, ip, model;
  int port = 11000;
  int64_t seen = 0;
};
struct BluStatus {
  bool ok = false;
  std::string etag, state, title1, title2, title3, image, service, format, prid;
  int volume = -1, secs = 0, total = 0;
  bool mute = false, can_skip = true;
  bool playing() const { return state == "play" || state == "stream" || state == "connecting"; }
  static BluStatus parse(const std::string& xml);
};
struct BluItem { std::string text, text2, image, browse, play, action, type; bool heading = false; };
struct BluPage { std::string title, error, next, search; std::vector<BluItem> items; static BluPage parse(const std::string& xml); };

class BluClient {
 public:
  BluClient(const std::string& ip, int port) : base_(strf("http://%s:%d", ip.c_str(), port)) {}
  bool get(const std::string& path, std::string* out = nullptr, const Cancel* c = nullptr, int timeout_ms = 8000);
  BluStatus status(const std::string& etag, int wait_s, const Cancel* c);  // waits for a change when etag is given
  BluPage presets();
  BluPage browse(const std::string& key, const std::string& q = "");
  std::string image_url(const std::string& ref) const { return ref.empty() ? "" : Url::resolve(base_ + "/", ref); }
 private:
  std::string base_;
};

// What the Radio reports about itself and accepts as commands.
struct BluSelf {
  std::string id, name, mac;
  std::function<BluStatus()> status;
  struct Preset { int id; std::string name, url, image; };
  std::function<std::vector<Preset>()> presets;
  std::function<void(const std::string& cmd, const std::string& arg)> command;  // play, pause, toggle, stop, skip, back, volume, mute, preset, url
};

class Bluos {
 public:
  ~Bluos();
  void start(const BluSelf& self, bool announce);
  std::vector<BluPlayer> players();
  void changed();  // wakes controllers waiting for news
  std::string handle(const std::string& method, const std::string& target);  // body of an answer, public for tests
  std::function<void()> on_players;

 private:
  void discover();
  void serve();
  void client(int fd);
  std::string status_xml(const BluStatus& s, const std::string& etag);
  std::string sync_xml(const BluStatus& s, const std::string& etag);
  void hold(const std::map<std::string, std::string>& q, const std::function<std::string()>& etag);
  BluSelf self_;
  bool announce_ = true;
  std::mutex m_;
  std::condition_variable cv_;
  uint32_t gen_ = 1;
  std::map<std::string, BluPlayer> players_;
  std::atomic<bool> stop_{false};
  std::atomic<int> clients_{0};
  std::thread disc_, srv_;
};
