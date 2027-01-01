#include "gfx.h"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <fcntl.h>
#include <linux/fb.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include <ft2build.h>
#include FT_FREETYPE_H
#include FT_OUTLINE_H

#define STB_IMAGE_IMPLEMENTATION
#define STBI_NO_STDIO
#define STBI_NO_HDR
#define STBI_NO_LINEAR
#define STBI_NO_TGA
#define STBI_NO_PSD
#define STBI_NO_PIC
#define STBI_NO_PNM
#define STBI_NO_SIMD
#define STBI_MAX_DIMENSIONS 2600
#define STB_IMAGE_STATIC
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function"
#include "stb_image.h"
#pragma GCC diagnostic pop

Image Image::decode(const std::string& d, int max_w, int max_h) {
  Image out;
  int w, h, n;
  const uint8_t* p = (const uint8_t*)d.data();
  // Decoding needs width * height * 4 bytes, for a progressive JPEG twice that, and there are 64 MB on the Radio, 128 MB on the Touch.
  const int most = device::kTouch ? 2300 : 1500;
  if (!stbi_info_from_memory(p, (int)d.size(), &w, &h, &n) || w < 1 || h < 1 || (int64_t)w * h > most * most) return out;
  uint8_t* px = stbi_load_from_memory(p, (int)d.size(), &w, &h, &n, 4);
  if (!px) return out;
  out = scale(px, w, h, max_w, max_h);
  stbi_image_free(px);
  return out;
}
Image Image::scale(const uint8_t* px, int w, int h, int max_w, int max_h) {
  Image out;
  double s = std::min((double)max_w / w, (double)max_h / h);
  out.w = std::max(1, (int)lround(w * s));
  out.h = std::max(1, (int)lround(h * s));
  out.rgba.resize((size_t)out.w * out.h * 4);
  // Area average when shrinking, nearest neighbours blended when growing.
  for (int y = 0; y < out.h; y++)
    for (int x = 0; x < out.w; x++) {
      int x0 = x * w / out.w, x1 = std::max(x0 + 1, (x + 1) * w / out.w), y0 = y * h / out.h, y1 = std::max(y0 + 1, (y + 1) * h / out.h);
      uint32_t c[4] = {}, k = 0;
      for (int j = y0; j < y1; j++)
        for (int i = x0; i < x1; i++, k++) {
          const uint8_t* q = px + ((size_t)j * w + i) * 4;
          for (int e = 0; e < 3; e++) c[e] += q[e] * q[3] / 255;
          c[3] += q[3];
        }
      uint8_t* o = &out.rgba[((size_t)y * out.w + x) * 4];
      uint32_t a = c[3] / k;
      for (int e = 0; e < 3; e++) o[e] = (uint8_t)(a ? std::min<uint32_t>(255, c[e] * 255 / k / a) : 0);
      o[3] = (uint8_t)a;
    }
  return out;
}

namespace theme {
Color bg{0, 0, 0}, panel{26, 27, 30}, line{48, 50, 55}, text{255, 255, 255}, dim{165, 170, 178}, faint{105, 110, 118},
    accent{255, 176, 32}, on_accent{20, 14, 0}, on_accent_dim{70, 48, 4}, bad{255, 92, 80}, good{90, 210, 130};
void use(const std::string& code) {
  const auto& all = themes();
  const Theme* t = &all[0];
  for (auto& x : all) if (code == x.code) t = &x;
  bg = t->bg; panel = t->panel; line = t->line; text = t->text; dim = t->dim; faint = t->faint;
  accent = t->accent; on_accent = t->on_accent; on_accent_dim = t->on_accent_dim; bad = t->bad; good = t->good;
}
}  // namespace theme

const std::vector<Theme>& themes() {
  static const std::vector<Theme> all = {
      {"black", "Black", {0, 0, 0}, {26, 27, 30}, {48, 50, 55}, {255, 255, 255}, {165, 170, 178}, {105, 110, 118}, {255, 176, 32}, {20, 14, 0}, {70, 48, 4}, {255, 92, 80}, {90, 210, 130}},
      {"light", "Light", {246, 246, 243}, {226, 228, 232}, {196, 199, 206}, {18, 20, 24}, {72, 78, 88}, {112, 118, 128}, {150, 78, 0}, {255, 255, 255}, {255, 244, 224}, {190, 40, 30}, {20, 120, 60}},
      {"blue", "Blue", {8, 22, 46}, {18, 40, 76}, {40, 66, 108}, {240, 246, 255}, {160, 184, 214}, {110, 134, 164}, {110, 190, 255}, {6, 18, 38}, {22, 50, 86}, {255, 120, 100}, {120, 230, 160}},
      {"green", "Green", {6, 30, 18}, {18, 52, 34}, {42, 76, 56}, {240, 255, 244}, {164, 200, 176}, {110, 140, 122}, {120, 226, 140}, {6, 30, 14}, {22, 64, 34}, {255, 120, 100}, {150, 240, 170}},
  };
  return all;
}

