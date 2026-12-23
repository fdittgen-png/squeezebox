// The part of ALSA the Radio needs, straight on the kernel interface. The binary is static and must not
// depend on the C library of the original firmware (glibc 2.11) or its plugins.
#pragma once
#include <cstdint>
#include <functional>
#include <string>

class Pcm {
 public:
  ~Pcm() { close(); }
  // bits is 24 (in 32 bit words) or 16
  bool open(const char* dev, bool capture, int rate, int bits, int period, int buffer);
  void close();
  bool is_open() const { return fd_ >= 0; }
  int write(const void* data, int frames);  // blocks; frames written or -1 when the device is gone
  int read(void* data, int frames);
  int delay();  // frames between now and the converter
  void drop();
  int xruns = 0;

 private:
  int fd_ = -1, frame_ = 0;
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
