// What can play: internet radio, the music server, AirPlay, line in, a BluOS player in another room and, on the Touch,
// music from cards and drives. Each is one class behind the same interface, and App only ever talks to the one that is
// chosen. A new source needs a class here, a value in Mode and a place in a menu.
//
// All calls come from the UI thread. None may wait for the network or a drive.
#pragma once
#include "airplay.h"
#include "bluos.h"
#include "directory.h"
#include "lang.h"
#include "slim.h"
#include "stream.h"
#include "track.h"
#if SB_TOUCH
#include "player.h"
#endif

class App;

enum class Mode { None, Radio, Server, AirPlay, LineIn, Blu, Local };
constexpr int kModes = 7;

struct NowPlaying {
  Mode mode = Mode::None;
  bool playing = false, waiting = false;
  std::string title, line2, line3, source, logo, quality, image, error;  // logo: address of the picture of the source
  int secs = 0, total = 0;
  bool can_skip = false, can_seek = false;
  bool has_order = false;                         // the music server, with more than one song in the queue
  int back = 0, forward = 0;                      // seconds the buttons jump within a podcast; 0: they change the song
  int jumped = 0;                                 // seconds, shown for a moment after a jump
  int shuffle = 0, repeat = 0;                    // as the server counts: shuffle 1 songs, 2 albums; repeat 1 this song, 2 all
};
struct Level { int volume = 0; bool mute = false; };

class Source {
 public:
  Source(App& a, Mode m) : mode(m), a_(a) {}
  virtual ~Source() {}
  virtual void now(NowPlaying& n) = 0;
  virtual void toggle() = 0;                      // Play or Pause
  virtual void stop();                            // for good
  virtual void leave() {}                         // another source takes over: be silent
  virtual void tick() {}                          // five times a second while chosen
  virtual void skip(bool next) = 0;
  virtual bool hold_skip(bool next) { (void)next; return false; }  // the same button held; false: nothing to do
  virtual void seek(int seconds) { (void)seconds; }
  virtual bool resumes() { return false; }        // plays right now, and can go on after switching off and on
  // Presets. What brings back that which is playing, empty when nothing can; its name; and back again.
  virtual std::string bookmark(std::string& name) { (void)name; return ""; }
  virtual void recall(const std::string& bookmark) { (void)bookmark; }
  // The volume, when it is not the one of this device
  virtual bool remote() const { return false; }
  virtual Level level() const { return Level(); }
  virtual void set_volume(int v) { (void)v; }     // for all others: tells it what the user has set
  virtual void set_mute(bool m) { (void)m; }
  const Mode mode;
 protected:
  App& a_;
};

class RadioSource : public Source {
 public:
  explicit RadioSource(App& a) : Source(a, Mode::Radio) {}
  void now(NowPlaying& n) override;
  void toggle() override;
  void leave() override { drop(); error_.clear(); waits_ = false; }
  void tick() override;
  void skip(bool next) override;
  bool resumes() override { return play_ || waits_; }
  std::string bookmark(std::string& name) override { name = station.name; return "radio|" + station.dump(); }
  void recall(const std::string& b) override;
  void tune(const Station& s);
  void network();                                 // it is back: go on where it was missing
  bool can_skip();                                // there is another favourite or preset
  Station station;                                // the last one, also while nothing plays
 private:
  struct Play {
    NetStream stream;
    std::unique_ptr<Track> track;
    explicit Play(const std::string& u) : stream(u) {}
    ~Play() { stream.cancel(); track.reset(); }
  };
  void drop();
  std::vector<Station> neighbours();
  std::shared_ptr<Play> play_;
  std::string error_, title_;
  int seen_ = -1;
  bool waits_ = false;                            // for the network
};

// The device as a player of Lyrion Music Server or a compatible one, and the server's state
class ServerSource : public Source {
 public:
  explicit ServerSource(App& a) : Source(a, Mode::Server) {}
  void now(NowPlaying& n) override;
  void toggle() override;
  void stop() override { cmd({"stop"}); }
  void leave() override;
  void skip(bool next) override;
  bool hold_skip(bool next) override;             // another episode, where a press only jumps
  void seek(int s) override;
  std::string bookmark(std::string& name) override;
  void recall(const std::string& b) override;
  void set_volume(int v) override { cmd({"mixer", "volume", std::to_string(v)}); }
  void set_mute(bool m) override { cmd({"mixer", "muting", m ? "1" : "0"}); }