struct Canvas::Fonts {
  FT_Library lib = nullptr;
  FT_Face face[2]{}, fall[2]{};
  FT_Face clock = nullptr;
  std::string dir, clock_file;
  int px[5]{};
  ~Fonts() { if (lib) FT_Done_FreeType(lib); }
};
Canvas::Canvas() : px_(W * H), f_(new Fonts) {}
Canvas::~Canvas() {}
bool Canvas::load_fonts(const std::string& dir) {
  if (FT_Init_FreeType(&f_->lib)) return false;
  f_->dir = dir;
  bool ok = !FT_New_Face(f_->lib, (dir + "/Inter-Regular.ttf").c_str(), 0, &f_->face[0]) &&
            !FT_New_Face(f_->lib, (dir + "/Inter-SemiBold.ttf").c_str(), 0, &f_->face[1]);
  // Letters Inter does not have (Arabic, Hebrew, ...) come from the font of the original firmware.
  FT_New_Face(f_->lib, "/usr/share/jive/fonts/FreeSans.ttf", 0, &f_->fall[0]);
  FT_New_Face(f_->lib, "/usr/share/jive/fonts/FreeSansBold.ttf", 0, &f_->fall[1]);
  return ok;
}
bool Canvas::clock_font(const std::string& file) {
  if (file == f_->clock_file) return f_->clock || file.empty();
  if (f_->clock) FT_Done_Face(f_->clock);
  f_->clock = nullptr;
  f_->clock_file = file;
  f_->px[4] = 0;
  for (auto it = cache_.begin(); it != cache_.end();) {
    if ((it->first & 3) == kClock) { cache_bytes_ -= it->second.a.size() + 100; it = cache_.erase(it); }
    else ++it;
  }
  return file.empty() || !FT_New_Face(f_->lib, (f_->dir + "/" + file).c_str(), 0, &f_->clock);
}
void Canvas::set_clip(int x, int y, int w, int h) {
  cx0_ = std::max(0, x); cy0_ = std::max(0, y); cx1_ = std::min(W, x + w); cy1_ = std::min(H, y + h);
}
void Canvas::clear(Color c) { std::fill(px_.begin(), px_.end(), to_pixel(c)); }
void Canvas::rect(int x, int y, int w, int h, Color c, int al) {
  for (int j = std::max(y, cy0_); j < std::min(y + h, cy1_); j++)
    for (int i = std::max(x, cx0_); i < std::min(x + w, cx1_); i++) blend(i, j, c, al);
}
// Coverage of a quarter circle of radius r at (dx, dy) from its outer corner, 0..255
static int corner(int r, int dx, int dy) {
  float d = r - sqrtf((r - dx - .5f) * (r - dx - .5f) + (r - dy - .5f) * (r - dy - .5f)) + .5f;
  return d <= 0 ? 0 : d >= 1 ? 255 : (int)(d * 255);
}
void Canvas::round_rect(int x, int y, int w, int h, int r, Color c, int al) {
  r = std::min(r, std::min(w, h) / 2);
  if (r <= 0) { rect(x, y, w, h, c, al); return; }
  rect(x, y + r, w, h - 2 * r, c, al);
  rect(x + r, y, w - 2 * r, r, c, al);
  rect(x + r, y + h - r, w - 2 * r, r, c, al);
  for (int j = 0; j < r; j++)
    for (int i = 0; i < r; i++) {
      int a = corner(r, i, j) * al / 255;
      if (!a) continue;
      for (int k = 0; k < 4; k++) {
        int px = k & 1 ? x + w - 1 - i : x + i, py = k & 2 ? y + h - 1 - j : y + j;
        if (px >= cx0_ && px < cx1_ && py >= cy0_ && py < cy1_) blend(px, py, c, a);
      }
    }
}
// Coverage 0..255 of a shape's edge: d is the distance in sixteenths of a pixel, positive inside.
static int cover(int64_t d) { return (int)std::clamp<int64_t>((d + 8) * 255 / 16, 0, 255); }
static int64_t isqrt(int64_t v) {  // up to 1023 pixels
  int64_t r = 0;
  for (int64_t b = 1 << 13; b; b >>= 1) if ((r | b) * (r | b) <= v) r |= b;
  return r;
}
void Canvas::stroke(int x0, int y0, int x1, int y1, int w, Color c, int al) {
  int64_t dx = x1 - x0, dy = y1 - y0, len2 = dx * dx + dy * dy, half = w * 8;
  int m = w / 2 + 2;
  int xa = std::max(cx0_, (std::min(x0, x1) >> 4) - m), xb = std::min(cx1_, (std::max(x0, x1) >> 4) + m + 1);
  int ya = std::max(cy0_, (std::min(y0, y1) >> 4) - m), yb = std::min(cy1_, (std::max(y0, y1) >> 4) + m + 1);
  for (int y = ya; y < yb; y++)
    for (int x = xa; x < xb; x++) {
      int64_t px = x * 16 + 8 - x0, py = y * 16 + 8 - y0;
      int64_t t = len2 ? std::clamp<int64_t>(px * dx + py * dy, 0, len2) : 0;  // where the nearest point is on the line
      int64_t ex = px - (len2 ? dx * t / len2 : 0), ey = py - (len2 ? dy * t / len2 : 0);
      int a = al * cover(half - isqrt(ex * ex + ey * ey)) / 255;
      if (a > 0) blend(x, y, c, a);
    }
}
void Canvas::arc(int cx, int cy, int r, int w, int a0, int a1, Color c, int al) {
  if (a1 <= a0) return;
  const double pi = 3.14159265358979323846;
  int sweep = std::min(a1 - a0, 360);
  // Sine and cosine of both ends, times 1024: the tangent of each end points into the section
  int s0 = (int)std::lround(std::sin(a0 * pi / 180) * 1024), c0 = (int)std::lround(std::cos(a0 * pi / 180) * 1024);
  int s1 = (int)std::lround(std::sin(a1 * pi / 180) * 1024), c1 = (int)std::lround(std::cos(a1 * pi / 180) * 1024);
  int64_t ro = r * 16, ri = (r - w) * 16;
  for (int y = std::max(cy0_, cy - r - 1); y < std::min(cy1_, cy + r + 2); y++)
    for (int x = std::max(cx0_, cx - r - 1); x < std::min(cx1_, cx + r + 2); x++) {
      int64_t dx = x * 16 + 8 - cx * 16, dy = y * 16 + 8 - cy * 16;
      int64_t d2 = dx * dx + dy * dy;
      if (d2 > (ro + 8) * (ro + 8) || (ri > 8 && d2 < (ri - 8) * (ri - 8))) continue;  // most of the square: no root needed
      int64_t d = isqrt(d2);
      int rad = std::min(cover(d - ri), cover(ro - d)), ang = 255;
      if (!rad) continue;
      if (sweep < 360) {  // inside a half-plane at each end; both at once for a short section, either for a long one
        int f0 = (int)((dx * c0 + dy * s0) / 1024), f1 = (int)(-(dx * c1 + dy * s1) / 1024);
        ang = sweep <= 180 ? std::min(cover(f0), cover(f1)) : std::max(cover(f0), cover(f1));
      }
      int a = al * rad / 255 * ang / 255;
      if (a > 0) blend(x, y, c, a);
    }
}
void Canvas::mask(const Glyph& g, int x, int y, Color c, int al) {
  for (int j = std::max(0, cy0_ - y); j < std::min(g.h, cy1_ - y); j++)
    for (int i = std::max(0, cx0_ - x); i < std::min(g.w, cx1_ - x); i++) {
      int a = g.a[(size_t)j * g.w + i];
      if (a) blend(x + i, y + j, c, a * al / 255);
    }
}

