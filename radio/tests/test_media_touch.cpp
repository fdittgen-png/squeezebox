// The Touch's own parts: files on a card (made by card.py), the player, the outputs' arithmetic and the touch screen.
#include <algorithm>
#include <cmath>
#include <cstring>
#include <linux/input.h>
#include <sys/stat.h>
#include <unistd.h>

#include "../src/dsp.h"
#include "../src/hw.h"
#include "../src/library.h"
#include "../src/player.h"
#include "../src/sink_touch.h"
#include "test.h"

static std::string card() { const char* e = getenv("SBTOUCH_CARD"); return e ? e : ""; }
using Pcmv = std::vector<int32_t>;
static Pcmv left(const std::string& p, int start, int& rate, std::string* codec = nullptr) {
  Pcmv v;
  std::string err;
  auto f = MediaFile::open(p, start, MediaFile::Off, &err);
  if (!f) { printf("   %s: %s\n", p.c_str(), err.c_str()); return v; }
  PcmBlock b;
  while (f->decode(b)) {
    rate = b.rate;
    for (size_t i = 0; i < b.lr.size(); i += 2) v.push_back(b.lr[i]);
    b.clear();
  }
  if (codec) *codec = f->codec;
  return v;
}
// Difference between a[at...] and b[...], in dB below the signal
static double diff(const Pcmv& a, size_t at, const Pcmv& b, size_t bat, size_t n) {
  double e = 0, s = 1;
  for (size_t i = 0; i < n; i++) {
    double x = at + i < a.size() ? a[at + i] : 0, y = bat + i < b.size() ? b[bat + i] : 0;
    e += (x - y) * (x - y);
    s += y * y;
  }
  return 10 * log10(e / s + 1e-20);
}

static void formats() {
  std::string dir = card() + "/Formats/";
  int rate = 0;
  Pcmv ref = left(dir + "wav.wav", 0, rate);
  CHECK_EQ((int)ref.size(), 44100 * 6);
  if (ref.size() < 44100 * 6) return;
  struct { const char* f; const char* codec; double exact, seek; int slip = 0; } t[] = {
      {"alac.m4a", "ALAC", -190, -190}, {"flac.flac", "FLAC", -190, -190}, {"wavpack.wv", "WavPack", -190, -190}, {"tta.tta", "TTA", -190, -190},
      {"aiff.aif", "PCM", -190, -190}, {"wav.wav", "PCM", -190, -190}, {"mka.mka", "FLAC", -80, -190, 24}, {"mp3.mp3", "MP3", -40, -60}, {"vbr.mp3", "MP3", -30, -60},
      {"aac.m4a", "AAC", -40, -60}, {"vorbis.ogg", "Vorbis", -30, -60}, {"wma.wma", "WMA", 0, -40, 5000}, {"mp2.mp2", "MP2", 0, -50}, {"ac3.ac3", "AC-3", 0, -50, 50}};
  for (auto& x : t) {
    int fails = g_fail;
    std::string codec;
    Pcmv all = left(dir + x.f, 0, rate, &codec);
    CHECK_EQ(codec, std::string(x.codec));
    CHECK_EQ(rate, 44100);
    if (x.exact < 0) {  // same length, same place, same sound
      CHECK(abs((int)all.size() - (int)ref.size()) <= (x.exact < -100 ? 0 : 1));
      CHECK(diff(all, 1000, ref, 1000, ref.size() - 2000) < x.exact);
    } else CHECK(all.size() > ref.size() - 2100 && all.size() < ref.size() + 4000);
    for (int ms : {10, 1234, 4321}) {  // a seek lands on the very sample, or close to it where the file has only coarse times
      Pcmv s = left(dir + x.f, ms, rate);
      size_t at = (size_t)((int64_t)ms * 44100 / 1000);
      double d = 0;
      for (int o = 0; o <= x.slip && d >= x.seek; o++) d = std::min(diff(s, 200, all, at + 200 + o, 20000), (int)at < o ? 0.0 : diff(s, 200, all, at + 200 - o, 20000));
      CHECK(d < x.seek);
      if (d >= x.seek) printf("   seek to %d ms: %.1f dB\n", ms, d);
    }
    if (g_fail != fails) printf("   in %s (%d samples, %.1f dB)\n", x.f, (int)all.size(), diff(all, 1000, ref, 1000, ref.size() - 2000));
  }
  std::string codec;
  Pcmv op = left(dir + "opus.opus", 0, rate, &codec);
  CHECK_EQ(codec, std::string("Opus"));
  CHECK_EQ(rate, 48000);
  CHECK(abs((int)op.size() - 48000 * 6) <= 1);
  auto level = [](const Pcmv& v, size_t from, int rate) {
    double c = 0, s = 0, e = 0;
    int n = rate / 2;
    for (int i = 0; i < n; i++) { double p = 2 * M_PI * 1000 * i / rate, x = v[from + i] / (double)dsp::kFs; c += x * cos(p); s += x * sin(p); e += x * x; }
    double a = 2 * hypot(c, s) / n;
    return std::make_pair(20 * log10(a), 10 * log10(e / n - a * a / 2 + 1e-15));
  };
  Pcmv d = left(dir + "dsd.dsf", 0, rate, &codec);
  CHECK_EQ(codec, std::string("DSD64"));
  CHECK_EQ(rate, 352800);
  if (rate) {
    // On its way to the converters the noise above the audible range goes away.
    dsp::Resampler rs;
    std::vector<int32_t> in, out;
    for (int32_t v : d) { in.push_back(v); in.push_back(v); }
    rs.init(rate, 44100);
    rs.run(in.data(), (int)d.size(), out);
    d.clear();
    for (size_t i = 0; i < out.size(); i += 2) d.push_back(out[i]);
    rate = 44100;
    auto l = level(d, 10000, rate); CHECK(fabs(l.first - 20 * log10(0.4)) < 1); CHECK(l.second < -78); if (l.second >= -78) printf("   DSD at %d Hz: %.1f dB, noise %.1f dB\n", rate, l.first, l.second); }
  Pcmv m = left(dir + "center51.flac", 0, rate);
  if (m.size() > 40000) CHECK(level(m, 10000, rate).first > -30);  // speech from the middle is on both sides
  else CHECK(false);
  CHECK(!MediaFile::open(card() + "/Music/broken.mp3"));
  CHECK(!MediaFile::open(card() + "/nothing.flac"));
}

