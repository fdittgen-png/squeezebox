// The equaliser screen of the Radio. Only the Radio has it, see eq_radio.h.
#include "eq_radio.h"

#include <algorithm>
#include <cmath>

#include "app.h"

namespace {
const char* const kKeys[3] = {"bass", "mid", "treble"}, *const kNames[3] = {"Bass", "Mids", "Treble"};
constexpr double kDots[3] = {80, 900, 9000};  // the points to set, in Hz
// The plot: 40 Hz at x 12, 16 kHz at x 308, 0 dB at y 98 and 6.2 pixels per dB. The bars stand on y 154.
constexpr int kX0 = 12, kX1 = 308, kZero = 98, kTop = 40, kBottom = 154;
constexpr double kPerDb = 6.2;
constexpr int kPts = 75;  // the curve, every 4 pixels
int x_of(double hz) { return kX0 + (int)lrint((kX1 - kX0) * log(hz / 40) / log(400)); }
int y16_of(double db) { return std::clamp((int)lrint((kZero - db * kPerDb) * 16), kTop * 16, kBottom * 16); }  // in sixteenths of a pixel

class EqScreen : public Screen {
 public:
  explicit EqScreen(App& a) {
    for (int i = 0; i < kPts; i++) hz_[i] = 40 * pow(400.0, 4.0 * i / (kX1 - kX0));
    for (int k = 0; k < 3; k++) dot_x_[k] = x_of(kDots[k]);
    update(a);
  }
  void draw(Canvas& c, App& a) override {
    Sink& s = a.audio().sink();
    playing_ = a.now().playing;
    if (playing_ && mono_ms() - bars_at_ >= 100) {
      int r = a.audio().out_rate();
      s.spectrum.bars(bars_, r ? r : 44100);
      bars_at_ = mono_ms();
    } else if (!playing_) {
      std::fill(bars_, bars_ + dsp::Spectrum::kBars, 0);
    }
    update(a);
    a.draw_bar(c, tr("Equaliser"));
    for (int x = kX0; x < kX1; x += 8) c.rect(x, kZero, 4, 1, theme::faint);
    for (int b = 0; b < dsp::Spectrum::kBars; b++) {
      int h = bars_[b] * 110 / 100;  // up to 110 pixels
      if (h) c.rect(kX0 + b * (kX1 - kX0) / dsp::Spectrum::kBars, kBottom - h, 8, h, theme::line);
    }
    for (int i = 0; i + 1 < kPts; i++) c.stroke((kX0 + 4 * i) * 16, curve_[i], (kX0 + 4 * i + 4) * 16, curve_[i + 1], 3, theme::accent);
    for (int k = 0; k < 3; k++) {
      int x = dot_x_[k], y = dot_y_[k];
      if (k == sel_) { c.circle(x, y, 9, theme::accent); c.arc(x, y, 9, 2, 0, 360, theme::text); }
      else c.arc(x, y, 6, 2, 0, 360, theme::text);
    }
    for (int k = 0; k < 3; k++) {
      bool on = k == sel_;
      int db = key_[k];
      c.round_rect(12 + 102 * k, 162, 92, 44, 9, on ? theme::accent : theme::panel);
      c.text(12 + 102 * k, 178, tr(kNames[k]), 14, on ? theme::on_accent_dim : theme::dim, false, 92, Align::Center);
      c.text(12 + 102 * k, 199, db > 0 ? strf("+%d dB", db) : strf("%d dB", db), 17, on ? theme::on_accent : theme::text, true, 92, Align::Center);
    }
    c.text(0, 227, tr("Turn: level   Press: next point"), 14, theme::dim, false, 320, Align::Center);
  }
  bool event(const Event& e, App& a) override {
    if (e.type == Event::Turn) {
      if (e.delta) {
        std::atomic<int>* lv[3] = {&a.audio().sink().bass, &a.audio().sink().mid, &a.audio().sink().treble};
        int v = std::clamp(*lv[sel_] + (e.delta > 0 ? 1 : -1), -dsp::Tone::kMax, dsp::Tone::kMax);
        *lv[sel_] = v;
        a.store().seti(kKeys[sel_], v);
      }
      return true;
    }
    if (e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Right)) {
      sel_ = (sel_ + 1) % 3;
      return true;
    }
    return false;
  }
  bool animated() override { return playing_; }
  bool watches_spectrum() override { return true; }

 private:
  // The curve and the points are worked out only when a level or the rate has changed.
  void update(App& a) {
    Sink& s = a.audio().sink();
    int r = a.audio().out_rate();
    int key[4] = {s.bass, s.mid, s.treble, r};
    if (std::equal(key, key + 4, key_)) return;
    std::copy(key, key + 4, key_);
    double rate = r ? r : 44100;
    for (int i = 0; i < kPts; i++) curve_[i] = y16_of(dsp::tone_db(hz_[i], key[0], key[1], key[2], rate));
    for (int k = 0; k < 3; k++) dot_y_[k] = (y16_of(dsp::tone_db(kDots[k], key[0], key[1], key[2], rate)) + 8) >> 4;
  }
  int sel_ = 0;
  int key_[4] = {-99, -99, -99, -1};  // the levels and rate the curve was worked out for
  double hz_[kPts];
  int curve_[kPts] = {};              // y of each point, in sixteenths of a pixel
  int dot_x_[3] = {}, dot_y_[3] = {};
  uint8_t bars_[dsp::Spectrum::kBars] = {};
  int64_t bars_at_ = 0;
  bool playing_ = false;
};
}  // namespace

std::shared_ptr<Screen> make_eq_screen(App& a) { return std::make_shared<EqScreen>(a); }
