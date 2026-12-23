// sbradio: the Squeezebox Radio's software in one program.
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
  puts("sbradio " SBRADIO_VERSION "\n"
       "  --data DIR       settings (/etc/sbradio)\n"
       "  --share DIR      fonts and certificates (/usr/share/sbradio)\n"
       "  --tmp DIR        short-lived files (/tmp)\n"
       "  --bits 16|24     samples for the converter (24)\n"
       "  --wav FILE       write the sound to a file, for tests\n"
       "  --no-hardware    run on a PC without display and buttons\n"
       "  --no-services    no music server, AirPlay or BluOS\n"
       "  --syslog         log to the system log\n"
       "  --restore        set mixer and display back for the original software, and exit\n"
       "  --script FILE    follow a list of commands: turn N, vol N, click KEY, hold KEY, wait MS, shot FILE, quit\n"
       "  --play URL       start with this stream");
  return 2;
}
static Key key_by_name(const std::string& s) {
  static const std::pair<const char*, Key> k[] = {{"ok", Key::Ok}, {"back", Key::Back}, {"home", Key::Home}, {"play", Key::Play}, {"pause", Key::Pause}, {"next", Key::Next}, {"prev", Key::Prev},
    {"add", Key::Add}, {"alarm", Key::Alarm}, {"power", Key::Power}, {"mute", Key::Mute}, {"1", Key::Preset1}, {"2", Key::Preset2}, {"3", Key::Preset3}, {"4", Key::Preset4}, {"5", Key::Preset5}, {"6", Key::Preset6}};
  for (auto& x : k) if (s == x.first) return x.second;
  fprintf(stderr, "unknown button %s\n", s.c_str());
  return Key::None;
}
static void script(App& a, const std::string& file) {
  std::ifstream f(file);
  std::string cmd, arg;
  while (f >> cmd >> arg) {
    if (cmd == "turn") for (int n = atoi(arg.c_str()), d = n < 0 ? -1 : 1; n; n -= d) a.input({Event::Turn, Key::None, d});
    else if (cmd == "vol") a.input({Event::Volume, Key::None, atoi(arg.c_str())});
    else if (cmd == "click") { a.input({Event::Press, key_by_name(arg)}); a.input({Event::Click, key_by_name(arg)}); }
    else if (cmd == "hold") a.input({Event::Hold, key_by_name(arg)});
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
    else if (a == "--no-hardware") c.hardware = false;
    else if (a == "--no-services") c.services = false;
    else if (a == "--script") scr = val();
    else if (a == "--play") play = val();
    else if (a == "--syslog") { g_syslog = true; openlog("sbradio", 0, LOG_DAEMON); }
    else if (a == "--restore") { Audio::restore(c.audio); Display d; d.open(); return 0; }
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
