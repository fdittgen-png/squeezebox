// All menus. Nothing is shown that cannot be used right now: no server entry without a server, no line in
// without a cable.
#include <algorithm>

#include "app.h"
#include "process.h"
#if SB_TOUCH
#include "sink_touch.h"
#endif

using List = std::shared_ptr<ListScreen>;
static List list(const std::string& t) { return std::make_shared<ListScreen>(t); }
static Row row(Icon i, const std::string& t, std::function<void()> ok, const std::string& value = "") {
  Row r;
  r.icon = i;
  r.text = t;
  r.value = value;
  r.arrow = true;
  r.ok = std::move(ok);
  return r;
}
static Row heading(const std::string& t) { Row r; r.text = t; r.heading = true; return r; }
static std::string hhmm(int m) { return strf("%d:%02d", m / 60, m % 60); }

// ---- Home ----
List App::home_menu() {
  auto s = list("Home");
  s->tiles = device::kTouch;
  if (mode_ != Mode::None && !device::kTouch) {  // the Touch shows a small player below its tiles
    NowPlaying n = now();
    Row r = row(n.playing ? Icon::Play : Icon::Pause, "Now playing", [this] { show_now(); });
    r.sub = n.title;
    s->rows.push_back(r);
  }
  s->rows.push_back(row(Icon::Radio, "Radio", [this] { open_radio(); }));
  if (server_.known()) s->rows.push_back(row(Icon::Music, server_.label(), [this] { open_page(server_.label(), {}); }));
#if SB_TOUCH
  home_tiles(s->rows);
#endif
  if (!blu_players().empty()) s->rows.push_back(row(Icon::Bluos, "BluOS", [this] { open_blu(); }));
  if (audio_.line_in()) { Row r = row(Icon::LineIn, "Line in", [this] { linein_.start(); }); r.arrow = false; s->rows.push_back(r); }
  if (!online_) s->rows.push_back(row(Icon::Wifi, device::kTouch ? "No network" : "Connect to the network", [this] { open_wifi(); }));
  s->rows.push_back(row(Icon::Alarm, "Alarm", [this] { open_alarms(); }));
  s->rows.push_back(row(Icon::Gear, "Settings", [this] { open_settings(); }));
  s->select(0);
  return s;
}