static void pictures() {
  Image i = decode_picture(read_file(card() + "/Holiday/0.jpg", 1 << 22), 480, 272);
  CHECK(i.h > i.w);  // turned upright
  CHECK(i.h <= 272 && i.h > 260);
  std::string c = embedded_cover(card() + "/Music/The Band/Second/CD1/1.flac");
  CHECK(!c.empty());
  i = decode_picture(c, 176, 176);
  CHECK_EQ(i.w, 176);
  CHECK(embedded_cover(card() + "/Music/loose.mp3").empty());
  CHECK_EQ(Library::folder_cover(card() + "/Music/The Band/First (1999)"), card() + "/Music/The Band/First (1999)/cover.jpg");
  CHECK(!decode_picture("nonsense", 100, 100));
}

static void library() {
  std::string media = card().substr(0, card().rfind('/')), data = media + "/data";
  if (system(("rm -rf '" + data + "'; mkdir -p '" + data + "'").c_str())) CHECK(false);
  setenv("SBTOUCH_MOUNTS", ("/dev/mmcblk0p1 " + card() + " vfat rw 0 0").c_str(), 1);
  auto wait = [](Library& l) { for (int i = 0; i < 200 && (l.searching() || l.catalog()->songs.empty()); i++) sleep_ms(50); };
  auto at = [](const Catalog& c, const std::string& n) { for (auto& a : c.albums) if (a.name == n) return &a; return (const Album*)nullptr; };
  {
    Library l(media, data);
    l.start();
    wait(l);
    auto c = l.catalog();
    CHECK_EQ(l.drives().size(), (size_t)1);
    CHECK_EQ(l.drives()[0].name, std::string("SD card"));
    CHECK_EQ(c->albums.size(), (size_t)3);
    auto *f = at(*c, "First"), *s = at(*c, "Second"), *p = at(*c, "Party");
    CHECK(f && s && p);
    if (f && s && p) {
      CHECK_EQ(f->artist, std::string("The Band"));
      CHECK_EQ(f->year, 1999);
      CHECK_EQ(f->songs.size(), (size_t)3);
      CHECK_EQ(c->songs[f->songs[1]].title, std::string("Élan"));
      CHECK_EQ(s->year, 2004);
      CHECK_EQ(s->songs.size(), (size_t)4);
      CHECK_EQ(c->songs[s->songs[2]].title, std::string("Disc 2 song 1"));
      CHECK_EQ(p->artist, std::string("Various artists"));
      CHECK_EQ(p->songs.size(), (size_t)3);
    }
    CHECK_EQ(c->artists.size(), (size_t)3);  // Anna, The Band, Various artists
    CHECK_EQ(c->artists[0].first, std::string("anna"));
    CHECK_EQ(c->genres.size(), (size_t)2);
    CHECK_EQ(c->playlists.size(), (size_t)2);
    CHECK_EQ(c->picture_dirs.size(), (size_t)1);
    bool plain = false;
    for (auto& x : c->songs) if (x.title == "untagged name") plain = x.seconds == 1;
    CHECK(plain);
  }
  {  // the second time everything comes from the index; a changed card is noticed
    std::string extra = card() + "/Music/new.mp3";
    if (system(("cp '" + card() + "/Music/loose.mp3' '" + extra + "'").c_str())) CHECK(false);
    Library l(media, data);
    size_t first = 0;
    l.on_change = [&] { if (!first) first = l.catalog()->songs.size(); };
    l.start();
    wait(l);
    CHECK_EQ(l.catalog()->songs.size(), first + 1);
    unlink(extra.c_str());
    l.rescan();
    for (int i = 0; i < 100 && l.catalog()->songs.size() != first; i++) sleep_ms(50);
    CHECK_EQ(l.catalog()->songs.size(), first);
  }
  auto v = Library::read_playlist(card() + "/Lists/mine.m3u");
  CHECK_EQ(v.size(), (size_t)2);
  if (v.size() == 2) CHECK(ends_with(v[0], "/Music/Party/2.mp3"));
  v = Library::read_playlist(card() + "/Lists/radio.pls");
  CHECK(v.size() == 1 && v[0] == "http://example.org/live");
  auto d = Library::parse_mounts("/dev/root / ubifs\n/dev/sda1 /media/sda1 ntfs\n/dev/sdb1 /media/My\\040Disk vfat\n/dev/mmcblk0p1 /media/mmcblk0p1 vfat\n", "/media");
  CHECK_EQ(d.size(), (size_t)3);
  if (d.size() == 3) { CHECK_EQ(d[0].name, std::string("USB drive 1")); CHECK_EQ(d[1].mount, std::string("/media/My Disk")); CHECK_EQ(d[2].name, std::string("SD card")); }
  CHECK_EQ(sort_key("The Édith"), std::string("edith"));
  CHECK_EQ(sort_key("The"), std::string("the"));
}