  void start();                                   // shows up as a player
  void end() { slim_.reset(); }
  void look();                                    // every few seconds, while there is a network
  void look_now() { find_at_ = 0; }
  void background();                              // five times a second, also while something else plays
  void connect(const std::string& ip, int port, const std::string& name);
  void forget();
  void rename(const std::string& n) { if (slim_) slim_->set_name(n); }
  void cmd(std::vector<std::string> c);           // nothing happens without a server
  void favourite();                               // keeps what is playing
  void set_order(int shuffle, int repeat);
  void take();                                    // the user chose something there
  bool known() const { return !ip.empty(); }
  std::string label() const { return name.empty() ? tr("Music server") : name; }
  std::string ip, name, url;                      // url: of what is playing
  int port = 9000;
  int index = 0;                                  // place of what is playing in the queue
 private:
  void poll();
  bool lost() const;
  std::unique_ptr<SlimPlayer> slim_;
  NowPlaying state_;
  int64_t at_ = 0, find_at_ = 0;                  // at: of the last question, 0 to ask again soon
  int64_t since_ = 0;                             // when state_.secs was right
  int64_t jump_until_ = 0;                        // until then our place counts, not the server's: it jumps a little later
  int jumped_ = 0;
  int missed_ = 0;                                // answers in a row that did not come
  bool busy_ = false, finding_ = false;
  std::atomic<int64_t> block_{0};
};

class AirPlaySource : public Source {
 public:
  explicit AirPlaySource(App& a) : Source(a, Mode::AirPlay) {}
  void now(NowPlaying& n) override;
  void toggle() override { remote_key("playpause"); }
  void leave() override { air_->kick(); }
  void skip(bool next) override { remote_key(next ? "nextitem" : "previtem"); }

  void start();
  void end() { if (air_) air_->stop(); }
  void enable(bool on);
  bool available() const { return air_ && air_->available(); }
  std::string picture() { return air_ ? air_->info().art : ""; }
 private:
  void remote_key(const std::string& k);
  std::unique_ptr<AirPlay> air_;
};

class LineInSource : public Source {
 public:
  explicit LineInSource(App& a) : Source(a, Mode::LineIn) {}
  void now(NowPlaying& n) override;
  void toggle() override { stop(); }
  void leave() override;
  void skip(bool) override {}
  void start();
 private:
  struct Run { std::atomic<bool> stop{false}; std::thread th; ~Run() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Run> run_;
  std::string error_;
};

// Remote control for a player in another room. The sound never passes through here.
class BluSource : public Source {
 public:
  explicit BluSource(App& a) : Source(a, Mode::Blu) {}
  void now(NowPlaying& n) override;
  void toggle() override { cmd(st_.playing() ? "/Pause" : "/Play"); }
  void stop() override { cmd("/Stop"); }
  void leave() override;
  void skip(bool next) override { cmd(next ? "/Skip" : "/Back"); }
  void seek(int s) override;
  std::string bookmark(std::string& name) override;
  void recall(const std::string& b) override;
  bool remote() const override { return true; }
  Level level() const override { return {st_.volume, st_.mute}; }  // volume -1: fixed
  void set_volume(int v) override;
  void set_mute(bool m) override;
  void tick() override;

  void control(const BluPlayer& p);               // shows it and follows what it plays
  void order(const BluPlayer& p, const std::string& path, const std::string& title);  // starts something there
  BluPlayer player;
 private:
  void cmd(const std::string& path);
  struct Follow { std::atomic<bool> stop{false}; std::thread th; ~Follow() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Follow> follow_;
  BluStatus st_;
  int64_t at_ = 0, turned_ = 0, sent_ = 0;
  bool tell_ = false;
  std::string order_, order_name_, order_ip_;     // the last thing started from here
};

#if SB_TOUCH
class LocalSource : public Source {
 public:
  explicit LocalSource(App& a);
  void now(NowPlaying& n) override;
  void toggle() override;
  void leave() override { save(); player.stop(); }
  void skip(bool next) override;
  void seek(int s) override;
  bool resumes() override { return player.playing(); }
  std::string bookmark(std::string& name) override;
  void recall(const std::string& b) override;

  void background();
  void play(std::vector<Song> v, int at);         // at -1: anywhere
  void play_all(std::vector<Song> v) { play(std::move(v), player.shuffle() ? -1 : 0); }
  void add(std::vector<Song> v, bool next);
  void jump(int i);
  void remove(int i);
  void cycle(bool shuffle);                       // off and on, or the next kind of repeating
  void library_changed(const std::vector<Drive>& gone);
  void save();                                    // the queue is still there after switching off
  LocalPlayer player;
 private:
  bool loaded_ = false;
};
#endif