// ---- Radio ----
Row App::station_row(const Station& st) {
  Row r;
  r.icon = Icon::Radio;
  r.text = st.name;
  r.sub = st.detail();
  r.image = st.logo;
  r.ok = [this, st] { play_station(st); };
  r.add = [this, st] { add_favorite(st); };
  if (device::kTouch) r.add_text = "Add to or remove from favourites";
  return r;
}
void App::open_radio() {
  auto s = list("Radio");
  std::string cc = st_.get("country", "DE"), cn = cc;
  for (auto& c : countries()) if (cc == c.code) cn = c.name;
  if (!stations("favs").empty()) s->rows.push_back(row(Icon::StarFull, "Favourites", [this] { open_local("Favourites", "favs"); }));
  if (!stations("recent").empty()) s->rows.push_back(row(Icon::Radio, "Recently played", [this] { open_local("Recently played", "recent"); }));
  s->rows.push_back(row(Icon::Flame, "Popular in " + cn, [this, cc, cn] { open_stations(cn, [this, cc](std::string* e) { return dir_.top(cc, e); }); }));
  s->rows.push_back(row(Icon::Search, "Search", [this] { open_search(); }));
  s->rows.push_back(row(Icon::Tag, "Genres", [this] { open_genres(); }));
  s->rows.push_back(row(Icon::Pin, "Countries", [this] {
    open_countries(false, [this](const Country& c) { std::string code = c.code; open_stations(c.name, [this, code](std::string* e) { return dir_.top(code, e); }); });
  }));
  s->rows.push_back(row(Icon::Globe, "Popular worldwide", [this] { open_stations("Popular worldwide", [this](std::string* e) { return dir_.top("", e); }); }));
  s->select(0);
  push(s);
}
void App::open_stations(const std::string& title, std::function<std::vector<Station>(std::string*)> load) {
  auto s = list(title);
  s->empty = "No stations found";
  s->loading = true;
  std::weak_ptr<ListScreen> w = s;
  s->retry = [this, w, load] {
    async([this, w, load]() -> std::function<void()> {
      std::string err;
      auto v = load(&err);
      return [this, w, v, err] {
        auto s = w.lock();
        if (!s) return;
        s->loading = false;
        s->error = err;
        for (auto& x : v) s->rows.push_back(station_row(x));
        s->select(0);
        dirty_ = true;
      };
    });
  };
  s->retry();
  push(s);
}
void App::open_local(const std::string& title, const std::string& key) {
  auto s = list(title);
  s->empty = device::kTouch ? "Play a station and touch the star to keep it here" : "Play a station and press + to keep it here";
  for (auto& x : stations(key)) s->rows.push_back(station_row(x));
  if (key == "favs")
    for (size_t i = 0; i < s->rows.size(); i++) {
      std::weak_ptr<ListScreen> w = s;
      auto f = s->rows[i].add;
      s->rows[i].add = [this, f, w] {  // + takes a favourite away again, and the list shows it
        auto s = w.lock();
        f();
        if (!s) return;
        int at = s->sel;
        s->rows.erase(s->rows.begin() + at);
        s->select(std::max(0, std::min(at, (int)s->rows.size() - 1)));
      };
    }
  s->select(0);
  push(s);
}
void App::open_search() {
  push(std::make_shared<TextScreen>("Station, city or genre", false, "", [this](std::string t) {
    t = trim(t);
    if (t.empty()) return;
    stack_.pop_back();
    open_stations(t, [this, t](std::string* e) { return dir_.search(t, e); });
  }));
}
void App::open_genres() {
  auto s = list("Genres");
  for (auto& g : genres()) {
    std::string n = g.first, tag = g.second;
    s->rows.push_back(row(Icon::Count, n, [this, n, tag] { open_stations(n, [this, tag](std::string* e) { return dir_.genre(tag, e); }); }));
  }
  push(s);
}
void App::open_countries(bool pick, std::function<void(const Country&)> f) {
  auto s = list(pick ? strf("Where is the %s?", device::kShort) : std::string("Countries"));
  s->stay = pick;
  std::string cc = st_.get("country", pick ? "DE" : "");
  int at = 0;
  for (auto& c : countries()) {
    if (cc == c.code) at = (int)s->rows.size();
    Row r = row(Icon::Count, c.name, [f, c] { f(c); });
    r.arrow = !pick;
    s->rows.push_back(r);
  }
  s->select(at);
  push(s);
}