static uint32_t next_cp(const std::string& s, size_t& i) {
  unsigned char c = s[i++];
  int n = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : 0;
  uint32_t v = n == 3 ? c & 7 : n == 2 ? c & 15 : n == 1 ? c & 31 : c;
  while (n-- && i < s.size()) v = v << 6 | ((unsigned char)s[i++] & 63);
  return v;
}
const Canvas::Glyph& Canvas::glyph(uint32_t cp, int px, int bold) {
  if (bold == kClock && !f_->clock) bold = 1;
  uint64_t key = (uint64_t)cp << 16 | (uint64_t)px << 2 | bold;
  auto it = cache_.find(key);
  if (it != cache_.end()) return it->second;
  if (cache_bytes_ > 1500000) { cache_.clear(); cache_bytes_ = 0; }
  Glyph g;
  int fi = bold;
  FT_Face f = bold == kClock ? f_->clock : f_->face[bold];
  FT_UInt gi = f ? FT_Get_Char_Index(f, cp) : 0;
  if (bold == kClock) { fi = 4; if (!gi) { bold = 1; fi = 1; f = f_->face[1]; gi = FT_Get_Char_Index(f, cp); } }  // it has digits, not letters
  if (!gi && f_->fall[bold] && (gi = FT_Get_Char_Index(f_->fall[bold], cp))) { f = f_->fall[bold]; fi += 2; }
  if (f && (gi || cp > 32)) {
    if (f_->px[fi] != px) { FT_Set_Pixel_Sizes(f, 0, px); f_->px[fi] = px; }
    if (!FT_Load_Glyph(f, gi, FT_LOAD_RENDER | FT_LOAD_NO_HINTING)) {
      auto* s = f->glyph;
      g.w = s->bitmap.width; g.h = s->bitmap.rows; g.l = s->bitmap_left; g.t = s->bitmap_top; g.adv = (int)(s->linearHoriAdvance >> 10);
      g.a.resize((size_t)g.w * g.h);
      for (int y = 0; y < g.h; y++) memcpy(&g.a[(size_t)y * g.w], s->bitmap.buffer + y * s->bitmap.pitch, g.w);
    }
  }
  cache_bytes_ += g.a.size() + 100;
  return cache_[key] = std::move(g);
}
int Canvas::text_width(const std::string& s, int px, int bold) {
  int w = 0;
  for (size_t i = 0; i < s.size();) w += glyph(next_cp(s, i), px, bold).adv;
  return (w + 63) >> 6;
}
std::pair<int, int> Canvas::ink(const std::string& s, int px, int bold) {
  int pen = 0, l = W * 16, r = 0;
  for (size_t i = 0; i < s.size();) {
    const Glyph& g = glyph(next_cp(s, i), px, bold);
    int x = ((pen + 32) >> 6) + g.l;
    auto edge = [&](int col) { int a = 0; for (int j = 0; j < g.h; j++) a = std::max<int>(a, g.a[(size_t)j * g.w + col]); return a / 16; };
    if (g.w) { l = std::min(l, (x + 1) * 16 - edge(0)); r = std::max(r, (x + g.w - 1) * 16 + edge(g.w - 1)); }
    pen += g.adv;
  }
  return {std::min(l, r), r};
}
int Canvas::text(int x, int y, const std::string& in, int px, Color c, int bold, int max_w, Align a, int al) {
  std::string s = in;
  int w = text_width(s, px, bold);
  if (max_w && w > max_w) {
    int room = (max_w << 6) - glyph(0x2026, px, bold).adv, at = 0;
    size_t i = 0, cut = 0;
    while (i < s.size() && (at += glyph(next_cp(s, i), px, bold).adv) <= room) cut = i;
    s = s.substr(0, cut);
    while (!s.empty() && s.back() == ' ') s.pop_back();
    s += "\xE2\x80\xA6";
    w = text_width(s, px, bold);
  }
  if (max_w && a == Align::Center) x += (max_w - w) / 2;
  if (max_w && a == Align::Right) x += max_w - w;
  int pen = 0;
  for (size_t i = 0; i < s.size();) {
    const Glyph& g = glyph(next_cp(s, i), px, bold);
    if (g.w) mask(g, x + ((pen + 32) >> 6) + g.l, y - g.t, c, al);
    pen += g.adv;
  }
  return w;
}
bool Canvas::marquee(int x, int y, const std::string& s, int px, Color c, bool bold, int max_w, int64_t ms, Align a) {
  int w = text_width(s, px, bold);
  if (w <= max_w) { text(x, y, s, px, c, bold, max_w, a); return false; }
  int loop = w + 50, off = ms < 2500 ? 0 : (int)((ms - 2500) * 36 / 1000 % (loop + 72));  // stands still at the start of each round
  off = std::max(0, off - 72 * (ms >= 2500 && off < 72 ? 1 : 0));
  if (off > loop) off = 0;
  int ox0 = cx0_, oy0 = cy0_, ox1 = cx1_, oy1 = cy1_;
  set_clip(std::max(x, ox0), oy0, std::min(x + max_w, ox1) - std::max(x, ox0), oy1 - oy0);
  text(x - off, y, s, px, c, bold);
  text(x - off + loop, y, s, px, c, bold);
  cx0_ = ox0; cy0_ = oy0; cx1_ = ox1; cy1_ = oy1;
  return true;
}
std::vector<std::string> Canvas::wrap(const std::string& s, int px, bool bold, int max_w, int max_lines) {
  std::vector<std::string> out;
  for (auto& para : split(s, '\n')) {
    std::string cur;
    for (auto& w : split(para, ' ')) {
      std::string t = cur.empty() ? w : cur + " " + w;
      if (!cur.empty() && text_width(t, px, bold) > max_w) {
        if ((int)out.size() == max_lines - 1) { cur = t; continue; }  // the rest gets an ellipsis when drawn
        out.push_back(cur);
        cur = w;
      } else cur = t;
    }
    if ((int)out.size() < max_lines) out.push_back(cur);
  }
  return out;
}