static std::vector<Song> songs(const std::vector<std::string>& f) { std::vector<Song> v; for (auto& p : f) { Song s; s.path = card() + p; s.title = p; v.push_back(s); } return v; }
static Pcmv read_out(const std::string& wav) {
  std::string d = read_file(wav, 1 << 26);
  Pcmv v(d.size() / 8);
  for (size_t i = 0; i < v.size(); i++) memcpy(&v[i], d.data() + i * 8, 4);
  return v;
}
struct Rig {
  std::string wav;
  Audio a;
  LocalPlayer p;
  static AudioConfig cfg(const std::string& w) { AudioConfig c; c.wav = w; return c; }
  explicit Rig(const std::string& name) : wav("/tmp/sbtouch-" + std::to_string(getpid()) + name), a(cfg(wav)), p(a) { a.start(); a.set_volume(100); }
  ~Rig() { p.stop(); a.stop(); unlink(wav.c_str()); }
  Pcmv recording() { a.stop(); return read_out(wav); }  // stopping writes the rest of the file
  bool until(const std::function<bool()>& f, int ms) { for (int64_t e = mono_ms() + ms; mono_ms() < e; sleep_ms(20)) { p.tick(); if (f()) return true; } return false; }
};

static void exact() {
  // At full volume the converters get the very samples of the file.
  int rate = 0;
  Pcmv want = left(card() + "/Formats/noise.flac", 0, rate);
  CHECK_EQ(rate, 96000);
  Rig r("noise");
  r.p.play(songs({"/Formats/noise.flac"}), 0);
  CHECK(r.until([&] { return !r.p.active(); }, 6000));
  Pcmv got = r.recording();
  auto s24 = [](int32_t v) { int32_t o[1]; dsp::to_s24(&v, o, 1); return o[0]; };
  size_t at = 0, same = 0;
  while (at < got.size() && got[at] != s24(want[0])) at++;
  while (same < want.size() && at + same < got.size() && got[at + same] == s24(want[same])) same++;
  CHECK_EQ(same, want.size());
}
static void gapless(const std::string& ext, double limit) {
  Rig r(ext);
  r.p.play(songs({"/Gapless/1." + ext, "/Gapless/2." + ext}), 0);
  bool second = false;
  CHECK(r.until([&] { if (r.p.index() == 1 && r.p.active()) second = true; return !r.p.active(); }, 9000));
  CHECK(second);
  Pcmv g = r.recording();
  // The whole is one tone: what a fitted 997 Hz leaves over around the cut has to be small.
  size_t a = 0;
  while (a < g.size() && !g[a]) a++;
  const int w = 4410;
  double worst = -200;
  if (g.size() < a + 44100 * 3) { CHECK(false); return; }
  double w0 = 2 * M_PI * 997 / 44100, c = 0, s = 0;
  for (int i = 0; i < 44100; i++) { c += g[a + i] * cos(w0 * i); s += g[a + i] * sin(w0 * i); }  // phase from the first second
  c /= 22050; s /= 22050;
  for (size_t b = 4410; b + w < 44100 * 3; b += w) {
    double e = 0;
    for (int i = 0; i < w; i++) { double x = g[a + b + i] - c * cos(w0 * (double)(b + i)) - s * sin(w0 * (double)(b + i)); e += x * x; }
    worst = std::max(worst, 10 * log10(e / w / 8388608.0 / 8388608.0 + 1e-20));
  }
  CHECK(worst < limit);
  if (worst >= limit) printf("   %s: %.1f dB beside the tone\n", ext.c_str(), worst);
}

