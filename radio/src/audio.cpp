#include "audio.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>

namespace {
constexpr int kPeriod = 512, kBuffer = 4096;   // 93 ms at 44.1 kHz
constexpr size_t kRing = 48000 * 2 * 2;        // two seconds of decoded audio; the compressed buffer is larger
constexpr double kHeadroom = 9;                // dB of volume done before the loudspeaker limiter
constexpr int kIdleMs = 20000;                 // amplifier off after this much silence
}  // namespace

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

void Audio::start() {
  ring_.resize(kRing);
  tmp_.resize(kPeriod * 2);
  if (cfg_.wav.empty()) {
    if (!mix_.open(cfg_.ctl.c_str())) logf("audio: no mixer");
    hp_ = mix_.get("Headphone Switch") > 0;
    linein_ = mix_.get("Line In Switch") > 0;
    mix_.set_enum("Endpoint", "Off");
    mix_.set("PCM Playback Volume", 127);
  }
  th_ = std::thread([this] { run(); });
  if (cfg_.wav.empty()) jacks_ = std::thread([this] { watch_jacks(); });
}
void Audio::stop() {
  if (stop_.exchange(true)) return;
  more_.notify_all();
  room_.notify_all();
  if (th_.joinable()) th_.join();
  if (jacks_.joinable()) jacks_.join();
}
void Audio::restore(const AudioConfig& c) {
  Mixer m;
  if (!m.open(c.ctl.c_str())) return;
  for (const char* n : {"Line DAC Playback Volume", "HP DAC Playback Volume", "PCM Playback Volume"}) m.set(n, 127);
  m.set_enum("Endpoint", m.get("Headphone Switch") > 0 ? "Headphone" : "Speaker");
}

uint32_t Audio::begin(int rate, bool gapless, int prebuffer_ms) {
  std::unique_lock<std::mutex> l(m_);
  if (gapless && rate == rate_ && fill_) { /* keep playing, the count goes on from here */
    taken_ = -(int64_t)(fill_ / 2);
  } else {
    if (gapless) room_.wait(l, [&] { return stop_ || !fill_; });
    fill_ = head_ = 0;
    hold_ = true;
    taken_ = 0;
    flush_ = !gapless;
  }
  rate_ = rate;
  eof_ = false;
  start_at_ = 0;
  if (!gapless) shift_ = 0;
  pre_ = std::min(ring_.size(), (size_t)rate * 2 * prebuffer_ms / 1000);
  owner_ = ++next_owner_;
  room_.notify_all();
  more_.notify_all();
  return next_owner_;
}
bool Audio::write(uint32_t o, const int32_t* lr, int frames) {
  size_t n = (size_t)frames * 2;
  std::unique_lock<std::mutex> l(m_);
  while (n) {
    room_.wait(l, [&] { return stop_ || owner_ != o || fill_ < ring_.size(); });
    if (stop_ || owner_ != o) return false;
    size_t w = (head_ + fill_) % ring_.size();
    size_t k = std::min({n, ring_.size() - fill_, ring_.size() - w});
    memcpy(&ring_[w], lr, k * sizeof *lr);
    fill_ += k;
    lr += k;
    n -= k;
    if (hold_ && fill_ >= pre_) hold_ = false;
    more_.notify_one();
  }
  return true;
}
void Audio::finish(uint32_t o) {
  std::lock_guard<std::mutex> l(m_);
  if (owner_ != o) return;
  eof_ = true;
  hold_ = false;
  more_.notify_all();
}
bool Audio::drain(uint32_t o) {
  finish(o);
  std::unique_lock<std::mutex> l(m_);
  room_.wait(l, [&] { return stop_ || owner_ != o || !fill_; });
  int64_t end = mono_ms() + delay_ * 1000LL / rate_;
  while (!stop_ && owner_ == o && mono_ms() < end) room_.wait_for(l, std::chrono::milliseconds(20));
  return owner_ == o;
}
void Audio::end(uint32_t o) {
  std::lock_guard<std::mutex> l(m_);
  if (owner_ != o) return;
  owner_ = ++next_owner_;
  fill_ = 0;
  flush_ = true;
  hold_ = false;
  room_.notify_all();
}
void Audio::pause(bool on) {
  std::lock_guard<std::mutex> l(m_);
  paused_ = on;
  start_at_ = 0;
  more_.notify_all();
}
void Audio::resume_at(int64_t t) {
  std::lock_guard<std::mutex> l(m_);
  paused_ = false;
  start_at_ = t;
  more_.notify_all();
}
void Audio::shift_ms(int ms) {
  std::lock_guard<std::mutex> l(m_);
  shift_ += ms * rate_ / 1000;
}
int64_t Audio::played_ms(uint32_t o) {
  std::lock_guard<std::mutex> l(m_);
  if (owner_ != o) return 0;
  return std::max<int64_t>(0, taken_ - delay_) * 1000 / rate_;
}
int Audio::queued_ms() {
  std::lock_guard<std::mutex> l(m_);
  return (int)(fill_ / 2 * 1000 / rate_);
}

