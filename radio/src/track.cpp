#include "track.h"

#include <pthread.h>

Track::Track(Audio& a, Factory f, const Opts& o) : a_(a), f_(std::move(f)), o_(o) { th_ = std::thread([this] { run(); }); }
Track::~Track() { stop(); }
void Track::stop() {
  stop_ = true;
  if (owner_) a_.end(owner_);
  if (th_.joinable()) th_.join();
  if (owner_) a_.end(owner_);
}
TrackInfo Track::info() { std::lock_guard<std::mutex> l(m_); return info_; }
int64_t Track::played_ms() { return owner_ ? base_ms_ + a_.played_ms(owner_) : 0; }

void Track::run() {
  auto d = f_();
  PcmBlock b;
  dsp::Resampler rs;
  std::vector<int32_t> out;
  int rate = 0, out_rate = 0, dry = a_.underruns();
  int64_t skip = -1;
  bool any = false;
  while (!stop_ && d) {
    b.clear();
    if (!d->decode(b)) break;
    if (!b.frames() || b.rate < 4000 || b.rate > 400000) continue;
    if (b.rate != rate) {
      rate = b.rate;
      int want = dsp::output_rate_for(rate);
      rs.init(rate, want);
      if (want != out_rate) {
        if (stop_) break;
        if (any) base_ms_ += a_.queued_ms() + a_.played_ms(owner_);
        owner_ = a_.begin(want, any || o_.gapless, o_.prebuffer_ms);
        if (stop_) break;
        out_rate = want;
      }
      any = true;
    }
    {
      std::lock_guard<std::mutex> l(m_);
      info_.codec = d->codec;
      info_.bitrate = d->bitrate;
      info_.rate = rate;
      if (!d->title.empty()) info_.title = d->title;
    }
    if (skip < 0) skip = (int64_t)o_.skip_ms * rate / 1000;
    if (skip >= b.frames()) { skip -= b.frames(); continue; }
    out.clear();
    rs.run(b.lr.data() + skip * 2, b.frames() - (int)skip, out);
    skip = 0;
    if (a_.underruns() != dry) {
      dry = a_.underruns();
      if (o_.on_dry) o_.on_dry();
    }
    if (!out.empty() && !a_.write(owner_, out.data(), (int)out.size() / 2)) { finished_ = true; return; }
  }
  failed_ = !any;
  if (any && !stop_) {
    std::vector<int32_t> tail(256, 0);  // push the filter's last samples out
    out.clear();
    if (!rs.bypass()) rs.run(tail.data(), 128, out);
    if (!out.empty()) a_.write(owner_, out.data(), (int)out.size() / 2);
    a_.finish(owner_);
    decoded_ = true;
    a_.drain(owner_);
  }
  decoded_ = finished_ = true;
}