// ---- Music server ----
void App::open_page(const std::string& title, std::vector<std::string> cmd) {
  auto s = list(title);
  s->loading = true;
  std::weak_ptr<ListScreen> w = s;
  std::string ip = server_.ip, id = mac();
  int port = server_.port;
  s->retry = [=, this] {
    async([=, this]() -> std::function<void()> {
      Lms l(ip, port, id);
      auto p = std::make_shared<SlimPage>(cmd.empty() ? l.home() : cmd[0] == "folder" ? l.home(cmd[1]) : l.page(cmd));
      return [this, w, p] {
        auto s = w.lock();
        if (!s) return;
        s->loading = false;
        s->error = p->error;
        fill_page(s, p);
        s->select(0);
        dirty_ = true;
      };
    });
  };
  s->retry();
  push(s);
}
// For lines without a picture: the usual entries of the top menu, and searches.
static Icon menu_icon(const SlimItem& it) {
  std::string id = it.raw["id"].s();
  auto has = [&](const char* s) { return id.find(s) != std::string::npos; };
  if (it.input || has("Search")) return Icon::Search;
  if (id == "favorites" || it.raw["style"].s() == "item_fav") return Icon::Star;
  if (id == "radios") return Icon::Radio;
  if (id == "randomplay") return Icon::Shuffle;
  if (has("myMusicArtists")) return Icon::Person;
  if (has("myMusicAlbums") || id == "myMusicNewMusic") return Icon::Disc;
  if (id == "myMusic") return Icon::Music;
  return it.opens ? Icon::Folder : it.playable ? Icon::Music : Icon::Info;
}
void App::fill_page(const List& s, const std::shared_ptr<SlimPage>& p) {
  Lms l(server_.ip, server_.port, "");
  for (size_t i = 0; i < p->items.size(); i++) {
    const SlimItem& it = p->items[i];
    Row r;
    r.text = it.text;
    r.sub = it.sub;
    r.check = it.check;
    r.arrow = it.opens && it.check < 0;
    r.image = l.art_url(it.icon, 40);
    r.icon = menu_icon(it);
    if (!it.order.empty()) {
      r.icon = it.order == "play" ? Icon::Play : it.order == "insert" ? Icon::Next : Icon::Plus;
      if (it.playable) r.ok = r.play = [this, p, i] { use_item(p, i, "go"); };
      s->rows.push_back(r);
      continue;
    }
    if (!it.passive && (it.opens || it.playable)) r.ok = [this, p, i] { use_item(p, i, p->items[i].opens ? "go" : "play"); };
    if (it.playable) {
      r.play = [this, p, i] { use_item(p, i, "play"); };
      r.add = [this, p, i] { use_item(p, i, "add"); };
      if (device::kTouch) r.add_text = "Add to the queue";
    }
    s->rows.push_back(r);
  }
  int next = p->start + 100;
  if (!p->cmd.empty() && p->total > next) {
    std::weak_ptr<ListScreen> w = s;
    std::string ip = server_.ip, id = mac();
    int port = server_.port;
    s->more = [=, this] {
      async([=, this]() -> std::function<void()> {
        auto q = std::make_shared<SlimPage>(Lms(ip, port, id).page(p->cmd, next));
        return [this, w, q] { if (auto s = w.lock()) { fill_page(s, q); dirty_ = true; } };
      });
    };
  }
}
void App::use_item(const std::shared_ptr<SlimPage>& p, size_t i, const std::string& verb) {
  const SlimItem& it = p->items[i];
  if (it.raw["isANode"].i()) { open_page(it.text, {"folder", it.raw["id"].s()}); return; }
  if (it.input && verb == "go") {
    std::string title = it.raw["input"]["title"].s(it.text);
    push(std::make_shared<TextScreen>(title, false, "", [this, p, i, title](std::string t) {
      if (trim(t).empty()) return;
      auto cmd = Lms::action(*p, p->items[i], "go", trim(t));
      stack_.pop_back();
      open_page(title + ": " + trim(t), cmd);
    }));
    return;
  }
  auto cmd = Lms::action(*p, it, verb);
  if (!it.order.empty()) {
    if (cmd.empty()) cmd = Lms::action(*p, it, "play");
    if (it.order == "play") { server_.take(); show_now(); }
    else { toast("Added to the queue", Icon::Check); back(); }
    server_.cmd(cmd);
    return;
  }
  if (cmd.empty()) return;
  // Menus answer with a list; everything else is an order to the server.
  bool menu = verb == "go" && it.check < 0 && !it.raw["actions"]["do"] && it.raw["nextWindow"].s().empty();
  if (menu) { open_page(it.text, cmd); return; }
  if (verb == "play") { server_.take(); show_now(); }
  else if (verb == "add") toast("Added to the queue", Icon::Check);
  server_.cmd(cmd);
}

