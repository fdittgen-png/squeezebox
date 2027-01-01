// The audio engine: a queue of stereo samples and one real-time thread that carries them to the device's
// output (sink.h), which applies the volume and feeds the converters.
#pragma once
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>

#include "dsp.h"
#include "sink.h"
#include "util.h"

class Audio {
 public:
  explicit Audio(const AudioConfig& c) : cfg_(c), sink_(Sink::make(c)) {}
  ~Audio() { stop(); }
  void start();
  void stop();

  // Producer side. A new begin() takes the output over: everything queued by the previous owner is thrown
  // away unless `gapless`, and further write() calls of the previous owner return false.
  // Sound starts, and restarts after running dry, once `prebuffer_ms` is queued.
  uint32_t begin(int rate, bool gapless = false, int prebuffer_ms = 1500);
  bool write(uint32_t owner, const int32_t* lr, int frames);  // blocks while the queue is full
  void finish(uint32_t owner);                                // no more data: play what is there
  bool drain(uint32_t owner);                                 // until everything has been heard
  void end(uint32_t owner);                                   // drop the queue and release the output
  void pause(bool on);
  void resume_at(int64_t mono_ms);     // sample accurate start, for playing together with other players
  void shift_ms(int ms);               // > 0 inserts silence, < 0 skips: small corrections while in sync
  int64_t played_ms(uint32_t owner);   // audio of this owner that has left the loudspeaker
  int queued_ms();
  bool owns(uint32_t owner) const { return owner_ == owner; }

  void set_volume(int v) { sink_->volume = v; }
  void set_mute(bool m) { sink_->mute = m; }
  void set_track_gain_db(double db) { sink_->track_db = (int)(db * 100); }
  bool headphones() const { return sink_->headphones; }
  bool line_in() const { return sink_->line_in; }
  int rate_for(int in_rate) const { return sink_->rate_for(in_rate); }
  Sink& sink() { return *sink_; }
  int out_rate() const { return out_rate_; }  // of the output, 0 when it is closed
  int underruns() const { return dry_; }  // times the queue ran empty in the middle of a stream
  bool waiting() const { return hold_; }
  int xruns() const { return sink_->xruns; }
  int bits() const { return sink_->bits; }
  // Peak of the last block, 0..32767, whatever the volume is: lets the alarm notice that it is not being heard.
  int level() const { return sink_->level; }
  const AudioConfig& config() const { return cfg_; }
  std::function<void()> on_jack;

 private:
  void run();
  bool open_out(int rate);
  void close_out();
  void emit(int32_t* lr, int frames);

  AudioConfig cfg_;
  std::unique_ptr<Sink> sink_;
  std::thread th_, jacks_;
  std::atomic<bool> stop_{false}, paused_{false};
  std::atomic<uint32_t> owner_{0};

  std::mutex m_;
  std::condition_variable more_, room_;
  std::vector<int32_t> ring_;
  size_t head_ = 0, fill_ = 0;  // in samples
  int rate_ = 44100;            // of the queue
  uint32_t next_owner_ = 0;
  int64_t taken_ = 0;           // frames of the current owner handed to the codec
  bool flush_ = false, eof_ = false;
  std::atomic<bool> hold_{false};
  std::atomic<int> dry_{0};
  size_t pre_ = 0;
  int64_t start_at_ = 0;
  int shift_ = 0;               // frames

  // audio thread only, except out_rate_, which the screens read
  std::atomic<int> out_rate_{0};
  std::vector<int32_t> tmp_;
  std::atomic<int> delay_{0};
};
