// The clock faces of the Radio's standby screen. Each face draws the same time in its own way.
#pragma once
#include <ctime>
#include <string>
#include <vector>

#include "gfx.h"

struct ClockFace { const char *code, *name; };
const std::vector<ClockFace>& clock_faces();

struct ClockFont { const char *code, *name, *file; };  // the digits of the time; the first one is Inter
const std::vector<ClockFont>& clock_fonts();

struct ClockInfo {
  tm now{};
  std::string time, alarm;  // as shown, "7:05"; alarm is empty without one
  int alarm_minute = -1;    // minute of the day of the alarm, 0 to 1439, or -1
  bool snoozed = false, battery_low = false;
  std::string font;         // code of the digits, unknown: Inter
};

// Draws into a canvas that is already cleared. Unknown codes are digital. Only depends on its arguments.
void draw_clock(Canvas& c, const std::string& face, const ClockInfo& i);