// ---- BluOS ----
void App::open_blu() {
  auto s = list("BluOS");
  for (auto& p : blu_players()) {
    Row r = row(Icon::Speaker, p.name, [this, p] { open_blu_player(p); });
    r.sub = p.model;
    s->rows.push_back(r);
  }
  s->select(0);
  push(s);
}
void App::open_blu_player(const BluPlayer& p) {
  auto s = list(p.name);
  s->rows.push_back(row(Icon::Play, "Control this player", [this, p] { blu_.control(p); }));
  s->rows.push_back(row(Icon::Star, "Presets", [this, p] { open_blu_list(p, "Presets", [](BluClient& c) { return c.presets(); }); }));
  s->rows.push_back(row(Icon::Music, "Music services", [this, p] { open_blu_list(p, "Music services", [](BluClient& c) { return c.browse(""); }); }));
  push(s);
}
void App::open_blu_list(const BluPlayer& p, const std::string& title, std::function<BluPage(BluClient&)> load) {
  auto s = list(title);
  s->loading = true;
  std::weak_ptr<ListScreen> w = s;
  s->retry = [this, w, load, p] {
    async([this, w, load, p]() -> std::function<void()> {
      BluClient c(p.ip, p.port);
      BluPage g = load(c);
      return [this, w, g, p] {
        auto s = w.lock();
        if (!s) return;
        s->loading = false;
        s->error = g.error;
        fill_blu(s, p, g);
        s->select(0);
        dirty_ = true;
      };
    });
  };
  s->retry();
  push(s);
}
void App::fill_blu(const List& s, const BluPlayer& p, const BluPage& g) {
  BluClient c(p.ip, p.port);
  if (!g.search.empty() && s->rows.empty())
    s->rows.push_back(row(Icon::Search, "Search", [this, p, g] {
      push(std::make_shared<TextScreen>("Search", false, "", [this, p, g](std::string t) {
        t = trim(t);
        if (t.empty()) return;
        stack_.pop_back();
        open_blu_list(p, t, [g, t](BluClient& c) { return c.browse(g.search, t); });
      }));
    }));
  for (auto& it : g.items) {
    if (it.heading) { s->rows.push_back(heading(it.text)); continue; }
    Row r;
    r.text = it.text;
    r.sub = it.text2;
    r.image = c.image_url(it.image);
    r.icon = it.browse.empty() ? Icon::Music : Icon::Folder;
    r.arrow = !it.browse.empty();
    auto order = [this, p, it](const std::string& path) { return [this, p, path, it] { blu_.order(p, path, it.text); }; };
    if (!it.play.empty()) r.play = order(it.play);
    if (!it.browse.empty()) { std::string key = it.browse; r.ok = [this, p, it, key] { open_blu_list(p, it.text, [key](BluClient& c) { return c.browse(key); }); }; }
    else if (!it.play.empty()) r.ok = r.play;
    else if (!it.action.empty()) r.ok = order(it.action);
    s->rows.push_back(r);
  }
  if (!g.next.empty()) {
    std::weak_ptr<ListScreen> w = s;
    std::string key = g.next;
    s->more = [this, w, p, key] {
      async([this, w, p, key]() -> std::function<void()> {
        BluPage n = BluClient(p.ip, p.port).browse(key);
        return [this, w, p, n] { if (auto s = w.lock()) { fill_blu(s, p, n); dirty_ = true; } };
      });
    };
  }
}

// ---- What is playing ----
void App::open_now_menu() {
  auto s = list(now().title);
  if (mode_ == Mode::Radio) {
    bool fav = is_favorite(radio_.station);
    Row r = row(fav ? Icon::StarFull : Icon::Star, fav ? "Remove from favourites" : "Add to favourites", [this] { add_favorite(radio_.station); back(); });
    r.arrow = false;
    s->rows.push_back(r);
  }
  std::string what;
  if (source() && !source()->bookmark(what).empty()) s->rows.push_back(row(Icon::Plus, device::kTouch ? "Save on a remote control button" : "Save on a preset button", [this] { open_presets(); }));
#if SB_TOUCH
  if (mode_ == Mode::Local) s->rows.push_back(row(Icon::Queue, "Queue", [this] { open_queue(); }, strf("%d", (int)local_.player.queue().size())));
#endif
  if (mode_ == Mode::Server) s->rows.push_back(row(Icon::Music, "Queue", [this] { open_page("Queue", {"status", "menu:menu", "useContextMenu:1"}); }));
  if (mode_ == Mode::Blu) s->rows.push_back(row(Icon::Speaker, "Choose music", [this] { open_blu_player(blu_.player); }));
  s->rows.push_back(row(Icon::Moon, "Sleep timer", [this] { open_sleep(); }, sleep_.on() ? strf("%d min", sleep_.minutes_left(mono_ms())) : ""));
  s->select(0);
  push(s);
}
void App::open_presets() {
  auto s = list("Save on button");
  for (int i = 1; i <= 6; i++) {
    std::string n = preset_name(i);
    if (n.empty()) n = "free";
    Row r = row(Icon::Count, strf("%d   ", i) + n, [this, i] { save_preset(i); show_now(); });
    r.arrow = false;
    s->rows.push_back(r);
  }
  push(s);
}
void App::choose(const std::string& title, const std::vector<std::string>& opts, int cur, std::function<void(int)> f) {
  auto s = list(title);
  for (size_t i = 0; i < opts.size(); i++) {
    Row r;
    r.text = opts[i];
    r.icon = (int)i == cur ? Icon::Check : Icon::Count;
    r.ok = [this, f, i] { back(); f((int)i); dirty_ = true; };
    s->rows.push_back(r);
  }
  s->select(std::max(0, cur));
  push(s);
}
void App::open_sleep() {
  static const int m[] = {0, 15, 30, 45, 60, 90};
  choose("Sleep timer", {"Off", "15 minutes", "30 minutes", "45 minutes", "1 hour", "1½ hours"}, sleep_.on() ? -1 : 0, [this](int i) { set_sleep(m[i]); show_now(); });
}

