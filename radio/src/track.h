// Plays one compressed source: decode, resample, hand to the audio engine.
#pragma once
#include "audio.h"
#include "decode.h"

struct TrackInfo { std::string codec, title; int rate = 0, bitrate = 0; };

class Track {
 public:
  struct Opts {
    bool gapless = false;       // continue behind what is already queued
    int prebuffer_ms = 1500;
    int skip_ms = 0;
    std::function<void()> on_dry;  // called on the decoder's thread after the sound ran dry
  };
  using Factory = std::function<std::unique_ptr<Decoder>()>;
  Track(Audio& a, Factory f, const Opts& o);
  ~Track();  // the source must be cancelled first, so that the decoder is not left waiting
  void stop();
  TrackInfo info();
  int64_t played_ms();
  bool sounding() { return played_ms() > 0; }
  bool decoded() const { return decoded_; }    // everything is in the queue
  bool finished() const { return finished_; }  // everything has been heard, or it failed
  bool failed() const { return failed_; }

 private:
  void run();
  Audio& a_;
  Factory f_;
  Opts o_;
  std::atomic<bool> stop_{false}, decoded_{false}, finished_{false}, failed_{false};
  std::atomic<uint32_t> owner_{0};
  std::atomic<int64_t> base_ms_{0};
  std::mutex m_;
  TrackInfo info_;
  std::thread th_;
};
