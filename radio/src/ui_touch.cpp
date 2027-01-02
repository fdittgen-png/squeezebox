// The Touch's building blocks: lists that follow the finger, a keyboard, a time setter. With the remote
// control in the hand the same lists get larger letters and a marked line.
#include "ui.h"

#include <algorithm>
#include <cmath>

#include "app.h"

namespace {
constexpr int W = Canvas::W, H = Canvas::H, kBar = 44, kView = H - kBar;
constexpr int kMenuZone = 52, kIndexZone = 40;
constexpr Color kDown{44, 46, 52};  // below a finger
}  // namespace

void draw_spinner(Canvas& c, int cx, int cy, int r) {
  int k = (int)(mono_ms() / 90 % 10);
  for (int i = 0; i < 10; i++) {
    double a = i * M_PI / 5;
    c.circle(cx + (int)lround(r * sin(a)), cy - (int)lround(r * cos(a)), std::max(3, r / 5), theme::text, 40 + 215 * ((i - k + 9) % 10 + 1) / 10);
  }
}

// ---- List ----
int ListScreen::row_height() const { return big_ ? 76 : 57; }
int ListScreen::span() const { return tiles && !big_ ? 0 : (int)rows.size() * row_height(); }
int ListScreen::row_at(int y) const {
  int i = (int)((y - kBar + pos_) / row_height());
  return y < kBar || i < 0 || i >= (int)rows.size() ? -1 : i;
}
bool ListScreen::has_menu(const Row& r) { return r.add || !r.acts.empty() || (r.play && r.ok); }
bool ListScreen::has_index() const { return sorted && !big_ && rows.size() > 24; }
void ListScreen::settle() {  // moves on after the finger has let go, and never beyond the ends
  int64_t now = mono_ms();
  double dt = std::min<int64_t>(now - moved_at_, 100) / 1000.0, end = std::max(0, span() - kView);
  moved_at_ = now;
  if (speed_ != 0) {
    pos_ += speed_ * dt;
    speed_ *= exp(-2.6 * dt);
    if (fabs(speed_) < 25) speed_ = 0;
  }
  if (pos_ < 0 || pos_ > end) { pos_ = pos_ < 0 ? 0 : end; speed_ = 0; }
}
void ListScreen::scroll_to_sel() {
  int h = row_height(), y = sel * h, room = sel > 0 && (sel + 1) < (int)rows.size() ? h / 2 : 0;
  if (y - room < pos_) pos_ = y - room;
  if (y + h + room > pos_ + kView) pos_ = y + h + room - kView;
  pos_ = std::max(0.0, std::min(pos_, (double)std::max(0, span() - kView)));
  speed_ = 0;
}
void ListScreen::select(int i) {
  sel = 0;
  pos_ = 0;
  move(i);
}
void ListScreen::move(int d) {
  if (rows.empty()) return;
  int n = (int)rows.size(), dir = d < 0 ? -1 : 1, old = sel;
  sel = std::min(n - 1, std::max(0, sel + d));
  while (rows[sel].heading && sel + dir >= 0 && sel + dir < n) sel += dir;
  if (rows[sel].heading) { dir = -dir; while (rows[sel].heading && sel + dir >= 0 && sel + dir < n) sel += dir; }
  if (old != sel) sel_time_ = mono_ms();
  scroll_to_sel();
}
void ListScreen::draw_row(Canvas& c, App& a, Row& r, int i, int y, int h) {
  int s = big_ ? 1 : 0;
  bool on = big_ && i == sel;
  if (r.heading) { c.text(18, y + h - 16, r.text, 16 + 4 * s, theme::accent, true, W - 40); return; }
  int full = has_index() ? W - 24 : W - 12;
  if (on) c.round_rect(6, y + 1, W - 12, h - 2, 10, theme::accent);
  else if (i == press_) c.round_rect(6, y + 1, full, h - 2, 10, kDown);
  else c.rect(18, y + h - 1, full - 24, 1, theme::panel);
  Color fg = on ? theme::on_accent : theme::text, sub = on ? theme::on_accent_dim : theme::dim;
  int x = 18;
  const Image* im = r.image.empty() || fabs(speed_) > 1500 ? nullptr : a.image(r.image, 44);
  if (im && *im) { c.image(*im, x + (44 - im->w) / 2, y + (h - im->h) / 2, 5); x += 58; }
  else if (r.icon != Icon::Count) { int z = big_ ? 34 : 28; c.icon(r.icon, x + (44 - z) / 2, y + (h - z) / 2, z, fg); x += 58; }
  int right = has_index() ? W - 38 : W - 20;
  if (has_menu(r) && !big_) { right -= 24; c.icon(Icon::More, right, y + (h - 24) / 2, 24, sub); right -= 12; }
  else if (r.arrow) { right -= 18; c.icon(Icon::Chevron, right, y + (h - 18) / 2, 18, sub); right -= 8; }
  if (r.check >= 0) {
    right -= 50;
    c.round_rect(right, y + h / 2 - 14, 50, 28, 14, r.check ? (on ? theme::on_accent : theme::accent) : theme::faint);
    c.circle(right + (r.check ? 36 : 14), y + h / 2, 11, r.check && on ? theme::accent : theme::text);
    right -= 12;
  }
  if (!r.value.empty()) { int px = 17 + 3 * s, w = std::min(180, c.text_width(r.value, px)); right -= w; c.text(right, y + h / 2 + 6, r.value, px, sub, false, w); right -= 12; }
  int w = right - x, px = 20 + 6 * s, py = 14 + 4 * s, base = r.sub.empty() ? y + h / 2 + 7 + s : y + h / 2 - (big_ ? 2 : 1);
  if (on) sliding_ |= c.marquee(x, base, r.text, px, fg, true, w, mono_ms() - sel_time_, Align::Left);
  else c.text(x, base, r.text, px, fg, false, w);
  if (!r.sub.empty()) c.text(x, base + 20 + 5 * s, r.sub, py, sub, false, w);
}
void ListScreen::draw_tiles(Canvas& c, App& a) {
  // The home screen. While something plays, its lower part shows what.
  NowPlaying n = a.now();
  bool strip = n.mode != Mode::None;
  int count = (int)rows.size(), cols = count > 8 ? 5 : count > 6 ? 4 : 3, lines = (count + cols - 1) / cols;
  int top = kBar + 2, room = H - top - (strip ? 62 : 8), gap = 8;
  int w = (W - 24 - (cols - 1) * gap) / cols, h = (room - (lines - 1) * gap) / std::max(1, lines);
  for (int i = 0; i < count; i++) {
    int x = 12 + i % cols * (w + gap), y = top + i / cols * (h + gap);
    Row& r = rows[i];
    c.round_rect(x, y, w, h, 12, a.pressed(x, y, w, h) ? theme::accent : theme::panel);
    Color fg = a.pressed(x, y, w, h) ? theme::on_accent : theme::text;
    int z = h > 90 ? 44 : 32, at = y + (h - z - 24) / 2;
    c.icon(r.icon, x + (w - z) / 2, at, z, a.pressed(x, y, w, h) ? theme::on_accent : theme::accent);
    c.text(x + 4, at + z + 20, r.text, c.text_width(r.text, 16) > w - 8 ? 14 : 16, fg, false, w - 8, Align::Center);
    a.hot(x, y, w, h, [this, i, &a] { choose(i, a); });
  }
  if (!strip) return;
  int y = H - 54;
  bool down = a.pressed(0, y, W - 72, 54);
  c.rect(0, y, W, 54, down ? kDown : theme::panel);
  const Image* im = a.image(n.image, 44);
  int x = 12;
  if (im && *im) { c.image(*im, x + (44 - im->w) / 2, y + 5 + (44 - im->h) / 2, 5); x += 56; }
  std::string l2 = n.line2.empty() ? n.source : n.line2;
  c.text(x, y + 24, n.title, 18, theme::text, true, W - 84 - x);
  c.text(x, y + 43, l2, 14, theme::dim, false, W - 84 - x);
  a.hot(0, y, W - 72, 54, [&a] { a.show_now(); });
  a.button(n.playing ? Icon::Pause : Icon::Play, W - 72, y, 72, 54, 28, theme::text, [&a] { a.toggle(); });
}
void ListScreen::draw_index(Canvas& c) {
  int n = (int)rows.size(), h = std::max(34, kView * kView / std::max(1, span())), y = kBar + (int)((kView - h) * pos_ / std::max(1, span() - kView));
  c.round_rect(W - 11, y, 7, h, 3, jump_ ? theme::accent : theme::faint);
  if (!jump_ || !n) return;
  std::string t = rows[std::min(n - 1, std::max(0, (int)((pos_ + 10) / row_height())))].text;
  size_t k = 1;
  while (k < t.size() && ((unsigned char)t[k] & 0xC0) == 0x80) k++;
  std::string first = t.substr(0, k);
  if (first.size() == 1) first[0] = (char)toupper((unsigned char)first[0]);
  c.round_rect(W - 130, H / 2 - 24, 80, 80, 14, theme::accent);
  c.text(W - 130, H / 2 + 34, first, 52, theme::on_accent, true, 80, Align::Center);
}
void ListScreen::draw(Canvas& c, App& a) {
  sliding_ = false;
  if (big_ != a.remote_view()) {  // keep the place when the size changes
    int first = (int)(pos_ / row_height());
    big_ = a.remote_view();
    pos_ = first * row_height();
    if (big_ && row_at(kBar + 10) >= 0 && (sel * row_height() < pos_ || (sel + 1) * row_height() > pos_ + kView)) { sel = first; move(0); }
  }
  if (tiles && !big_ && !rows.empty()) { draw_tiles(c, a); a.draw_bar(c, ""); return; }
  if (rows.empty()) {
    a.draw_bar(c, title);
    if (loading) { draw_spinner(c, W / 2, 150, 22); return; }
    auto l = c.wrap(error.empty() ? empty : error, 20, false, 400, 4);
    int y = 140 - (int)l.size() * 13;
    for (auto& s : l) { c.text(30, y, s, 20, theme::dim, false, W - 60, Align::Center); y += 27; }
    if (!error.empty() && retry) {
      c.round_rect(W / 2 - 90, y, 180, 48, 12, a.pressed(W / 2 - 90, y, 180, 48) ? theme::text : theme::accent);
      c.text(W / 2 - 90, y + 31, "Try again", 19, theme::on_accent, true, 180, Align::Center);
      a.hot(W / 2 - 90, y, 180, 48, [this] { error.clear(); loading = true; auto f = retry; f(); });
    }
    return;
  }
  settle();
  sliding_ = speed_ != 0;
  int h = row_height(), n = (int)rows.size();
  c.set_clip(0, kBar, W, kView);
  for (int i = std::max(0, (int)(pos_ / h)); i < n && i * h < pos_ + kView; i++) draw_row(c, a, rows[i], i, kBar + (int)lrint(i * h - pos_), h);
  if (has_index()) draw_index(c);
  else if (span() > kView) {
    int b = std::max(24, kView * kView / span());
    c.round_rect(W - 5, kBar + (int)((kView - b) * pos_ / (span() - kView)), 3, b, 1, theme::faint);
  }
  c.no_clip();
  a.draw_bar(c, title);
  if (more && !loading && pos_ + kView > span() - 20 * h) { auto f = more; more = nullptr; f(); }
}
void ListScreen::choose(int i, App& a) {
  if (i < 0 || i >= (int)rows.size()) return;
  auto keep = shared_from_this();
  Row r = rows[i];  // a copy: the action may replace the list
  if (r.heading) return;
  sel = i;
  if (r.ok) r.ok();
  else if (r.play) r.play();
  (void)a;
}
bool ListScreen::event(const Event& e, App& a) {
  auto keep = shared_from_this();
  if (e.touch()) {
    if (rows.empty() || (tiles && !big_)) return true;
    switch (e.type) {
      case Event::Down:
        jump_ = has_index() && e.x >= W - kIndexZone && e.y >= kBar;
        press_ = jump_ || speed_ != 0 ? -1 : row_at(e.y);  // a finger on a moving list only stops it
        speed_ = 0;
        if (!jump_) break;
        [[fallthrough]];
      case Event::Drag:
        press_ = e.type == Event::Drag ? -1 : press_;
        moved_at_ = mono_ms();
        if (jump_) pos_ = std::max(0.0, std::min(1.0, (e.y - kBar - 17.0) / (kView - 34))) * std::max(0, span() - kView);
        else pos_ -= e.dy;
        break;
      case Event::Tap: {
        int i = press_;
        press_ = -1;
        if (i < 0) break;
        if (has_menu(rows[i]) && e.x >= W - (has_index() ? kIndexZone : 0) - kMenuZone) { sel = i; Row r = rows[i]; a.row_menu(r); }
        else choose(i, a);
        break;
      }
      case Event::Long: {
        int i = press_;
        press_ = -1;
        if (i >= 0 && has_menu(rows[i])) { sel = i; Row r = rows[i]; a.row_menu(r); }
        break;
      }
      case Event::Up:
        press_ = -1;
        if (!jump_ && std::abs(e.dy) > 80) { speed_ = std::max(-3500, std::min(3500, -e.dy)); moved_at_ = mono_ms(); }
        jump_ = false;
        break;
      default: break;
    }
    return true;
  }
  Key k = e.key;
  if (e.type == Event::Hold && (k == Key::Right || k == Key::Add) && !rows.empty() && has_menu(rows[sel])) { Row r = rows[sel]; a.row_menu(r); return true; }
  if (e.type != Event::Click) return false;
  if (rows.empty()) {
    if ((k == Key::Ok || k == Key::Right) && !loading && retry) { error.clear(); loading = true; auto f = retry; f(); return true; }
    return k == Key::Ok || k == Key::Right;
  }
  Row r = rows[std::min((size_t)sel, rows.size() - 1)];
  if (k == Key::Ok || k == Key::Right) { choose(sel, a); return true; }
  if (k == Key::Play && (r.play || (r.ok && !r.arrow && r.check < 0))) { if (r.play) r.play(); else r.ok(); return true; }
  if (k == Key::Add && r.add) { r.add(); return true; }
  if (k == Key::Up || k == Key::Down) { move(k == Key::Up ? -1 : 1); return true; }
  return false;
}