// ---- Icons: outlines on a 24 x 24 grid. M L C Z as in SVG, O cx cy r is a circle, H reverses it (a hole). ----
static const char* icon_path(Icon i) {
  switch (i) {
    case Icon::Radio: return "M3 8 L21 8 L21 21 L3 21 Z M5 10 L5 19 L19 19 L19 10 Z M6.2 7.6 L17 2.2 L17.9 4 L9.8 8 Z O9 14.5 3 O15.7 12.8 1.2 O15.7 16.4 1.2";
    case Icon::Music: return "M9 4 L20 2 L20 5.5 L11 7.2 L11 17.5 L9 17.5 Z M18 5 L20 5 L20 15.5 L18 15.5 Z O7.8 17.8 3.2 O16.8 15.8 3.2";
    case Icon::Star: return "M12 2.2 L15 8.8 L22.2 9.6 L16.8 14.4 L18.3 21.5 L12 17.9 L5.7 21.5 L7.2 14.4 L1.8 9.6 L9 8.8 Z M12 7 L10.3 10.6 L6.4 11.1 L9.3 13.7 L8.5 17.6 L12 15.6 L15.5 17.6 L14.7 13.7 L17.6 11.1 L13.7 10.6 Z";
    case Icon::StarFull: return "M12 2.2 L15 8.8 L22.2 9.6 L16.8 14.4 L18.3 21.5 L12 17.9 L5.7 21.5 L7.2 14.4 L1.8 9.6 L9 8.8 Z";
    case Icon::Gear: return "M10.3 1.8 L13.7 1.8 L14.3 4.6 L16.6 5.6 L19 4 L21 6.4 L19.2 8.6 L20 10.4 L22.2 10.9 L22.2 13.9 L19.8 14.4 L18.9 16.4 L20.3 18.8 L18 20.9 L15.8 19.4 L13.7 20.2 L13.2 22.4 L10.3 22.4 L9.8 20.1 L7.7 19.2 L5.5 20.6 L3.3 18.5 L4.8 16.3 L3.9 14.2 L1.8 13.7 L1.8 10.6 L4 10.1 L4.9 8 L3.5 5.9 L5.6 3.8 L7.8 5.2 L9.8 4.4 Z H12 12.1 3.6";
    case Icon::LineIn: return "M10 2 L14 2 L14 6 L15.5 6 L15.5 14 L13.2 16 L13.2 22 L10.8 22 L10.8 16 L8.5 14 L8.5 6 L10 6 Z";
    case Icon::AirPlay: return "M12 14.5 L18.5 22 L5.5 22 Z M3 3 L21 3 L21 17 L17.2 17 L15.5 15 L19 15 L19 5 L5 5 L5 15 L8.5 15 L6.8 17 L3 17 Z";
    case Icon::Speaker: return "M6 2 L18 2 L18 22 L6 22 Z H12 14.8 4.4 O12 14.8 2 H12 6.2 1.7";
    case Icon::Play: return "M6 3 L20 12 L6 21 Z";
    case Icon::Pause: return "M5.5 3.5 L10 3.5 L10 20.5 L5.5 20.5 Z M14 3.5 L18.5 3.5 L18.5 20.5 L14 20.5 Z";
    case Icon::Search: return "O10 10 7.2 H10 10 5 M14.2 15.7 L15.7 14.2 L21.8 20.3 L20.3 21.8 Z";
    case Icon::Globe: return "O12 12 10 H12 12 8 M3 11 L21 11 L21 13 L3 13 Z M12 2 C6 7 6 17 12 22 L12 19.2 C8.6 15.5 8.6 8.5 12 4.8 Z M12 2 L12 4.8 C15.4 8.5 15.4 15.5 12 19.2 L12 22 C18 17 18 7 12 2 Z";
    case Icon::Wifi: return "O12 18.5 2 M6.6 14.2 C9.6 11 14.4 11 17.4 14.2 L15.9 15.6 C13.7 13.3 10.3 13.3 8.1 15.6 Z M3.4 11 C8.2 5.8 15.8 5.8 20.6 11 L19.1 12.4 C15.1 8.1 8.9 8.1 4.9 12.4 Z M0.6 7.6 C6.9 0.9 17.1 0.9 23.4 7.6 L21.9 9 C16.4 3.2 7.6 3.2 2.1 9 Z";
    case Icon::Battery: return "M1 7 L20.5 7 L20.5 10 L22.5 10 L22.5 14 L20.5 14 L20.5 17 L1 17 Z M2.8 8.8 L2.8 15.2 L18.7 15.2 L18.7 8.8 Z";
    case Icon::Bolt: return "M13.5 1.5 L5 13.6 L11 13.6 L9.8 22.5 L19 9.8 L12.6 9.8 Z";
    case Icon::Alarm: return "O12 13 8.6 H12 13 6.6 M11 8 L13 8 L13 12.4 L16 15 L14.7 16.5 L11 13.4 Z M1.6 6.2 L6.4 2.2 L7.7 3.7 L2.9 7.7 Z M22.4 6.2 L21.1 7.7 L16.3 3.7 L17.6 2.2 Z";
    case Icon::Moon: return "M14.5 2.5 C8.5 1.5 3 6 3 12.2 C3 18 7.6 21.8 12.6 21.8 C16.4 21.8 19.6 19.8 21.2 16.6 C14.5 18.6 8.5 11 14.5 2.5 Z";
    case Icon::Back: return "M15.5 3.5 L17.4 5.4 L10.8 12 L17.4 18.6 L15.5 20.5 L7 12 Z";
    case Icon::Chevron: return "M8.5 3.5 L17 12 L8.5 20.5 L6.6 18.6 L13.2 12 L6.6 5.4 Z";
    case Icon::Next: return "M4 4 L15 12 L4 20 Z M16.5 4 L19.5 4 L19.5 20 L16.5 20 Z";
    case Icon::Prev: return "M20 4 L20 20 L9 12 Z M4.5 4 L7.5 4 L7.5 20 L4.5 20 Z";
    case Icon::Check: return "M3.4 12.4 L5.4 10.4 L9.6 14.6 L18.8 5.4 L20.8 7.4 L9.6 18.6 Z";
    case Icon::Mute: return "M2.5 8.5 L7 8.5 L13 3.5 L13 20.5 L7 15.5 L2.5 15.5 Z M16 8.7 L17.3 7.4 L19.5 9.6 L21.7 7.4 L23 8.7 L20.8 10.9 L23 13.1 L21.7 14.4 L19.5 12.2 L17.3 14.4 L16 13.1 L18.2 10.9 Z";
    case Icon::Headphone: return "M2.5 13 C2.5 -0.6 21.5 -0.6 21.5 13 L21.5 20.5 L16 20.5 L16 13 L19.5 13 C19.5 2 4.5 2 4.5 13 L8 13 L8 20.5 L2.5 20.5 Z";
    case Icon::Flame: return "M12.5 1.5 C13 6 19 8.5 19 15 C19 19.4 15.9 22.4 12 22.4 C8.1 22.4 5 19.4 5 15.4 C5 12 7 10.2 8 7.6 C9 8.6 9.4 9.4 9.5 10.6 C11.6 8.4 12.7 5 12.5 1.5 Z";
    case Icon::Tag: return "M2.5 2.5 L12 2.5 L21.8 12.3 L12.3 21.8 L2.5 12 Z H7 7 1.8";
    case Icon::Pin: return "M12 22.4 C6 15.6 4.6 12.4 4.6 9.2 C4.6 5 7.9 1.8 12 1.8 C16.1 1.8 19.4 5 19.4 9.2 C19.4 12.4 18 15.6 12 22.4 Z H12 9.2 2.8";
    case Icon::Folder: return "M2 4.5 L9.5 4.5 L11.8 7 L22 7 L22 20 L2 20 Z";
    case Icon::Info: return "O12 12 10 H12 12 8 O12 7.6 1.3 M11 10.3 L13 10.3 L13 17.3 L11 17.3 Z";
    case Icon::Lock: return "M4.5 10.5 L19.5 10.5 L19.5 21.5 L4.5 21.5 Z M7 11 L7 7.2 C7 0.6 17 0.6 17 7.2 L17 11 L15 11 L15 7.4 C15 3.2 9 3.2 9 7.4 L9 11 Z";
    case Icon::Plus: return "M10.7 3.5 L13.3 3.5 L13.3 10.7 L20.5 10.7 L20.5 13.3 L13.3 13.3 L13.3 20.5 L10.7 20.5 L10.7 13.3 L3.5 13.3 L3.5 10.7 L10.7 10.7 Z";
    case Icon::Delete: return "M8 5 L22 5 L22 19 L8 19 L1.5 12 Z M12 8.2 L10.6 9.6 L13 12 L10.6 14.4 L12 15.8 L14.4 13.4 L16.8 15.8 L18.2 14.4 L15.8 12 L18.2 9.6 L16.8 8.2 L14.4 10.6 Z";
    case Icon::Home: return "M12 2.5 L22.5 12 L19.5 12 L19.5 21.5 L14 21.5 L14 15 L10 15 L10 21.5 L4.5 21.5 L4.5 12 L1.5 12 Z";
    case Icon::Volume: return "M2 8.5 L6.5 8.5 L12.5 3.5 L12.5 20.5 L6.5 15.5 L2 15.5 Z M15 8.6 L16.3 7.3 C19 9.8 19 14.2 16.3 16.7 L15 15.4 C16.9 13.6 16.9 10.4 15 8.6 Z M17.8 5.8 L19.1 4.5 C23.3 8.6 23.3 15.4 19.1 19.5 L17.8 18.2 C21.2 14.9 21.2 9.1 17.8 5.8 Z";
    case Icon::Card: return "M6 2 L15 2 L20 7 L20 22 L4 22 L4 8 L6 6 Z M7.5 4.5 L7.5 9 L9 9 L9 4.5 Z M10.5 4.5 L10.5 9 L12 9 L12 4.5 Z M13.5 4.5 L13.5 9 L15 9 L15 4.5 Z";
    case Icon::Usb: return "M12 1.5 L15 6 L13 6 L13 14.2 L16.6 12.2 L16.6 10.2 L15.4 10.2 L15.4 6.8 L18.8 6.8 L18.8 10.2 L18 10.2 L18 13.2 L13 16.1 L13 18 C15.6 18.6 15.6 22.6 12 22.6 C8.4 22.6 8.4 18.6 11 18 L11 17.6 L6 14.7 L6 11.6 C3.8 10.6 4.6 7.6 6.7 7.6 C8.8 7.6 9.6 10.6 7.4 11.6 L7.4 13.8 L11 15.8 L11 6 L9 6 Z";
    case Icon::Picture: return "M2 4 L22 4 L22 20 L2 20 Z M4 6 L4 16.2 L9 10.5 L13 15 L15.5 12.5 L20 17 L20 6 Z O16.2 9 1.6";
    case Icon::Shuffle: return "M2 6 L7 6 L10.2 10.2 L8.9 11.9 L5.9 8 L2 8 Z M2 16 L5.9 16 L14 5.9 L17 5.9 L17 3.2 L22 7 L17 10.8 L17 8 L15 8 L7 18 L2 18 Z M12.2 14.4 L13.5 12.7 L15.6 15.9 L17 15.9 L17 13.2 L22 17 L17 20.8 L17 18 L14.6 18 Z";
    case Icon::Repeat: return "M6.5 5 L16.5 5 L16.5 2 L21.5 6 L16.5 10 L16.5 7 L6.5 7 L4.5 9 L4.5 12 L2.5 12 L2.5 8.2 L5.6 5 Z M17.5 19 L7.5 19 L7.5 22 L2.5 18 L7.5 14 L7.5 17 L17.5 17 L19.5 15 L19.5 12 L21.5 12 L21.5 15.8 L18.4 19 Z";
    case Icon::Close: return "M5.2 3.6 L12 10.4 L18.8 3.6 L20.4 5.2 L13.6 12 L20.4 18.8 L18.8 20.4 L12 13.6 L5.2 20.4 L3.6 18.8 L10.4 12 L3.6 5.2 Z";
    case Icon::More: return "O12 4.5 2.1 O12 12 2.1 O12 19.5 2.1";
    case Icon::Power: return "M10.8 1.8 L13.2 1.8 L13.2 12 L10.8 12 Z M7.6 4.6 L8.9 6.7 C2.6 10.6 5.4 20 12 20 C18.6 20 21.4 10.6 15.1 6.7 L16.4 4.6 C25 9.8 21.2 22.4 12 22.4 C2.8 22.4 -1 9.8 7.6 4.6 Z";
    case Icon::Minus: return "M3.5 10.7 L20.5 10.7 L20.5 13.3 L3.5 13.3 Z";
    case Icon::Disc: return "O12 12 10 H12 12 8.2 O12 12 4.4 H12 12 1.7";
    case Icon::Person: return "O12 7.4 4.8 M3 21.5 C3 11.6 21 11.6 21 21.5 Z";
    case Icon::Queue: return "M2 4.5 L16 4.5 L16 6.8 L2 6.8 Z M2 9.8 L16 9.8 L16 12.1 L2 12.1 Z M2 15.1 L11 15.1 L11 17.4 L2 17.4 Z M14 13.6 L22 18 L14 22.4 Z";
    case Icon::Eject: return "M12 3.5 L21 15 L3 15 Z M3 17.6 L21 17.6 L21 20.6 L3 20.6 Z";
    case Icon::Keyboard: return "M1 5 L23 5 L23 19 L1 19 Z M3 7 L3 17 L21 17 L21 7 Z M5 9 L7 9 L7 11 L5 11 Z M9 9 L11 9 L11 11 L9 11 Z M13 9 L15 9 L15 11 L13 11 Z M17 9 L19 9 L19 11 L17 11 Z M7 13 L17 13 L17 15 L7 15 Z";
    case Icon::Shift: return "M12 2.5 L21.5 12.5 L16.5 12.5 L16.5 20.5 L7.5 20.5 L7.5 12.5 L2.5 12.5 Z M12 5.6 L7 10.6 L9.4 10.6 L9.4 18.6 L14.6 18.6 L14.6 10.6 L17 10.6 Z";
    case Icon::Bluos: return "O12 12 10 H12 12 8 O12 12 4";
    default: return "";
  }
}
const Canvas::Glyph& Canvas::icon_glyph(Icon ic, int size) {
  uint64_t key = 1ull << 62 | (uint64_t)ic << 16 | (uint64_t)size;
  auto it = cache_.find(key);
  if (it != cache_.end()) return it->second;
  std::vector<FT_Vector> pt;
  std::vector<unsigned char> tag;
  std::vector<unsigned short> ends;
  auto add = [&](double x, double y, int on) { pt.push_back({(FT_Pos)lrint(x * size * 64 / 24), (FT_Pos)lrint((24 - y) * size * 64 / 24)}); tag.push_back(on ? FT_CURVE_TAG_ON : FT_CURVE_TAG_CUBIC); };
  auto end = [&] { ends.push_back((unsigned short)(pt.size() - 1)); };
  const char* p = icon_path(ic);
  auto num = [&] { char* e; double v = strtod(p, &e); p = e; return v; };
  while (*p) {
    char c = *p++;
    if (c == 'M' || c == 'L') { double x = num(), y = num(); add(x, y, 1); }
    else if (c == 'C') { for (int k = 0; k < 3; k++) { double x = num(), y = num(); add(x, y, k == 2); } }
    else if (c == 'Z') end();
    else if (c == 'O' || c == 'H') {
      double x = num(), y = num(), r = num(), k = r * 0.5523, s = c == 'O' ? 1 : -1;
      add(x + r, y, 1); add(x + r, y + s * k, 0); add(x + k, y + s * r, 0); add(x, y + s * r, 1);
      add(x - k, y + s * r, 0); add(x - r, y + s * k, 0); add(x - r, y, 1); add(x - r, y - s * k, 0);
      add(x - k, y - s * r, 0); add(x, y - s * r, 1); add(x + k, y - s * r, 0); add(x + r, y - s * k, 0);
      end();
    }
  }
  Glyph g;
  g.w = g.h = size;
  g.a.assign((size_t)size * size, 0);
  if (!pt.empty() && f_->lib) {
    FT_Outline o{};
    o.n_contours = (short)ends.size();
    o.n_points = (short)pt.size();
    o.points = pt.data();
    o.tags = tag.data();
    o.contours = ends.data();
    o.flags = FT_OUTLINE_EVEN_ODD_FILL;
    // Even-odd leaves holes where a shape lies in another one, but also where two parts merely overlap.
    // The outlines above avoid the latter.
    FT_Bitmap b{};
    b.rows = b.width = size;
    b.pitch = size;
    b.buffer = g.a.data();
    b.num_grays = 256;
    b.pixel_mode = FT_PIXEL_MODE_GRAY;
    FT_Outline_Get_Bitmap(f_->lib, &o, &b);
  }
  cache_bytes_ += g.a.size() + 100;
  return cache_[key] = std::move(g);
}
void Canvas::icon(Icon i, int x, int y, int size, Color c, int al) { mask(icon_glyph(i, size), x, y, c, al); }
void Canvas::image(const Image& im, int x, int y, int r) {
  for (int j = std::max(0, cy0_ - y); j < std::min(im.h, cy1_ - y); j++)
    for (int i = std::max(0, cx0_ - x); i < std::min(im.w, cx1_ - x); i++) {
      const uint8_t* p = &im.rgba[((size_t)j * im.w + i) * 4];
      int a = p[3];
      int dx = std::min(i, im.w - 1 - i), dy = std::min(j, im.h - 1 - j);
      if (dx < r && dy < r) a = a * corner(r, dx, dy) / 255;
      if (a) blend(x + i, y + j, {p[0], p[1], p[2]}, a);
    }
}
bool Canvas::save_ppm(const std::string& path) const {
  std::string s = strf("P6\n%d %d\n255\n", W, H);
  for (Pixel p : px_) { Color c = from_pixel(p); s += (char)c.r; s += (char)c.g; s += (char)c.b; }
  return write_file_atomic(path, s);
}

