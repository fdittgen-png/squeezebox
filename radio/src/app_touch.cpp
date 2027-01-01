// What only the Touch does: choice of outputs, controls of the player screen.
#include <algorithm>
#include <cmath>

#include "app.h"
#include "sink_touch.h"

bool App::can_step() { return mode_ == Mode::Radio ? radio_.can_skip() : now().can_skip; }
void App::seek(double p) {
  if (source()) source()->seek((int)(p * now().total));
  dirty_ = true;
}
void App::cycle(bool shuffle) {
  if (mode_ == Mode::Server) { server_.cmd({"button", shuffle ? "shuffle" : "repeat"}); toast(shuffle ? "Shuffle changed" : "Repeat changed", shuffle ? Icon::Shuffle : Icon::Repeat); }
  else if (mode_ == Mode::Local || mode_ == Mode::None) local_.cycle(shuffle);
}
void App::now_controls(Canvas& c, const Control& ctl) {
  if (mode_ == Mode::Local) {
    auto& p = local_.player;
    ctl(Icon::Shuffle, 36, 60, 26, p.shuffle() ? theme::accent : theme::faint, [this] { cycle(true); });
    ctl(Icon::Repeat, 96, 60, 26, p.repeat() ? theme::accent : theme::faint, [this] { cycle(false); });
    if (p.repeat() == LocalPlayer::One) c.text(86, 244, "1", 14, theme::accent, true, 20, Align::Center);
    ctl(Icon::Queue, 384, 60, 26, theme::text, [this] { open_queue(); });
  }
  if (mode_ == Mode::Radio) {
    bool fav = is_favorite(radio_.station);
    ctl(fav ? Icon::StarFull : Icon::Star, 36, 64, 28, fav ? theme::accent : theme::text, [this] { add_favorite(radio_.station); });
  }
}

// ---- Outputs ----
void App::setup_outputs() {
  sink_fixed_ = st_.geti("fixed_volume", 0);
  local_.player.set_gain((MediaFile::Gain)st_.geti("levelling", 0));
  configure_outputs(audio_.sink(), st_.geti("outputs", 0), st_.geti("usb_audio", 1), sink_fixed_);
}
void App::open_sound() {
  auto s = std::make_shared<ListScreen>("Sound");
  auto redraw = [this] { setup_outputs(); back(); open_sound(); };
  static const char* names[] = {"All outputs", "Digital only", "Analogue only"};
  int o = std::min(2, std::max(0, st_.geti("outputs", 0)));
  Row r;
  r.icon = Icon::Speaker; r.text = "Outputs"; r.value = names[o]; r.arrow = true;
  r.sub = o == 1 ? "Optical and coaxial, up to 192 kHz" : o == 2 ? "Up to 96 kHz" : "Analogue, optical and coaxial, up to 96 kHz";
  r.ok = [this, o, redraw] { choose("Outputs", {"All outputs, up to 96 kHz", "Optical and coaxial, up to 192 kHz", "Analogue only"}, o, [this, redraw](int i) { st_.seti("outputs", i); redraw(); }); };
  s->rows.push_back(r);
  if (usb_present(audio_.sink()) || !st_.geti("usb_audio", 1)) {
    std::string n = usb_output(audio_.sink());
    Row u;
    u.icon = Icon::Usb; u.text = "USB converter"; u.sub = n.empty() ? "Not used" : n; u.check = st_.geti("usb_audio", 1);
    u.ok = [this, redraw] { st_.seti("usb_audio", !st_.geti("usb_audio", 1)); redraw(); };
    s->rows.push_back(u);
  }
  Row f;
  f.icon = Icon::Lock; f.text = "Fixed volume"; f.check = sink_fixed_;
  f.sub = "Full signal, for an amplifier with its own control";
  f.ok = [this, redraw] {
    if (sink_fixed_) { st_.seti("fixed_volume", 0); redraw(); return; }
    push(std::make_shared<NoteScreen>("Fixed volume", "Music will play at full level from now on. Turn your amplifier down before you go on.", Icon::Speaker, [this, redraw] { st_.seti("fixed_volume", 1); back(); redraw(); }, "Go on"));
  };
  s->rows.push_back(f);
  if (!drives_.empty()) {
    static const char* g[] = {"Off", "Each song", "Each album"};
    int cur = std::min(2, std::max(0, st_.geti("levelling", 0)));
    Row l;
    l.icon = Icon::Music; l.text = "Equal loudness"; l.sub = "For files that say how loud they are. Off leaves every sample as it is"; l.value = g[cur]; l.arrow = true;
    l.ok = [this, cur, redraw] { choose("Equal loudness", {g[0], g[1], g[2]}, cur, [this, redraw](int i) { st_.seti("levelling", i); redraw(); }); };
    s->rows.push_back(l);
  }
  s->select(0);
  push(s);
}
