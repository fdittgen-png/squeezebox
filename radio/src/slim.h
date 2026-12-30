// Client for Lyrion Music Server (Logitech Media Server) and compatible servers such as Music Assistant:
// the Slimproto player protocol, server discovery and the JSON interface with its menus.
#pragma once
#include "audio.h"
#include "net.h"
#include "track.h"

struct SlimServer {
  std::string name, ip, version, uuid;
  int port = 9000;
  bool operator==(const SlimServer& o) const { return ip == o.ip && port == o.port; }
};
std::vector<SlimServer> slim_discover(int wait_ms = 1500);
SlimServer slim_parse_reply(const std::string& packet, const std::string& ip);

class SlimPlayer {
 public:
  struct Hooks {
    std::function<bool()> may_play;         // the server wants to start: take the output from others
    std::function<void(double)> volume_db;  // the server changes the volume
    std::function<void()> changed;          // playing, paused or connected changed
    std::function<void(int)> brightness;
    std::function<int()> signal;
  };
  SlimPlayer(Audio& a, const std::string& mac, const std::string& uuid, Hooks h);
  ~SlimPlayer();
  void connect(const std::string& ip);  // empty: disconnect
  bool connected() const { return connected_; }
  std::string server() const;
  void set_name(const std::string& n);
  void stop_local();  // another source took over: silence this one and tell the server
  bool active();      // has a stream
  TrackInfo info();
  std::string last_name() const { return name_; }

 private:
  class Source;
  struct Play {
    std::unique_ptr<Source> src;
    std::unique_ptr<Track> track;
    char format = 0;
    int threshold = 0;
    bool full = false, started = false, decoded = false, resumed = false, under = false, dry = false;
    int dry_mark = 0;
    char autostart = '0';
  };
  void run();
  void session(Conn& c);
  void packet(Conn& c, const std::string& op, const std::string& d);
  void strm(Conn& c, const std::string& d);
  void timer(Conn& c);
  void send(Conn& c, const std::string& op, const std::string& body);
  void stat(Conn& c, const char* ev, uint32_t ts = 0);
  void quit();
  Audio& a_;
  std::string mac_, uuid_, name_;
  Hooks h_;
  mutable std::mutex m_;
  std::string ip_, next_ip_;
  std::atomic<bool> connected_{false}, change_{false};
  Cancel cancel_{false}, stop_{false};
  std::unique_ptr<Play> cur_, old_;
  uint64_t bytes_ = 0;
  int64_t last_stat_ = 0;
  bool dirty_name_ = false;
  std::string outbox_;  // packets from other threads
  std::thread th_;
};

// One line of a server menu.
struct SlimItem {
  std::string text, sub, icon;
  Json raw;
  bool playable = false, opens = false, input = false, passive = false;
  int check = -1;  // -1 none, otherwise off/on
  std::string order;  // play, add or insert: the line is a button for this, not something to open
};
struct SlimPage {
  std::string title, error;
  std::vector<SlimItem> items;
  Json base;
  int total = 0, start = 0;
  std::vector<std::string> cmd;  // to load more
};
class Lms {
 public:
  Lms(const std::string& ip, int port, const std::string& player) : ip_(ip), port_(port), id_(player) {}
  Json request(const std::vector<std::string>& cmd, std::string* err = nullptr);
  SlimPage home(const std::string& folder = "home");   // the top menu, or a folder of it
  static SlimPage arrange(const SlimPage& all, const std::string& folder);  // the server sends all folders in one list
  SlimPage page(const std::vector<std::string>& cmd, int start = 0);
  // What `verb` (go, play, add) on an item means as a command; empty when it has no such action.
  static std::vector<std::string> action(const SlimPage& p, const SlimItem& it, const std::string& verb, const std::string& typed = "");
  std::string art_url(const std::string& ref, int size) const;
  static SlimPage parse(const Json& result);
 private:
  std::string ip_;
  int port_;
  std::string id_;
};
