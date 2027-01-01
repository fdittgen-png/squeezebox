// The radio as a whole: what is playing, which screen is shown, what each button does.
#pragma once
#include "lang.h"
#include <condition_variable>
#include <deque>
#include <list>
#include <thread>

#include "alarm.h"
#include "alsa.h"
#include "audio.h"
#include "gfx.h"
#include "hw.h"
#include "pool.h"
#include "sources.h"
#include "ui.h"
#include "wifi.h"

#define SBRADIO_VERSION "1.2.0"

struct AppConfig {
  std::string data = std::string("/etc/") + device::kProgram;                // settings, survives updates
  std::string share = std::string("/usr/share/") + device::kProgram;         // fonts, certificates
  std::string tmp = "/tmp";
  std::string airplay = "/usr/bin/shairport-sync";
  std::string media = "/media";                     // Touch: where cards and drives appear
  AudioConfig audio;
  bool hardware = true;   // false on a PC: no display, buttons or network set-up
  bool services = true;   // discovery, AirPlay and so on
  std::function<bool()> network;                   // tests: whether there is one
};

class App {
 public:
  explicit App(const AppConfig& c);
  ~App();
  int run();   // returns the exit code: 0 stop, 10 start the original software
  void post(std::function<void()> f);
  // Runs `work` on another thread; what it returns runs on the UI thread.
  void async(std::function<std::function<void()>()> work) { on(jobs_, std::move(work)); }
  void ordered(std::function<void()> f);  // one after the other, for commands to other machines
  void trash(std::shared_ptr<void> p);    // destroys something slow to stop on another thread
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
  void cycle(bool shuffle);
  void press_key(Key k) { input({Event::Click, k}); }
  void show_volume();
  // For the screen that shows what is playing
  using Control = std::function<void(Icon, int center, int width, int size, Color, std::function<void()>)>;
  void now_controls(Canvas& c, const Control& ctl);  // star, or shuffle and repeat
  bool can_step();                                   // there is a next and a previous one
  void seek(double part);                            // 0..1
  void stay_awake() { last_input_ = mono_ms(); }
  const std::vector<Drive>& drives() const { return drives_; }
  std::shared_ptr<const Catalog> catalog() const { return lib_->catalog(); }
#endif

  // screens
  void push(std::shared_ptr<Screen> s);
  void back();
  void home();
  void show_now();
  void refresh_home();  // the home screen lists only what is there right now
  void toast(const std::string& s, Icon i = Icon::Info);
  void draw_bar(Canvas& c, const std::string& title, Icon icon = Icon::Count, const std::string& logo = "");
  const Image* image(const std::string& url, int size);  // null until loaded
  // While it rings the alarm lies on top of everything, whatever happens to the screens below.
  std::shared_ptr<Screen> top_screen() const { return clock_.ringing() ? ring_ : stack_.empty() ? nullptr : stack_.back(); }
  Screen* top() const { return top_screen().get(); }
  void redraw() { dirty_ = true; }
  void now_menu() { open_now_menu(); }
  ServerSource& server() { return server_; }
  int64_t last_input() const { return last_input_; }
  Canvas& canvas() { return cv_; }
  void render();
  NowPlaying now();
  Mode mode() const { return mode_; }
  Audio& audio() { return audio_; }
  Store& store() { return st_; }
  const AppConfig& config() const { return cfg_; }
  std::string name();
  std::string mac();
  int signal() const { return wifi_signal_; }         // of the Wi-Fi, -1 without
  bool online() const { return online_; }
  bool network() const;                               // asks right now
  bool battery_low() const { return bat_.low; }
  std::vector<BluPlayer> blu_players() { return bluos_ ? bluos_->players() : std::vector<BluPlayer>(); }

  // playing
  void play_station(const Station& s);
  void play_url(const std::string& url, const std::string& name);
  void stop();
  void toggle();
  void recall(int preset);
  void save_preset(int preset);
  void take(Mode m);                                  // makes it the source and silences the one before
  void finished(Mode m);                              // it has ended by itself
  void publish();                                     // tells controllers in the network what is playing
  // The volume of what is heard: the alarm's, the one of a player in another room, or our own
  Level level() const;
  void turn(int d);
  void set_volume(int v, bool show = true, bool tell = true);  // our own
  void follow_volume(int v);                          // the music server wants it, unless the knob is being turned
  void fade_volume(int v);                            // the music server fades around a pause: heard, neither shown nor kept
  void set_mute(bool m);
  void set_power(bool on);
  bool power() const { return power_; }
  void ring(const AlarmEntry& a);
  void answer_ring(bool snooze);
  void end_snooze();
  bool ringing() const { return clock_.ringing(); }
  bool snoozed() const { return clock_.snoozed(); }
  time_t next_alarm(time_t now) const;                // within a day, or 0
  const std::vector<Station>& stations(const std::string& key);  // favs, recent

