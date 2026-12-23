// What only the Touch does: choice of outputs, controls of the player screen.
#include <algorithm>
#include <cmath>

#include "app.h"
#include "sink_touch.h"

void App::change_volume(int d) {
  if (mode_ == Mode::Blu) { input({Event::Volume, Key::None, d}); return; }
  if (mute_ && d > 0) set_mute(false);
  set_volume(vol_ + d);
}
bool App::can_step() {
  switch (mode_) {
    case Mode::Radio: {
      if (stations("favs").size() > 1) return true;
      int n = 0;
      for (int i = 1; i <= 6; i++) n += starts_with(st_.get("preset" + std::to_string(i)), "radio|");
      return n > 1;
    }
    case Mode::None: return false;
    default: return now().can_skip;
  }
}
void App::seek(double p) {
  NowPlaying n = now();
  int s = (int)(p * n.total);
  if (mode_ == Mode::Server) { server_cmd({"time", std::to_string(s)}); lms_now_.secs = s; lms_at_ = mono_ms(); }
  else if (mode_ == Mode::Blu) { blu_cmd(strf("/Play?seek=%d", s)); blu_st_.secs = s; blu_at_ = mono_ms(); }
  else if (mode_ == Mode::Local) { local_->seek(s); publish(); }
  dirty_ = true;
}
void App::cycle(bool shuffle) {
  if (local_ && (mode_ == Mode::Local || mode_ == Mode::None)) {
    if (shuffle) { local_->set_shuffle(!local_->shuffle()); toast(local_->shuffle() ? "Shuffle on" : "Shuffle off", Icon::Shuffle); }
    else { local_->set_repeat((LocalPlayer::Repeat)((local_->repeat() + 1) % 3)); static const char* t[] = {"Repeat off", "Repeat everything", "Repeat this song"}; toast(t[local_->repeat()], Icon::Repeat); }
    queue_at_ = -2;
    return;
  }
  if (mode_ == Mode::Server) { server_cmd({"button", shuffle ? "shuffle" : "repeat"}); toast(shuffle ? "Shuffle changed" : "Repeat changed", shuffle ? Icon::Shuffle : Icon::Repeat); }
}
void App::now_controls(Canvas& c, const Control& ctl) {
  if (mode_ == Mode::Local) {
    ctl(Icon::Shuffle, 36, 60, 26, local_->shuffle() ? theme::accent : theme::faint, [this] { cycle(true); });
    ctl(Icon::Repeat, 96, 60, 26, local_->repeat() ? theme::accent : theme::faint, [this] { cycle(false); });
    if (local_->repeat() == LocalPlayer::One) c.text(86, 244, "1", 14, theme::accent, true, 20, Align::Center);
    ctl(Icon::Queue, 384, 60, 26, theme::text, [this] { open_queue(); });
  }
  if (mode_ == Mode::Radio) {
    auto v = stations("favs");
    bool fav = std::any_of(v.begin(), v.end(), [&](const Station& x) { return x.url == station_.url; });
    ctl(fav ? Icon::StarFull : Icon::Star, 36, 64, 28, fav ? theme::accent : theme::text, [this] { add_favorite(station_); });
  }
}

// ---- Outputs ----
void App::setup_outputs() {
  sink_fixed_ = st_.geti("fixed_volume", 0);
  if (local_) local_->set_gain((MediaFile::Gain)st_.geti("levelling", 0));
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
