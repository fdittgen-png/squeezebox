// The program as a whole, without a display and buttons: what a person does and what comes of it.
#include <cstdlib>
#include <sys/resource.h>

#include "../src/app.h"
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
#endif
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
}  // namespace
void test_app() {
  pictures_give_way();
  picture_again();
  large_pictures();
  presets();
  server_gone();
  server_fades();
  on_and_off();
  alarm();
  no_network();
  silent_alarm();
#if !SB_TOUCH
  home_follows();
#endif
  server_position();
}
