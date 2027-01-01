#include "ui.h"

#include <algorithm>
#include <cmath>

#include "app.h"

namespace {
constexpr int kBar = 34, kRow = 41, kRows = 5;
}
void draw_spinner(Canvas& c, int cx, int cy, int r) {
  int k = (int)(mono_ms() / 90 % 10);
  for (int i = 0; i < 10; i++) {
    double a = i * M_PI / 5;
    c.circle(cx + (int)lround(r * sin(a)), cy - (int)lround(r * cos(a)), 3, theme::text, 40 + 215 * ((i - k + 9) % 10 + 1) / 10);
  }
}

// ---- List ----
void ListScreen::select(int i) { sel = 0; top = 0; move(i); }
void ListScreen::move(int d) {
  if (rows.empty()) return;
  int n = (int)rows.size(), dir = d < 0 ? -1 : 1, old = sel;
  sel = std::min(n - 1, std::max(0, sel + d));
  while (rows[sel].heading && sel + dir >= 0 && sel + dir < n) sel += dir;
  if (rows[sel].heading) { dir = -dir; while (rows[sel].heading && sel + dir >= 0 && sel + dir < n) sel += dir; }
  if (sel < top + (sel > 0)) top = std::max(0, sel - 1);
  if (sel > top + kRows - 1 - (sel < n - 1)) top = sel - kRows + 1 + (sel < n - 1);
  top = std::max(0, std::min(top, std::max(0, n - kRows)));
  if (old != sel) sel_time_ = mono_ms();
  if (more && !loading && sel > n - 20) { auto f = more; more = nullptr; f(); }
}
void ListScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title);
  sliding_ = false;
  if (rows.empty()) {
    if (loading) { draw_spinner(c, 160, 136, 16); return; }
    auto l = c.wrap(tr(error.empty() ? empty : error), 17, false, 270, 4);
    int y = 130 - (int)l.size() * 11;
    for (auto& s : l) { c.text(20, y, s, 17, theme::dim, false, 280, Align::Center); y += 23; }
    if (!error.empty() && retry) c.text(20, y + 14, tr("Press to try again"), 15, theme::accent, true, 280, Align::Center);
    return;
  }
  for (int i = 0; i < kRows && top + i < (int)rows.size(); i++) {
    Row& r = rows[top + i];
    int y = kBar + i * kRow;
    bool on = top + i == sel;
    if (r.heading) { c.text(14, y + 28, r.text, 14, theme::accent, true, 290); continue; }
    if (on) c.round_rect(4, y + 1, 306, kRow - 2, 9, theme::accent);
    Color fg = on ? theme::on_accent : theme::text, sub = on ? theme::on_accent_dim : theme::dim;
    int x = 14;
    const Image* im = r.image.empty() ? nullptr : a.image(r.image, 32);
    if (im && *im) { c.image(*im, x + (32 - im->w) / 2, y + (kRow - im->h) / 2, 5); x += 42; }
    else if (r.icon != Icon::Count) { c.icon(r.icon, x + 4, y + 9, 23, fg); x += 42; }
    int right = 302;
    if (r.arrow) { right -= 14; c.icon(Icon::Chevron, right, y + 13, 15, sub); right -= 6; }
    if (r.check >= 0) {
      right -= 34;
      c.round_rect(right, y + 11, 34, 19, 10, r.check ? (on ? theme::on_accent : theme::accent) : theme::faint);
      c.circle(right + (r.check ? 24 : 10), y + 20, 7, r.check && on ? theme::accent : theme::text);
      right -= 8;
    }
    if (r.mark) { right -= 24; c.icon(Icon::Check, right, y + 9, 23, on ? fg : theme::accent); right -= 6; }
    if (r.slide && c.text_width(r.value, 15) > 122) {
      right -= 122;
      if (on) sliding_ |= c.marquee(right, y + 26, r.value, 15, sub, false, 122, mono_ms() - sel_time_, Align::Left);
      else c.text(right, y + 26, r.value, 15, sub, false, 122);
      right -= 8;
    } else if (!r.value.empty()) { 
      // The name of the row comes first; the value gets what is left
      int w = std::min(std::clamp(right - x - 10 - c.text_width(r.text, 18, on), 50, 170), c.text_width(r.value, 15));
      right -= w;
      c.text(right, y + 26, r.value, 15, sub, false, w);
      right -= 8;
    }
    int w = right - x;
    int base = r.sub.empty() ? y + 27 : y + 19;
    if (on) sliding_ |= c.marquee(x, base, r.text, 18, fg, true, w, mono_ms() - sel_time_, Align::Left);
    else c.text(x, base, r.text, 18, fg, false, w);
    if (!r.sub.empty()) c.text(x, y + 35, r.sub, 14, sub, false, w);
  }
  int n = (int)rows.size();
  if (n > kRows) {
    int h = std::max(18, kRows * kRow * kRows / n), y = kBar + (kRows * kRow - h) * top / (n - kRows);
    c.round_rect(313, y, 4, h, 2, theme::dim);
  }
}
bool ListScreen::event(const Event& e, App& a) {
  Key k = e.key;
  if (e.type == Event::Turn) {
    int d = e.delta;
    if ((int)rows.size() > 30 && std::abs(d) > 1) d *= 3;  // spinning the knob crosses long lists quickly
    move(d);
    return true;
  }
  if (rows.empty()) {
    if (e.type == Event::Click && (k == Key::Ok || k == Key::Right) && !loading && retry) { error.clear(); loading = true; retry(); return true; }
    return e.type == Event::Click && k == Key::Ok;
  }
  Row r = rows[std::min((size_t)sel, rows.size() - 1)];  // a copy: the action may replace the list
  if (e.type == Event::Click && (k == Key::Ok || k == Key::Right)) { if (r.ok) r.ok(); else if (r.play) r.play(); return true; }
  if (e.type == Event::Click && k == Key::Play && (r.play || (r.ok && !r.arrow && r.check < 0))) { if (r.play) r.play(); else r.ok(); return true; }
  if (e.type == Event::Click && k == Key::Add && r.add) { r.add(); return true; }
  if (e.type == Event::Click && k == Key::Up) { move(-1); return true; }
  if (e.type == Event::Click && k == Key::Down) { move(1); return true; }
  (void)a;
  return false;
}

