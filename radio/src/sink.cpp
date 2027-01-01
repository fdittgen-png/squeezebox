#include "sink.h"

#include <algorithm>
#include <cmath>

#include "dsp.h"

// Same law as the original: 0.5 dB per step in the upper three quarters, faster below.
double volume_db(int v) {
  if (v <= 0) return -120;
  if (v >= 100) return 0;
  return v >= 25 ? -(100 - v) * 37.0 / 75 : -37 - (25 - v) * 37.0 / 24;
}
int volume_from_db(double db) {
  if (db <= -75) return 0;
  int best = 1;
  for (int v = 1; v <= 100; v++) if (fabs(volume_db(v) - db) < fabs(volume_db(best) - db)) best = v;
  return best;
}
void Sink::measure(const int32_t* lr, int frames) {
  int32_t pk = 0;
  for (int i = 0; i < frames * 2; i += 3) pk = std::max(pk, lr[i] < 0 ? -lr[i] : lr[i]);
  level = std::min(32767, pk >> (dsp::kFsBits - 15));
}

bool WavOut::open(const std::string& path, int rate) {
  close();
  f_ = fopen(path.c_str(), "wb");
  rate_ = rate;
  return f_;
}
void WavOut::close() {
  if (f_) fclose(f_);
  f_ = nullptr;
}
void WavOut::write(const void* data, int bytes, int frames) {
  fwrite(data, 1, bytes, f_);
  due_ = std::max(due_, (double)mono_ms() - 100) + frames * 1000.0 / rate_;
  sleep_ms(std::max(0, (int)(due_ - mono_ms())));
}