static void player() {
  Rig r("player");
  std::string e = "/Music/The Band/First (1999)/0";
  auto five = songs({e + "1 x.mp3", e + "2 x.mp3", e + "3 x.mp3", "/Music/loose.mp3", "/Formats/flac.flac"});
  r.p.play(five, 4);
  CHECK(r.until([&] { return r.p.sounding(); }, 3000));
  CHECK_EQ(r.p.total(), 6);
  r.p.seek(4);
  CHECK(r.until([&] { return r.p.sounding() && r.p.seconds() >= 4; }, 1500));
  r.p.pause(true);
  int at = r.p.seconds();
  sleep_ms(1200);
  CHECK(abs(r.p.seconds() - at) <= 1);
  CHECK(!r.p.playing());
  // stop and go on later, from a stored queue too
  r.p.stop();
  std::string s = r.p.dump();
  Catalog c;
  c.songs = five;
  {
    Rig q("player2");
    q.p.restore(s, c);
    CHECK_EQ(q.p.index(), 4);
    CHECK(abs(q.p.seconds() - at) <= 1);
    q.p.toggle();
    CHECK(q.until([&] { return q.p.sounding(); }, 3000));
    CHECK(q.p.seconds() >= 4);
  }
  // Shuffle plays each song once
  r.p.set_shuffle(true);
  r.p.play(five, -1);
  std::vector<int> seen{r.p.index()};
  for (int i = 0; i < 4; i++) { r.p.step(1); seen.push_back(r.p.index()); }
  std::sort(seen.begin(), seen.end());
  CHECK(seen == (std::vector<int>{0, 1, 2, 3, 4}));
  r.p.set_shuffle(false);
  // Changes of the queue leave the current song alone
  r.p.jump(1);
  r.p.add(songs({"/Music/Party/1.mp3"}), true);
  CHECK_EQ(r.p.queue()[2].title, std::string("/Music/Party/1.mp3"));
  r.p.remove(0);
  CHECK_EQ(r.p.index(), 0);
  CHECK_EQ(r.p.song()->title, e + "2 x.mp3");
  r.p.step(1);
  CHECK_EQ(r.p.song()->title, std::string("/Music/Party/1.mp3"));
  // A broken file is skipped, alone it says why
  r.p.play(songs({"/Music/loose.mp3", "/Music/broken.mp3", "/Music/Party/1.mp3"}), 0);
  CHECK(r.until([&] { return r.p.index() == 2 && r.p.sounding(); }, 5000));
  r.p.play(songs({"/Music/broken.mp3"}), 0);
  CHECK(r.until([&] { return !r.p.active(); }, 3000));
  CHECK(!r.p.error().empty());
  // Repeat one
  r.p.set_repeat(LocalPlayer::One);
  r.p.play(songs({"/Music/loose.mp3", "/Music/Party/1.mp3"}), 0);
  sleep_ms(100);
  r.until([&] { return false; }, 2600);
  CHECK_EQ(r.p.index(), 0);
  CHECK(r.p.active());
}

