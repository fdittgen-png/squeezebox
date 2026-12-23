#include "audio.h"

#include <algorithm>
#include <cstring>
#include <pthread.h>
#include <sched.h>
#include <sys/mman.h>

#include "device.h"

namespace {
constexpr int kPeriod = Sink::kPeriod;
constexpr size_t kRing = device::kMaxRate * 2 * 2;  // two seconds of decoded audio; the compressed buffer is larger
constexpr int kIdleMs = 20000;                 // amplifier off after this much silence
}  // namespace

void Audio::start() {
  ring_.resize(kRing);
  tmp_.resize(kPeriod * 2);
  sink_->on_change = [this] { if (on_jack) on_jack(); };
  sink_->start();
  th_ = std::thread([this] { run(); });
  jacks_ = std::thread([this] { sink_->watch(stop_); });
}
void Audio::stop() {
  if (stop_.exchange(true)) return;
  more_.notify_all();
  room_.notify_all();
  if (th_.joinable()) th_.join();
  if (jacks_.joinable()) jacks_.join();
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

bool Audio::open_out(int rate) {
  close_out();
  if (!sink_->open(rate)) return false;
  out_rate_ = rate;
  return true;
}
void Audio::close_out() {
  if (!out_rate_) return;
  sink_->close();
  out_rate_ = 0;
  delay_ = 0;
}
void Audio::emit(int32_t* lr, int frames) {
  if (!sink_->play(lr, frames)) {
    logf("audio: output lost, reopening");
    close_out();
    sleep_ms(200);
    return;
  }
  delay_ = sink_->delay();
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
      if (out_rate_) sink_->drop();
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
    if (out_rate_ != rate || sink_->stale()) {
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