// ---- Text ----
static const char* kDone = "\x01";
static const char* kDel = "\x02";
TextScreen::TextScreen(std::string t, bool full, std::string start, std::function<void(std::string)> done)
    : title_(std::move(t)), text_(std::move(start)), full_(full), done_(std::move(done)) {
  auto run = [&](const std::string& s) { jump_.push_back((int)keys_.size()); for (char c : s) keys_.push_back(std::string(1, c)); };
  keys_ = {kDone, kDel};
  if (full) { run("abcdefghijklmnopqrstuvwxyz"); run("ABCDEFGHIJKLMNOPQRSTUVWXYZ"); run("0123456789"); run(" .,-_!?@#$%&*+=/\\:;'\"()[]{}<>^~`|"); }
  else { run("abcdefghijklmnopqrstuvwxyz"); run("0123456789"); jump_.push_back((int)keys_.size()); for (const char* s : {" ", ".", "-", "&", "ä", "ö", "ü", "é", "è", "à", "ç"}) keys_.push_back(s); }
}
void TextScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  c.round_rect(12, 48, 296, 44, 8, theme::panel);
  std::string shown = text_;
  while (c.text_width(shown, 22) > 268) shown.erase(0, 1);
  while (!shown.empty() && ((unsigned char)shown[0] & 0xC0) == 0x80) shown.erase(0, 1);
  int w = c.text(22, 78, shown, 22, theme::text);
  if (mono_ms() / 500 % 2 == 0) c.rect(24 + w, 58, 2, 24, theme::accent);
  int n = (int)keys_.size();
  c.round_rect(138, 106, 44, 52, 10, theme::accent);
  for (int d = -4; d <= 4; d++) {
    int i = ((pos_ + d) % n + n) % n, x = 160 + d * 40 - (d < 0 ? 4 : d > 0 ? -4 : 0);
    Color col = d ? (std::abs(d) > 2 ? theme::faint : theme::dim) : theme::on_accent;
    if (keys_[i] == kDone) c.icon(Icon::Check, x - 12, 120, 24, col);
    else if (keys_[i] == kDel) c.icon(Icon::Delete, x - 12, 120, 24, col);
    else if (keys_[i] == " ") c.text(x - 20, 138, tr("space"), d ? 12 : 14, col, false, 40, Align::Center);
    else c.text(x - 20, 142, keys_[i], d ? 24 : 30, col, !d, 40, Align::Center);
  }
  const char* names[] = {"abc", full_ ? "ABC" : "123", full_ ? "123" : tr("more"), "#@!"};
  for (size_t i = 0; i < jump_.size(); i++) {
    int x = 22 + (int)i * 72;
    c.round_rect(x, 172, 20, 20, 5, theme::line);
    c.text(x, 187, std::to_string(i + 1), 13, theme::text, true, 20, Align::Center);
    c.text(x + 26, 187, names[i], 14, theme::dim);
  }
  c.text(12, 222, tr("Press: enter   Back: delete   Play: done"), 14, theme::faint, false, 296, Align::Center);
}
bool TextScreen::event(const Event& e, App& a) {
  int n = (int)keys_.size();
  if (e.type == Event::Turn) { pos_ = ((pos_ + e.delta) % n + n) % n; return true; }
  auto del = [&] { while (!text_.empty()) { unsigned char c = text_.back(); text_.pop_back(); if ((c & 0xC0) != 0x80) break; } };
  auto finish = [&] { auto f = done_; std::string t = text_; f(t); };
  if (e.key >= Key::Preset1 && e.key <= Key::Preset6) {
    size_t i = (size_t)((int)e.key - (int)Key::Preset1);
    if (e.type == Event::Press && i < jump_.size()) pos_ = jump_[i];
    return true;
  }
  if (e.type == Event::Hold && e.key == Key::Back) { text_.clear(); return true; }
  if (e.type != Event::Click) return false;
  if (e.key >= Key::D0 && e.key <= Key::D9) { text_ += (char)('0' + (int)e.key - (int)Key::D0); return true; }
  switch (e.key) {
    case Key::Ok: case Key::Right:
      if (keys_[pos_] == kDone) finish();
      else if (keys_[pos_] == kDel) del();
      else if (text_.size() < 64) text_ += keys_[pos_];
      return true;
    case Key::Up: pos_ = (pos_ + n - 1) % n; return true;
    case Key::Down: pos_ = (pos_ + 1) % n; return true;
    case Key::Back: case Key::Left: if (text_.empty()) return false; del(); return true;
    case Key::Play: finish(); return true;
    default: (void)a; return false;
  }
}

