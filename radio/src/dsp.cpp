#include "dsp.h"

#include <algorithm>
#include <cmath>
#include <cstring>

namespace dsp {
static Coef make(double b0, double b1, double b2, double a0, double a1, double a2) {
  auto q = [&](double v) { return (int32_t)lrint(v / a0 * (1 << 28)); };
  return {q(b0), q(b1), q(b2), q(-a1), q(-a2)};
}
Coef highpass(double f, double q, double fs) {
  double w = 2 * M_PI * f / fs, a = sin(w) / (2 * q), c = cos(w);
  return make((1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + a, -2 * c, 1 - a);
}
Coef lowpass(double f, double q, double fs) {
  double w = 2 * M_PI * f / fs, a = sin(w) / (2 * q), c = cos(w);
  return make((1 - c) / 2, 1 - c, (1 - c) / 2, 1 + a, -2 * c, 1 - a);
}
Coef peak(double f, double q, double db, double fs) {
  double w = 2 * M_PI * f / fs, a = sin(w) / (2 * q), c = cos(w), A = pow(10, db / 40);
  return make(1 + a * A, -2 * c, 1 - a * A, 1 + a / A, -2 * c, 1 - a / A);
}
Coef negate(Coef c) { return {-c.b0, -c.b1, -c.b2, c.a1, c.a2}; }

void Biquad::run(const int32_t* in, int32_t* out, int n) {
  int32_t X1 = x1, X2 = x2, Y1 = y1, Y2 = y2;
  uint32_t e = (uint32_t)err;
  const Coef k = c;
  while (n--) {
    int32_t x = *in++;
    int64_t a = (int64_t)k.b0 * x + (int64_t)k.b1 * X1 + (int64_t)k.b2 * X2 + (int64_t)k.a1 * Y1 + (int64_t)k.a2 * Y2 + e;
    int32_t y = (int32_t)(a >> 28);
    e = (uint32_t)a & ((1u << 28) - 1);
    X2 = X1; X1 = x; Y2 = Y1; Y1 = y;
    *out++ = y;
  }
  x1 = X1; x2 = X2; y1 = Y1; y2 = Y2; err = (int32_t)e;
}
void Biquad::run(int32_t* x, int n) { run(x, x, n); }

void Limiter::init(double rate, int channels, double ceiling) {
  ch_ = channels;
  ceil_ = (int32_t)(ceiling * kFs);
  relk_ = (int32_t)((1 - exp(-kBlock / (0.15 * rate))) * (1 << 30));  // 150 ms release
  delay_.assign((size_t)kBlock * kAhead * ch_, 0);
  reset();
}
void Limiter::reset() {
  rel_ = gain_ = 1 << 30;
  std::fill(req_, req_ + kAhead + 2, 1 << 30);
  std::fill(box_, box_ + kAhead, 1 << 30);
  std::fill(delay_.begin(), delay_.end(), 0);
  pos_ = 0;
}
void Limiter::run(int32_t* x, int frames) {
  const int n = kBlock * ch_;
  for (; frames >= kBlock; frames -= kBlock, x += n) {
    int32_t pk = 0;
    for (int i = 0; i < n; i++) { int32_t v = x[i] ^ (x[i] >> 31); if (v > pk) pk = v; }
    memmove(req_, req_ + 1, sizeof req_ - sizeof req_[0]);
    req_[kAhead + 1] = pk <= ceil_ ? 1 << 30 : (int32_t)(((int64_t)ceil_ << 30) / pk);
    // The block that leaves the delay now is req_[1]. Its gain ramps from gain_ to g, and both ends must
    // satisfy it. Everything averaged below covers the neighbouring block too, so both do.
    int32_t m = *std::min_element(req_ + 1, req_ + kAhead + 2);
    rel_ = std::min<int32_t>(m, rel_ + mulq((1 << 30) - rel_, relk_, 30) + 1);
    memmove(box_, box_ + 1, sizeof box_ - sizeof box_[0]);
    box_[kAhead - 1] = rel_;
    int64_t s = 0;
    for (int32_t b : box_) s += b;
    int32_t g = (int32_t)(s / kAhead);
    int32_t* d = &delay_[(size_t)pos_ * n];
    pos_ = (pos_ + 1) % kAhead;
    if (g >= (1 << 30) - 1 && gain_ >= (1 << 30) - 1) {
      for (int i = 0; i < n; i++) std::swap(d[i], x[i]);
    } else {
      int32_t step = (g - gain_) / kBlock, v = gain_;
      for (int i = 0; i < kBlock; i++) {
        v += step;
        for (int c = 0; c < ch_; c++) {
          int k = i * ch_ + c;
          int32_t o = mulq(d[k], v, 30);
          d[k] = x[k];
          x[k] = o;
        }
      }
    }
    gain_ = g;
  }
}

// Voicing of the Radio's cabinet, found by measuring what the original software does to a test signal and
// fitting standard filters to the result (within 0.04 dB from 35 Hz to 18 kHz). Unlike the original, the
// filters are recomputed for each sample rate, so 48 kHz stations get the same crossover as 44.1 kHz ones.
void Speaker::init(double fs) {
  eq_[0].c = highpass(51.4, 0.568, fs);
  eq_[1].c = peak(81.8, 0.565, 7.43, fs);
  eq_[2].c = peak(129.4, 0.685, -6.04, fs);
  eq_[3].c = peak(4620, 2.0, -4.0, fs);
  eq_[4].c = peak(9500, 2.0, 4.0, fs);
  // Second order Linkwitz-Riley at 2 kHz. The two halves are in phase when one is inverted.
  lp_.c = lowpass(2000, 0.5, fs);
  hp_.c = negate(highpass(2000, 0.5, fs));
  lim_t_.init(fs, 1);
  lim_w_.init(fs, 1);
  reset();
}
void Speaker::reset() {
  for (auto& e : eq_) e.reset();
  lp_.reset();
  hp_.reset();
  lim_t_.reset();
  lim_w_.reset();
}
void Speaker::run(int32_t* lr, int n) {
  int32_t w[512], t[512];
  for (int i = 0; i < n; i++) w[i] = lr[2 * i] + lr[2 * i + 1];
  for (auto& e : eq_) e.run(w, n);
  hp_.run(w, t, n);
  lp_.run(w, n);
  lim_t_.run(t, n);
  lim_w_.run(w, n);
  for (int i = 0; i < n; i++) { lr[2 * i] = t[i]; lr[2 * i + 1] = w[i]; }
}

void Gain::run(int32_t* x, int frames, int ch) {
  if (now_ == target_) {
    if (now_ == 1 << 28) return;
    if (!now_) { memset(x, 0, sizeof(int32_t) * frames * ch); return; }
    for (int i = 0; i < frames * ch; i++) x[i] = mulq(x[i], now_, 28);
    return;
  }
  // Reach the target within about 12 ms at 512 frames per call.
  int32_t step = (target_ - now_) / frames, g = now_;
  for (int i = 0; i < frames; i++) {
    g += step;
    for (int c = 0; c < ch; c++, x++) *x = mulq(*x, g, 28);
  }
  now_ = target_;
}
int32_t db_to_q28(double db) { return (int32_t)lrint(pow(10, db / 20) * (1 << 28)); }

int output_rate_for(int r) { return r % 11025 == 0 ? 44100 : 48000; }

static double bessel0(double x) {
  double s = 1, t = 1;
  for (int k = 1; k < 40; k++) { t *= x / 2 / k; s += t * t; }
  return s;
}
void Resampler::init(int in, int out) {
  int a = in, b = out;
  while (b) { int t = a % b; a = b; b = t; }
  l_ = out / a;
  m_ = in / a;
  phase_ = 0;
  hist_.clear();
  h_.clear();
  if (l_ == m_) return;
  // Odd rates would need a huge table. Nothing on the air uses them, so round to the nearest small ratio.
  if (l_ > 640) { m_ = (int)lrint((double)in / out * 480); l_ = 480; }
  double ratio = m_ > l_ ? (double)m_ / l_ : 1;
  taps_ = ((int)(64 * ratio) + 7) & ~7;
  if (taps_ > 384) taps_ = 384;
  const int N = taps_ * l_;
  const double fc = 0.5 / ratio * 0.955, beta = 10.0, i0 = bessel0(beta);
  h_.resize(N);
  // Bank p holds the filter sampled at offset p/L. The coefficients run backwards to match the history.
  for (int p = 0; p < l_; p++) {
    std::vector<double> v(taps_);
    double sum = 0;
    for (int k = 0; k < taps_; k++) {
      double t = k - taps_ / 2 + 1 - (double)p / l_, x = 2 * t / taps_;
      double w = fabs(x) < 1 ? bessel0(beta * sqrt(1 - x * x)) / i0 : 0;
      v[k] = w * (fabs(t) < 1e-9 ? 2 * fc : sin(2 * M_PI * fc * t) / (M_PI * t));
      sum += v[k];
    }
    for (int k = 0; k < taps_; k++) h_[p * taps_ + k] = (int32_t)lrint(v[k] / sum * (1 << 30));
  }
  hist_.assign((size_t)(taps_ / 2 - 1) * 2, 0);
}
void Resampler::run(const int32_t* in, int frames, std::vector<int32_t>& out) {
  if (bypass()) { out.insert(out.end(), in, in + frames * 2); return; }
  hist_.insert(hist_.end(), in, in + frames * 2);
  int have = (int)hist_.size() / 2, pos = 0;
  while (pos + taps_ <= have) {
    const int32_t *s = &hist_[pos * 2], *h = &h_[phase_ * taps_];
    int64_t a = 1 << 29, b = 1 << 29;
    for (int k = 0; k < taps_; k += 4, s += 8, h += 4) {
      a += (int64_t)s[0] * h[0] + (int64_t)s[2] * h[1] + (int64_t)s[4] * h[2] + (int64_t)s[6] * h[3];
      b += (int64_t)s[1] * h[0] + (int64_t)s[3] * h[1] + (int64_t)s[5] * h[2] + (int64_t)s[7] * h[3];
    }
    out.push_back((int32_t)(a >> 30));
    out.push_back((int32_t)(b >> 30));
    phase_ += m_;
    pos += phase_ / l_;
    phase_ %= l_;
  }
  pos = std::min(pos, have);
  hist_.erase(hist_.begin(), hist_.begin() + pos * 2);
}

void to_s24(const int32_t* in, int32_t* out, int n) {
  while (n--) {
    int32_t v = (*in++ + 8) >> (kFsBits - 23);
    *out++ = v > 0x7FFFFF ? 0x7FFFFF : v < -0x800000 ? -0x800000 : v;
  }
}
void To16::run(const int32_t* in, int16_t* out, int n) {
  constexpr int sh = kFsBits - 15;
  while (n--) {
    r_ = r_ * 1664525 + 1013904223;
    int32_t d = (int32_t)(r_ >> (32 - sh));
    r_ = r_ * 1664525 + 1013904223;
    d -= (int32_t)(r_ >> (32 - sh));
    int32_t v = (*in++ + d + (1 << (sh - 1))) >> sh;
    *out++ = (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
  }
}
}  // namespace dsp
