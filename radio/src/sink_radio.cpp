// The Radio's output: one codec for headphones and for the loudspeaker, which needs its crossover and
// equalisation done here. The order in which the two are switched protects the tweeter.
#include <algorithm>
#include <cmath>
#include <poll.h>

#include "alsa.h"
#include "dsp.h"
#include "sink.h"

namespace {
constexpr double kHeadroom = 9;  // dB of volume done before the loudspeaker limiter

class RadioSink : public Sink {
 public:
  explicit RadioSink(const AudioConfig& c) : cfg_(c) { bits = c.bits; }
  void start() override {
    if (!cfg_.wav.empty()) return;
    if (!mix_.open(cfg_.ctl.c_str())) logf("audio: no mixer");
    headphones = mix_.get("Headphone Switch") > 0;
    line_in = mix_.get("Line In Switch") > 0;
    mix_.set_enum("Endpoint", "Off");
    mix_.set("PCM Playback Volume", 127);
  }
  bool open(int rate) override {
    close();
    rate_ = rate;
    out_hp_ = headphones;
    if (!cfg_.wav.empty()) {
      if (!wav_.open(cfg_.wav, rate)) return false;
    } else {
      if (bits == 24 && !out_.open(cfg_.pcm.c_str(), false, rate, 24, kPeriod, kBuffer)) {
        logf("audio: falling back to 16 bit with dither");
        bits = 16;
      }
      if (!out_.is_open() && !out_.open(cfg_.pcm.c_str(), false, rate, 16, kPeriod, kBuffer)) return false;
    }
    spk_.init(rate);
    hp_lim_.init(rate, 2);
    apply_volume(true);
    if (cfg_.wav.empty()) mix_.set_enum("Endpoint", out_hp_ ? "Headphone" : "Speaker");
    return true;
  }
  void close() override {
    if (cfg_.wav.empty()) mix_.set_enum("Endpoint", "Off");
    out_.close();
    wav_.close();
    level = 0;
  }
  // The sound chip takes left and right in turn from a small buffer. Stopped and started again, it finds there what was
  // left, and an odd number of samples exchanges the two: the tweeter gets the bass. Only closing the device empties
  // that buffer. So the output runs on, and what it already has (93 ms at most) is heard. Found by LeZerb on a real Radio.
  void drop() override {
    spk_.reset();
    hp_lim_.reset();
    gain_.jump(0);
  }
  int delay() override { return wav_ ? 0 : out_.delay(); }
  int rate_for(int in) override { return dsp::output_rate_for(in); }
  bool play(int32_t* lr, int frames) override {
    int gaps = out_.xruns;
    if (out_hp_ != headphones) switch_output();
    apply_volume(false);
    measure(lr, frames);
    gain_.run(lr, frames, 2);
    if (out_hp_) hp_lim_.run(lr, frames);
    else spk_.run(lr, frames);
    if (bits == 24) dsp::to_s24(lr, lr, frames * 2);
    else to16_.run(lr, (int16_t*)lr, frames * 2);
    if (wav_) wav_.write(lr, frames * (bits == 24 ? 8 : 4), frames);
    else if (out_.write(lr, frames) < 0) return false;
    xruns = out_.xruns;
    if (out_.xruns != gaps) return open(rate_);  // a gap has stopped the output: see drop()
    return true;
  }
  void watch(std::atomic<bool>& stop) override {
    if (!cfg_.wav.empty()) return;
    int fd = mix_.event_fd();
    while (!stop) {
      pollfd p{fd, POLLIN, 0};
      int r = fd >= 0 ? poll(&p, 1, 500) : (sleep_ms(500), 0);
      if (r > 0) while (!mix_.next_event().empty()) {}
      // Also read on every timeout, so that a lost event cannot leave the wrong output on.
      bool hp = mix_.get("Headphone Switch") > 0, li = mix_.get("Line In Switch") > 0;
      bool changed = hp != headphones || li != line_in;
      headphones = hp;
      line_in = li;
      if (changed && on_change) on_change();
    }
  }

 private:
  // The volume is split. The codec attenuates after its converter, which lowers the converter's noise together
  // with the music, so it gets everything except the last 9 dB on the loudspeaker: those stay in front of the
  // limiter, which therefore only ever works when the knob is near the top.
  void apply_volume(bool force) {
    int v = mute ? 0 : (int)volume;
    double db = volume_db(v), digital = 0;
    double track = track_db / 100.0;
    if (!out_hp_) digital = std::max(db, -kHeadroom);
    int steps = std::min(100, (int)lrint((digital - db) * 2));  // the codec's scale is linear down to -50 dB
    if (v == 0) steps = ana_ < 0 ? 100 : ana_;
    else digital = db + steps / 2.0;
    int32_t g = v == 0 ? 0 : dsp::db_to_q28(std::min(18.0, digital + track));
    if (force) gain_.jump(g);
    else gain_.set(g);
    if (steps != ana_ || force) {
      ana_ = steps;
      if (cfg_.wav.empty()) mix_.set(out_hp_ ? "HP DAC Playback Volume" : "Line DAC Playback Volume", 127 - steps);
    }
  }
  // The tweeter must never see bass. Plugging in: switch the outputs first, then the processing.
  // Pulling out: change the processing, wait until the codec has played the old samples, then switch.
  // Either way the new output gets its level before it is switched on.
  void switch_output() {
    bool real = cfg_.wav.empty();
    out_hp_ = headphones;
    if (out_hp_) {
      hp_lim_.reset();
      apply_volume(true);
      if (real) mix_.set_enum("Endpoint", "Headphone");
    } else {
      spk_.reset();
      if (real) {
        std::vector<int32_t> zero(kPeriod * 2, 0);
        for (int left = kBuffer; left > 0; left -= kPeriod) out_.write(zero.data(), kPeriod);  // then only silence is left
      }
      apply_volume(true);
      if (real) mix_.set_enum("Endpoint", "Speaker");
    }
  }
  AudioConfig cfg_;
  Mixer mix_;
  Pcm out_;
  WavOut wav_;
  bool out_hp_ = false;
  int ana_ = -1, rate_ = 0;
  dsp::Gain gain_;
  dsp::Limiter hp_lim_;
  dsp::Speaker spk_;
  dsp::To16 to16_;
};
}  // namespace

std::unique_ptr<Sink> Sink::make(const AudioConfig& c) { return std::unique_ptr<Sink>(new RadioSink(c)); }
void Sink::restore(const AudioConfig& c) {
  Mixer m;
  if (!m.open(c.ctl.c_str())) return;
  for (const char* n : {"Line DAC Playback Volume", "HP DAC Playback Volume", "PCM Playback Volume"}) m.set(n, 127);
  m.set_enum("Endpoint", m.get("Headphone Switch") > 0 ? "Headphone" : "Speaker");
}
