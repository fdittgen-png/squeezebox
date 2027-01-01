// sbradio and sbtouch: the software of the Squeezebox Radio and the Squeezebox Touch, each in one program.
#include <csignal>
#include <cstring>
#include <fstream>
#include <sys/stat.h>
#include <syslog.h>
#include <unistd.h>

#include "app.h"

static App* g_app;
static void on_signal(int) { if (g_app) g_app->quit(0); }

static int usage() {
  printf("%s " SBRADIO_VERSION "\n"
       "  --data DIR       settings (/etc/%s)\n"
       "  --share DIR      fonts and certificates (/usr/share/%s)\n"
       "  --tmp DIR        short-lived files (/tmp)\n"
       "  --bits 16|24     samples for the converter (24)\n"
       "  --wav FILE       write the sound to a file, for tests\n"
       "  --media DIR      Touch: where memory cards and USB drives appear (/media)\n"
       "  --no-hardware    run on a PC without display and buttons\n"
       "  --no-services    no music server, AirPlay or BluOS\n"
       "  --syslog         log to the system log\n"
       "  --restore        set mixer and display back for the original software, and exit\n"
       "  --script FILE    follow a list of commands: turn N, vol N, click KEY, hold KEY, choose TEXT, wait MS, shot FILE, quit\n"
       "                   Touch: tap X,Y, long X,Y, drag X,Y,X,Y, remote KEY\n"
       "  --play URL       start with this stream\n", device::kProgram, device::kProgram, device::kProgram);
  return 2;
}
static Key key_by_name(const std::string& s) {
  static const std::pair<const char*, Key> k[] = {{"ok", Key::Ok}, {"back", Key::Back}, {"home", Key::Home}, {"play", Key::Play}, {"pause", Key::Pause}, {"next", Key::Next}, {"prev", Key::Prev},
    {"add", Key::Add}, {"alarm", Key::Alarm}, {"power", Key::Power}, {"mute", Key::Mute}, {"1", Key::Preset1}, {"2", Key::Preset2}, {"3", Key::Preset3}, {"4", Key::Preset4}, {"5", Key::Preset5}, {"6", Key::Preset6},
    {"up", Key::Up}, {"down", Key::Down}, {"left", Key::Left}, {"right", Key::Right}, {"search", Key::Search}, {"favorites", Key::Favorites}, {"shuffle", Key::Shuffle}, {"repeat", Key::Repeat}};
  for (auto& x : k) if (s == x.first) return x.second;
  fprintf(stderr, "unknown button %s\n", s.c_str());
  return Key::None;
}
// The way of a finger, as the touch controller would report it.
static void finger(App& a, const std::string& cmd, const std::string& arg) {
  auto v = split(arg, ',');
  if (v.size() < 2) return;
  Event e{Event::Down};
  e.x = atoi(v[0].c_str()); e.y = atoi(v[1].c_str());
  a.input(e);
  a.step(0);
  if (cmd == "drag" && v.size() > 3) {
    int x1 = atoi(v[2].c_str()), y1 = atoi(v[3].c_str()), x0 = e.x, y0 = e.y;
    e.type = Event::Drag;
    for (int i = 1; i <= 8; i++) {
      int x = x0 + (x1 - x0) * i / 8, y = y0 + (y1 - y0) * i / 8;
      e.dx = x - e.x; e.dy = y - e.y; e.x = x; e.y = y;
      a.input(e);
      a.step(0);
    }
  } else { e.type = cmd == "long" ? Event::Long : Event::Tap; a.input(e); }
  e.type = Event::Up;
  e.dx = e.dy = 0;
  a.input(e);
}
static void script(App& a, const std::string& file) {
  std::ifstream f(file);
  std::string cmd, arg;
  while (f >> cmd && std::getline(f, arg)) {
    arg = trim(arg);
    if (cmd == "turn") for (int n = atoi(arg.c_str()), d = n < 0 ? -1 : 1; n; n -= d) a.input({Event::Turn, Key::None, d});
    else if (cmd == "vol") a.input({Event::Volume, Key::None, atoi(arg.c_str())});
    else if (cmd == "click") { a.input({Event::Press, key_by_name(arg)}); a.input({Event::Click, key_by_name(arg)}); }
    else if (cmd == "hold") a.input({Event::Hold, key_by_name(arg)});
    else if (cmd == "remote") {
      Key k = arg.size() == 1 && isdigit((unsigned char)arg[0]) ? (Key)((int)Key::D0 + arg[0] - '0') : key_by_name(arg);
      a.input({Event::Press, k, 0, true}); a.input({Event::Click, k, 0, true});
    }
    else if (cmd == "tap" || cmd == "long" || cmd == "drag") finger(a, cmd, arg);
    else if (cmd == "choose") {  // a line of the list, by its beginning
      auto* l = dynamic_cast<ListScreen*>(a.top());
      size_t i = 0;
      while (l && i < l->rows.size() && l->rows[i].text.compare(0, arg.size(), arg)) i++;
      if (!l || i == l->rows.size()) { logf("script: there is no \"%s\"", arg.c_str()); continue; }
      auto ok = l->rows[i].ok;
      l->select((int)i);
      if (ok) ok();
    }
    else if (cmd == "ring") a.ring(AlarmEntry());
    else if (cmd == "shot") { a.step(0); a.render(); a.canvas().save_ppm(arg); }
    if (cmd == "quit") break;
    for (int64_t end = mono_ms() + (cmd == "wait" ? atoi(arg.c_str()) : 1); mono_ms() < end;) a.step(20);
  }
}
int main(int argc, char** argv) {
  AppConfig c;
  std::string scr, play;
  for (int i = 1; i < argc; i++) {
    std::string a = argv[i];
    auto val = [&]() -> std::string { return i + 1 < argc ? argv[++i] : ""; };
    if (a == "--data") c.data = val();
    else if (a == "--share") c.share = val();
    else if (a == "--tmp") c.tmp = val();
    else if (a == "--bits") c.audio.bits = atoi(val().c_str()) == 16 ? 16 : 24;
    else if (a == "--wav") c.audio.wav = val();
    else if (a == "--airplay") c.airplay = val();
    else if (a == "--media") c.media = val();
    else if (a == "--no-hardware") c.hardware = false;
    else if (a == "--no-services") c.services = false;
    else if (a == "--script") scr = val();
    else if (a == "--play") play = val();
    else if (a == "--syslog") { g_syslog = true; openlog(device::kProgram, 0, LOG_DAEMON); }
    else if (a == "--restore") { Sink::restore(c.audio); Display d; d.open(); return 0; }
    else if (a == "--version") { puts(SBRADIO_VERSION); return 0; }
    else return usage();
  }
  signal(SIGPIPE, SIG_IGN);
  signal(SIGTERM, on_signal);
  signal(SIGINT, on_signal);
  mkdir(c.data.c_str(), 0755);
  int code = 0;
  {
    App a(c);
    g_app = &a;
    if (!play.empty()) a.play_url(play, "");
    if (!scr.empty()) script(a, scr); else code = a.run();
    g_app = nullptr;
    // A thread may be waiting for a name server. Settings are saved by now, so do not wait along.
    a.store().flush();
    std::thread([code] { sleep_ms(4000); _exit(code); }).detach();
  }
  _exit(code);
}
