// The program as a whole, without a display and buttons: what a person does and what comes of it.
#include <algorithm>
#include <cstdlib>
#include <cstring>
#include <sys/resource.h>

#include "../src/app.h"
#if !SB_TOUCH
#include "../src/clock_radio.h"
#endif
#include "server.h"
#include "test.h"

namespace {
struct Bench {
  std::string dir;
  std::atomic<bool> net{true};
  std::unique_ptr<App> a;
  using Set = std::map<std::string, std::string>;
  explicit Bench(const Set& set) {
    char t[] = "/tmp/apptestXXXXXX";
    dir = mkdtemp(t);
    {
      Store s(dir + "/settings");
      s.set("country", "DE");
      s.set("tz", "UTC0");
      for (auto& x : set) s.set(x.first, x.second);
      s.flush();
    }
    AppConfig c;
    c.data = c.tmp = dir;
    c.share = TEST_DATA "/../../assets";
    c.media = dir + "/media";
    c.audio.wav = dir + "/out.wav";
    c.hardware = c.services = false;
    c.network = [this] { return (bool)net; };
    a.reset(new App(c));
  }
  ~Bench() { a.reset(); if (system(("rm -rf " + dir).c_str())) {} }
  bool until(std::function<bool()> f, int ms) {
    for (int64_t end = mono_ms() + ms; mono_ms() < end;) { if (f()) return true; a->step(20); }
    return f();
  }
  void run(int ms) { until([] { return false; }, ms); }
  void click(Key k) { a->input({Event::Press, k}); a->input({Event::Click, k}); a->step(0); a->render(); }
  bool at_home() { return dynamic_cast<ListScreen*>(a->top()) != nullptr; }
  bool on_now() { return a->top()->is_now(); }
  bool playing() { return a->mode() == Mode::Radio && a->now().playing && !a->now().waiting; }
  int heard() { return a->audio().sink().volume; }
#if SB_TOUCH
  void tap(int x, int y) {
    a->render();
    Event e{Event::Down};
    e.x = x; e.y = y;
    a->input(e); e.type = Event::Tap; a->input(e); e.type = Event::Up; a->input(e);
    a->step(0);
  }
#endif
};
std::string live() {
  static const std::string tone = read_file(TEST_DATA "/tone.mp3");
  std::string r = "HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\n\r\n";
  while (r.size() < 4000000) r += tone;
  return r;
}
std::string station(TestServer& t, const char* name) { Station s; s.name = name; s.url = t.url(std::string("/") + name); return s.dump(); }

void server_origin() {  // the bar names where the song comes from
  std::atomic<int> n{0};
  static const char* const urls[] = {"spoton://track:1", "applepodcast://1/http://a/b.mp3", "http://a/live", "file:///music/a.flac", ""};
  TestServer t([&](const std::string&, const std::string&) {
    return ok("application/json", strf("{\"result\":{\"mode\":\"play\",\"remote\":%d,\"playlist_loop\":[{\"title\":\"T%d\",\"url\":\"%s\"}]}}", n < 3, (int)n, urls[n]));
  });
  std::unique_ptr<ServerSource> srv;
  Bench b(Bench::Set{});
  App& a = *b.a;
  srv.reset(new ServerSource(a));
  srv->connect("127.0.0.1", t.port, "Test");
  a.take(Mode::Server);
  static const char* const names[] = {"Spotify", "Apple Podcasts", "Internet radio", "Lyrion library", "Test"};
  for (int i = 0; i < 5; i++) {
    n = i;
    NowPlaying p;
    CHECK(b.until([&] { srv->background(); p = NowPlaying(); srv->now(p); return p.title == strf("T%d", i); }, 5000));
    CHECK_EQ(p.source, std::string(names[i]));
    CHECK(p.logo.empty() == (i > 1));
  }
}
#if !SB_TOUCH
void home_follows() {  // the first line of the home screen follows the music while it is shown
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Morgen")}});
  App& a = *b.a;
  a.take(Mode::Radio);
  a.home();
  auto list = [&] { return dynamic_cast<ListScreen*>(a.top()); };
  auto line = [&](Icon i) { return [&, i] { return list() && list()->rows[0].sub == "Morgen" && list()->rows[0].icon == i; }; };
  CHECK(line(Icon::Pause)());
  list()->select(1);
  std::string chosen = list()->rows[1].text;
  a.toggle();  // as from a phone: the home screen stays
  CHECK(b.until(line(Icon::Play), 3000));
  a.toggle();
  CHECK(b.until(line(Icon::Pause), 3000));
  CHECK_EQ(list()->rows[list()->sel].text, chosen);  // the choice stays where it was
}
void knob_while_playing() {  // it shows what comes next, and never leaves the playing screen for nothing
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Abend")}});
  App& a = *b.a;
  auto turn = [&] { a.input({Event::Turn, Key::None, 1}); };
  b.click(Key::Play);
  CHECK(b.until([&] { return b.playing(); }, 5000));
  CHECK(a.top()->is_now());
  turn();
  auto l = dynamic_cast<ListScreen*>(a.top());
  CHECK(l && l->title == "Favourites");
  b.click(Key::Back);
  CHECK(a.top()->is_now());
  a.take(Mode::LineIn);
  a.show_now();
  turn();
  CHECK(a.top()->is_now());
  a.take(Mode::Server);
  a.show_now();
  turn();
  l = dynamic_cast<ListScreen*>(a.top());
  CHECK(l && l->title == "Queue");
}
void shuffle_repeat() {  // two lines of the menu, only where there is an order
  std::atomic<int> tracks{3}, shuffle{0}, repeat{0};
  TestServer t([&](const std::string&, const std::string& r) {
    auto set = [&](const char* what, std::atomic<int>& v) {
      size_t at = r.find(std::string("\"") + what + "\",\"");
      if (at != std::string::npos) v = atoi(r.c_str() + at + strlen(what) + 4);
    };
    set("shuffle", shuffle);
    set("repeat", repeat);
    return ok("application/json", strf("{\"result\":{\"mode\":\"play\",\"time\":5,\"duration\":100,\"playlist_tracks\":%d,\"playlist shuffle\":%d,\"playlist repeat\":%d,"
                                       "\"playlist_loop\":[{\"title\":\"T\",\"url\":\"u\"}]}}", (int)tracks, (int)shuffle, (int)repeat));
  });
  Bench b(Bench::Set{});
  App& a = *b.a;
  a.take(Mode::Server);
  a.server().connect("127.0.0.1", t.port, "Test");
  a.show_now();
  CHECK(b.until([&] { return a.now().has_order; }, 5000));
  a.now_menu();
  auto list = [&] { return dynamic_cast<ListScreen*>(a.top()); };
  auto find = [&](const char* text) { for (size_t i = 0; list() && i < list()->rows.size(); i++) if (list()->rows[i].text == text) return (int)i; return -1; };
  int s = find("Shuffle"), r = find("Repeat");
  CHECK(s > 0 && r > 0);
  if (s < 0 || r < 0) return;
  CHECK_EQ((int)list()->rows.size(), 5);  // fits without scrolling
  CHECK_EQ(list()->rows[s].check, 0);
  CHECK_EQ(list()->rows[r].value, std::string("Off"));
  list()->select(s);
  b.click(Key::Ok);  // the menu stays open and shows the new state
  CHECK_EQ(list()->rows[s].check, 1);
  CHECK(b.until([&] { return shuffle == 1; }, 3000));
  list()->select(r);
  static const struct { const char* name; int value; } steps[] = {{"All", 2}, {"One song", 1}, {"Off", 0}, {"All", 2}};
  for (auto& x : steps) {
    b.click(Key::Ok);
    CHECK_EQ(list()->rows[r].value, std::string(x.name));
    CHECK(b.until([&] { return repeat == x.value; }, 3000));
  }
  CHECK_EQ((int)shuffle, 1);
  b.click(Key::Back);
  shuffle = 2;  // by album, chosen elsewhere: on here, and one press switches it off
  CHECK(b.until([&] { return a.now().shuffle == 2; }, 5000));
  a.now_menu();
  CHECK_EQ(list()->rows[s].check, 1);
  list()->select(s);
  b.click(Key::Ok);
  CHECK(b.until([&] { return shuffle == 0; }, 3000));
  b.click(Key::Back);
  tracks = 1;  // one song, or started from the Spotify app
  CHECK(b.until([&] { return !a.now().has_order; }, 5000));
  a.now_menu();
  CHECK(find("Queue") == 0 && find("Shuffle") < 0 && find("Repeat") < 0);
}
#endif
void podcast_jump() {  // the buttons jump within a podcast; held, they change the episode
  std::atomic<int> tracks{1}, time{100}, jumps{0}, index{0};
  std::atomic<bool> podcast{true};
  TestServer t([&](const std::string&, const std::string& r) {
    if (r.find("jump_") != std::string::npos) jumps++;
    if (r.find("\"index\",\"+1\"") != std::string::npos) index++;
    if (r.find("\"index\",\"-1\"") != std::string::npos) index--;
    if (r.find("\"time\",\"0\"") != std::string::npos) time = 0;
    return ok("application/json", strf("{\"result\":{\"mode\":\"pause\",\"time\":%d,\"duration\":1000,\"remote\":1,\"playlist_tracks\":%d,"
                                       "\"playlist_loop\":[{\"title\":\"T\",\"url\":\"%s\",\"buttons\":{\"rew\":15,\"fwd\":30}}]}}", (int)time, (int)tracks, podcast ? "applepodcast://1/http://a" : "http://a"));
  });
  Bench b(Bench::Set{});
  App& a = *b.a;
  a.take(Mode::Server);
  a.server().connect("127.0.0.1", t.port, "Test");
  a.show_now();
  CHECK(b.until([&] { return a.now().forward == 30 && a.now().back == 15; }, 5000));
  b.click(Key::Next);
  CHECK_EQ(a.now().secs, 130);  // at once, before the server has jumped
  b.click(Key::Next);
  CHECK_EQ(a.now().secs, 160);
  CHECK_EQ(a.now().jumped, 60);
  CHECK(b.until([&] { return jumps == 2; }, 3000));
  b.run(700);
  CHECK_EQ(a.now().secs, 160);  // the server still tells the old place
  b.click(Key::Prev);
  CHECK_EQ(a.now().secs, 145);
  CHECK_EQ(a.now().jumped, -15);
  time = 145;
  CHECK(b.until([&] { return a.now().jumped == 0; }, 4000));
  time = 990;
  CHECK(b.until([&] { return a.now().secs == 990; }, 5000));
  b.click(Key::Next);
  CHECK_EQ(a.now().secs, 995);
  auto hold = [&](Key k) { a.input({Event::Press, k}); a.input({Event::Hold, k}); };
  hold(Key::Next);  // the only episode: nothing happens
  hold(Key::Prev);  // back to its start
  CHECK(b.until([&] { return time == 0 && a.now().secs == 0; }, 5000));
  CHECK_EQ((int)index, 0);
  tracks = 3;
  CHECK(b.until([&] { return a.now().has_order; }, 5000));
  hold(Key::Next);
  CHECK(b.until([&] { return index == 1; }, 3000));
  hold(Key::Prev);
  CHECK(b.until([&] { return index == 0; }, 3000));
  podcast = false;  // anything else: as before
  CHECK(b.until([&] { return !a.now().forward; }, 5000));
  int before = jumps;
  b.click(Key::Next);
  CHECK_EQ(a.now().jumped, 0);
  CHECK(b.until([&] { return jumps == before + 1; }, 3000));
  hold(Key::Next);
  b.run(300);
  CHECK_EQ((int)index, 0);
}
void server_position() {  // it goes on evenly while the state is asked for again
  TestServer t([](const std::string&, const std::string&) {
    return ok("application/json", "{\"result\":{\"mode\":\"play\",\"time\":10,\"duration\":100000,\"playlist_loop\":[{\"title\":\"T\"}]}}");
  });
  std::unique_ptr<ServerSource> srv;  // outlives the program's threads
  Bench b(Bench::Set{});
  App& a = *b.a;
  srv.reset(new ServerSource(a));
  srv->connect("127.0.0.1", t.port, "Test");
  a.take(Mode::Server);
  auto now = [&] { srv->background(); NowPlaying n; srv->now(n); return n; };
  CHECK(b.until([&] { return now().playing; }, 5000));
  int most = 0, asked = t.connections;
  srv->skip(true);
  b.until([&] { most = std::max(most, now().secs); return false; }, 2500);
  CHECK(t.connections > asked + 1);  // the command, and the state after it
  CHECK(most >= 10 && most < 15);
}
void alarm() {
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Morgen")}, {"vol", "60"}, {"alarm_volume", "40"}});
  App& a = *b.a;
  b.click(Key::Power);
  CHECK(!a.power() && b.on_now());
  a.set_mute(true);
  a.ring(AlarmEntry());
  Screen* ring = a.top();
  CHECK(a.power() && a.ringing() && !b.on_now() && !b.at_home());
  CHECK(a.level().volume >= 10 && a.level().volume < 15 && !a.level().mute);
  CHECK(!a.audio().sink().mute);
  CHECK(b.until([&] { return b.playing(); }, 5000));
  CHECK(a.top() == ring);  // the station does not cover it
  a.input({Event::Volume, Key::None, 5});
  CHECK(a.ringing() && a.level().volume >= 15);
  // Any button: nine more minutes
  b.click(Key::Home);
  CHECK(!a.ringing() && a.snoozed() && !a.power() && b.on_now() && a.mode() == Mode::None);
  CHECK_EQ(b.heard(), 60);  // as loud as it was before
  CHECK(a.next_alarm(time(nullptr)) > time(nullptr) + 500);
  // Power switches the alarm off, not the radio on
  b.click(Key::Power);
  CHECK(!a.snoozed() && !a.power() && a.next_alarm(time(nullptr)) == 0);
  // The ringing screen never comes back
  b.click(Key::Ok);
  CHECK(a.power() && b.at_home());
  for (int i = 0; i < 5; i++) { b.click(Key::Back); CHECK(a.top() != ring); }
  // Switched on again while it waits: the person is up
  a.ring(AlarmEntry());
  a.answer_ring(true);
  b.click(Key::Ok);
  CHECK(a.power() && !a.snoozed());
  // Power while it rings
  a.ring(AlarmEntry());
  b.click(Key::Power);
  CHECK(!a.ringing() && !a.snoozed() && !a.power());
#if SB_TOUCH
  a.ring(AlarmEntry());
  b.tap(240, 170);
  CHECK(a.snoozed());
  b.run(600);
  b.tap(240, 230);  // the message is only put away
  CHECK(a.snoozed() && !a.power());
  b.tap(400, 240);
  CHECK(!a.snoozed() && !a.power());
#endif
}
#if !SB_TOUCH
void delete_alarm() {  // only after a second press
  Bench b(Bench::Set{});
  App& a = *b.a;
  auto list = [&] { return dynamic_cast<ListScreen*>(a.top()); };
  b.click(Key::Alarm);
  for (int i = 0; i < 3; i++) b.click(Key::Ok);  // new, hours, minutes
  CHECK(list() && list()->rows.back().text == "Delete this alarm");
  auto ask = [&] { list()->select((int)list()->rows.size() - 1); b.click(Key::Ok); CHECK(!list()); };
  ask();
  b.click(Key::Back);
  CHECK(list() && list()->rows.back().text == "Delete this alarm");
  CHECK(!a.store().get("alarms").empty());
  ask();
  b.click(Key::Ok);
  CHECK(list() && list()->rows.size() == 1);  // the list of alarms, with "New alarm" only
  CHECK(a.store().get("alarms").empty());
  b.click(Key::Back);
  CHECK(!list() || list()->title != "Alarm");  // nothing old lies below
}
#endif
void silent_alarm() {
  Bench b(Bench::Set{{"alarm_volume", "40"}});  // no station was ever played
  b.a->ring(AlarmEntry());
  CHECK_EQ((int)b.a->mode(), (int)Mode::None);
  CHECK(b.until([&] { return b.a->audio().level() > 1000; }, 16000));  // the tone, noticed however quietly it begins
  CHECK(b.a->ringing());
}
void on_and_off() {
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Abend")}});
  App& a = *b.a;
  // Off and on without music: the home screen, and quiet
  b.click(Key::Power);
  b.click(Key::Power);
  CHECK(a.power() && b.at_home() && a.mode() == Mode::None);
  b.click(Key::Play);
  CHECK(b.until([&] { return b.playing(); }, 5000));
  b.click(Key::Power);
  CHECK(!a.power() && a.mode() == Mode::None && b.on_now());
  b.click(Key::Power);  // goes on as an ordinary radio does
  CHECK(a.power() && a.mode() == Mode::Radio && a.now().title == "Abend");
  // Paused is not playing
  CHECK(b.until([&] { return b.playing(); }, 5000));
  b.click(Key::Pause);
  CHECK(!a.now().playing);
  b.click(Key::Power);
  b.click(Key::Power);
  CHECK(a.mode() == Mode::None && b.at_home());
}
void no_network() {
  std::atomic<bool> up{false};
  TestServer t([&](const std::string&, const std::string&) { return up ? live() : std::string("HTTP/1.1 503 No\r\nContent-Length: 0\r\n\r\n"); });
  Bench b(Bench::Set{{"last", station(t, "Fern")}});
  App& a = *b.a;
  auto has = [&](const char* w) { auto* l = dynamic_cast<ListScreen*>(a.top()); if (l) for (auto& r : l->rows) if (icontains(r.text, w)) return true; return false; };
  CHECK(!has("network"));
  b.net = false;
  CHECK(b.until([&] { return has("network"); }, 6000));  // where to change that is one step away
  b.click(Key::Play);
  CHECK(b.until([&] { return !a.now().error.empty(); }, 8000));
  CHECK(icontains(a.now().error, "No network"));
  up = true;
  b.net = true;
  CHECK(b.until([&] { return b.playing(); }, 9000));  // by itself
  CHECK(a.now().error.empty());
  // With a network the error is the station's
  up = false;
  Station s;
  s.name = "Weg";
  s.url = t.url("/weg");
  a.play_station(s);
  CHECK(b.until([&] { return !a.now().error.empty(); }, 8000));
  CHECK_EQ(a.now().error, std::string("The station does not answer"));
}
void presets() {
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"preset2", "radio|" + station(t, "Zwei")}, {"preset3", "blu|Jazz|Salon|10.0.0.9|%2FPlay"}, {"preset4", "unsinn"}, {"favs", station(t, "A") + "\n" + station(t, "B") + "\n"}});
  App& a = *b.a;
  a.save_preset(1);
  CHECK(a.store().get("preset1").empty());  // nothing plays
  a.recall(2);
  CHECK_EQ(a.now().title, std::string("Zwei"));
  a.save_preset(1);
  CHECK_EQ(a.store().get("preset1"), a.store().get("preset2"));
  a.recall(3);  // that player is not there: what plays goes on
  a.recall(4);
  a.recall(5);
  CHECK_EQ(a.now().title, std::string("Zwei"));
  b.click(Key::Next);
  CHECK_EQ(a.now().title, std::string("A"));
  b.click(Key::Prev);
  CHECK_EQ(a.now().title, std::string("B"));
  CHECK_EQ((int)a.stations("favs").size(), 2);
  b.click(Key::Add);
  CHECK_EQ((int)a.stations("favs").size(), 1);
  CHECK_EQ((int)a.stations("recent").size(), 3);
}
void server_gone() {
  Bench b(Bench::Set{});
  App& a = *b.a;
  a.take(Mode::Server);
  CHECK(!a.now().playing && icontains(a.now().error, "does not answer"));
  b.click(Key::Play);  // looks for it, and does not hang
  a.stop();
  a.take(Mode::None);
  CHECK_EQ((int)a.mode(), (int)Mode::None);
}
void server_fades() {  // around a pause: heard, but the volume set stays what it is
  Bench b(Bench::Set{{"vol", "40"}});
  App& a = *b.a;
  a.take(Mode::Server);
  a.fade_volume(0);
  CHECK_EQ(b.heard(), 0);
  CHECK_EQ(a.level().volume, 40);
  CHECK_EQ(a.store().geti("vol", 0), 40);
  a.fade_volume(41);  // rounding on the way there
  CHECK_EQ(b.heard(), 40);
  a.fade_volume(0);
  a.take(Mode::Radio);  // paused there, on with something else
  CHECK_EQ(b.heard(), 40);
  a.follow_volume(25);  // really set at the server
  CHECK_EQ(a.level().volume, 25);
  CHECK_EQ(b.heard(), 25);
}
void pictures_give_way() {
  int low = 0, normal = 0, before = getpriority(PRIO_PROCESS, 0);
  {
    Pool a(1, 15), b(1);
    std::atomic<int> done{0};
    a.add([&] { low = getpriority(PRIO_PROCESS, 0); done++; });
    b.add([&] { normal = getpriority(PRIO_PROCESS, 0); done++; });
    for (int i = 0; i < 200 && done < 2; i++) sleep_ms(10);
  }
  CHECK_EQ(low, 15);
  CHECK_EQ(normal, before);
}
std::string bmp(int w, int h) {  // white, 24 bit
  std::string s = "BM";
  auto le = [&](uint32_t v, int n) { for (; n--; v >>= 8) s += (char)v; };
  le(54 + w * h * 3, 4); le(0, 4); le(54, 4); le(40, 4); le(w, 4); le(h, 4); le(1, 2); le(24, 2);
  for (int i = 0; i < 6; i++) le(0, 4);
  return s + std::string((size_t)w * h * 3, '\xFF');
}
void picture_again() {  // one that did not come is asked for again, but not for ever
  std::atomic<int> late{0}, never{0};
  TestServer t([&](const std::string& path, const std::string&) {
    if (path == "/never") { never++; return std::string("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"); }
    return ++late < 2 ? std::string("HTTP/1.1 500 Busy\r\nContent-Length: 0\r\n\r\n") : ok("image/bmp", bmp(8, 8));
  });
  Bench b(Bench::Set{});
  auto have = [&](const char* p) { const Image* im = b.a->image(t.url(p), 40); return im && *im; };
  CHECK(!b.until([&] { return have("/late"); }, 1500));
  CHECK_EQ((int)late, 1);  // not at once
  CHECK(b.until([&] { return have("/late"); }, 4000));
  b.run(300);
  CHECK(have("/late"));
  CHECK_EQ((int)late, 2);
  b.until([&] { return have("/never"); }, 19500);  // after 3, 6 and 9 seconds
  CHECK_EQ((int)never, 4);
}
void large_pictures() {
  const int most = device::kTouch ? 2300 : 1500;  // multiples of 4, so that no line needs filling
  Image i = Image::decode(bmp(most, most), 120);
  CHECK(i.w == 120 && i.h == 120 && i.rgba[0] == 255);
  CHECK(!Image::decode(bmp(most + 4, most), 120));
}
#if !SB_TOUCH
// Opens the row with this text on the list shown.
void open_row(Bench& b, const char* text) {
  auto l = dynamic_cast<ListScreen*>(b.a->top());
  for (size_t i = 0; l && i < l->rows.size(); i++) if (l->rows[i].text == text) { l->select((int)i); b.click(Key::Ok); return; }
  CHECK(!"no such row");
}
// Equaliser: Settings > Equaliser. Turn sets the level of the chosen point, Ok or Right takes the next one, and the
// spectrum is watched exactly while the screen is the one shown.
void equaliser() {
  Bench b(Bench::Set{{"bass", "4"}, {"mid", "-2"}});
  App& a = *b.a;
  auto list = [&] { return dynamic_cast<ListScreen*>(a.top()); };
  auto turn = [&](int d) { a.input({Event::Turn, Key::None, d}); };
  Sink& s = a.audio().sink();
  CHECK(s.bass == 4 && s.mid == -2 && s.treble == 0);  // read at the start
  b.click(Key::Home);
  open_row(b, "Settings");
  open_row(b, "Playback");
  bool sound = false;
  for (auto& r : list()->rows) sound |= r.text == "Sound";
  CHECK(!sound && std::count_if(list()->rows.begin(), list()->rows.end(), [](const Row& r) { return r.text == "Equaliser"; }) == 1);
  open_row(b, "Equaliser");
  CHECK(list() == nullptr);  // a screen of its own
  CHECK(s.watch_spectrum);
  turn(1);  // bass: 4 to 5, heard and stored at once
  CHECK(s.bass == 5 && a.store().geti("bass", 0) == 5);
  for (int i = 0; i < 9; i++) turn(1);
  CHECK(s.bass == 6 && a.store().geti("bass", 0) == 6);  // clamped at +6
  turn(-1);
  turn(-1);  // one step per event
  CHECK(s.bass == 4);
  b.click(Key::Ok);  // the mids
  CHECK(s.mid == -2 && s.bass == 4);
  turn(-1);
  CHECK(s.mid == -3 && a.store().geti("mid", 0) == -3);
  for (int i = 0; i < 9; i++) turn(-1);
  CHECK(s.mid == -6 && a.store().geti("mid", 0) == -6);  // clamped at -6
  b.click(Key::Right);  // the treble
  for (int i = 0; i < 3; i++) turn(1);
  CHECK(s.treble == 3 && a.store().geti("treble", 0) == 3 && s.mid == -6);
  b.click(Key::Ok);  // after the treble comes the bass
  turn(-1);
  CHECK(s.bass == 3 && s.treble == 3);
  // Watched exactly while shown: Back, Home, the now-playing screen and power off all take it away
  b.click(Key::Back);
  CHECK(!s.watch_spectrum && list() && list()->title == "Playback");
  open_row(b, "Equaliser");
  CHECK(s.watch_spectrum);
  b.click(Key::Home);
  CHECK(!s.watch_spectrum && list());
  open_row(b, "Settings");
  open_row(b, "Playback");
  open_row(b, "Equaliser");
  CHECK(s.watch_spectrum);
  b.click(Key::NowPlaying);
  CHECK(!s.watch_spectrum && a.top()->is_now());
  b.click(Key::Back);
  CHECK(s.watch_spectrum && list() == nullptr);  // back on the equaliser
  b.click(Key::Power);
  CHECK(!a.power() && !s.watch_spectrum);
  b.click(Key::Power);
  CHECK(a.power() && !s.watch_spectrum && list());
  // The screen's words fit their places, in English and in French
  Canvas c;
  CHECK(c.load_fonts(TEST_DATA "/../../assets/fonts"));
  for (const char* lang : {"en", "fr"}) {
    set_language(lang);
    CHECK(c.text_width(tr("Turn: level   Press: next point"), 14) <= 296);
    for (const char* name : {"Bass", "Mids", "Treble"}) CHECK(c.text_width(tr(name), 14) <= 92);
  }
  set_language("fr");
  CHECK_EQ(std::string(tr("Equaliser")), std::string("Égaliseur"));
  CHECK_EQ(std::string(tr("Mids")), std::string("Médiums"));
  CHECK_EQ(std::string(tr("Turn: level   Press: next point")), std::string("Tourner : niveau   Appui : point suivant"));
  set_language("en");
}
// The spectrum shows what plays while the screen is up.
void equaliser_plays() {
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Abend")}});
  App& a = *b.a;
  b.click(Key::Play);
  CHECK(b.until([&] { return b.playing(); }, 5000));
  b.click(Key::Home);
  open_row(b, "Settings");
  open_row(b, "Playback");
  open_row(b, "Equaliser");
  b.run(1500);
  std::vector<uint8_t> v(dsp::Spectrum::kBars);
  a.audio().sink().spectrum.bars(v.data(), 44100);
  CHECK(*std::max_element(v.begin(), v.end()) > 20);
}
#endif
#if !SB_TOUCH
// The clock faces: six, each its own picture of the same time, each with what the clock shows.
ClockInfo at(int h, int mi, bool alarm) {
  ClockInfo i;
  i.now.tm_year = 126; i.now.tm_mon = 8; i.now.tm_mday = 30; i.now.tm_wday = 3; i.now.tm_hour = h; i.now.tm_min = mi;
  i.time = strf("%d:%02d", h, mi);
  if (alarm) { i.alarm = "7:05"; i.alarm_minute = 425; }
  return i;
}
void faces_draw() {
  Canvas c;
  CHECK(c.load_fonts(TEST_DATA "/../../assets/fonts"));
  const char* codes[] = {"digital", "analog", "big", "rings", "day", "duo"};
  const char* names[] = {"Digital", "Analog", "Big digits", "Rings", "24 hours", "Clock and calendar"};
  auto& faces = clock_faces();
  CHECK_EQ((int)faces.size(), 6);
  for (size_t k = 0; k < faces.size() && k < 6; k++) {
    CHECK_EQ(std::string(faces[k].code), std::string(codes[k]));
    CHECK_EQ(std::string(faces[k].name), std::string(names[k]));
  }
  auto paint = [&](const char* face, const ClockInfo& i) {
    c.no_clip(); c.clear(theme::bg); draw_clock(c, face, i);
    return std::vector<Pixel>(c.pixels(), c.pixels() + Canvas::W * Canvas::H);
  };
  ClockInfo plain = at(12, 58, false), alarm = at(12, 58, true);
  std::vector<Pixel> first[6];
  for (int k = 0; k < 6; k++) {
    const char* f = codes[k];
    first[k] = paint(f, plain);
    CHECK(first[k] != paint(f, alarm));  // the alarm shows
    CHECK(first[k] != paint(f, at(7, 5, false)));  // the time shows
    // Nothing is drawn outside the clip rectangle
    c.no_clip(); c.clear(theme::bg); c.set_clip(0, 0, 160, 120); draw_clock(c, f, alarm); c.no_clip();
    bool outside = false;
    for (int y = 0; y < Canvas::H; y++)
      for (int x = 0; x < Canvas::W; x++)
        if ((x >= 160 || y >= 120) && c.pixels()[y * Canvas::W + x] != to_pixel(theme::bg)) outside = true;
    CHECK(!outside);
    // Snoozed, low battery and the longest texts: still a picture
    ClockInfo worst = at(12, 58, true);
    worst.snoozed = worst.battery_low = true;
    CHECK(paint(f, worst) != first[k]);
  }
  for (int k = 0; k < 6; k++)
    for (int j = 0; j < k; j++) CHECK(first[k] != first[j]);
  CHECK(paint("unknown", plain) == first[0]);  // digital is the one for any other code
  // The hour stands in the middle, whatever its digits: the same space left and right of what is drawn
  struct { const char* face; int x, y0, y1; } hour[] = {{"digital", 0, 55, 140}, {"rings", 93, 103, 138}, {"day", 93, 86, 121}};
  for (auto& f : hour)
    for (int h : {1, 7, 11, 20, 23}) {
      paint(f.face, at(h, 11, false));
      int l = Canvas::W, r = 0;
      for (int y = f.y0; y < f.y1; y++)
        for (int x = f.x; x < Canvas::W - f.x; x++)
          if (from_pixel(c.pixels()[y * Canvas::W + x]).b > 128) { l = std::min(l, x); r = std::max(r, x + 1); }
      CHECK(r > l && std::abs(l + r - Canvas::W) <= 2);
    }
  // The alarm's mark on the 24 hour dial is only there with its minute; the calendar follows the date
  ClockInfo day = alarm;
  day.alarm_minute = -1;
  CHECK(paint("day", day) != paint("day", alarm));
  ClockInfo feb = plain;
  feb.now.tm_mon = 1; feb.now.tm_mday = 1;
  ClockInfo feb2 = feb;
  feb2.now.tm_year = 128;
  CHECK(paint("duo", feb) != paint("duo", feb2));
  // French: the names and the calendar are translated
  set_language("fr");
  CHECK_EQ(std::string(tr("Analog")), std::string("Aiguilles"));
  CHECK_EQ(std::string(tr("Clock and calendar")), std::string("Horloge et calendrier"));
  CHECK(paint("duo", plain) != first[5]);
  set_language("en");
}
void clock_knob() {
  TestServer t([](const std::string&, const std::string&) { return live(); });
  Bench b(Bench::Set{{"last", station(t, "Abend")}});
  App& a = *b.a;
  auto face = [&] { return a.store().get("clock_face", "digital"); };
  auto turn = [&](int d) { a.input({Event::Turn, Key::None, d}); };
  // Switched off: the knob goes from face to face, and nothing starts
  b.click(Key::Power);
  CHECK(!a.power() && b.on_now());
  turn(1);
  CHECK_EQ(face(), std::string("analog"));
  a.render();
  CHECK(a.canvas().pixels()[210 * Canvas::W + 24] == to_pixel(theme::bg));  // no message over the face, it would lie here
  turn(4);  // one face per turn, however far it goes
  CHECK_EQ(face(), std::string("big"));
  turn(-1); turn(-1); turn(-1);
  CHECK_EQ(face(), std::string("duo"));  // wraps round
  turn(1);
  CHECK_EQ(face(), std::string("digital"));
  CHECK(!a.power() && a.mode() == Mode::None && b.on_now());
  // Switched on with nothing chosen: the same
  b.click(Key::Power);
  b.click(Key::NowPlaying);
  CHECK(a.power() && a.mode() == Mode::None && b.on_now());
  turn(-1);
  CHECK_EQ(face(), std::string("duo"));
  // Playing: the knob does what it did, the face stays
  b.click(Key::Play);
  CHECK(b.until([&] { return b.playing(); }, 5000));
  turn(1);
  CHECK_EQ(face(), std::string("duo"));
}
// Every font changes the time and nothing else, and stays within the screen
void clock_fonts_draw() {
  Canvas c;
  CHECK(c.load_fonts(TEST_DATA "/../../assets/fonts"));
  auto paint = [&](const char* face, const char* time, const char* font) {
    ClockInfo i = at(12, 58, true);
    i.time = time;
    i.font = font;
    c.no_clip(); c.clear(theme::bg); draw_clock(c, face, i);
    return std::vector<Pixel>(c.pixels(), c.pixels() + Canvas::W * Canvas::H);
  };
  auto& fonts = clock_fonts();
  CHECK_EQ((int)fonts.size(), 7);
  for (const char* face : {"digital", "big", "rings", "day"}) {
    auto inter = paint(face, "20:08", "inter");
    CHECK(inter == paint(face, "20:08", ""));
    CHECK(inter == paint(face, "20:08", "nothing"));
    for (size_t k = 1; k < fonts.size(); k++) {
      CHECK(c.clock_font(fonts[k].file));  // the file is there
      auto p = paint(face, "20:08", fonts[k].code);
      CHECK(p != inter);
      CHECK(p != paint(face, "20:09", fonts[k].code));
      for (int y = 0; y < Canvas::H; y++) CHECK(p[y * Canvas::W] == to_pixel(theme::bg) && p[y * Canvas::W + Canvas::W - 1] == to_pixel(theme::bg));
    }
    CHECK(inter == paint(face, "20:08", "inter"));  // and back
  }
  for (const char* face : {"analog", "duo"}) CHECK(paint(face, "20:08", "inter") == paint(face, "20:08", "orbitron"));
}
void clock_settings() {
  Bench b(Bench::Set{{"clock_face", "analog"}});
  App& a = *b.a;
  auto list = [&] { return dynamic_cast<ListScreen*>(a.top()); };
  auto find = [&](const std::string& text) {
    int r = -1;
    if (list()) for (size_t i = 0; i < list()->rows.size(); i++) if (list()->rows[i].text == text) r = (int)i;
    return r;
  };
  auto press = [&](int k) { auto ok = list()->rows[k].ok; ok(); };  // a copy, as in ListScreen: the list may go away
  a.home();
  CHECK(find("Settings") >= 0);
  press(find("Settings"));
  CHECK_EQ((int)list()->rows.size(), 5);  // fits without scrolling
  press(find("Standby"));
  int k = find("Clock face");
  CHECK(k >= 0);
  CHECK_EQ(list()->rows[k].value, std::string("Analog"));
  CHECK_EQ(list()->rows[k + 1].text, std::string("Font"));
  auto turn = [&](int d) { a.input({Event::Turn, Key::None, d}); };
  // The clock itself is shown. Nothing is kept before the press.
  press(k);
  CHECK(!list());
  turn(-1);
  turn(-3);  // one step for each event, and around the end
  b.click(Key::Back);
  CHECK_EQ(a.store().get("clock_face"), std::string("analog"));
  press(find("Clock face"));
  turn(-1);
  b.click(Key::Ok);
  CHECK_EQ(a.store().get("clock_face"), std::string("digital"));
  CHECK(list() && list()->title == "Standby");
  CHECK_EQ(list()->rows[find("Clock face")].value, std::string("Digital"));
  b.click(Key::Back);
  CHECK(list() && list()->title == "Settings");  // no old page below
  press(find("Standby"));
  // A font needs a face with digits
  a.store().set("clock_face", "duo");
  press(find("Font"));
  turn(1);
  b.click(Key::Ok);
  CHECK_EQ(a.store().get("clock_font"), std::string("oswald"));
  CHECK_EQ(a.store().get("clock_face"), std::string("digital"));
}
#endif
}  // namespace
// The colour theme: chosen in Settings, black while switched off, back when on.
static void colour_theme() {
  const Theme& blue = themes()[2];
  Bench b(Bench::Set{{"theme", "blue"}});
  App& a = *b.a;
  CHECK_EQ(theme::bg.rgb888(), blue.bg.rgb888());
  b.click(Key::Power);
  CHECK(!a.power());
  CHECK_EQ(theme::bg.rgb888(), 0u);  // the clock stands next to a bed
  b.click(Key::Power);
  CHECK(a.power());
  CHECK_EQ(theme::bg.rgb888(), blue.bg.rgb888());
#if !SB_TOUCH
  // Settings: "Theme" comes right after "Brightness", and choosing one takes effect at once
  auto pick = [&](const std::string& text) {
    auto l = dynamic_cast<ListScreen*>(a.top());
    size_t i = 0;
    while (l && i < l->rows.size() && l->rows[i].text != text) i++;
    CHECK(l && i < l->rows.size());
    if (!l || i == l->rows.size()) return;
    l->select((int)i);
    b.click(Key::Ok);
  };
  pick("Settings");
  pick("Display");
  auto s = dynamic_cast<ListScreen*>(a.top());
  CHECK(s && s->rows.size() > 2);
  if (s) {
    size_t n = 0;
    while (n < s->rows.size() && s->rows[n].text != "Brightness") n++;
    CHECK(n + 1 < s->rows.size() && s->rows[n + 1].text == "Theme");
    if (n + 1 < s->rows.size()) CHECK_EQ(s->rows[n + 1].value, std::string("Blue"));
  }
  pick("Theme");
  pick("Green");
  CHECK_EQ(a.store().get("theme"), std::string("green"));
  CHECK_EQ(theme::bg.rgb888(), themes()[3].bg.rgb888());
  s = dynamic_cast<ListScreen*>(a.top());
  CHECK(s && s->title == "Display");
  if (s) for (auto& r : s->rows) if (r.text == "Theme") CHECK_EQ(r.value, std::string("Green"));
#endif
  theme::use("black");
}
void test_app() {
  colour_theme();
  pictures_give_way();
  picture_again();
  large_pictures();
  presets();
  server_gone();
  server_fades();
  on_and_off();
  alarm();
  no_network();
#if !SB_TOUCH
  delete_alarm();
#endif
  silent_alarm();
  server_origin();
#if !SB_TOUCH
  home_follows();
  knob_while_playing();
  shuffle_repeat();
#endif
  podcast_jump();
  server_position();
#if !SB_TOUCH
  equaliser();
  equaliser_plays();
#endif
#if !SB_TOUCH
  faces_draw();
  clock_knob();
  clock_fonts_draw();
  clock_settings();
#endif
}
