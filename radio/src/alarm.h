// When the device rings, rings again and goes to sleep. Only times and loudness are decided here; what is played and
// shown is up to App. The time comes from outside, so that a test can let a night pass at once.
//
// The loudness of the moment always follows from the time. Nothing here changes the volume that the user has set, so
// there is nothing to put back afterwards.
#pragma once
#include <ctime>

#include "util.h"

struct AlarmEntry {
  bool on = true;
  int minutes = 7 * 60, repeat = 0, preset = 0;  // repeat: 0 every day, 1 Monday-Friday, 2 weekend, 3 once. preset 0: last station, -1 (Touch): beep
  std::string dump() const { return strf("%d|%d|%d|%d", on, minutes, repeat, preset); }
  static AlarmEntry load(const std::string& s);
  // Next time it rings after `now`, 0 when off.
  time_t next(time_t now) const;
};

constexpr time_t kClockValid = 1735689600;  // 2025: before that the clock has not been set

// Quiet -> ring() -> Ringing -> snooze() -> Snoozed -> Ringing again, and off() leads back to Quiet from everywhere.
class AlarmClock {
 public:
  static constexpr int kSnoozeMinutes = 9, kGiveUpMinutes = 60;
  std::vector<AlarmEntry> list;

  void load(const std::string& s);
  std::string dump() const;
  bool ringing() const { return state_ == Ringing; }
  bool snoozed() const { return state_ == Snoozed; }
  bool set() const;                             // something is going to ring some day
  time_t next(time_t now) const;                // the next time it does, 0 when never
  // True when it is time; `a` says for which alarm. Each rings once, however often this is called.
  bool due(time_t now, AlarmEntry& a);
  void clock_set(time_t now) { minute_ = now / 60; }  // the time has jumped: what lies between does not ring

  void ring(const AlarmEntry& a, int loudness, int64_t ms);
  void snooze(time_t now);
  void off() { state_ = Quiet; }
  const AlarmEntry& entry() const { return now_; }
  int64_t ringing_for(int64_t ms) const { return ms - since_; }

  int volume(int64_t ms) const;                 // begins quietly and rises, until somebody turns the knob
  void turn(int d, int64_t ms);
  void heard(int64_t ms) { heard_ = ms; }       // there is sound
  bool unheard(int64_t ms) const { return ms - heard_ > 12000; }
  bool given_up(int64_t ms) const { return ringing_for(ms) > kGiveUpMinutes * 60000ll; }

 private:
  enum { Quiet, Ringing, Snoozed } state_ = Quiet;
  AlarmEntry now_;
  time_t again_ = 0, minute_ = 0;
  int64_t since_ = 0, heard_ = 0;
  int loud_ = 40, hand_ = -1;                   // hand: as set with the knob while it rings
};

class SleepTimer {
 public:
  static constexpr int kFadeMs = 30000;
  void set(int minutes, int64_t ms) { end_ = minutes ? ms + minutes * 60000ll : 0; }
  void off() { end_ = 0; }
  bool on() const { return end_ != 0; }
  bool over(int64_t ms) const { return end_ && ms >= end_; }
  bool fading(int64_t ms) const { return end_ && end_ - ms < kFadeMs; }
  int minutes_left(int64_t ms) const { return end_ ? (int)((end_ - ms + 59999) / 60000) : 0; }
  int volume(int v, int64_t ms) const;          // what is left of `v` right now
 private:
  int64_t end_ = 0;
};