// ---- Text ----
namespace {
struct KeyRows { const char* r[3]; };
const KeyRows kQwerty{{"qwertyuiop", "asdfghjkl", "zxcvbnm"}}, kQwertz{{"qwertzuiop", "asdfghjkl", "yxcvbnm"}}, kAzerty{{"azertyuiop", "qsdfghjklm", "wxcvbn"}};
const KeyRows kSigns[2] = {{{"1234567890", "@#&_-+()/", ".,?!:;'\""}}, {{"[]{}<>^~`|", "$%*=\\\u20ac\u00a3\u00a7\u00b0", ".,?!:;'\""}}};
std::vector<std::string> letters(const std::string& s) {
  std::vector<std::string> v;
  for (size_t i = 0; i < s.size();) {
    size_t k = i + 1;
    while (k < s.size() && ((unsigned char)s[k] & 0xC0) == 0x80) k++;
    v.push_back(s.substr(i, k - i));
    i = k;
  }
  return v;
}
std::string upper(std::string s) {
  if (s.size() == 1) s[0] = (char)toupper((unsigned char)s[0]);
  else if (s.size() == 2 && (unsigned char)s[0] == 0xC3 && (unsigned char)s[1] >= 0xA0 && (unsigned char)s[1] != 0xB7) s[1] = (char)(s[1] - 0x20);
  return s;
}
}  // namespace
TextScreen::TextScreen(std::string t, bool full, std::string start, std::function<void(std::string)> done)
    : title_(std::move(t)), text_(std::move(start)), full_(full), done_(std::move(done)) {}
