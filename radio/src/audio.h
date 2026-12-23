// The audio engine: one real-time thread that takes stereo samples from a queue, applies volume, limiter
// and loudspeaker processing, and feeds the codec. It also owns the headphone/speaker switch, because the
// order of that switch protects the tweeter.
#pragma once
#include <condition_variable>
#include <deque>
#include <mutex>
#include <thread>

#include "alsa.h"
#include "dsp.h"
#include "util.h"

struct AudioConfig {
  std::string pcm = "/dev/snd/pcmC0D0p", capture = "/dev/snd/pcmC0D0c", ctl = "/dev/snd/controlC0";
  std::string wav;  // tests: write the converter's input to this file instead of a device
  int bits = 24;
};

double volume_db(int volume);        // 1..100, 100 is 0 dB
int volume_from_db(double db);

class Audio {
 public:
  explicit Audio(const AudioConfig& c) : cfg_(c) {}
  ~Audio() { stop(); }
  void start();
  void stop();
  static void restore(const AudioConfig& c);  // the mixer as the original software expects it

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

  void set_volume(int v) { volume_ = v; }
  void set_mute(bool m) { mute_ = m; }
  void set_track_gain_db(double db) { track_db_ = (int)(db * 100); }
  bool headphones() const { return hp_; }
  bool line_in() const { return linein_; }
  int underruns() const { return dry_; }  // times the queue ran empty in the middle of a stream
  bool waiting() const { return hold_; }
  int xruns() const { return xruns_; }
  int bits() const { return cfg_.bits; }
  // Peak of the last block, 0..32767: lets the alarm notice that it is not being heard.
  int level() const { return level_; }
  const AudioConfig& config() const { return cfg_; }
  std::function<void()> on_jack;

 private:
  void run();
  void watch_jacks();
  bool open_out(int rate);
  void close_out();
  void apply_volume(bool force);
  void emit(int32_t* lr, int frames);

  AudioConfig cfg_;
  Mixer mix_;
  Pcm out_;
  FILE* wav_ = nullptr;
  std::thread th_, jacks_;
  std::atomic<bool> stop_{false}, mute_{false}, hp_{false}, linein_{false}, paused_{false};
  std::atomic<int> volume_{30}, track_db_{0}, xruns_{0}, level_{0};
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

  // audio thread only
  int out_rate_ = 0;
  bool out_hp_ = false;
  int ana_ = -1;
  dsp::Gain gain_;
  dsp::Limiter hp_lim_;
  dsp::Speaker spk_;
  dsp::To16 to16_;
  std::vector<int32_t> tmp_;
  std::atomic<int> delay_{0};
};
