#include "player.h"

#include <algorithm>
#include <cstdlib>

std::shared_ptr<LocalPlayer::Run> LocalPlayer::make(int i, int from, bool gapless) {
  auto r = std::make_shared<Run>();
  r->index = i;
  r->from = from;
  Track::Opts o;
  o.gapless = gapless;
  o.prebuffer_ms = 400;
  std::string path = q_[i].path;
  auto dur = r->dur;
  auto err = r->err;
  MediaFile::Gain g = gain_;
  if (g == MediaFile::Album && shuffle_) g = MediaFile::Track;
  r->t.reset(new Track(a_, [=]() -> std::unique_ptr<Decoder> {
    auto f = MediaFile::open(path, from * 1000, g, err.get());
    if (f) *dur = f->duration_ms() / 1000;
    return f;
  }, o));
  return r;
}
void LocalPlayer::drop(std::shared_ptr<Run>& r) {
  if (!r) return;
  // The sound has to end at once, the rest may take as long as the drive wants.
  auto p = std::move(r);
  r = nullptr;
  if (trash) trash(p);
}
void LocalPlayer::reorder() {
  order_.resize(q_.size());
  for (size_t i = 0; i < q_.size(); i++) order_[i] = (int)i;
  if (!shuffle_) return;
  for (size_t i = order_.size(); i > 1; i--) std::swap(order_[i - 1], order_[(size_t)(rand() / (RAND_MAX + 1.0) * (double)i)]);
  auto p = std::find(order_.begin(), order_.end(), at_);
  if (p != order_.end()) std::iter_swap(order_.begin(), p);  // the current one first, so that all others follow
}
int LocalPlayer::following(int i, bool hand) {
  if (q_.empty()) return -1;
  if (repeat_ == One && !hand) return i;
  auto p = std::find(order_.begin(), order_.end(), i);
  size_t k = p == order_.end() ? 0 : (size_t)(p - order_.begin()) + 1;
  if (k < order_.size()) return order_[k];
  return repeat_ == All || (repeat_ == One && hand) ? order_[0] : -1;
}
void LocalPlayer::start(int i, int from) {
  drop(next_);
  drop(now_);
  at_ = i;
  resume_ = 0;
  paused_ = false;
  if (i < 0 || i >= (int)q_.size()) return;
  a_.set_track_gain_db(0);
  a_.pause(false);
  heard_ms_ = 0;
  now_ = make(i, from, false);
}
void LocalPlayer::play(std::vector<Song> s, int i) {
  q_ = std::move(s);
  at_ = std::max(0, std::min(i, (int)q_.size() - 1));
  error_.clear();
  failed_ = 0;
  if (i < 0 && shuffle_ && !q_.empty()) at_ = (int)(rand() / (RAND_MAX + 1.0) * (double)q_.size());
  reorder();
  start(at_);
}
void LocalPlayer::add(std::vector<Song> s, bool next) {
  if (next_) drop(next_);
  size_t n = s.size(), where = next && at_ >= 0 ? (size_t)at_ + 1 : q_.size();
  q_.insert(q_.begin() + (long)where, s.begin(), s.end());
  // Keep the shuffled order: old places move up, new ones come right behind the current song or at the end.
  for (auto& o : order_) if (o >= (int)where) o += (int)n;
  std::vector<int> fresh;
  for (size_t i = 0; i < n; i++) fresh.push_back((int)(where + i));
  auto p = std::find(order_.begin(), order_.end(), at_);
  order_.insert(next && p != order_.end() ? p + 1 : order_.end(), fresh.begin(), fresh.end());
  if (at_ < 0) at_ = 0;
}
void LocalPlayer::remove(int i) {
  if (i < 0 || i >= (int)q_.size()) return;
  drop(next_);
  bool cur = i == at_, play = playing();
  int nx = cur ? following(i, true) : -1;
  q_.erase(q_.begin() + i);
  order_.erase(std::remove(order_.begin(), order_.end(), i), order_.end());
  for (auto& o : order_) if (o > i) o--;
  if (at_ > i) { at_--; if (now_) now_->index = at_; }
  if (!cur) return;
  drop(now_);
  if (nx > i) nx--;
  if (q_.empty() || nx < 0) { at_ = q_.empty() ? -1 : 0; return; }
  if (play) start(nx); else { at_ = nx; resume_ = 0; }
}
void LocalPlayer::jump(int i) { if (i >= 0 && i < (int)q_.size()) { error_.clear(); failed_ = 0; start(i); } }
void LocalPlayer::step(int d) {
  if (q_.empty()) return;
  error_.clear();
  failed_ = 0;
  if (d > 0) { int n = following(at_, true); start(n < 0 ? order_[0] : n); return; }
  if (seconds() > 4) { start(at_); return; }
  auto p = std::find(order_.begin(), order_.end(), at_);
  start(p == order_.end() || p == order_.begin() ? at_ : *(p - 1));
}
void LocalPlayer::pause(bool on) {
  if (!now_) { if (!on && at_ >= 0 && !q_.empty()) start(at_, resume_); return; }
  paused_ = on;
  a_.pause(on);
}
void LocalPlayer::toggle() { pause(playing()); }
void LocalPlayer::seek(int s) {
  if (at_ < 0) return;
  bool p = paused_ || !now_;
  start(at_, std::max(0, s));
  if (p) pause(true);
}
void LocalPlayer::stop() {
  if (now_) resume_ = seconds();
  drop(next_);
  drop(now_);
  paused_ = false;
}
bool LocalPlayer::tick() {
  if (!now_) return false;
  bool changed = false;
  if (now_->t->sounding()) { heard_ms_ = now_->t->played_ms(); heard_at_ = mono_ms(); }
  if (next_ && next_->t->sounding()) {  // the change happened in the sound already
    drop(now_);
    now_ = std::move(next_);
    next_ = nullptr;
    at_ = now_->index;
    failed_ = 0;
    changed = true;
  }
  if (now_->t->sounding() && !next_) failed_ = 0;
  if (!next_ && now_->t->decoded() && !now_->t->failed()) {
    int n = following(now_->index, false);
    if (n >= 0) next_ = make(n, 0, true);
  }
  if (next_ && next_->t->finished() && next_->t->failed()) {  // skip a file that does not play
    int bad = next_->index, n = following(bad, false);
    drop(next_);
    if (n >= 0 && n != bad && ++failed_ < (int)q_.size() && failed_ < 50) next_ = make(n, 0, true);
    else if (now_->t->finished()) { stop(); return true; }
  }
  if (now_->t->finished() && !next_) {
    bool bad = now_->t->failed();
    if (bad) error_ = now_->err->empty() ? "This file cannot be played" : *now_->err;
    int i = now_->index, n = following(i, false);
    if (bad && n >= 0 && n != i && ++failed_ < (int)q_.size() && failed_ < 50) { std::string e = error_; start(n); error_ = e; return true; }
    drop(now_);
    paused_ = false;
    resume_ = 0;
    if (!bad) at_ = order_.empty() ? -1 : order_[0];
    return true;
  }
  if (now_->t->sounding() && !error_.empty() && !now_->t->failed()) { error_.clear(); changed = true; }
  return changed;
}
void LocalPlayer::set_shuffle(bool on) {
  shuffle_ = on;
  drop(next_);
  reorder();
}
int LocalPlayer::seconds() {
  if (!now_) return resume_;
  int64_t ms = now_->t->played_ms();
  if (!ms && next_ && now_->t->decoded()) ms = heard_ms_ + (paused_ ? 0 : mono_ms() - heard_at_);
  return now_->from + (int)(ms / 1000);
}
int LocalPlayer::total() {
  if (now_ && *now_->dur) return *now_->dur;
  return song() ? (int)song()->seconds : 0;
}
std::string LocalPlayer::dump() {
  std::string s = strf("%d|%d|%d|%d\n", at_, seconds(), (int)shuffle_, (int)repeat_);
  for (size_t i = 0; i < q_.size() && i < 3000; i++) s += q_[i].path + "\n";
  return s;
}
void LocalPlayer::restore(const std::string& s, const Catalog& c) {
  auto l = split(s, '\n');
  int at = 0, sec = 0, sh = 0, re = 0;
  if (l.size() < 2 || sscanf(l[0].c_str(), "%d|%d|%d|%d", &at, &sec, &sh, &re) != 4) return;
  std::map<std::string, const Song*> m;
  for (auto& x : c.songs) m[x.path] = &x;
  std::vector<Song> v;
  int where = -1;
  for (size_t i = 1; i < l.size(); i++) {
    auto f = m.find(l[i]);
    if (f == m.end()) continue;
    if ((int)i - 1 == at) where = (int)v.size();
    v.push_back(*f->second);
  }
  shuffle_ = sh;
  repeat_ = (Repeat)std::min(2, std::max(0, re));
  if (v.empty()) return;
  q_ = std::move(v);
  at_ = std::max(0, where);
  resume_ = where >= 0 ? sec : 0;
  reorder();
}
void LocalPlayer::use_drive_gone(const std::string& mount) {
  if (now_ && song() && starts_with(song()->path, mount + "/")) { stop(); error_ = "The drive was taken out"; }
}