void TextScreen::type(const std::string& s) {
  if (text_.size() < 64) text_ += s;
  if (!lock_) shift_ = false;
}
void TextScreen::del() {
  tap_key_ = Key::None;
  while (!text_.empty()) { unsigned char c = text_.back(); text_.pop_back(); if ((c & 0xC0) != 0x80) break; }
}
void TextScreen::finish() { auto f = done_; std::string t = text_; f(t); }
void TextScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  bool typing = tap_key_ != Key::None && mono_ms() - tap_at_ < 1200;
  auto field = [&](int y, int h, int px) {
    c.round_rect(8, y, W - 16, h, 8, theme::panel);
    std::string shown = text_;
    while (c.text_width(shown, px) > W - 60) { shown.erase(0, 1); while (!shown.empty() && ((unsigned char)shown[0] & 0xC0) == 0x80) shown.erase(0, 1); }
    int w = c.text(20, y + h / 2 + px / 3, shown, px, theme::text);
    if (typing) c.rect(20, y + h - 6, w, 2, theme::accent);
    else if (mono_ms() / 500 % 2 == 0) c.rect(22 + w, y + 7, 2, h - 14, theme::accent);
  };
  if (a.remote_view()) {  // typing with the number keys, as on a telephone
    field(58, 60, 32);
    static const char* t[] = {"1  . , - &", "2  a b c", "3  d e f", "4  g h i", "5  j k l", "6  m n o", "7  p q r s", "8  t u v", "9  w x y z"};
    for (int i = 0; i < 9; i++) c.text(40 + i % 3 * 145, 150 + i / 3 * 27, t[i], 19, theme::dim);
    c.text(12, 250, full_ ? "0: space and 0   Shuffle: ABC   Left: delete   Play: done" : "0: space   Left: delete   Play: done", 17, theme::accent, true, W - 24, Align::Center);
    if (shift_) c.icon(Icon::Shift, W - 40, 68, 24, theme::accent);
    return;
  }
  field(48, 36, 22);
  // Four rows of keys fill the rest. The lowest one is taller: the panel is least exact at its edge.
  static const int y0 = 88, kh = 45, kw = W / 10;
  auto cap = [&](int x, int y, int w, int h, const std::string& s, Color bg, std::function<void()> f) {
    bool down = a.pressed(x, y, w, h);
    c.round_rect(x + 2, y + 2, w - 4, std::min(h, 47) - 4, 7, down ? theme::accent : bg);
    if (!s.empty()) c.text(x + 2, y + 30, s, s.size() > 4 ? 16 : 22, down ? theme::on_accent : theme::text, false, w - 4, Align::Center);
    a.hot(x, y, w, h, std::move(f));
  };
  std::string cc = a.store().get("country", "DE");
  const KeyRows& k = page_ ? kSigns[page_ - 1] : cc == "DE" || cc == "AT" || cc == "CH" || cc == "LU" ? kQwertz : cc == "FR" || cc == "BE" ? kAzerty : kQwerty;
  for (int r = 0; r < 3; r++) {
    auto v = letters(k.r[r]);
    int side = r == 2 ? kw * 3 / 2 : 0, x = side ? side + (W - 2 * side - (int)v.size() * kw) / 2 : (W - (int)v.size() * kw) / 2, y = y0 + r * kh;
    int wide = r == 2 && page_ ? (W - 2 * side) / (int)v.size() : kw;
    if (r == 2 && page_) x = side;
    for (auto& s0 : v) {
      std::string s = shift_ && !page_ ? upper(s0) : s0;
      cap(x, y, wide, kh, s, theme::line, [this, s] { type(s); });
      x += wide;
    }
  }
  int y = y0 + 2 * kh;
  cap(0, y, 66, kh, page_ == 1 ? "[ ] {" : page_ ? "123" : "", theme::panel, [this] {
    if (page_) { page_ = 3 - page_; return; }
    int64_t now = mono_ms();
    lock_ = shift_ && !lock_ && now - shift_at_ < 400;  // twice in a row stays on
    shift_ = lock_ || !shift_;
    shift_at_ = now;
  });
  if (!page_) c.icon(Icon::Shift, 21, y + 10, 24, lock_ ? theme::accent : shift_ ? theme::text : theme::faint);
  cap(W - 66, y, 66, kh, "", theme::panel, [this] { del(); });
  c.icon(Icon::Delete, W - 46, y + 10, 25, theme::text);
  y += kh;
  int low = H - y;
  cap(0, y, 84, low, page_ ? "abc" : "123", theme::panel, [this] { page_ = page_ ? 0 : 1; });
  int x = 84;
  if (!page_ && (cc == "DE" || cc == "AT" || cc == "CH"))
    for (const char* s : {"ä", "ö", "ü"}) { std::string u = shift_ ? upper(s) : s; cap(x, y, 40, low, u, theme::line, [this, u] { type(u); }); x += 40; }
  else if (!page_ && (cc == "FR" || cc == "BE"))
    for (const char* s : {"é", "è", "ç"}) { std::string u = shift_ ? upper(s) : s; cap(x, y, 40, low, u, theme::line, [this, u] { type(u); }); x += 40; }
  else for (const char* s : {"-", "."}) { std::string u = s; cap(x, y, 44, low, u, theme::line, [this, u] { type(u); }); x += 44; }
  cap(x, y, W - 100 - x, low, "space", theme::line, [this] { type(" "); });
  c.round_rect(W - 98, y + 2, 96, 43, 7, a.pressed(W - 100, y, 100, low) ? theme::text : theme::accent);
  c.icon(Icon::Check, W - 63, y + 11, 26, theme::on_accent);
  a.hot(W - 100, y, 100, low, [this] { finish(); });
}
bool TextScreen::event(const Event& e, App& a) {
  (void)a;
  if (e.touch()) return true;
  if (e.type == Event::Hold && e.key == Key::Left) { text_.clear(); return true; }
  if (e.type != Event::Click) return e.key >= Key::D0 && e.key <= Key::D9;
  if (e.key >= Key::D0 && e.key <= Key::D9) {
    static const char* t[] = {" 0", ".,-&1@!?_/:'", "abc2äà", "def3éè", "ghi4", "jkl5", "mno6ö", "pqrs7ß", "tuv8ü", "wxyz9"};
    auto v = letters(t[(int)e.key - (int)Key::D0]);
    int64_t now = mono_ms();
    if (e.key == tap_key_ && now - tap_at_ < 1200) { del(); tap_n_++; }
    else { tap_n_ = 0; }
    std::string s = v[tap_n_ % v.size()];
    bool sh = shift_, lk = lock_;
    lock_ = true;  // the case holds while the key is pressed again
    type(sh ? upper(s) : s);
    lock_ = lk;
    tap_key_ = e.key;
    tap_at_ = now;
    return true;
  }
  switch (e.key) {
    case Key::Shuffle: if (full_) { shift_ = lock_ = !shift_; } return true;
    case Key::Right: tap_key_ = Key::None; return true;
    case Key::Left: case Key::Back: if (text_.empty()) return false; del(); return true;
    case Key::Play: case Key::Ok: finish(); return true;
    case Key::Up: case Key::Down: return true;
    default: return false;
  }
}

