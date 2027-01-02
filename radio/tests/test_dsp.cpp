#include <algorithm>
#include <array>
#include <cmath>
#include <complex>
#include <cstdlib>
#include <utility>

#include "../src/dsp.h"
#include "test.h"
using namespace dsp;

// Level in dB of the output of f() for a sine of frequency hz, measured by correlation.
static std::pair<double, double> speaker_db(double rate, double hz, double level = 0.05) {
  Speaker s;
  s.init(rate);
  int n = (int)rate / 512 * 512;
  double cr[2] = {}, ci[2] = {};
  int cnt = 0;
  for (int o = 0; o < n; o += 512) {
    int32_t b[1024];
    for (int i = 0; i < 512; i++) { b[2 * i] = (int32_t)(level * kFs * sin(2 * M_PI * hz * (o + i) / rate)); b[2 * i + 1] = 0; }
    s.run(b, 512);
    if (o < n / 2) continue;
    for (int i = 0; i < 512; i++, cnt++)
      for (int c = 0; c < 2; c++) {
        cr[c] += b[2 * i + c] * cos(2 * M_PI * hz * (o + i) / rate);
        ci[c] += b[2 * i + c] * sin(2 * M_PI * hz * (o + i) / rate);
      }
  }
  auto db = [&](int c) { return 20 * log10(2 * hypot(cr[c], ci[c]) / cnt / (level * kFs) + 1e-12); };
  return {db(0), db(1)};
}

// Gain in dB of a coefficient set at frequency hz.
static double coef_db(Coef c, double hz, double rate) {
  std::complex<double> z = std::polar(1.0, -2 * M_PI * hz / rate), z2 = z * z;
  double k = 1.0 / (1 << 28);
  return 20 * log10(std::abs((c.b0 * k + c.b1 * k * z + c.b2 * k * z2) / (1.0 - c.a1 * k * z - c.a2 * k * z2)));
}

// Gain in dB of Tone for a sine of frequency hz, measured on the second half of one second.
static double heard_db(double rate, double hz, int bass, int mid, int treble, double level = 0.05) {
  Tone t;
  t.init(rate);
  t.set(bass, mid, treble);
  int n = (int)rate / 512 * 512;
  double c = 0, s = 0;
  int cnt = 0;
  for (int o = 0; o < n; o += 512) {
    int32_t b[1024];
    for (int i = 0; i < 512; i++) b[2 * i] = b[2 * i + 1] = (int32_t)(level * kFs * sin(2 * M_PI * hz * (o + i) / rate));
    t.run(b, 512);
    if (o < n / 2) continue;
    for (int i = 0; i < 512; i++, cnt++) {
      double p = 2 * M_PI * hz * (o + i) / rate;
      c += b[2 * i] * cos(p);
      s += b[2 * i] * sin(p);
    }
  }
  return 20 * log10(2 * hypot(c, s) / cnt / (level * kFs));
}

// Spectrum of a sine of amplitude amp (1 is full scale) over one block of 512 frames.
static std::vector<uint8_t> spectrum_of(double hz, double rate, double amp = 1, int frames = 512) {
  Spectrum sp;
  std::vector<int32_t> lr(2 * frames);
  for (int i = 0; i < frames; i++) lr[2 * i] = lr[2 * i + 1] = (int32_t)(amp * kFs * sin(2 * M_PI * hz * i / rate));
  sp.feed(lr.data(), frames);
  std::vector<uint8_t> out(Spectrum::kBars);
  sp.bars(out.data(), rate);
  return out;
}

// Largest jump between neighbouring samples of a sine while one band moves from one level to another.
// A click is a jump much larger than the sine's own steps, so the result is compared with a run that never moves.
static double max_jump(double hz, int band, int from, int to, bool moves) {
  Tone t;
  t.init(44100);
  int v[3] = {0, 0, 0};
  v[band] = from;
  t.set(v[0], v[1], v[2]);
  int32_t b[1024], prev = 0;
  double mx = 0;
  int blk = 0;
  auto feed = [&](int blocks) {
    for (int k = 0; k < blocks; k++, blk++) {
      for (int i = 0; i < 512; i++) b[2 * i] = b[2 * i + 1] = (int32_t)(0.3 * kFs * sin(2 * M_PI * hz * (blk * 512 + i) / 44100));
      t.run(b, 512);
      for (int i = 0; i < 1024; i += 2) {
        if (blk || i) mx = std::max(mx, (double)std::abs(b[i] - prev));
        prev = b[i];
      }
    }
  };
  feed(20);
  if (moves) { v[band] = to; t.set(v[0], v[1], v[2]); }
  feed(20);
  return mx;
}

