// The clock faces of the Radio's standby screen. Only the Radio has them, see clock_radio.h.
#include "clock_radio.h"

#include <algorithm>
#include <cmath>

#include "lang.h"

namespace {
const double kPi = 3.14159265358979323846;
std::string weekday_text(const tm& m) {
  static const char* days[] = {"Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"};
  return tr(days[m.tm_wday % 7]);
}
std::string month_text(const tm& m) {
  static const char* months[] = {"January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"};
  return tr(months[m.tm_mon % 12]);
}
std::string date_text(const tm& m) { return strf(tr("%s, %d %s"), weekday_text(m).c_str(), m.tm_mday, month_text(m).c_str()); }
// Text whose drawn pixels are centred on cx. Align::Center centres the advance widths, which leaves a 1 or a 7 off its place.
// The size at which the clock's font has digits as high as Inter at `px`, smaller when the text would then be wider than in Inter.
struct Digits { int px, y; };
Digits digits(Canvas& c, const std::string& s, int px, int y) {
  const int high = c.height("0", px, 1);
  int p = px * high / std::max(1, c.height("0", px, Canvas::kClock));
  const int room = c.text_width(s, px, 1), w = c.text_width(s, p, Canvas::kClock);
  if (w > room) p = p * room / w;
  return {p, y - (high - c.height("0", p, Canvas::kClock)) / 2};
}
void middle(Canvas& c, int cx, int y, const std::string& s, int px, Color col, int bold = 0) {
  auto k = c.ink(s, px, bold);
  c.text((cx * 32 - k.first - k.second + 16) >> 5, y, s, px, col, bold);
}
void middle_time(Canvas& c, int cx, int y, const std::string& s, int px) {
  auto d = digits(c, s, px, y);
  middle(c, cx, d.y, s, d.px, theme::text, Canvas::kClock);
}
int days_in(int y, int m) {
  static const int n[] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
  bool leap = y % 4 == 0 && (y % 100 != 0 || y % 400 == 0);
  return n[m - 1] + (m == 2 && leap ? 1 : 0);
}
// The alarm with its icon, centred at baseline y, and the snooze note after it on the same line.
void alarm_line(Canvas& c, const ClockInfo& i, int y, int cx = 160) {
  if (i.alarm.empty()) return;
  std::string note;
  if (i.snoozed) note = tr("Power button: alarm off");
  int w = c.text_width(i.alarm, 16, true) + 24, nw = note.empty() ? 0 : c.text_width(note, 13) + 16, x = cx - (w + nw) / 2;
  c.icon(Icon::Alarm, x, y - 14, 17, theme::accent);
  c.text(x + 24, y, i.alarm, 16, theme::accent, true);
  if (!note.empty()) c.text(x + w + 16, y, note, 13, theme::dim);
}
// A hand or a mark, deg clockwise from the top, from radius r0 to r1 (a negative r0 is a tail, equal radii a dot).
void hand(Canvas& c, int cx, int cy, double deg, int r0, int r1, int w, Color col) {
  double a = deg * kPi / 180, s = std::sin(a), co = std::cos(a);
  c.stroke(cx * 16 + (int)std::lround(r0 * 16 * s), cy * 16 - (int)std::lround(r0 * 16 * co), cx * 16 + (int)std::lround(r1 * 16 * s),
           cy * 16 - (int)std::lround(r1 * 16 * co), w, col);
}
// The dial with its hour marks, the hour hand (it moves between the hours too), the minute hand and the hub.
void dial(Canvas& c, const ClockInfo& i, int cx, int cy, int r) {
  c.circle(cx, cy, r, theme::panel);
  for (int k = 0; k < 24; k += 2) {  // 12, 3, 6 and 9 are bigger
    bool big = k % 6 == 0;
    hand(c, cx, cy, k * 15, r - (big ? 16 : 10), r - 4, big ? 4 : 2, big ? theme::text : theme::dim);
  }
  double m = i.now.tm_min, h = i.now.tm_hour % 12 * 30 + m / 2;
  hand(c, cx, cy, h, -8, r / 2, 5, theme::text);
  hand(c, cx, cy, m * 6, -10, r - 10, 3, theme::accent);
  c.circle(cx, cy, 4, theme::accent);
}
void face_digital(Canvas& c, const ClockInfo& i) {
  middle_time(c, 160, 136, i.time, 104);
  middle(c, 160, 174, date_text(i.now), 19, theme::dim);
  if (i.alarm.empty()) return;
  ClockInfo j = i;
  j.snoozed = false;
  alarm_line(c, j, 213);
  if (i.snoozed) middle(c, 160, 234, tr("Power button: alarm off"), 14, theme::dim);
}
// What stands below a dial. Without an alarm its line is free, and everything moves down to stay in the middle.
int lower(const ClockInfo& i) { return i.alarm.empty() ? 13 : 0; }
void face_analog(Canvas& c, const ClockInfo& i) {
  int dy = lower(i);
  dial(c, i, 160, 90 + dy, 84);
  middle(c, 160, 202 + dy, date_text(i.now), 19, theme::dim);
  alarm_line(c, i, 228);
}
// Hours above minutes, as big as the space allows; the date stands beside the hours, the alarm beside the minutes.
void face_big(Canvas& c, const ClockInfo& i) {
  const int px = 132, left = 14, side = 188, room = 122;
  size_t colon = i.time.find(':');
  std::string h = i.time.substr(0, colon), m = colon == std::string::npos ? "" : i.time.substr(colon + 1);
  const int font = Canvas::kClock;
  auto d = digits(c, "00", px, 112);  // both lines alike, whatever the digits
  c.text(left - (c.ink(h, d.px, font).first + 8) / 16, d.y, h, d.px, theme::text, font);
  c.text(left - (c.ink(m, d.px, font).first + 8) / 16, d.y + 110, m, d.px, theme::accent, font);
  auto date = c.wrap(date_text(i.now), 19, false, room, 3);
  int y = 71 - 12 * ((int)date.size() - 1);  // the middle of the hours is at 64
  for (auto& l : date) { c.text(side, y, l, 19, theme::dim); y += 24; }
  if (i.alarm.empty()) return;
  std::vector<std::string> note;
  if (i.snoozed) note = c.wrap(tr("Power button: alarm off"), 13, false, room, 3);
  y = 180 - 9 * (int)note.size();  // the middle of the minutes is at 174
  c.icon(Icon::Alarm, side, y - 14, 17, theme::accent);
  c.text(side + 24, y, i.alarm, 16, theme::accent, true);
  y += 22;
  for (auto& l : note) { c.text(side, y, l, 13, theme::dim); y += 16; }
}
// The rings: minutes of the hour on the outer ring, hours of the half day on the inner one, the time inside.
void face_rings(Canvas& c, const ClockInfo& i) {
  const int cx = 160, cy = 110 + (i.alarm.empty() ? 10 : 0);
  c.arc(cx, cy, 98, 10, 0, 360, theme::line);
  c.arc(cx, cy, 80, 10, 0, 360, theme::line);
  int m = i.now.tm_min, h = i.now.tm_hour % 12;
  c.arc(cx, cy, 98, 10, 0, m * 6, theme::accent);
  c.arc(cx, cy, 80, 10, 0, h * 30 + m / 2, theme::text);
  middle_time(c, cx, cy + 16, i.time, 44);
  middle(c, cx, cy - 32, weekday_text(i.now), 15, theme::dim);
  middle(c, cx, cy + 43, strf("%d %s", i.now.tm_mday, month_text(i.now).c_str()), 15, theme::dim);
  alarm_line(c, i, 234);
}
// A dial of 24 hours, midnight at the top; the present time in accent, the alarm as a dot.
void face_day(Canvas& c, const ClockInfo& i) {
  const int cx = 160, cy = 90 + lower(i), r = 84;
  c.circle(cx, cy, r, theme::panel);
  for (int k = 0; k < 24; k++) {
    bool big = k % 6 == 0, mid = k % 2 == 0;
    hand(c, cx, cy, k * 15, r - (big ? 16 : mid ? 10 : 6), r - 4, big ? 4 : mid ? 2 : 1, big ? theme::text : theme::dim);
  }
  double now = (i.now.tm_hour * 60 + i.now.tm_min) / 4.0;  // 1440 minutes make the full circle
  hand(c, cx, cy, now, r - 26, r - 4, 5, theme::accent);
  if (i.alarm_minute >= 0) hand(c, cx, cy, i.alarm_minute / 4.0, r - 12, r - 12, 7, theme::text);  // a dot
  middle_time(c, cx, cy + 15, i.time, 40);
  middle(c, cx, 202 + lower(i), date_text(i.now), 19, theme::dim);
  alarm_line(c, i, 228);
}
// The dial on the left, the month as a calendar on the right, weeks from Monday.
void calendar(Canvas& c, const tm& m) {
  static const char* weekdays[] = {"Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"};
  int y = m.tm_year + 1900, mon = m.tm_mon % 12;
  const int left = 162;  // the middle of the Monday column
  middle(c, left + 69, 36, month_text(m), 19, theme::text, true);
  for (int k = 0; k < 7; k++) middle(c, left + 23 * k, 62, tr(weekdays[k]), 12, theme::dim, true);
  int first = ((m.tm_wday - m.tm_mday) % 7 + 7) % 7, days = days_in(y, mon + 1);
  for (int d = 1; d <= days; d++) {
    int n = first + d - 1, cx = left + 23 * (n % 7), cy = 85 + 24 * (n / 7);
    bool today = d == m.tm_mday;
    if (today) c.circle(cx, cy, 10, theme::accent);
    middle(c, cx, cy + 5, strf("%d", d), 14, today ? theme::on_accent : theme::text, today);
  }
}
void face_duo(Canvas& c, const ClockInfo& i) {
  dial(c, i, 76, 113, 60);
  calendar(c, i.now);
  ClockInfo j = i;
  j.snoozed = false;  // the note is wider than the dial, it goes below both
  alarm_line(c, j, 203, 76);
  if (i.snoozed && !i.alarm.empty()) middle(c, 160, 236, tr("Power button: alarm off"), 14, theme::dim);
}
}  // namespace

