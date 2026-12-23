// AirPlay receiver. The protocol is handled by shairport-sync in its own process; this feeds its sound into
// the audio engine, follows its information about the song, and sends play, pause and skip back.
#pragma once
#include "audio.h"
#include "net.h"
#include "process.h"

struct AirInfo { bool active = false, playing = false; std::string title, artist, album, client, art; int64_t start_ms = 0; };  // art: picture data

// Splits shairport-sync's metadata stream into items.
class AirMeta {
 public:
  struct Item { std::string type, code, data; };
  std::vector<Item> feed(const char* p, size_t n);
 private:
  std::string b_;
};

class AirPlay {
 public:
  struct Hooks {
    std::function<bool()> may_play;
    std::function<void(int)> volume;  // 0..100, -1 mute
    std::function<void()> changed;
  };
  AirPlay(Audio& a, const std::string& program, const std::string& tmp_dir, Hooks h) : a_(a), prog_(program), dir_(tmp_dir), h_(std::move(h)) {}
  ~AirPlay() { stop(); }
  bool available() const;
  void start(const std::string& name);
  void stop();
  void kick() { kick_ = true; }  // end the current session: another source was chosen
  AirInfo info();
  void remote(const std::string& cmd);  // playpause, play, pause, nextitem, previtem
 private:
  void sound();
  void meta();
  int find_dacp_port();
  Audio& a_;
  std::string prog_, dir_, name_;
  Hooks h_;
  Child child_;
  std::atomic<bool> stop_{true}, kick_{false}, sounding_{false};
  std::mutex m_;
  AirInfo i_;
  std::string dacp_id_, token_, client_ip_;
  std::thread snd_, met_;
};
// mDNS: the port of service `instance` (full name), 0 when there is no answer.
int mdns_srv_port(const std::string& instance, int timeout_ms);
std::string mdns_query(const std::string& name);
int mdns_parse_srv(const std::string& packet, const std::string& name);