 private:
  void on(Pool& p, std::function<std::function<void()>()> work);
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
  void setup_outputs();
  void open_sound();
  // Music and pictures on cards and drives
  using Cat = std::shared_ptr<const Catalog>;
  void start_library();
  void library_changed();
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
  std::vector<Drive> drives_;
  struct Beeper { std::atomic<bool> stop{false}; std::thread th; ~Beeper() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Beeper> beeper_;
#else
  void forget_touch() {}
#endif
  void tick();
  void slow_tick();
  void light();
  void apply_volume();
  void silence_check();
  bool transport(const Event& e);
  Source* source() const { return sources_[(int)mode_]; }
  void resume();
  void wake();
  void apply_theme();  // the chosen colours, or black while off
  void switch_off();
  void set_sleep(int minutes);
  void add_favorite(const Station& s);
  bool is_favorite(const Station& s);
  void remember(const Station& s);
  std::string preset_name(int n);  // empty when it is free
  void save_stations(const std::string& key, const std::vector<Station>& v);
  void next_ordered();
  void save_alarms();

  // menus
  std::shared_ptr<ListScreen> home_menu();
  void open_radio();
  void open_stations(const std::string& title, std::function<std::vector<Station>(std::string*)> load);
  Row station_row(const Station& s);
  void open_server_queue();
  void open_next();
  void open_local(const std::string& title, const std::string& key);
  void open_search();
  void open_genres();
  void open_countries(bool pick, std::function<void(const Country&)> f);
  void open_server();
  void open_page(const std::string& title, std::vector<std::string> cmd, int start = 0);  // no command: the top menu; "folder", ID: a part of it
  void fill_page(const std::shared_ptr<ListScreen>& s, const std::shared_ptr<SlimPage>& p);
  void use_item(const std::shared_ptr<SlimPage>& p, size_t i, const std::string& verb);
  void open_blu();
  void open_blu_player(const BluPlayer& p);
  void open_blu_list(const BluPlayer& p, const std::string& title, std::function<BluPage(BluClient&)> load);
  void fill_blu(const std::shared_ptr<ListScreen>& s, const BluPlayer& p, const BluPage& g);
  enum class Settings { All, Playback, Standby, Display, System };
  void open_settings(Settings g = Settings::All);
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
  std::unique_ptr<Bluos> bluos_;  // the players in the house, and this one for them

  // main loop
  std::mutex qm_;
  std::condition_variable qcv_;
  std::deque<std::function<void()>> q_;
  std::deque<std::function<void()>> ord_;
  bool ord_busy_ = false;
  std::atomic<int> trash_{0};
  // Pictures come from slow servers all over the world. They must not hold up a command or a list.
  Pool jobs_{3}, pictures_{device::kTouch ? 2 : 1, 15};  // pictures only get the time that sound leaves; one large one at a time fits on the Radio
  bool looking_ = false;          // the job that asks the hardware is on its way
  std::atomic<bool> quit_{false};
  int code_ = 0;
  bool dirty_ = true;
  int64_t last_input_ = 0, last_tick_ = 0, last_slow_ = 0, last_frame_ = 0;
  int seconds_ = -1;              // of the song, as last drawn
  std::string home_now_;  // what the home screen says about the music

  // screens
  std::vector<std::shared_ptr<Screen>> stack_;
  std::shared_ptr<Screen> ring_;
  std::string toast_;
  Icon toast_icon_ = Icon::Info;
  int64_t toast_since_ = 0, toast_until_ = 0, vol_until_ = 0;
  struct Pic { std::string key; Image im; bool done = false; std::shared_ptr<std::atomic<bool>> wanted; int tries = 0; int64_t again = 0; };
  std::list<Pic> pics_;

  // playing
  Mode mode_ = Mode::None;
  RadioSource radio_{*this};
  ServerSource server_{*this};
  AirPlaySource air_{*this};
  LineInSource linein_{*this};
  BluSource blu_{*this};
#if SB_TOUCH
  LocalSource local_{*this};
  Source* const sources_[kModes] = {nullptr, &radio_, &server_, &air_, &linein_, &blu_, &local_};
#else
  Source* const sources_[kModes] = {nullptr, &radio_, &server_, &air_, &linein_, &blu_, nullptr};
#endif
  bool resume_ = false;           // it was playing when it was switched off
  struct Tone { std::atomic<bool> stop{false}; std::thread th; ~Tone() { stop = true; if (th.joinable()) th.join(); } };
  std::shared_ptr<Tone> tone_;
  int vol_ = 30;
  bool mute_ = false, hp_ = false, power_ = true;
  int64_t vol_input_ = 0, vol_sent_ = 0;
  bool vol_tell_ = false;
  std::map<std::string, std::pair<std::string, std::vector<Station>>> station_lists_;  // as stored, and read

  std::mutex snap_m_;
  BluStatus snap_;
  std::vector<BluSelf::Preset> snap_presets_;

  // clock
  AlarmClock clock_;
  SleepTimer sleep_;
  time_t last_minute_ = 0, wake_set_ = -1;
  int64_t clock_try_ = 0, off_since_ = 0;
  int light_now_ = 60;
  double room_ = -1;
  Battery bat_;
  int wifi_signal_ = -1;
  bool online_ = false, bat_warned_ = false;
};
// Asks a time server; milliseconds since 1970 or 0.
int64_t sntp_time(const std::string& host, int timeout_ms);
