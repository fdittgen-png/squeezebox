#include "alarm.h"

#include <algorithm>

AlarmEntry AlarmEntry::load(const std::string& s) {
  AlarmEntry a;
  int on = 0;
  if (sscanf(s.c_str(), "%d|%d|%d|%d", &on, &a.minutes, &a.repeat, &a.preset) != 4) return a;
  a.on = on;
  a.minutes = std::min(1439, std::max(0, a.minutes));
  return a;
}
time_t AlarmEntry::next(time_t now) const {
  if (!on) return 0;
  for (int d = 0; d < 9; d++) {
    tm t;
    localtime_r(&now, &t);
    t.tm_mday += d;
    t.tm_hour = minutes / 60;
    t.tm_min = minutes % 60;
    t.tm_sec = 0;
    t.tm_isdst = -1;
    time_t w = mktime(&t);
    if (w <= now) continue;
    bool weekend = t.tm_wday == 0 || t.tm_wday == 6;
    if ((repeat == 1 && weekend) || (repeat == 2 && !weekend)) continue;
    return w;
  }
  return 0;
}

void AlarmClock::load(const std::string& s) {
  list.clear();
  for (auto& l : split(s, '\n')) if (!l.empty()) list.push_back(AlarmEntry::load(l));
}
std::string AlarmClock::dump() const {
  std::string s;
  for (auto& a : list) s += a.dump() + "\n";
  return s;
}
bool AlarmClock::set() const { return snoozed() || std::any_of(list.begin(), list.end(), [](const AlarmEntry& a) { return a.on; }); }
time_t AlarmClock::next(time_t now) const {
  time_t r = snoozed() ? again_ : 0;
  for (auto& a : list) { time_t n = a.next(now); if (n && (!r || n < r)) r = n; }
  return r;
}
bool AlarmClock::due(time_t now, AlarmEntry& out) {
  bool fresh = now / 60 != minute_;
  minute_ = now / 60;
  if (now < kClockValid) return false;
  const AlarmEntry* first = nullptr;
  // All of this minute, also while another one rings: "once" is over then and must not wait for tomorrow.
  if (fresh) for (auto& a : list) {
    time_t n = a.next(now - now % 60 - 1);
    if (!n || n / 60 != now / 60) continue;
    if (!first) first = &a;
    if (a.repeat == 3) a.on = false;
  }
  if (ringing()) return false;
  if (snoozed() && now >= again_) { out = now_; return true; }
  if (!first) return false;
  out = *first;
  out.on = true;
  return true;
}
void AlarmClock::ring(const AlarmEntry& a, int loudness, int64_t ms) {
  state_ = Ringing;
  now_ = a;
  loud_ = loudness;
  hand_ = -1;
  since_ = heard_ = ms;
}
void AlarmClock::snooze(time_t now) {
  state_ = Snoozed;
  again_ = now + kSnoozeMinutes * 60;
}
int AlarmClock::volume(int64_t ms) const {
  if (hand_ >= 0) return hand_;
  int start = std::max(5, loud_ / 4);
  return (int)std::min<int64_t>(std::max(loud_, start), start + ringing_for(ms) / 1500);
}
void AlarmClock::turn(int d, int64_t ms) { hand_ = std::min(100, std::max(0, volume(ms) + d)); }

int SleepTimer::volume(int v, int64_t ms) const {
  if (!fading(ms) || v <= 0) return v;
  return std::max(1, (int)(v * std::max<int64_t>(0, end_ - ms) / kFadeMs));
}
