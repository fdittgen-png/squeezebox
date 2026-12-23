// The radio as a whole: what is playing, which screen is shown, what each button does.
#pragma once
#include <condition_variable>
#include <deque>
#include <list>
#include <thread>

#include "airplay.h"
#include "alsa.h"
#include "audio.h"
#include "bluos.h"
#include "directory.h"
#include "gfx.h"
#include "hw.h"
#include "slim.h"
#include "stream.h"
#include "track.h"
#include "ui.h"
#include "wifi.h"
#if SB_TOUCH
#include "player.h"
#endif

#define SBRADIO_VERSION "1.1.0"

struct AppConfig {
  std::string data = std::string("/etc/") + device::kProgram;                // settings, survives updates
  std::string share = std::string("/usr/share/") + device::kProgram;         // fonts, certificates
  std::string tmp = "/tmp";
  std::string airplay = "/usr/bin/shairport-sync";
  std::string media = "/media";                     // Touch: where cards and drives appear
  AudioConfig audio;
  bool hardware = true;   // false on a PC: no display, buttons or network set-up
  bool services = true;   // discovery, AirPlay and so on
};

enum class Mode { None, Radio, Server, AirPlay, LineIn, Blu, Local };

struct NowPlaying {
  Mode mode = Mode::None;
  bool playing = false, waiting = false;
  std::string title, line2, line3, source, quality, image, error;
  int secs = 0, total = 0;
  bool can_skip = false, can_seek = false;
};

struct AlarmEntry {
  bool on = true;
  int minutes = 7 * 60, repeat = 0, preset = 0;  // repeat: 0 every day, 1 Monday-Friday, 2 weekend, 3 once. preset 0: last station, -1 (Touch): beep
  std::string dump() const { return strf("%d|%d|%d|%d", on, minutes, repeat, preset); }
  static AlarmEntry load(const std::string& s);
  // Next time it rings after `now`, 0 when off.
  time_t next(time_t now) const;
};

class App {
 public:
  explicit App(const AppConfig& c);
  ~App();
  int run();   // returns the exit code: 0 stop, 10 start the original software
  void post(std::function<void()> f);
  // Runs `work` on another thread; what it returns runs on the UI thread.
  void async(std::function<std::function<void()>()> work);
  void quit(int code) { code_ = code; quit_ = true; }
  void step(int max_wait_ms);  // one turn of the main loop
  void input(const Event& e);

#if SB_TOUCH
  // Places on the screen that react to a finger. Screens name them while they draw; what is drawn last lies on
  // top. `tap` runs when the finger goes up inside, `drag` for every movement after it went down there.
  void hot(int x, int y, int w, int h, std::function<void()> tap);
  void hot_drag(int x, int y, int w, int h, std::function<void(const Event&)> drag);
  bool pressed(int x, int y, int w, int h) const;  // a finger is on this place right now
  // An icon with a place around it, w x h.
  void button(Icon i, int x, int y, int w, int h, int size, Color c, std::function<void()> tap, int center_y = -1);
  bool remote_view() const { return remote_; }     // larger letters while the remote control is used
  void row_menu(const Row& r);
  void press_key(Key k) { input({Event::Click, k}); }
  void show_volume();
  void change_volume(int d);
  // For the screen that shows what is playing
  using Control = std::function<void(Icon, int center, int width, int size, Color, std::function<void()>)>;
  void now_controls(Canvas& c, const Control& ctl);  // star, or shuffle and repeat
  void now_menu() { open_now_menu(); }
  bool can_step();                                   // there is a next and a previous one
  void seek(double part);                            // 0..1
  void answer_ring(bool snooze);
  time_t next_alarm(time_t now) const;               // within a day, or 0
  int64_t last_input() const { return last_input_; }
  void stay_awake() { last_input_ = mono_ms(); }
  bool online() const { return online_; }
#endif

  // screens
  void push(std::shared_ptr<Screen> s);
  void back();
  void home();
  void show_now();
  void refresh_home();  // the home screen lists only what is there right now
  void toast(const std::string& s, Icon i = Icon::Info);
  void draw_bar(Canvas& c, const std::string& title);
  const Image* image(const std::string& url, int size);  // null until loaded
  Screen* top() { return stack_.empty() ? nullptr : stack_.back().get(); }
  Canvas& canvas() { return cv_; }
  void render();
  NowPlaying now();
  Mode mode() const { return mode_; }
  Audio& audio() { return audio_; }
  Store& store() { return st_; }