// ---- Alarms ----
static const char* kRepeat[] = {"Every day", "Monday to Friday", "Weekend", "Once"};
void App::open_alarms() {
  auto s = list("Alarm");
  for (size_t i = 0; i < clock_.list.size(); i++) {
    Row r = row(Icon::Alarm, hhmm(clock_.list[i].minutes), [this, i] { open_alarm((int)i); });
    r.sub = kRepeat[clock_.list[i].repeat & 3];
    r.value = clock_.list[i].on ? "On" : "Off";
    s->rows.push_back(r);
  }
  s->rows.push_back(row(Icon::Plus, "New alarm", [this] {
    push(std::make_shared<TimeScreen>("New alarm", 7 * 60, [this](int m) {
      AlarmEntry a;
      a.minutes = m;
      clock_.list.push_back(a);
      save_alarms();
      stack_.pop_back();
      stack_.pop_back();
      open_alarms();
      open_alarm((int)clock_.list.size() - 1);
      toast("Alarm on: " + hhmm(m), Icon::Alarm);
    }));
  }));
  s->select(0);
  push(s);
}
void App::open_alarm(int i) {
  // Every change is saved at once and the page is drawn again.
  auto change = [this, i](std::function<void(AlarmEntry&)> f) {
    f(clock_.list[i]);
    save_alarms();
    auto l = dynamic_cast<ListScreen*>(top());
    int at = l ? l->sel : 0;
    stack_.pop_back();
    stack_.pop_back();
    open_alarms();
    open_alarm(i);
    if (auto n = dynamic_cast<ListScreen*>(top())) n->select(at);
  };
  AlarmEntry a = clock_.list[i];
  auto s = list("Alarm " + hhmm(a.minutes));
  Row on;
  on.icon = Icon::Alarm; on.text = "Alarm"; on.check = a.on;
  on.ok = [change] { change([](AlarmEntry& e) { e.on = !e.on; }); };
  s->rows.push_back(on);
  s->rows.push_back(row(Icon::Count, "Time", [this, a, change] {
    push(std::make_shared<TimeScreen>("Alarm time", a.minutes, [this, change](int m) { stack_.pop_back(); change([m](AlarmEntry& e) { e.minutes = m; e.on = true; }); }));
  }, hhmm(a.minutes)));
  s->rows.push_back(row(Icon::Count, "Repeat", [this, a, change] {
    choose("Repeat", {kRepeat[0], kRepeat[1], kRepeat[2], kRepeat[3]}, a.repeat, [change](int r) { change([r](AlarmEntry& e) { e.repeat = r; }); });
  }, kRepeat[a.repeat & 3]));
  std::vector<std::string> names = {"Last station"};
  std::vector<int> id = {0};
  if (device::kTouch) { names.push_back("Beep from the built-in speaker"); id.push_back(-1); }
  for (int p = 1; p <= 6; p++) {
    std::string n = preset_name(p);
    if (n.empty() || starts_with(st_.get("preset" + std::to_string(p)), "blu|")) continue;  // it has to ring here
    names.push_back(n);
    id.push_back(p);
  }
  int cur = 0;
  for (size_t k = 0; k < id.size(); k++) if (id[k] == a.preset) cur = (int)k;
  s->rows.push_back(row(Icon::Count, "Wake up with", [this, names, id, cur, change] {
    choose("Wake up with", names, cur, [change, id](int k) { int p = id[k]; change([p](AlarmEntry& e) { e.preset = p; }); });
  }, names[cur]));
  int vol = st_.geti("alarm_volume", 40);
  s->rows.push_back(row(Icon::Count, "Volume", [this, vol, change] {
    static const int v[] = {20, 30, 40, 55, 70};
    int c = 0;
    for (int k = 0; k < 5; k++) if (v[k] <= vol) c = k;
    choose("Alarm volume", {"Very quiet", "Quiet", "Medium", "Loud", "Very loud"}, c, [this, change](int k) { st_.seti("alarm_volume", v[k]); change([](AlarmEntry&) {}); });
  }, vol < 30 ? "Very quiet" : vol < 40 ? "Quiet" : vol < 55 ? "Medium" : vol < 70 ? "Loud" : "Very loud"));
  Row del = row(Icon::Delete, "Delete this alarm", [this, i] {
    clock_.list.erase(clock_.list.begin() + i);
    save_alarms();
    stack_.pop_back();
    stack_.pop_back();
    open_alarms();
  });
  del.arrow = false;
  s->rows.push_back(del);
  s->select(0);
  push(s);
}

