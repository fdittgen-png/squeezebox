#include <cstdlib>

#include "../src/alarm.h"
#include "test.h"

static time_t at(int d, int h, int m) { tm t{}; t.tm_year = 126; t.tm_mon = 11; t.tm_mday = d; t.tm_hour = h; t.tm_min = m; t.tm_isdst = -1; return mktime(&t); }

// Lets the time pass in steps of a second and says when it wants to ring, 0 if never.
static time_t until(AlarmClock& c, time_t from, time_t to, AlarmEntry& e) {
  for (time_t t = from; t < to; t++) if (c.due(t, e)) return t;
  return 0;
}
static void nights() {
  AlarmClock c;
  AlarmEntry e;
  CHECK(!c.set() && !c.next(at(23, 22, 0)));
  c.load("1|420|0|0\n1|450|3|2\n0|400|0|0\n");  // 7:00 every day, 7:30 once with preset 2, 6:40 switched off
  CHECK_EQ(c.dump(), std::string("1|420|0|0\n1|450|3|2\n0|400|0|0\n"));
  CHECK(c.set());
  CHECK_EQ(c.next(at(23, 22, 0)), at(24, 7, 0));
  CHECK_EQ(until(c, at(23, 22, 0), at(24, 12, 0), e), at(24, 7, 0));
  c.ring(e, 40, 1000);
  CHECK(c.ringing());
  // Nothing else rings in between, also not the second alarm
  CHECK_EQ(until(c, at(24, 7, 0) + 1, at(24, 7, 5), e), (time_t)0);
  c.snooze(at(24, 7, 5));
  CHECK(!c.ringing() && c.snoozed() && c.set());
  CHECK_EQ(c.next(at(24, 7, 5)), at(24, 7, 14));
  e = AlarmEntry();
  CHECK_EQ(until(c, at(24, 7, 5), at(24, 7, 30), e), at(24, 7, 14));
  CHECK_EQ(e.minutes, 420);
  c.ring(e, 40, 1000);
  c.off();
  CHECK(!c.ringing() && !c.snoozed());
  // The second one with its own preset, and only once
  CHECK_EQ(until(c, at(24, 7, 15), at(24, 12, 0), e), at(24, 7, 30));
  CHECK_EQ(e.preset, 2);
  CHECK(!c.list[1].on);
  c.off();
  CHECK_EQ(until(c, at(24, 7, 31), at(25, 12, 0), e), at(25, 7, 0));
  c.off();
  // Changing the time zone jumps over an alarm without ringing
  c.clock_set(at(26, 7, 0));
  CHECK(!c.due(at(26, 7, 0) + 5, e));
  // Without a clock nothing rings
  AlarmClock d;
  d.load("1|60|0|0\n");
  setenv("TZ", "UTC0", 1); tzset();
  CHECK_EQ(until(d, 3500, 3700, e), (time_t)0);
}
// "Once" is over after its minute, also when another alarm was first
static void once() {
  AlarmEntry e;
  AlarmClock c;
  c.load("1|420|0|0\n1|420|3|2\n");  // both at 7:00
  CHECK_EQ(until(c, at(23, 22, 0), at(24, 12, 0), e), at(24, 7, 0));
  CHECK(e.on && e.preset == 0);
  CHECK(c.list[0].on && !c.list[1].on);
  AlarmClock d;
  d.load("1|420|0|0\n1|430|3|0\n");  // 7:00 still rings at 7:10
  CHECK_EQ(until(d, at(23, 22, 0), at(24, 12, 0), e), at(24, 7, 0));
  d.ring(e, 40, 1000);
  CHECK_EQ(until(d, at(24, 7, 0) + 1, at(24, 7, 15), e), (time_t)0);
  CHECK(d.list[0].on && !d.list[1].on);
  d.off();
  CHECK_EQ(until(d, at(24, 7, 15), at(25, 12, 0), e), at(25, 7, 0));
  d.off();
  CHECK_EQ(until(d, at(25, 7, 1), at(25, 12, 0), e), (time_t)0);
}
static void loudness() {
  AlarmClock c;
  c.ring(AlarmEntry(), 40, 0);
  CHECK_EQ(c.volume(0), 10);
  CHECK_EQ(c.volume(15000), 20);
  CHECK_EQ(c.volume(600000), 40);
  c.turn(3, 15000);
  CHECK_EQ(c.volume(600000), 23);  // turned by hand: it stays there
  c.turn(-90, 15000);
  CHECK_EQ(c.volume(20000), 0);
  c.ring(AlarmEntry(), 4, 0);
  CHECK_EQ(c.volume(0), 5);
  CHECK(!c.unheard(12000) && c.unheard(12001));
  c.heard(12001);
  CHECK(!c.unheard(20000));
  CHECK(!c.given_up(3600000) && c.given_up(3600001));
}
static void sleep_timer() {
  SleepTimer s;
  CHECK(!s.on() && !s.over(1) && !s.fading(1) && s.volume(50, 1) == 50);
  s.set(15, 1000);
  CHECK(s.on() && s.minutes_left(1000) == 15);
  CHECK_EQ(s.minutes_left(1001), 15);
  CHECK_EQ(s.volume(50, 1000 + 14 * 60000), 50);
  int64_t end = 1000 + 15 * 60000;
  CHECK(!s.fading(end - 30000) && s.fading(end - 29999));
  CHECK_EQ(s.volume(50, end - 15000), 25);
  CHECK_EQ(s.volume(50, end - 1), 1);  // quiet, but not silent before it is over
  CHECK(!s.over(end - 1) && s.over(end));
  s.off();
  CHECK_EQ(s.volume(50, end - 1), 50);
}
void test_alarm() {
  setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3", 1);
  tzset();
  once();
  nights();
  loudness();
  sleep_timer();
}