const std::vector<ClockFace>& clock_faces() {
  static const std::vector<ClockFace> faces = {{"digital", "Digital"},   {"analog", "Analog"}, {"big", "Big digits"},
                                               {"rings", "Rings"},       {"day", "24 hours"},  {"duo", "Clock and calendar"}};
  return faces;
}

const std::vector<ClockFont>& clock_fonts() {
  static const std::vector<ClockFont> fonts = {{"inter", "Classic", ""},
                                               {"oswald", "Condensed", "clock-oswald.ttf"},
                                               {"nunito", "Rounded", "clock-nunito.ttf"},
                                               {"space", "Geometric", "clock-space.ttf"},
                                               {"orbitron", "Futuristic", "clock-orbitron.ttf"},
                                               {"serif", "Elegant", "clock-serif.ttf"},
                                               {"mono", "Machine", "clock-mono.ttf"}};
  return fonts;
}

void draw_clock(Canvas& c, const std::string& face, const ClockInfo& i) {
  std::string file;
  for (auto& f : clock_fonts()) if (i.font == f.code) file = f.file;
  c.clock_font(file);
  if (face == "analog") face_analog(c, i);
  else if (face == "big") face_big(c, i);
  else if (face == "rings") face_rings(c, i);
  else if (face == "day") face_day(c, i);
  else if (face == "duo") face_duo(c, i);
  else face_digital(c, i);
  if (i.battery_low) c.icon(Icon::Battery, 290, 12, 18, theme::bad);
}
