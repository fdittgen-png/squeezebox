// Drawing: text, icons, pictures. Everything is anti-aliased and drawn into
// memory; only finished frames reach the panel.
#pragma once
#include "device.h"
#include "util.h"

struct Color {
  uint8_t r, g, b;
  uint16_t rgb565() const { return (uint16_t)((r & 0xF8) << 8 | (g & 0xFC) << 3 | b >> 3); }
  uint32_t rgb888() const { return (uint32_t)r << 16 | (uint32_t)g << 8 | b; }
};
#if SB_TOUCH
using Pixel = uint32_t;  // 0x00RRGGBB
inline Pixel to_pixel(Color c) { return c.rgb888(); }
inline Color from_pixel(Pixel p) { return {(uint8_t)(p >> 16), (uint8_t)(p >> 8), (uint8_t)p}; }
#else
using Pixel = uint16_t;  // RGB565
inline Pixel to_pixel(Color c) { return c.rgb565(); }
inline Color from_pixel(Pixel p) { return {(uint8_t)(p >> 11 << 3), (uint8_t)((p >> 5 & 63) << 2), (uint8_t)((p & 31) << 3)}; }
#endif
// A colour theme. Black is the default and the colours the Radio always had.
struct Theme { const char *code, *name; Color bg, panel, line, text, dim, faint, accent, on_accent, on_accent_dim, bad, good; };
const std::vector<Theme>& themes();
namespace theme {
// The colours in use now. Set by use(), so drawing code reads them as before.
extern Color bg, panel, line, text, dim, faint, accent, on_accent, on_accent_dim, bad, good;
void use(const std::string& code);  // unknown: black
}

struct Image {
  int w = 0, h = 0;
  std::vector<uint8_t> rgba;
  // Decodes PNG, JPEG, GIF or BMP and scales it to fit into size x size. Empty on failure.
  static Image decode(const std::string& data, int size) { return decode(data, size, size); }
  static Image decode(const std::string& data, int max_w, int max_h);
  // The same for pixels that are there already, 4 bytes each.
  static Image scale(const uint8_t* rgba, int w, int h, int max_w, int max_h);
  explicit operator bool() const { return w > 0; }
};

enum class Icon { Radio, Music, Star, StarFull, Gear, LineIn, AirPlay, Speaker, Play, Pause, Search, Globe, Wifi, Battery, Bolt, Alarm, Moon, Back, Next, Prev,
                  Check, Chevron, Mute, Headphone, Flame, Tag, Pin, Folder, Info, Lock, Plus, Delete, Bluos,
                  Home, Volume, Card, Usb, Picture, Shuffle, Repeat, Close, More, Power, Minus, Disc, Person, Queue, Eject, Keyboard, Shift, Count };
enum class Align { Left, Center, Right };

class Canvas {
 public:
  static constexpr int W = device::kWidth, H = device::kHeight;
  Canvas();
  ~Canvas();
  bool load_fonts(const std::string& dir);
  // The font of the clock's digits, a file of the same folder; drawn with bold = kClock. Empty or missing: Inter SemiBold.
  static constexpr int kClock = 2;
  bool clock_font(const std::string& file);

  void clear(Color c);
  void rect(int x, int y, int w, int h, Color c, int alpha = 255);
  void round_rect(int x, int y, int w, int h, int r, Color c, int alpha = 255);
  void circle(int cx, int cy, int r, Color c, int alpha = 255) { round_rect(cx - r, cy - r, 2 * r, 2 * r, r, c, alpha); }
  // Coordinates in sixteenths of a pixel, so that a hand can start and end between two pixels. Round ends.
  void stroke(int x0, int y0, int x1, int y1, int w, Color c, int alpha = 255);
  // Part of a ring: from angle a0 to a1 in degrees, clockwise from the top; r is the outer radius, w the width.
  void arc(int cx, int cy, int r, int w, int a0, int a1, Color c, int alpha = 255);
  // y is the baseline. Text that does not fit into max_w ends in an ellipsis. Returns the width drawn.
  int text(int x, int y, const std::string& s, int px, Color c, int bold = 0, int max_w = 0, Align a = Align::Left, int alpha = 255);
  int text_width(const std::string& s, int px, int bold = 0);
  int height(const char* s, int px, int bold) { return glyph((unsigned char)*s, px, bold).t; }  // of one letter, above the line
  // Where the drawn pixels of a text start and end, from x, in sixteenths of a pixel: without the space a
  // font leaves around each letter, and a faint edge counts as little as it shows.
  std::pair<int, int> ink(const std::string& s, int px, int bold = 0);
  // Text that slides when it is wider than the space; ms is the time it has been on screen. True while moving.
  bool marquee(int x, int y, const std::string& s, int px, Color c, bool bold, int max_w, int64_t ms, Align a = Align::Center);
  std::vector<std::string> wrap(const std::string& s, int px, bool bold, int max_w, int max_lines);
  void icon(Icon i, int x, int y, int size, Color c, int alpha = 255);  // top left
  void image(const Image& im, int x, int y, int radius = 0);
  void set_clip(int x, int y, int w, int h);
  void no_clip() { set_clip(0, 0, W, H); }
  const Pixel* pixels() const { return px_.data(); }
  bool save_ppm(const std::string& path) const;

 private:
  struct Glyph { int w = 0, h = 0, l = 0, t = 0; int adv = 0; std::vector<uint8_t> a; };
  struct Fonts;
  const Glyph& glyph(uint32_t cp, int px, int bold);
  const Glyph& icon_glyph(Icon i, int size);
  void mask(const Glyph& g, int x, int y, Color c, int alpha);
  void blend(int x, int y, Color c, int a) {
    Pixel& p = px_[y * W + x];
    if (a >= 255) { p = to_pixel(c); return; }
    Color o = from_pixel(p);
    int r = o.r, g = o.g, b = o.b;
    r += (c.r - r) * a / 255; g += (c.g - g) * a / 255; b += (c.b - b) * a / 255;
    p = to_pixel({(uint8_t)r, (uint8_t)g, (uint8_t)b});
  }
  std::vector<Pixel> px_;
  int cx0_ = 0, cy0_ = 0, cx1_ = W, cy1_ = H;
  std::unique_ptr<Fonts> f_;
  std::map<uint64_t, Glyph> cache_;
  size_t cache_bytes_ = 0;
};

// The panel. Pages are flipped. The Radio's is mounted sideways, so the picture is turned while copying.
class Display {
 public:
  ~Display();
  bool open(const char* dev = "/dev/fb0");
  void show(const Pixel* px);
  static void rotate(const uint16_t* src, uint16_t* dst);  // 320x240 to 240x320
 private:
  void copy(const Pixel* px, uint8_t* page);
  int fd_ = -1, line_ = 0;
  uint8_t* mem_ = nullptr;
  size_t len_ = 0, second_ = 0;
  bool flip_ = false;
  int page_ = 0;
};