// ---- Settings ----
void App::open_settings() {
  auto s = list("Settings");
  std::string net = cfg_.hardware ? wifi_.current() : "";
  s->rows.push_back(row(Icon::Wifi, "Network", [this] { open_wifi(); }, net.empty() ? (online_ ? "Cable" : "Not connected") : net));
#if SB_TOUCH
  s->rows.push_back(row(Icon::Speaker, "Sound", [this] { open_sound(); }, usb_output(audio_.sink())));
#endif
  s->rows.push_back(row(Icon::Flame, "Brightness", [this] { open_brightness(); }));
  std::string cc = st_.get("country"), cn;
  for (auto& c : countries()) if (cc == c.code) cn = c.name;
  s->rows.push_back(row(Icon::Globe, "Country and time", [this] {
    open_countries(true, [this](const Country& c) { st_.set("country", c.code); set_zone(c.tz); back(); std::string code = c.code; if (code == "US" || code == "CA" || code == "AU" || code == "BR") open_zone(code); });
  }, cn));
  s->rows.push_back(row(Icon::Tag, "Name", [this] {
    push(std::make_shared<TextScreen>(strf("Name of this %s", device::kShort), true, name(), [this](std::string t) {
      t = trim(t);
      if (t.empty()) return;
      st_.set("name", t);
      server_.rename(t);
      // AirPlay and BluOS announce the name when they start.
      if (st_.geti("airplay", 1)) air_.enable(true);
      back();
      back();
      open_settings();
      toast("The new name is " + t, Icon::Check);
    }));
  }, name()));
  s->rows.push_back(row(Icon::Music, "Music server", [this] { open_servers(); }, server_.known() ? server_.label() : ""));
  if (air_.available()) {
    Row r;
    r.icon = Icon::AirPlay; r.text = "AirPlay"; r.check = st_.geti("airplay", 1);
    r.ok = [this] {
      int on = !st_.geti("airplay", 1);
      st_.seti("airplay", on);
      air_.enable(on);
      if (auto l = dynamic_cast<ListScreen*>(top())) l->rows[l->sel].check = on;
    };
    s->rows.push_back(r);
  }
  s->rows.push_back(row(Icon::Info, "About", [this] { open_about(); }));
  s->select(0);
  push(s);
}
void App::open_brightness() {
  int m = st_.geti("brightness", 0);
  static const int v[] = {0, 5, 3, 1};
  int cur = 0;
  for (int i = 0; i < 4; i++) if (v[i] == m) cur = i;
  choose("Brightness", {"Automatic", "Bright", "Medium", "Dark"}, cur, [this](int i) { st_.seti("brightness", v[i]); });
}
void App::open_servers() {
  auto s = list("Music server");
  s->loading = true;
  s->empty = "No server found in this network";
  std::weak_ptr<ListScreen> w = s;
  async([this, w]() -> std::function<void()> {
    auto v = slim_discover();
    return [this, w, v] {
      auto s = w.lock();
      if (!s) return;
      s->loading = false;
      std::string cur = st_.get("server", "auto");
      auto add = [&](const std::string& t, const std::string& key, std::function<void()> f) {
        Row r;
        r.text = t;
        r.icon = cur == key ? Icon::Check : Icon::Count;
        r.ok = [this, key, f] { st_.set("server", key); f(); back(); };
        s->rows.push_back(r);
      };
      add("Automatic", "auto", [this] { server_.look_now(); if (!server_.known()) toast("Looking for a server", Icon::Search); });
      for (auto& x : v) add(x.name, x.ip + " " + std::to_string(x.port) + " " + x.name, [this, x] { server_.connect(x.ip, x.port, x.name); });
      add("None", "off", [this] { if (mode_ == Mode::Server) take(Mode::None); server_.forget(); });
      s->select(0);
      dirty_ = true;
    };
  });
  push(s);
}
void App::open_about() {
  auto s = list("About");
  auto info = [&](const std::string& t, const std::string& v) { Row r; r.text = t; r.value = v; s->rows.push_back(r); };
  info("Version", SBRADIO_VERSION);
  for (auto& i : interfaces()) if (i.ip != "127.0.0.1") info("Address", i.ip);
  info("MAC", mac());
  if (board_.revision()) info("Hardware", strf("Revision %d", board_.revision()));
  Row o = row(Icon::Back, "Original software", [this] {
    push(std::make_shared<NoteScreen>("Original software", strf("The software from Logitech runs until the %s is restarted. Then this one is back.", device::kShort), Icon::Info, [this] { quit(10); }, "Start"));
  });
  s->rows.push_back(o);
  Row r = row(Icon::Bolt, "Restart", [this] {
    push(std::make_shared<NoteScreen>("Restart", "One moment", Icon::Bolt));
    st_.flush();
    ordered([] { run_program({"/sbin/reboot"}, 10000); });
  });
  r.arrow = false;
  s->rows.push_back(r);
  push(s);
}
void App::set_zone(const std::string& tz) {
  st_.set("tz", tz);
  setenv("TZ", tz.c_str(), 1);
  tzset();
  clock_.clock_set(time(nullptr));  // do not take the jump for an alarm that is due
  dirty_ = true;
}
void App::open_zone(const std::string& cc) {
  struct Z { const char *cc, *name, *tz; };
#define DST ",M3.2.0,M11.1.0"
#define AUD ",M10.1.0,M4.1.0/3"
  static const Z z[] = {
      {"US", "Eastern", "EST5EDT" DST}, {"US", "Central", "CST6CDT" DST}, {"US", "Mountain", "MST7MDT" DST}, {"US", "Arizona", "MST7"},
      {"US", "Pacific", "PST8PDT" DST}, {"US", "Alaska", "AKST9AKDT" DST}, {"US", "Hawaii", "HST10"},
      {"CA", "Newfoundland", "NST3:30NDT" DST}, {"CA", "Atlantic", "AST4ADT" DST}, {"CA", "Eastern", "EST5EDT" DST}, {"CA", "Central", "CST6CDT" DST},
      {"CA", "Saskatchewan", "CST6"}, {"CA", "Mountain", "MST7MDT" DST}, {"CA", "Pacific", "PST8PDT" DST},
      {"AU", "Sydney, Melbourne, Hobart", "AEST-10AEDT" AUD}, {"AU", "Brisbane", "AEST-10"}, {"AU", "Adelaide", "ACST-9:30ACDT" AUD},
      {"AU", "Darwin", "ACST-9:30"}, {"AU", "Perth", "AWST-8"},
      {"BR", "Brasília, São Paulo, Rio", "<-03>3"}, {"BR", "Manaus", "<-04>4"}, {"BR", "Rio Branco", "<-05>5"}, {"BR", "Fernando de Noronha", "<-02>2"}};
#undef DST
#undef AUD
  std::vector<std::string> names, tz;
  int cur = 0;
  for (auto& x : z) if (cc == x.cc) { if (st_.get("tz") == x.tz) cur = (int)names.size(); names.push_back(x.name); tz.push_back(x.tz); }
  choose("Time zone", names, cur, [this, tz](int i) { set_zone(tz[i]); });
}