  // playing
  void play_station(const Station& s);
  void play_url(const std::string& url, const std::string& name);
  void stop();
  void toggle();
  void recall(int preset);
  void save_preset(int preset);
  void set_volume(int v, bool show = true, bool tell = true);
  int volume() const { return vol_; }
  void set_mute(bool m);
  void set_power(bool on);
  bool power() const { return power_; }
  void ring(const AlarmEntry& a);
  bool ringing() const { return ringing_; }
  void connect_server(const std::string& ip, int port);

 private:
  friend class NowScreen;
  friend class RingScreen;
#if SB_TOUCH
  bool before_input(const Event& e);  // true: dealt with
  void draw_overlay();
  void forget_touch() { hots_.clear(); held_ = Hot(); }
  struct Hot { int x = 0, y = 0, w = 0, h = 0; std::function<void()> tap; std::function<void(const Event&)> drag; bool in(int px, int py) const { return px >= x && px < x + w && py >= y && py < y + h; } };
  std::vector<Hot> hots_;
  Hot held_;
  bool remote_ = false, swallow_ = false, finger_ = false;
  int fx_ = 0, fy_ = 0;
  double vol_drag_ = 0;
  bool sink_fixed_ = false;           // full volume, the amplifier does the rest
  void cycle(bool shuffle);
  void setup_outputs();
  void open_sound();
  // Music and pictures on cards and drives
  using Cat = std::shared_ptr<const Catalog>;
  void start_library();
  void library_changed();
  void local_tick();
  void local_toggle();
  void local_now(NowPlaying& n);
  void play_local(std::vector<Song> v, int at);
  void play_preset_local(const std::string& path);
  void save_queue();
  void home_tiles(std::vector<Row>& rows);
  void open_music();
  void open_artists();
  void open_artist(Cat c, int i);
  void open_albums();
  void open_album(Cat c, int i);
  void open_songs(const std::string& title, std::vector<Song> v, bool sorted, bool numbers);
  void open_all_songs();
  void open_genre_list();
  void open_folder(const std::string& dir, const std::string& title);
  void open_playlist(const std::string& path);
  void open_playlists();
  void search_music();
  void open_queue();
  void open_pictures();
  void show_pictures(const std::string& dir, const std::string& first);
  Row song_row(const Song& s);
  Row album_row(const Cat& c, int i);
  void add_acts(Row& r, std::function<std::vector<Song>()> songs);
  std::string cover_data(const std::string& url);     // "cover:" + path of a song. Any thread.
  void speaker_alarm();
  std::unique_ptr<Library> lib_;
  std::unique_ptr<LocalPlayer> local_;
  std::vector<Drive> drives_;
  bool queue_loaded_ = false;
  int queue_at_ = -1;
  struct Beeper { std::atomic<bool> stop{false}; std::thread th; ~Beeper() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Beeper> beeper_;
  int ring_preset_ = 0;
#else
  void forget_touch() {}
#endif
  void take(Mode m);
  void trash(std::shared_ptr<void> p);  // destroys something slow to stop on another thread
  void tick();
  void slow_tick();
  void light();
  void apply_volume();
  void silence_check();
  bool transport(const Event& e);
  void snooze();
  void end_ring();
  void set_sleep(int minutes);
  void add_favorite(const Station& s);
  void remember(const Station& s);
  std::vector<Station> stations(const std::string& key);
  void save_stations(const std::string& key, const std::vector<Station>& v);
  void ordered(std::function<void()> f);  // one after the other, for commands to other machines
  void next_ordered();
  void server_cmd(std::vector<std::string> cmd);
  void blu_cmd(const std::string& path);
  void poll_server();
  void follow_blu();
  void publish();
  std::string name();
  std::string mac();
  void load_alarms();
  void save_alarms();