// ---- Time ----
void TimeScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  for (int f = 0; f < 2; f++) {
    int x = f ? 170 : 42;
    c.round_rect(x, 78, 108, 84, 12, f == field_ ? theme::accent : theme::panel);
    c.text(x, 140, strf("%02d", f ? min_ % 60 : min_ / 60), 56, f == field_ ? theme::on_accent : theme::text, true, 108, Align::Center);
  }
  c.text(150, 136, ":", 48, theme::text, true, 20, Align::Center);
  c.text(12, 210, field_ ? tr("Turn: minutes   Press: done") : tr("Turn: hours   Press: minutes"), 15, theme::dim, false, 296, Align::Center);
}
bool TimeScreen::event(const Event& e, App& a) {
  int d = e.type == Event::Turn ? e.delta : e.type == Event::Click && e.key == Key::Up ? 1 : e.type == Event::Click && e.key == Key::Down ? -1 : 0;
  if (d) {
    int h = min_ / 60, m = min_ % 60;
    if (field_) m = ((m + d) % 60 + 60) % 60;
    else h = ((h + d) % 24 + 24) % 24;
    min_ = h * 60 + m;
    return true;
  }
  if (e.type != Event::Click) return false;
  if (e.key == Key::Ok || e.key == Key::Right || e.key == Key::Play) { if (field_++) { field_ = 1; auto f = done_; f(min_); } return true; }
  if (e.key == Key::Back && field_) { field_ = 0; return true; }
  (void)a;
  return false;
}

// ---- Note ----
void NoteScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  if (busy) draw_spinner(c, 160, 80, 14);
  else c.icon(icon_, 142, 52, 36, theme::accent);
  auto l = c.wrap(body_, 16, false, 284, 6);
  int y = 118;
  for (auto& s : l) { c.text(18, y, s, 16, theme::text, false, 284, Align::Center); y += 21; }
  if (!hint_.empty()) c.text(18, 230, tr("Press: ") + lower(hint_) + (ok_ ? tr("   Back: cancel") : ""), 15, theme::accent, true, 284, Align::Center);
}
bool NoteScreen::event(const Event& e, App& a) {
  if (e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Play)) {
    if (busy) return true;
    if (ok_) { auto f = ok_; f(); } else a.back();
    return true;
  }
  return busy && e.key == Key::Back;
}