// The volume is split. The codec attenuates after its converter, which lowers the converter's noise together
// with the music, so it gets everything except the last 9 dB on the loudspeaker: those stay in front of the
// limiter, which therefore only ever works when the knob is near the top.
void Audio::apply_volume(bool force) {
  int v = mute_ ? 0 : (int)volume_;
  double db = volume_db(v), digital = 0;
  double track = track_db_ / 100.0;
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

bool Audio::open_out(int rate) {
  close_out();
  out_hp_ = hp_;
  if (!cfg_.wav.empty()) {
    wav_ = fopen(cfg_.wav.c_str(), "wb");
    if (!wav_) return false;
  } else {
    if (cfg_.bits == 24 && !out_.open(cfg_.pcm.c_str(), false, rate, 24, kPeriod, kBuffer)) {
      logf("audio: falling back to 16 bit with dither");
      cfg_.bits = 16;
    }
    if (!out_.is_open() && !out_.open(cfg_.pcm.c_str(), false, rate, 16, kPeriod, kBuffer)) return false;
  }
  out_rate_ = rate;
  spk_.init(rate);
  hp_lim_.init(rate, 2);
  apply_volume(true);
  if (cfg_.wav.empty()) mix_.set_enum("Endpoint", out_hp_ ? "Headphone" : "Speaker");
  return true;
}
void Audio::close_out() {
  if (!out_rate_) return;
  if (cfg_.wav.empty()) mix_.set_enum("Endpoint", "Off");
  out_.close();
  if (wav_) fclose(wav_);
  wav_ = nullptr;
  out_rate_ = 0;
  delay_ = 0;
  level_ = 0;
}

void Audio::emit(int32_t* lr, int frames) {
  if (out_hp_ != hp_) {
    // The tweeter must never see bass. Plugging in: switch the outputs first, then the processing.
    // Pulling out: change the processing, wait until the codec has played the old samples, then switch.
    // Either way the new output gets its level before it is switched on.
    bool real = cfg_.wav.empty();
    out_hp_ = hp_;
    if (out_hp_) {
      hp_lim_.reset();
      apply_volume(true);
      if (real) mix_.set_enum("Endpoint", "Headphone");
    } else {
      spk_.reset();
      if (real) {
        std::vector<int32_t> zero(kPeriod * 2, 0);
        for (int left = out_.delay() + kPeriod; left > 0; left -= kPeriod) out_.write(zero.data(), kPeriod);
        out_.drop();  // whatever is left is silence
      }
      apply_volume(true);
      if (real) mix_.set_enum("Endpoint", "Speaker");
    }
  }
  apply_volume(false);
  gain_.run(lr, frames, 2);
  if (out_hp_) hp_lim_.run(lr, frames);
  else spk_.run(lr, frames);
  int32_t pk = 0;
  for (int i = 0; i < frames * 2; i += 3) pk = std::max(pk, lr[i] < 0 ? -lr[i] : lr[i]);
  level_ = std::min(32767, pk >> (dsp::kFsBits - 15));
  if (cfg_.bits == 24) dsp::to_s24(lr, lr, frames * 2);
  else to16_.run(lr, (int16_t*)lr, frames * 2);
  if (wav_) {
    fwrite(lr, cfg_.bits == 24 ? 8 : 4, frames, wav_);
    // As fast as a converter would take it
    static double due = 0;
    due = std::max(due, (double)mono_ms() - 100) + frames * 1000.0 / out_rate_;
    sleep_ms(std::max(0, (int)(due - mono_ms())));
  } else if (out_.write(lr, frames) < 0) {
    logf("audio: output lost, reopening");
    close_out();
    sleep_ms(200);
    return;
  }
  xruns_ = out_.xruns;
  delay_ = wav_ ? 0 : out_.delay();
}

void Audio::run() {
  sched_param sp{};
  sp.sched_priority = 45;  // below the codec's interrupt threads on the real-time kernel
  if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp)) logf("audio: no real-time priority");
  int64_t idle_since = mono_ms();
  std::unique_lock<std::mutex> l(m_);
  while (!stop_) {
    if (flush_) {
      flush_ = false;
      if (out_rate_) { out_.drop(); spk_.reset(); hp_lim_.reset(); gain_.jump(0); }
      delay_ = 0;
    }
    bool have = fill_ && !paused_ && !hold_;
    if (!have) {
      if (!out_rate_) { more_.wait_for(l, std::chrono::milliseconds(500)); idle_since = mono_ms(); continue; }
      if (mono_ms() - idle_since > kIdleMs) { l.unlock(); close_out(); l.lock(); continue; }
      // Keep the codec running on silence, so that a pause or a short gap makes no click.
      l.unlock();
      std::fill(tmp_.begin(), tmp_.end(), 0);
      emit(tmp_.data(), kPeriod);
      l.lock();
      continue;
    }
    idle_since = mono_ms();
    int rate = rate_;
    if (out_rate_ != rate) {
      l.unlock();
      bool ok = open_out(rate);
      if (!ok) sleep_ms(1000);
      l.lock();
      if (!ok || flush_ || rate_ != rate) continue;
    }
    if (start_at_) {  // silence up to the agreed moment, to the sample
      int64_t lead = (start_at_ - mono_ms()) * rate / 1000 - delay_;
      start_at_ = 0;
      if (lead > 0 && lead < 10 * rate) shift_ += (int)lead;
    }
    if (shift_ < 0) {
      size_t k = std::min(fill_, (size_t)-shift_ * 2);
      head_ = (head_ + k) % ring_.size();
      fill_ -= k;
      taken_ += k / 2;
      shift_ += (int)(k / 2);
      room_.notify_all();
    }
    size_t gap = (size_t)std::min(std::max(shift_, 0), kPeriod) * 2;
    shift_ -= (int)(gap / 2);
    std::fill(tmp_.begin(), tmp_.end(), 0);
    size_t k = std::min(fill_, tmp_.size() - gap);
    for (size_t i = 0; i < k;) {
      size_t c = std::min(k - i, ring_.size() - head_);
      memcpy(&tmp_[gap + i], &ring_[head_], c * sizeof(int32_t));
      head_ = (head_ + c) % ring_.size();
      i += c;
    }
    fill_ -= k;
    taken_ += k / 2;
    if (!fill_ && !eof_) { hold_ = true; dry_++; }
    room_.notify_all();
    l.unlock();
    emit(tmp_.data(), kPeriod);
    l.lock();
  }
  l.unlock();
  close_out();
}

void Audio::watch_jacks() {
  int fd = mix_.event_fd();
  while (!stop_) {
    pollfd p{fd, POLLIN, 0};
    int r = fd >= 0 ? poll(&p, 1, 500) : (sleep_ms(500), 0);
    if (r > 0) while (!mix_.next_event().empty()) {}
    // Also read on every timeout, so that a lost event cannot leave the wrong output on.
    bool hp = mix_.get("Headphone Switch") > 0, li = mix_.get("Line In Switch") > 0;
    bool changed = hp != hp_ || li != linein_;
    hp_ = hp;
    linein_ = li;
    if (changed && on_jack) on_jack();
  }
}