  // menus
  std::shared_ptr<ListScreen> home_menu();
  void open_radio();
  void open_stations(const std::string& title, std::function<std::vector<Station>(std::string*)> load);
  Row station_row(const Station& s);
  void open_local(const std::string& title, const std::string& key);
  void open_search();
  void open_genres();
  void open_countries(bool pick, std::function<void(const Country&)> f);
  void open_server();
  void open_page(const std::string& title, std::vector<std::string> cmd);  // no command: the top menu
  void fill_page(const std::shared_ptr<ListScreen>& s, const std::shared_ptr<SlimPage>& p);
  void use_item(const std::shared_ptr<SlimPage>& p, size_t i, const std::string& verb);
  void open_blu();
  void open_blu_player(const BluPlayer& p);
  void open_blu_list(const std::string& title, std::function<BluPage(BluClient&)> load);
  void fill_blu(const std::shared_ptr<ListScreen>& s, const BluPage& p);
  void open_settings();
  void open_wifi(std::function<void()> after = nullptr);
  void open_alarms();
  void open_alarm(int i);
  void open_sleep();
  void open_now_menu();
  void open_presets();
  void open_about();
  void open_servers();
  void open_brightness();
  void open_zone(const std::string& cc);
  void first_run();
  void choose(const std::string& title, const std::vector<std::string>& opts, int cur, std::function<void(int)> f);
  void set_zone(const std::string& tz);
  void line_in();
  void check_clock();

  AppConfig cfg_;
  Store st_;
  Board board_;
  Audio audio_;
  Canvas cv_;
  Display disp_;
  Input in_;
  Directory dir_;
  Wifi wifi_;
  std::unique_ptr<SlimPlayer> slim_;
  std::unique_ptr<AirPlay> air_;
  std::unique_ptr<Bluos> blu_;

  // main loop
  std::mutex qm_;
  std::condition_variable qcv_;
  std::deque<std::function<void()>> q_;
  std::deque<std::function<std::function<void()>()>> jobs_;
  std::condition_variable jcv_;
  std::deque<std::function<void()>> ord_;
  bool ord_busy_ = false;
  std::atomic<int> trash_{0};
  std::vector<std::thread> workers_;
  std::atomic<bool> quit_{false};
  int code_ = 0;
  bool dirty_ = true;
  int64_t last_input_ = 0, last_tick_ = 0, last_slow_ = 0, last_frame_ = 0;

  // screens
  std::vector<std::shared_ptr<Screen>> stack_;
  std::string toast_;
  Icon toast_icon_ = Icon::Info;
  int64_t toast_until_ = 0, vol_until_ = 0;
  struct Pic { std::string key; Image im; bool done = false; std::shared_ptr<std::atomic<bool>> wanted; };
  std::list<Pic> pics_;

  // playing
  Mode mode_ = Mode::None;
  struct RadioPlay { NetStream stream; std::unique_ptr<Track> track; explicit RadioPlay(const std::string& u) : stream(u) {} ~RadioPlay() { stream.cancel(); track.reset(); } };
  std::shared_ptr<RadioPlay> radio_;
  Station station_;
  std::string radio_error_, radio_title_;
  int radio_seen_ = -1;
  int64_t radio_since_ = 0;
  struct LineIn { std::atomic<bool> stop{false}; std::thread th; ~LineIn() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<LineIn> linein_;
  struct Tone { std::atomic<bool> stop{false}; std::thread th; ~Tone() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Tone> tone_;
  int vol_ = 30;
  bool mute_ = false, hp_ = false, power_ = true;
  int64_t vol_input_ = 0, vol_sent_ = 0;
  bool vol_tell_ = false;
  std::atomic<int64_t> server_block_{0};

  // server
  std::string lms_ip_;
  int lms_port_ = 9000;
  std::string lms_name_;
  NowPlaying lms_now_;
  int64_t lms_at_ = 0;
  std::string lms_url_;
  bool lms_busy_ = false, finding_ = false;
  int64_t find_at_ = 0;

  // BluOS
  BluPlayer blu_player_;
  BluStatus blu_st_;
  int64_t blu_at_ = 0;
  struct Follow { std::atomic<bool> stop{false}; std::thread th; ~Follow() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Follow> follow_;
  std::mutex snap_m_;
  BluStatus snap_;
  std::vector<BluSelf::Preset> snap_presets_;

  // clock
  std::vector<AlarmEntry> alarms_;
  time_t snooze_at_ = 0, last_minute_ = 0, wake_set_ = -1;
  bool ringing_ = false;
  int64_t ring_since_ = 0, ring_heard_ = 0;
  int ring_volume_ = 0, vol_before_ring_ = 0;
  int64_t sleep_at_ = 0;
  int64_t clock_try_ = 0, off_since_ = 0;
  int sleep_volume_ = -1;
  int light_now_ = 60;
  double room_ = -1;
  Battery bat_;
  int wifi_signal_ = -1;
  bool online_ = false, bat_warned_ = false;
};
// Asks a time server; milliseconds since 1970 or 0.
int64_t sntp_time(const std::string& host, int timeout_ms);
