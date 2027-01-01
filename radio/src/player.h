// Plays a list of files from memory cards and USB drives, one behind the other without a gap.
#pragma once
#include "library.h"
#include "track.h"

class LocalPlayer {
 public:
  enum Repeat { Off, All, One };
  explicit LocalPlayer(Audio& a) : a_(a) {}
  ~LocalPlayer() { stop(); }
  // All calls come from one thread. None of them waits for the drive.
  void play(std::vector<Song> songs, int start);    // replaces the queue
  void add(std::vector<Song> songs, bool next);      // at the end, or behind the current song
  void remove(int i);
  void jump(int i);
  void step(int d);                                  // +1, -1; back in the middle of a song starts it again
  void toggle();
  void pause(bool on);
  void seek(int seconds);
  void stop();                                       // keeps the queue
  bool tick();                                       // about five times a second; true when something has changed
  void set_shuffle(bool on);
  void set_repeat(Repeat r) { repeat_ = r; }
  void set_gain(MediaFile::Gain g) { gain_ = g; }
  bool shuffle() const { return shuffle_; }
  Repeat repeat() const { return repeat_; }
  bool active() const { return now_ != nullptr; }
  bool playing() const { return now_ && !paused_; }
  bool sounding() const { return now_ && now_->t->sounding(); }
  const std::vector<Song>& queue() const { return q_; }
  int index() const { return at_; }
  const Song* song() const { return at_ >= 0 && at_ < (int)q_.size() ? &q_[at_] : nullptr; }
  int seconds();
  int total();
  TrackInfo info() { return now_ ? now_->t->info() : TrackInfo(); }
  std::string error() const { return error_; }
  // The queue as it is stored, with the place in it
  std::string dump();
  void restore(const std::string& s, const Catalog& c);
  void use_drive_gone(const std::string& mount);     // stops when the song came from there
  std::function<void(std::shared_ptr<void>)> trash;  // destroys something slow to stop on another thread

 private:
  struct Run {                                       // one file being played
    int index = 0, from = 0;                         // seconds
    std::shared_ptr<std::atomic<int>> dur = std::make_shared<std::atomic<int>>(0);
    std::shared_ptr<std::string> err = std::make_shared<std::string>();
    std::unique_ptr<Track> t;
  };
  std::shared_ptr<Run> make(int i, int from, bool gapless);
  int following(int i, bool by_hand);                // -1 at the end
  void start(int i, int from = 0);
  void drop(std::shared_ptr<Run>& r);
  void reorder();
  Audio& a_;
  std::vector<Song> q_;
  std::vector<int> order_;                           // the order while shuffled
  int at_ = -1, resume_ = 0, failed_ = 0;
  bool shuffle_ = false, paused_ = false;
  Repeat repeat_ = Off;
  MediaFile::Gain gain_ = MediaFile::Off;
  std::shared_ptr<Run> now_, next_;
  std::string error_;
  int64_t heard_ms_ = 0, heard_at_ = 0;              // the last place known, for the seconds while a new file takes over
};
