// Network streams: plain HTTP, Shoutcast/Icecast with titles, playlists and HLS. One thread reads ahead
// into a buffer and reconnects on its own; the decoder reads from the other end.
#pragma once
#include <condition_variable>
#include <deque>
#include <thread>

#include "decode.h"
#include "net.h"

class NetStream : public ByteSource {
 public:
  enum State { Connecting, Streaming, Reconnecting, Ended, Failed };
  explicit NetStream(const std::string& url, size_t buffer = 768 * 1024);
  ~NetStream() override;
  int read(uint8_t* b, int n) override;
  std::string hint();     // waits until the server has answered
  void cancel();
  State state() const { return st_; }
  std::string error();
  std::string title();    // of the audio the decoder is at
  std::string station();  // name sent by the server
  size_t buffered();
  bool full();
  bool live() const { return live_; }

 private:
  struct Titled { uint64_t at; std::string text; };
  void run();
  bool put(const uint8_t* b, size_t n);
  void put_title(const std::string& t);
  void fail(const std::string& e);
  void ready(const std::string& hint);
  bool pause_ms(int ms);
  // Each returns false when the stream should be given up, true when it may be tried again.
  bool http(const std::string& url, int depth);
  bool copy(Http& h, const std::string& first);
  bool hls(const std::string& url, const std::string& body);
  std::string url_;
  Cancel cancel_{false};
  std::atomic<State> st_{Connecting};
  std::atomic<bool> live_{true};
  std::mutex m_;
  std::condition_variable cv_;
  std::vector<uint8_t> ring_;
  size_t head_ = 0, fill_ = 0;
  uint64_t in_ = 0, out_ = 0;
  bool ready_ = false, done_ = false;
  std::string hint_, error_, title_, station_, last_title_;
  std::deque<Titled> titles_;
  int64_t got_ = 0;  // bytes of a finite file, for resuming
  std::thread th_;
};

// Pieces that are tested on their own.
struct HlsSegment { std::string url, key_url, iv, title; int64_t seq = 0; double dur = 0; bool map = false; int64_t from = -1, len = 0; };
struct HlsPlaylist {
  std::vector<HlsSegment> seg;
  std::string map_url;
  int64_t map_from = -1, map_len = 0;
  double target = 6;
  bool ended = false;
  std::string variant;  // set when this is a master playlist
};
HlsPlaylist parse_hls(const std::string& url, const std::string& body);
std::vector<std::string> parse_playlist(const std::string& base, const std::string& body);
std::string icy_title(const std::string& meta);

// MPEG transport stream to elementary audio stream.
class TsDemux {
 public:
  void feed(const uint8_t* p, size_t n, std::string& out);
  void reset() { rest_.clear(); }
  std::string kind;  // "aac", "mp3", "latm"
 private:
  void packet(const uint8_t* p, std::string& out);
  std::string rest_;
  int pmt_ = -1, audio_ = -1;
  size_t skip_ = 0;
};
// What went wrong, in words for the person who chose the station.
std::string stream_error(const std::string& e);
