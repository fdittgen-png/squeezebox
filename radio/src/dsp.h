// Fixed point signal processing. The Radio's ARM926 has no floating point unit, so everything per sample
// is integer: samples are 32 bit with full scale at 2^27 (24 dB of headroom), products are 64 bit.
#pragma once
#include <algorithm>
#include <cstdint>
#include <mutex>
#include <vector>

namespace dsp {
constexpr int kFsBits = 27;
constexpr int32_t kFs = 1 << kFsBits;

struct Coef { int32_t b0, b1, b2, a1, a2; };  // Q28, a1/a2 already negated
Coef highpass(double f, double q, double rate);
Coef lowpass(double f, double q, double rate);
Coef peak(double f, double q, double db, double rate);
Coef low_shelf(double f, double db, double rate);   // slope 1
Coef high_shelf(double f, double db, double rate);
Coef negate(Coef c);

// Direct form I with the rounding error fed back, which keeps low frequency sections silent.
struct Biquad {
  Coef c{1 << 28, 0, 0, 0, 0};
  int32_t x1 = 0, x2 = 0, y1 = 0, y2 = 0;
  int32_t err = 0;
  void reset() { x1 = x2 = y1 = y2 = err = 0; }
  void run(int32_t* x, int n);                      // in place
  void run(const int32_t* in, int32_t* out, int n);
};

// Look-ahead peak limiter: never lets a sample above the ceiling, never clips.
class Limiter {
 public:
  static constexpr int kBlock = 16, kAhead = 4;
  void init(double rate, int channels, double ceiling = 0.99);  // channels share one gain
  void reset();
  void run(int32_t* x, int frames);  // interleaved, frames must be a multiple of kBlock
  bool active() const { return rel_ < (1 << 30) - (1 << 24); }

 private:
  int ch_ = 1;
  int32_t ceil_ = 0, relk_ = 0;
  int32_t rel_ = 1 << 30, gain_ = 1 << 30;
  int32_t req_[kAhead + 2]{}, box_[kAhead]{};
  std::vector<int32_t> delay_;
  int pos_ = 0;
};

// The Radio has a woofer and a tweeter, each on its own codec channel and amplifier.
// This splits the mono sum and applies the loudspeaker's equalisation (see docs/audio.md).
class Speaker {
 public:
  void init(double rate);
  void reset();
  // in: stereo. out: left = tweeter, right = woofer. In place, frames a multiple of 16 and at most 512.
  void run(int32_t* lr, int frames);
  static constexpr int kEq = 5;

 private:
  Biquad eq_[kEq], lp_, hp_;
  Limiter lim_t_, lim_w_;
};

// Bass, middle and treble for the Radio. Interleaved stereo, in place. A change fades from the old filter to the new
// one over 512 frames, both fed the same input, so the level never jumps.
class Tone {
 public:
  static constexpr int kMax = 6;
  void init(double rate);
  void set(int bass, int mid, int treble);  // dB, clamped to -kMax..kMax; free when nothing changed
  void reset();                             // clears the filter state, keeps the levels
  void run(int32_t* lr, int frames);

 private:
  struct Band {
    Biquad cur[2], old[2];
    int db = 0, fade = 0;  // frames left in the fade
    void set(Coef c, int db_now);
    void run(int32_t* x, int n, int ch);
    void step(int n) { fade = std::max(0, fade - n); }
    bool on() const { return db || fade; }
  };
  Band band_[3];  // bass, mid, treble
  double rate_ = 44100;
};
// The gain of the three bands together at frequency f, in dB: the curve that Tone applies to a sine.
double tone_db(double f, int bass, int mid, int treble, double rate);

// Levels of the spectrum for the equaliser screen: 28 bands from 40 Hz to 16 kHz, 0 to 100 (100 is a full scale sine,
// 0 is -60 dB or less). Integer FFT of the newest 512 frames, as mono.
class Spectrum {
 public:
  static constexpr int kBars = 28;
  void feed(const int32_t* lr, int frames);  // sound thread: keeps only the newest 512 frames, never waits for the FFT
  void bars(uint8_t* out, double rate);      // screen: the levels of the last frames at this sample rate
 private:
  std::mutex m_;
  int32_t buf_[512] = {};
};

// Volume that moves smoothly to its target, so that the knob never clicks.
class Gain {
 public:
  void set(int32_t q28) { target_ = q28; }
  void jump(int32_t q28) { target_ = now_ = q28; }
  void run(int32_t* x, int frames, int channels);
  bool silent() const { return target_ == 0 && now_ == 0; }

 private:
  int32_t target_ = 0, now_ = 0;
};
int32_t db_to_q28(double db);

// Rational polyphase resampler (Kaiser windowed sinc, 100 dB stop band).
class Resampler {
 public:
  void init(int in_rate, int out_rate);
  bool bypass() const { return l_ == m_; }
  // Stereo in, stereo out appended to `out`.
  void run(const int32_t* in, int frames, std::vector<int32_t>& out);

 private:
  int l_ = 1, m_ = 1, taps_ = 0, phase_ = 0;
  std::vector<int32_t> h_;     // l_ banks of taps_ coefficients, Q30
  std::vector<int32_t> hist_;  // stereo input not consumed yet
};
int output_rate_for(int in_rate);  // 44100 or 48000: the only rates the Radio's codec driver accepts

inline int32_t mulq(int32_t a, int32_t b, int q) { return (int32_t)(((int64_t)a * b) >> q); }
void to_s24(const int32_t* in, int32_t* out, int n);
// 16 bit output with triangular dither
class To16 { public: void run(const int32_t* in, int16_t* out, int n); private: uint32_t r_ = 1; };
}  // namespace dsp