static void outputs() {
  auto c = parse_cards(" 0 [TXRX           ]: TXRX - TXRX\n                      TXRX (tx)\n 1 [fab4           ]: fab4 - fab4\n                      x\n 3 [DAC            ]: USB-Audio - My [very] good DAC\n                      y\n");
  CHECK_EQ(c.size(), (size_t)3);
  if (c.size() == 3) { CHECK_EQ(c[2].index, 3); CHECK_EQ(c[2].id, std::string("DAC")); CHECK_EQ(c[2].name, std::string("My [very] good DAC")); }
  std::vector<int> all{44100, 48000, 88200, 96000}, dig{32000, 44100, 48000, 88200, 96000, 176400, 192000};
  CHECK_EQ(best_rate(44100, all), 44100);
  CHECK_EQ(best_rate(22050, all), 44100);
  CHECK_EQ(best_rate(32000, all), 96000);
  CHECK_EQ(best_rate(32000, dig), 32000);
  CHECK_EQ(best_rate(192000, all), 96000);
  CHECK_EQ(best_rate(176400, all), 88200);
  CHECK_EQ(best_rate(192000, dig), 192000);
  CHECK_EQ(best_rate(96000, {48000}), 48000);
  int32_t in[2] = {0x123456, -2};
  uint8_t o[8];
  pack_samples(in, o, 2, SampleFormat::S24_3);
  CHECK(o[0] == 0x56 && o[1] == 0x34 && o[2] == 0x12 && o[3] == 0xFE && o[4] == 0xFF && o[5] == 0xFF);
  pack_samples(in, o, 2, SampleFormat::S32);
  int32_t w;
  memcpy(&w, o + 4, 4);
  CHECK_EQ(w, -512);
  CHECK(usb_needs_help("DAC at usb-fsl-ehci.0-1, full speed : USB Audio\n  Endpoint: 3 OUT (ASYNC)\n"));
  CHECK(!usb_needs_help("DAC at usb-fsl-ehci.0-1.2, full speed : USB Audio\n  Endpoint: 3 OUT (ASYNC)\n"));
  CHECK(!usb_needs_help("DAC at usb-fsl-ehci.0-1, high speed : USB Audio\n  Endpoint: 3 OUT (ASYNC)\n"));
  CHECK(!usb_needs_help("DAC at usb-fsl-ehci.0-1, full speed : USB Audio\n  Endpoint: 3 OUT (ADAPTIVE)\n"));
}

static void touch() {
  TouchLogic t(3000, 2000, 480, 272);
  auto put = [&](int x, int y, int fingers, int64_t now) {  // in pixels
    t.raw(EV_ABS, ABS_X, (479 - x) * 3001 / 480 + 3, now);
    t.raw(EV_ABS, ABS_Y, (271 - y) * 2001 / 272 + 3, now);
    t.raw(EV_ABS, ABS_MISC, fingers, now);
    t.raw(EV_SYN, SYN_REPORT, 0, now);
  };
  auto types = [&] { std::string s; for (auto& e : t.out) s += e.type == Event::Down ? 'd' : e.type == Event::Tap ? 't' : e.type == Event::Long ? 'l' : e.type == Event::Drag ? 'm' : e.type == Event::Up ? 'u' : '?'; return s; };
  put(100, 50, 1, 0);
  CHECK(!t.out.empty() && abs(t.out[0].x - 100) <= 1 && abs(t.out[0].y - 50) <= 1);
  put(103, 52, 1, 40);  // slips a little
  put(103, 52, 0, 90);
  CHECK_EQ(types(), std::string("dtu"));
  t.out.clear();
  put(200, 200, 1, 1000);
  t.tick(1500);
  t.tick(1750);
  put(200, 200, 0, 1900);
  CHECK_EQ(types(), std::string("dlu"));  // held: no tap at the end
  t.out.clear();
  for (int i = 0; i <= 10; i++) put(200, 250 - i * 10, 1, 2000 + i * 10);
  put(200, 150, 0, 2105);
  CHECK_EQ(types().front(), 'd');
  CHECK_EQ(types().back(), 'u');
  CHECK(types().find('t') == std::string::npos);
  CHECK(t.out.back().dy < -800 && t.out.back().dy > -1200);  // a flick at 1000 pixels a second
  int sum = 0;
  for (auto& e : t.out) if (e.type == Event::Drag) sum += e.dy;
  CHECK(abs(sum + 100) <= 2);
  t.out.clear();
  for (int i = 0; i <= 10; i++) put(200, 250 - i * 10, 1, 3000 + i * 10);
  put(200, 150, 0, 3400);  // rested before letting go
  CHECK_EQ(t.out.back().dy, 0);
}

void test_touch() {
  outputs();
  touch();
}
static bool have_card() { if (card().empty()) { printf("SBTOUCH_CARD is not set: no tests with files\n"); CHECK(false); return false; } return true; }
void test_media() { if (!have_card()) return; formats(); pictures(); library(); }
void test_player() { if (!have_card()) return; exact(); player(); }
void test_gapless() {
  if (!have_card()) return;
  gapless("flac", -88);
  gapless("mp3", -60);
  gapless("m4a", -40);
  gapless("ogg", -50);
}