// ---- Network ----
void App::open_wifi(std::function<void()> after) {
  auto s = list("Network");
  s->stay = (bool)after;
  s->loading = true;
  s->empty = "No Wi-Fi network found";
  auto done = [this, after] { if (after) after(); else { back(); back(); open_settings(); toast("Connected", Icon::Wifi); } };
  auto attempt = [this, done](const std::string& name, std::function<std::string()> f) {
    auto n = std::make_shared<NoteScreen>("Network", "Connecting to " + name, Icon::Wifi);
    n->busy = true;
    std::weak_ptr<NoteScreen> w = n;
    push(n);
    async([this, f, done, w]() -> std::function<void()> {
      std::string err = f();
      return [this, err, done, w] {
        auto n = w.lock();
        if (!n || stack_.back() != n) return;
        stack_.pop_back();
        last_input_ = mono_ms();
        if (err.empty()) done();
        else push(std::make_shared<NoteScreen>("Network", err, Icon::Wifi, nullptr, "Back"));
      };
    });
  };
  std::weak_ptr<ListScreen> w = s;
  s->retry = [this, w, attempt] {
    async([this, w, attempt]() -> std::function<void()> {
      auto v = wifi_.scan();
      std::string cur = wifi_.current();
      bool ok = wifi_.available();
      return [=, this] {
        auto s = w.lock();
        if (!s) return;
        s->loading = false;
        s->rows.clear();
        for (auto& n : v) {
          Row r = row(Icon::Wifi, n.ssid, [this, n, attempt] {
            if (n.wpa3_only) { toast(strf("This network allows only WPA3, which the %s's Wi-Fi chip cannot do", device::kShort), Icon::Lock); return; }
            if (!n.secure || n.known) { attempt(n.ssid, [this, n] { return wifi_.join(n, ""); }); return; }
            push(std::make_shared<TextScreen>("Password for " + n.ssid, true, "", [this, n, attempt](std::string pw) {
              if (!n.wep && pw.size() < 8) { toast("The password has at least 8 characters", Icon::Lock); return; }
              stack_.pop_back();
              attempt(n.ssid, [this, n, pw] { return wifi_.join(n, pw); });
            }));
          });
          r.arrow = false;
          if (n.ssid == cur) r.icon = Icon::Check;
          r.value = n.signal > 66 ? "strong" : n.signal > 33 ? "good" : "weak";
          s->rows.push_back(r);
        }
        Row c = row(Icon::Bolt, "Network cable", [this, attempt] { attempt("the cable", [this] { return wifi_.use_cable(); }); });
        c.arrow = false;
        s->rows.push_back(c);
        if (!ok) s->error = "Wi-Fi does not answer";
        Row a = row(Icon::Search, "Search again", [this, w] { if (auto s = w.lock()) { s->rows.clear(); s->loading = true; s->retry(); } });
        a.arrow = false;
        s->rows.push_back(a);
        s->select(0);
        dirty_ = true;
      };
    });
  };
  s->retry();
  push(s);
}
void App::first_run() {
  open_countries(true, [this](const Country& c) {
    std::string code = c.code;
    set_zone(c.tz);
    auto finish = [this, code] {
      st_.set("country", code);
      st_.flush();
      home();
      toast(device::kReady, Icon::Check);
    };
    auto net = [this, finish] {
      if (network() || !cfg_.hardware) finish(); else open_wifi(finish);
    };
    if (code == "US" || code == "CA" || code == "AU" || code == "BR") {
      open_zone(code);
      auto l = dynamic_cast<ListScreen*>(top());
      l->stay = true;
      for (auto& r : l->rows) { auto f = r.ok; r.ok = [f, net] { auto g = net; f(); g(); }; }
    } else net();
  });
}
