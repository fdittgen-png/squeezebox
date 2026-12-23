// The part of ALSA this software needs, straight on the kernel interface. The binary is static and must not
// depend on the C library of the original firmware (glibc 2.11) or its plugins.
#pragma once
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

enum class SampleFormat { S16, S24, S24_3, S32 };  // S24 is 24 bit in a 32 bit word, S24_3 in three bytes
inline int sample_bytes(SampleFormat f) { return f == SampleFormat::S16 ? 2 : f == SampleFormat::S24_3 ? 3 : 4; }

class Pcm {
 public:
  Pcm() {}
  Pcm(const Pcm&) = delete;
  ~Pcm() { close(); }
  // What a playback device can do. False when it is not there or busy.
  struct Caps { std::vector<int> rates; std::vector<SampleFormat> formats; };
  static bool probe(const char* dev, Caps& out);
  // bits is 24 (in 32 bit words) or 16
  bool open(const char* dev, bool capture, int rate, int bits, int period, int buffer) {
    return open(dev, capture, rate, bits == 24 ? SampleFormat::S24 : SampleFormat::S16, period, buffer);
  }
  bool open(const char* dev, bool capture, int rate, SampleFormat f, int period, int buffer);
  // Starts, stops and recovers together with another device, to the sample when both have the same clock.
  // From then on this one waits for the other to start.
  bool link(Pcm& leader);
  void close();
  bool is_open() const { return fd_ >= 0; }
  int write(const void* data, int frames);  // blocks; frames written or -1 when the device is gone
  int read(void* data, int frames);
  int delay();  // frames between now and the converter
  void drop();
  int xruns = 0;

 private:
  bool software(bool wait);
  int fd_ = -1, frame_ = 0, period_ = 0, buffer_ = 0;
  bool cap_ = false;
};

class Mixer {
 public:
  ~Mixer();
  bool open(const char* dev = "/dev/snd/controlC0");
  bool set(const char* name, long value);           // same value on all channels
  long get(const char* name, long def = 0);
  bool set_enum(const char* name, const char* item);
  int event_fd();                                    // becomes readable when a control changes
  std::string next_event();                          // name of the control, empty when there is none
 private:
  int fd_ = -1, efd_ = -1;
  std::string dev_;
};
