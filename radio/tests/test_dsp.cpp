#include <algorithm>
#include <cmath>
#include <cstdlib>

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
}
