// The last part of the audio path: volume, protection and the converters. Each device has its own.
// All calls except the setters come from the audio thread.
#pragma once
#include <atomic>
#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "dsp.h"
#include "util.h"

struct AudioConfig {
  std::string pcm = "/dev/snd/pcmC0D0p", capture = "/dev/snd/pcmC0D0c", ctl = "/dev/snd/controlC0";
  std::string snd = "/dev/snd", proc = "/proc/asound";  // Touch: cards are found by name
  std::string wav;  // tests: write the converter's input to this file instead of a device
  int bits = 24;
};

class Sink {
 public:
  static constexpr int kPeriod = 512, kBuffer = 4096;  // 93 ms at 44.1 kHz
  static std::unique_ptr<Sink> make(const AudioConfig& c);
  static void restore(const AudioConfig& c);  // the mixer as the original software expects it
  virtual ~Sink() {}
  virtual void start() {}                      // brings the outputs into a silent state
  virtual bool open(int rate) = 0;
  virtual void close() = 0;
  virtual bool play(int32_t* lr, int frames) = 0;  // blocks; changes the samples; false when the device is gone
  virtual void drop() = 0;                     // forget what has not been heard yet
  virtual int delay() = 0;                     // frames between now and the converter
  virtual int rate_for(int in_rate) = 0;       // the best rate for this material; any thread
  virtual bool stale() { return false; }       // another output was chosen or plugged in: open again
  virtual void watch(std::atomic<bool>& stop) = 0;  // runs in its own thread, calls on_change

  std::atomic<int> volume{30}, track_db{0};    // track_db in 1/100 dB
  std::atomic<int> bass{0}, mid{0}, treble{0}; // dB, Radio only
  std::atomic<bool> watch_spectrum{false};     // the equaliser is shown: the Radio feeds the spectrum
  dsp::Spectrum spectrum;
  std::atomic<bool> mute{false}, headphones{false}, line_in{false};
  std::atomic<int> level{0}, xruns{0}, bits{24};
  std::function<void()> on_change;             // a plug went in or out

 protected:
  void measure(const int32_t* lr, int frames);
};

double volume_db(int volume);        // 1..100, 100 is 0 dB
int volume_from_db(double db);

// Tests: writes at the speed of a real converter.
class WavOut {
 public:
  ~WavOut() { close(); }
  bool open(const std::string& path, int rate);
  void close();
  void write(const void* data, int bytes, int frames);
  explicit operator bool() const { return f_; }
 private:
  FILE* f_ = nullptr;
  int rate_ = 0;
  double due_ = 0;
};