// ---- Time ----
void TimeScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  bool rem = a.remote_view();
  for (int f = 0; f < 2; f++) {
    int x = f ? 190 : 24;
    bool on = rem && f == field_;
    c.round_rect(x, 104, 130, 72, 12, on ? theme::accent : theme::panel);
    c.text(x, 158, strf("%02d", f ? min_ % 60 : min_ / 60), 56, on ? theme::on_accent : theme::text, true, 130, Align::Center);
    for (int up = 0; up < 2; up++) {
      int y = up ? 50 : 180, d = up ? 1 : -1;
      if (rem) continue;
      c.round_rect(x, y + (up ? 0 : 2), 130, 50, 12, a.pressed(x, y, 130, 52) ? theme::accent : theme::line);
      c.icon(up ? Icon::Plus : Icon::Minus, x + 53, y + 13 + (up ? 0 : 2), 24, theme::text);
      auto step = [this, f, d](int by) {
        int h = min_ / 60, m = min_ % 60;
        if (f) m = ((m + d * by) % 60 + 60) % 60; else h = ((h + d * by) % 24 + 24) % 24;
        min_ = h * 60 + m;
      };
      a.hot(x, y, 130, up ? 52 : H - y, [this, step, f] { step(f && min_ % 5 == 0 ? 5 : 1); });
    }
  }
  c.text(154, 154, ":", 48, theme::text, true, 36, Align::Center);
  c.round_rect(346, 104, 110, 72, 12, a.pressed(346, 104, 110, 72) ? theme::text : theme::accent);
  c.icon(Icon::Check, 383, 122, 36, theme::on_accent);
  auto done = [this] { auto f = done_; int m = min_; f(m); };
  a.hot(346, 90, 134, 100, done);
  if (rem) c.text(12, 230, "Type the time with the number keys. Play: done", 18, theme::dim, false, W - 24, Align::Center);
}
bool TimeScreen::event(const Event& e, App& a) {
  (void)a;
  if (e.touch()) {
    // Holding a button counts on in single minutes, which a tap skips at every fifth
    if (e.type == Event::Long && e.y >= 40 && (e.y < 104 || e.y > 176) && e.x >= 190 && e.x < 320) { int m = min_ % 60 + (e.y < 104 ? 1 : -1); min_ = min_ / 60 * 60 + (m + 60) % 60; }
    return true;
  }
  if (e.type != Event::Click) return e.key >= Key::D0 && e.key <= Key::D9;
  if (e.key >= Key::D0 && e.key <= Key::D9) {  // 0 7 3 0
    int d = (int)e.key - (int)Key::D0, h = min_ / 60, m = min_ % 60;
    int n = field_ * 2 + digits_;
    if (n == 0) { h = d > 2 ? d : d * 10; if (d > 2) { field_ = 1; digits_ = 0; } else digits_ = 1; }
    else if (n == 1) { h = std::min(23, h / 10 * 10 + d); field_ = 1; digits_ = 0; }
    else if (n == 2) { m = std::min(5, d) * 10; digits_ = 1; }
    else { m = m / 10 * 10 + d; digits_ = 0; field_ = 0; }
    min_ = h * 60 + m;
    return true;
  }
  int d = e.key == Key::Up ? 1 : e.key == Key::Down ? -1 : 0;
  if (d) {
    int h = min_ / 60, m = min_ % 60;
    if (field_) m = ((m + d) % 60 + 60) % 60; else h = ((h + d) % 24 + 24) % 24;
    min_ = h * 60 + m;
    digits_ = 0;
    return true;
  }
  if (e.key == Key::Play || (e.key == Key::Right && field_)) { auto f = done_; int m = min_; f(m); return true; }
  if (e.key == Key::Right) { field_ = 1; digits_ = 0; return true; }
  if (e.key == Key::Left && field_) { field_ = 0; digits_ = 0; return true; }
  return false;
}

