// Drawing on the Radio's 320 x 240 display: text, icons, pictures. Everything is anti-aliased and drawn into
// memory; only finished frames reach the panel.
#pragma once
#include "util.h"

struct Color {
  uint8_t r, g, b;
  uint16_t rgb565() const { return (uint16_t)((r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3); }
};
namespace theme {
constexpr Color bg{0, 0, 0}, panel{26, 27, 30}, line{48, 50, 55}, text{255, 255, 255}, dim{165, 170, 178}, faint{105, 110, 118},
    accent{255, 176, 32}, on_accent{20, 14, 0}, bad{255, 92, 80}, good{90, 210, 130};
}

struct Image {
  int w = 0, h = 0;
  std::vector<uint8_t> rgba;
  // Decodes PNG, JPEG, GIF or BMP and scales it to fit into size x size. Empty on failure.
  static Image decode(const std::string& data, int size);
  explicit operator bool() const { return w > 0; }
};

enum class Icon { Radio, Music, Star, StarFull, Gear, LineIn, AirPlay, Speaker, Play, Pause, Search, Globe, Wifi, Battery, Bolt, Alarm, Moon, Back, Next, Prev,
                  Check, Chevron, Mute, Headphone, Flame, Tag, Pin, Folder, Info, Lock, Plus, Delete, Bluos, Count };
enum class Align { Left, Center, Right };

class Canvas {
 public:
  static constexpr int W = 320, H = 240;
  Canvas();
  ~Canvas();
  bool load_fonts(const std::string& dir);

  void clear(Color c);
  void rect(int x, int y, int w, int h, Color c, int alpha = 255);
  void round_rect(int x, int y, int w, int h, int r, Color c, int alpha = 255);
  void circle(int cx, int cy, int r, Color c, int alpha = 255) { round_rect(cx - r, cy - r, 2 * r, 2 * r, r, c, alpha); }
  // y is the baseline. Text that does not fit into max_w ends in an ellipsis. Returns the width drawn.
  int text(int x, int y, const std::string& s, int px, Color c, bool bold = false, int max_w = 0, Align a = Align::Left, int alpha = 255);
  int text_width(const std::string& s, int px, bool bold = false);
  // Text that slides when it is wider than the space; ms is the time it has been on screen. True while moving.
  bool marquee(int x, int y, const std::string& s, int px, Color c, bool bold, int max_w, int64_t ms, Align a = Align::Center);
  std::vector<std::string> wrap(const std::string& s, int px, bool bold, int max_w, int max_lines);
  void icon(Icon i, int x, int y, int size, Color c, int alpha = 255);  // top left
  void image(const Image& im, int x, int y, int radius = 0);
  void set_clip(int x, int y, int w, int h);
  void no_clip() { set_clip(0, 0, W, H); }
  const uint16_t* pixels() const { return px_.data(); }
  bool save_ppm(const std::string& path) const;

 private:
  struct Glyph { int w = 0, h = 0, l = 0, t = 0; int adv = 0; std::vector<uint8_t> a; };
  struct Fonts;
  const Glyph& glyph(uint32_t cp, int px, bool bold);
  const Glyph& icon_glyph(Icon i, int size);
  void mask(const Glyph& g, int x, int y, Color c, int alpha);
  void blend(int x, int y, Color c, int a) {
    uint16_t& p = px_[y * W + x];
    if (a >= 255) { p = c.rgb565(); return; }
    int r = p >> 11 << 3, g = (p >> 5 & 63) << 2, b = (p & 31) << 3;
    r += (c.r - r) * a / 255; g += (c.g - g) * a / 255; b += (c.b - b) * a / 255;
    p = Color{(uint8_t)r, (uint8_t)g, (uint8_t)b}.rgb565();
  }
  std::vector<uint16_t> px_;
  int cx0_ = 0, cy0_ = 0, cx1_ = W, cy1_ = H;
  std::unique_ptr<Fonts> f_;
  std::map<uint64_t, Glyph> cache_;
  size_t cache_bytes_ = 0;
};

// The panel. The frame buffer is portrait, so the picture is turned while copying, and pages are flipped.
class Display {
 public:
  ~Display();
  bool open(const char* dev = "/dev/fb0");
  void show(const uint16_t* px);
  static void rotate(const uint16_t* src, uint16_t* dst);  // 320x240 to 240x320
 private:
  int fd_ = -1;
  uint8_t* mem_ = nullptr;
  size_t len_ = 0, second_ = 0;
  bool flip_ = false;
  int page_ = 0;
};