// ---- Display ----
Display::~Display() {
  if (fd_ >= 0 && flip_) {  // the original software draws on the first page
    fb_var_screeninfo v;
    if (!ioctl(fd_, FBIOGET_VSCREENINFO, &v)) { v.yoffset = 0; ioctl(fd_, FBIOPAN_DISPLAY, &v); }
  }
  if (mem_) munmap(mem_, len_);
  if (fd_ >= 0) close(fd_);
}
bool Display::open(const char* dev) {
  fd_ = ::open(dev, O_RDWR | O_CLOEXEC);
  fb_var_screeninfo v{};
  fb_fix_screeninfo f{};
  if (fd_ < 0 || ioctl(fd_, FBIOGET_VSCREENINFO, &v) || ioctl(fd_, FBIOGET_FSCREENINFO, &f)) { logf("display: cannot open %s", dev); return false; }
#if SB_TOUCH
  if (v.xres != (unsigned)Canvas::W || v.yres != (unsigned)Canvas::H || (v.bits_per_pixel != 32 && v.bits_per_pixel != 16)) { logf("display: unexpected %ux%u at %u bit", v.xres, v.yres, v.bits_per_pixel); return false; }
  line_ = f.line_length ? f.line_length : v.xres * v.bits_per_pixel / 8;
  second_ = (size_t)line_ * v.yres;
  flip_ = v.yres_virtual >= 2 * v.yres && f.smem_len >= 2 * second_;
#else
  if (v.xres != 240 || v.yres != 320 || v.bits_per_pixel != 16) { logf("display: unexpected %ux%u at %u bit", v.xres, v.yres, v.bits_per_pixel); return false; }
  // The second page follows the first, except with the driver for command mode panels, which keeps it 256 KB in.
  constexpr size_t kPage = 240 * 320 * 2;
  second_ = f.smem_len == 256 * 1024 + kPage ? 256 * 1024 : kPage;
  flip_ = v.yres_virtual >= 640 && f.smem_len >= second_ + kPage;
  // The console's blinking cursor blackens 8 x 8 pixels of the first page: seen on every theme but black.
  int cur = ::open("/sys/class/graphics/fbcon/cursor_blink", O_WRONLY | O_CLOEXEC);
  if (cur >= 0) { if (write(cur, "0", 1) != 1) logf("display: the console's cursor stays on"); close(cur); }
#endif
  len_ = f.smem_len;
  mem_ = (uint8_t*)mmap(nullptr, len_, PROT_READ | PROT_WRITE, MAP_SHARED, fd_, 0);
  if (mem_ == MAP_FAILED) { mem_ = nullptr; return false; }
  return true;
}
void Display::rotate(const uint16_t* s, uint16_t* d) {
  // Work in strips of 8 lines, so that the cache sees each source line only a few times.
  for (int y0 = 0; y0 < 240; y0 += 8)
    for (int x = 0; x < 320; x++) {
      uint16_t* o = d + (319 - x) * 240 + y0;
      const uint16_t* p = s + y0 * 320 + x;
      for (int k = 0; k < 8; k++, p += 320) *o++ = *p;
    }
}
#if SB_TOUCH
constexpr int kRows = Canvas::H;
void Display::copy(const Pixel* px, uint8_t* page) {
  bool wide = line_ >= Canvas::W * 4;
  for (int y = 0; y < Canvas::H; y++, px += Canvas::W, page += line_) {
    if (wide) memcpy(page, px, Canvas::W * 4);
    else for (int x = 0; x < Canvas::W; x++) ((uint16_t*)page)[x] = from_pixel(px[x]).rgb565();
  }
}
#else
constexpr int kRows = 320;
void Display::copy(const Pixel* px, uint8_t* page) { rotate(px, (uint16_t*)page); }
#endif
void Display::show(const Pixel* px) {
  if (!mem_) return;
  int next = flip_ ? !page_ : 0;
  copy(px, mem_ + (next ? second_ : 0));
  if (!flip_) return;
  fb_var_screeninfo v{};
  if (ioctl(fd_, FBIOGET_VSCREENINFO, &v) == 0) {
    v.yoffset = next ? kRows : 0;
    if (ioctl(fd_, FBIOPAN_DISPLAY, &v) == 0) { page_ = next; return; }
  }
  flip_ = false;
  if (next) copy(px, mem_);
}