void test_dsp() {
  // Measured response of the original software, per driver, for one input channel at 44.1 kHz.
  struct { double hz, t, w; } ref[] = {{40, -99, -4.39}, {60, -99, 0.13}, {80, -99, 1.22}, {130, -99, -1.18}, {300, -99, -0.96},
                                       {1000, -14.15, -2.04}, {2000, -6.26, -6.25}, {3000, -3.97, -11.17}, {5000, -4.44, -21.0},
                                       {7000, -0.30, -23.5}, {10000, 3.23, -28}, {15000, 0.19, -44}};
  for (auto& r : ref) {
    auto a = speaker_db(44100, r.hz);
    CHECK(fabs(a.second - r.w) < (r.w < -20 ? 0.6 : 0.15));
    if (r.t > -90) CHECK(fabs(a.first - r.t) < 0.15);
    else CHECK(a.first < -25);
    if (r.hz < 12000) {  // the voicing must not depend on the sample rate
      auto b = speaker_db(48000, r.hz);
      if (r.w > -20) CHECK(fabs(b.second - r.w) < 0.5);
    }
  }
  // Loud material stays under full scale and is not clipped.
  {
    Speaker s;
    s.init(44100);
    int32_t mx = 0, b[1024];
    unsigned seed = 1;
    for (int o = 0; o < 200; o++) {
      for (int i = 0; i < 1024; i++) b[i] = (o / 20 % 2) ? ((int)(rand_r(&seed) % 2000) - 1000) * (kFs / 1000) : 0;
      s.run(b, 512);
      for (int v : b) mx = std::max(mx, std::abs(v));
    }
    CHECK(mx <= kFs);
    CHECK(mx > kFs * 0.9);
  }
  // Below the ceiling the limiter only delays.
  {
    Limiter l;
    l.init(44100, 2);
    int32_t b[1024], in[1024];
    for (int i = 0; i < 1024; i++) in[i] = b[i] = i * 1000;
    l.run(b, 512);
    bool same = true;
    for (int i = 128; i < 1024; i++) same &= b[i] == in[i - 128];
    CHECK(same);
  }
  // Resampling: tone level, image rejection and frame count.
  struct { int in, out; double hz; } rs[] = {{22050, 44100, 5000}, {32000, 48000, 9000}, {24000, 48000, 10000}, {96000, 48000, 15000}, {8000, 48000, 1000}, {37800, 48000, 3000}};
  for (auto& r : rs) {
    Resampler q;
    q.init(r.in, r.out);
    std::vector<int32_t> out, in(r.in * 2);
    for (int i = 0; i < r.in; i++) in[2 * i] = in[2 * i + 1] = (int32_t)(0.5 * kFs * sin(2 * M_PI * r.hz * i / r.in));
    for (int i = 0; i < r.in; i += 700) q.run(&in[2 * i], std::min(700, r.in - i), out);
    int n = (int)out.size() / 2;
    CHECK(abs(n - r.out) < 250);  // within the filter delay
    double c = 0, s = 0, e = 0;
    int a = n / 4, cnt = n / 2;
    for (int i = a; i < a + cnt; i++) {
      double v = out[2 * i] / (double)kFs, p = 2 * M_PI * r.hz * i / r.out;
      double w = 0.5 - 0.5 * cos(2 * M_PI * (i - a) / cnt);
      c += 2 * w * v * cos(p); s += 2 * w * v * sin(p); 
    }
    c = c * 2 / cnt; s = s * 2 / cnt;
    for (int i = a; i < a + cnt; i++) {
      double p = 2 * M_PI * r.hz * i / r.out, v = out[2 * i] / (double)kFs - c * cos(p) - s * sin(p);
      e += v * v;
    }
    CHECK(fabs(20 * log10(hypot(c, s) / 0.5)) < 0.02);
    if (r.in != 37800) CHECK(10 * log10(e / cnt / 0.125) < -90);
  }
  int32_t x[3] = {kFs, -kFs * 2, 16}, y[3];
  to_s24(x, y, 3);
  CHECK_EQ(y[0], 0x7FFFFF);
  CHECK_EQ(y[1], -0x800000);
  CHECK_EQ(y[2], 1);
  // Tone: shelves at 200 Hz (bass) and 4 kHz (treble), a peak at 900 Hz (mid), level changes, clamping, bit exact when flat.
  CHECK(fabs(coef_db(low_shelf(200, 6, 44100), 40, 44100) - 6) < 0.5);
  CHECK(fabs(coef_db(low_shelf(200, 6, 44100), 1000, 44100)) < 1);
  CHECK(fabs(coef_db(high_shelf(4000, -6, 48000), 15000, 48000) + 6) < 0.5);
  CHECK(fabs(coef_db(high_shelf(4000, -6, 48000), 1000, 48000)) < 1);
  for (double rate : {44100.0, 48000.0}) {
    CHECK(fabs(heard_db(rate, 40, 6, 0, 0) - 6) < 0.5);
    CHECK(fabs(heard_db(rate, 1000, 6, 0, 0)) < 1);
    CHECK(fabs(heard_db(rate, 15000, 6, 0, 0)) < 0.5);
    CHECK(fabs(heard_db(rate, 15000, 0, 0, -6) + 6) < 0.5);
    CHECK(fabs(heard_db(rate, 1000, 0, 0, -6)) < 1);
    CHECK(fabs(heard_db(rate, 40, 0, 0, -6)) < 0.5);
    CHECK(fabs(heard_db(rate, 40, 6, 0, -6) - 6) < 0.5);
    CHECK(fabs(heard_db(rate, 15000, 6, 0, -6) + 6) < 0.5);
    CHECK(fabs(heard_db(rate, 900, 0, 6, 0) - 6) < 0.5);
    CHECK(fabs(heard_db(rate, 900, 0, -6, 0) + 6) < 0.5);
    CHECK(fabs(heard_db(rate, 40, 0, -6, 0)) < 0.5);
    CHECK(fabs(heard_db(rate, 15000, 0, -6, 0)) < 0.5);
  }
  CHECK(fabs(heard_db(44100, 40, 20, 0, 0) - heard_db(44100, 40, 6, 0, 0)) < 0.01);
  CHECK(fabs(heard_db(44100, 15000, 0, 0, -20) - heard_db(44100, 15000, 0, 0, -6)) < 0.01);
  CHECK(fabs(heard_db(44100, 900, 0, 20, 0) - heard_db(44100, 900, 0, 6, 0)) < 0.01);
  // The curve on the screen is the one that is heard, for each rate and mix of levels
  for (double rate : {44100.0, 48000.0})
    for (auto c : {std::array<double, 4>{40, 6, -4, 2}, {900, -3, 6, 0}, {9000, 0, -5, -6}, {300, 4, 4, 4}})
      CHECK(fabs(tone_db(c[0], (int)c[1], (int)c[2], (int)c[3], rate) - heard_db(rate, c[0], (int)c[1], (int)c[2], (int)c[3])) < 0.2);
  {
    int32_t b[1024], in[1024];
    unsigned seed = 7;
    for (int i = 0; i < 1024; i++) in[i] = b[i] = (int)(rand_r(&seed) % 4000000) - 2000000;
    Tone flat;
    flat.run(b, 512);
    bool same = true;
    for (int i = 0; i < 1024; i++) same &= b[i] == in[i];
    CHECK(same);
    Tone t;
    t.init(44100);
    t.set(0, 0, 0);
    t.run(b, 512);
    same = true;
    for (int i = 0; i < 1024; i++) same &= b[i] == in[i];
    CHECK(same);
  }
  {
    Tone t;
    t.init(44100);
    t.set(6, -6, 6);
    int32_t b[1024];
    for (int i = 0; i < 1024; i++) b[i] = (i / 2) * 1000 * (i & 1 ? -1 : 1);
    t.run(b, 512);
    t.reset();
    for (int i = 0; i < 1024; i++) b[i] = 0;
    t.run(b, 512);
    bool zero = true;
    for (int v : b) zero &= v == 0;
    CHECK(zero);
  }
  // A change of level moves smoothly: no jump bigger than the sine's own steps at the new level.
  for (auto [hz, band] : {std::pair<double, int>{100, 0}, {900, 1}, {8000, 2}}) {
    double steady = max_jump(hz, band, 6, -6, false);
    CHECK(max_jump(hz, band, 0, 6, true) < steady * 1.2);
    CHECK(max_jump(hz, band, 6, 0, true) < steady * 1.2);
    CHECK(max_jump(hz, band, 6, -4, true) < steady * 1.2);
  }
  // Spectrum: a full scale sine shows in its band at full height, half the level 6 dB lower, the bands away from it stay low.
  for (auto [hz, band] : {std::pair<double, int>{1000, 15}, {4000, 21}, {12000, 26}}) {
    auto v = spectrum_of(hz, 44100);
    int peak = (int)(std::max_element(v.begin(), v.end()) - v.begin());
    CHECK_EQ(peak, band);
    CHECK(v[peak] >= 97);
    for (int b = 0; b < Spectrum::kBars; b++) if (abs(b - peak) >= 3) CHECK(v[b] < 40);
  }
  CHECK(spectrum_of(1000, 48000)[15] >= 97);
  {
    auto v = spectrum_of(1000, 44100, 0.5);
    CHECK(v[15] >= 85 && v[15] <= 95);  // -6 dB is 90 on the bars
  }
  {
    auto v = spectrum_of(1000, 44100, 0);
    bool none = true;
    for (uint8_t x : v) none &= x == 0;
    CHECK(none);  // silence
  }
  {  // only the newest 512 frames count
    Spectrum sp;
    std::vector<int32_t> sine(1024), quiet(1024, 0);
    for (int i = 0; i < 512; i++) sine[2 * i] = sine[2 * i + 1] = (int32_t)(kFs * sin(2 * M_PI * 1000 * i / 44100.0));
    sp.feed(sine.data(), 512);
    sp.feed(quiet.data(), 512);
    std::vector<uint8_t> v(Spectrum::kBars);
    sp.bars(v.data(), 44100);
    bool none = true;
    for (uint8_t x : v) none &= x == 0;
    CHECK(none);
  }
}