// ---- Note ----
void NoteScreen::draw(Canvas& c, App& a) {
  a.draw_bar(c, title_);
  if (busy) draw_spinner(c, W / 2, 92, 18);
  else c.icon(icon_, W / 2 - 22, 60, 44, theme::accent);
  auto l = c.wrap(body_, 19, false, W - 60, 4);
  int y = 134;
  for (auto& s : l) { c.text(24, y, s, 19, theme::text, false, W - 48, Align::Center); y += 25; }
  if (hint_.empty()) return;
  bool down = a.pressed(W / 2 - 90, 208, 180, 64);
  c.round_rect(W / 2 - 90, 212, 180, 48, 12, down ? theme::text : theme::accent);
  c.text(W / 2 - 90, 243, hint_, 20, theme::on_accent, true, 180, Align::Center);
  a.hot(W / 2 - 90, 208, 180, 64, [this, &a] { if (ok_) { auto f = ok_; f(); } else a.back(); });
}
bool NoteScreen::event(const Event& e, App& a) {
  if (e.touch()) return true;
  if (e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Right || e.key == Key::Play)) {
    if (busy) return true;
    if (ok_) { auto f = ok_; f(); } else a.back();
    return true;
  }
  return busy && (e.key == Key::Back || e.key == Key::Left);
}
