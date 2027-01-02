// All menus. Nothing is shown that cannot be used right now: no server entry without a server, no line in
// without a cable.
#include <algorithm>

#include "app.h"
#include "process.h"
#if !SB_TOUCH
#include "clock_radio.h"
#include "eq_radio.h"
#endif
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
  auto s = list(tr("Home"));
  s->tiles = device::kTouch;
  if (mode_ != Mode::None && !device::kTouch) {  // the Touch shows a small player below its tiles
    NowPlaying n = now();
    Row r = row(n.playing ? Icon::Play : Icon::Pause, tr("Now playing"), [this] { show_now(); });
    r.sub = n.title;
    s->rows.push_back(r);
  }
  s->rows.push_back(row(Icon::Radio, tr("Radio"), [this] { open_radio(); }));
  if (server_.known()) s->rows.push_back(row(Icon::Music, server_.label(), [this] { open_page(server_.label(), {}); }));
#if SB_TOUCH
  home_tiles(s->rows);
#endif
  if (!blu_players().empty()) s->rows.push_back(row(Icon::Bluos, "BluOS", [this] { open_blu(); }));
  if (audio_.line_in()) { Row r = row(Icon::LineIn, tr("Line in"), [this] { linein_.start(); }); r.arrow = false; s->rows.push_back(r); }
  if (!online_) s->rows.push_back(row(Icon::Wifi, device::kTouch ? tr("No network") : tr("Connect to the network"), [this] { open_wifi(); }));
  s->rows.push_back(row(Icon::Alarm, tr("Alarm"), [this] { open_alarms(); }));
  s->rows.push_back(row(Icon::Gear, tr("Settings"), [this] { open_settings(); }));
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
  if (device::kTouch) r.add_text = tr("Add to or remove from favourites");
  return r;
}
void App::open_radio() {
  auto s = list(tr("Radio"));
  std::string cc = st_.get("country", "DE"), cn = cc;
  for (auto& c : countries()) if (cc == c.code) cn = tr(c.name);
  if (!stations("favs").empty()) s->rows.push_back(row(Icon::StarFull, tr("Favourites"), [this] { open_local(tr("Favourites"), "favs"); }));
  if (!stations("recent").empty()) s->rows.push_back(row(Icon::Radio, tr("Recently played"), [this] { open_local(tr("Recently played"), "recent"); }));
  s->rows.push_back(row(Icon::Flame, tr("Popular in ") + cn, [this, cc, cn] { open_stations(cn, [this, cc](std::string* e) { return dir_.top(cc, e); }); }));
  s->rows.push_back(row(Icon::Search, tr("Search"), [this] { open_search(); }));
  s->rows.push_back(row(Icon::Tag, tr("Genres"), [this] { open_genres(); }));
  s->rows.push_back(row(Icon::Pin, tr("Countries"), [this] {
    open_countries(false, [this](const Country& c) { std::string code = c.code; open_stations(tr(c.name), [this, code](std::string* e) { return dir_.top(code, e); }); });
  }));
  s->rows.push_back(row(Icon::Globe, tr("Popular worldwide"), [this] { open_stations(tr("Popular worldwide"), [this](std::string* e) { return dir_.top("", e); }); }));
  s->select(0);
  push(s);
}
void App::open_stations(const std::string& title, std::function<std::vector<Station>(std::string*)> load) {
  auto s = list(title);
  s->empty = tr("No stations found");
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
  s->empty = device::kTouch ? tr("Play a station and touch the star to keep it here") : tr("Play a station and press + to keep it here");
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
  push(std::make_shared<TextScreen>(tr("Station, city or genre"), false, "", [this](std::string t) {
    t = trim(t);
    if (t.empty()) return;
    stack_.pop_back();
    open_stations(t, [this, t](std::string* e) { return dir_.search(t, e); });
  }));
}
void App::open_genres() {
  auto s = list(tr("Genres"));
  for (auto& g : genres()) {
    std::string n = tr(g.first), tag = g.second;
    s->rows.push_back(row(Icon::Count, n, [this, n, tag] { open_stations(n, [this, tag](std::string* e) { return dir_.genre(tag, e); }); }));
  }
  push(s);
}
void App::open_countries(bool pick, std::function<void(const Country&)> f) {
  auto s = list(pick ? strf(tr("Where is the %s?"), device::kShort) : std::string(tr("Countries")));
  s->stay = pick;
  std::string cc = st_.get("country", pick ? "DE" : "");
  int at = 0;
  auto all = countries();
  std::sort(all.begin(), all.end(), [](const Country& a, const Country& b) { return sort_text(tr(a.name)) < sort_text(tr(b.name)); });
  for (auto& c : all) {
    if (cc == c.code) at = (int)s->rows.size();
    Row r = row(Icon::Count, tr(c.name), [f, c] { f(c); });
    r.arrow = !pick;
    s->rows.push_back(r);
  }
  s->select(at);
  push(s);
}

// ---- Music server ----
void App::open_page(const std::string& title, std::vector<std::string> cmd, int start) {
  auto s = list(title);
  s->loading = true;
  std::weak_ptr<ListScreen> w = s;
  std::string ip = server_.ip, id = mac();
  int port = server_.port;
  s->retry = [=, this] {
    async([=, this]() -> std::function<void()> {
      Lms l(ip, port, id);
      auto p = std::make_shared<SlimPage>(cmd.empty() ? l.home() : cmd[0] == "folder" ? l.home(cmd[1]) : l.page(cmd, start));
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
      if (device::kTouch) r.add_text = tr("Add to the queue");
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
    else { toast(tr("Added to the queue"), Icon::Check); back(); }
    server_.cmd(cmd);
    return;
  }
  if (cmd.empty()) return;
  // Menus answer with a list; everything else is an order to the server.
  bool menu = verb == "go" && it.check < 0 && !it.raw["actions"]["do"] && it.raw["nextWindow"].s().empty();
  if (menu) { open_page(it.text, cmd); return; }
  if (verb == "play") { server_.take(); show_now(); }
  else if (verb == "add") toast(tr("Added to the queue"), Icon::Check);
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
  s->rows.push_back(row(Icon::Play, tr("Control this player"), [this, p] { blu_.control(p); }));
  s->rows.push_back(row(Icon::Star, tr("Presets"), [this, p] { open_blu_list(p, tr("Presets"), [](BluClient& c) { return c.presets(); }); }));
  s->rows.push_back(row(Icon::Music, tr("Music services"), [this, p] { open_blu_list(p, tr("Music services"), [](BluClient& c) { return c.browse(""); }); }));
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
    s->rows.push_back(row(Icon::Search, tr("Search"), [this, p, g] {
      push(std::make_shared<TextScreen>(tr("Search"), false, "", [this, p, g](std::string t) {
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
    Row r = row(fav ? Icon::StarFull : Icon::Star, fav ? tr("Remove from favourites") : tr("Add to favourites"), [this] { add_favorite(radio_.station); back(); });
    r.arrow = false;
    s->rows.push_back(r);
  }
  if (mode_ == Mode::Server) {
    s->rows.push_back(row(Icon::Queue, tr("Queue"), [this] { open_server_queue(); }));
    if (NowPlaying n = now(); !device::kTouch && n.has_order) {  // the Touch has buttons for it
      static const char* const names[] = {"Off", "One song", "All"};
      Row r = row(Icon::Shuffle, tr("Shuffle"), [this] {
        NowPlaying n = now();
        server_.set_order(!n.shuffle, n.repeat);
        if (auto l = dynamic_cast<ListScreen*>(top())) l->rows[l->sel].check = !n.shuffle;
      });
      r.check = n.shuffle != 0;
      r.arrow = false;
      s->rows.push_back(r);
      r = row(Icon::Repeat, tr("Repeat"), [this] {
        NowPlaying n = now();
        int next = n.repeat == 0 ? 2 : n.repeat == 2 ? 1 : 0;  // off, all, this song
        server_.set_order(n.shuffle, next);
        if (auto l = dynamic_cast<ListScreen*>(top())) l->rows[l->sel].value = tr(names[next]);
      }, tr(names[std::clamp(n.repeat, 0, 2)]));
      r.arrow = false;
      s->rows.push_back(r);
    }
  }
  std::string what;
  if (source() && !source()->bookmark(what).empty()) s->rows.push_back(row(Icon::Plus, device::kTouch ? tr("Save on a remote control button") : tr("Save on a preset button"), [this] { open_presets(); }));
#if SB_TOUCH
  if (mode_ == Mode::Local) s->rows.push_back(row(Icon::Queue, tr("Queue"), [this] { open_queue(); }, strf("%d", (int)local_.player.queue().size())));
#endif
  if (mode_ == Mode::Blu) s->rows.push_back(row(Icon::Speaker, tr("Choose music"), [this] { open_blu_player(blu_.player); }));
  s->rows.push_back(row(Icon::Moon, tr("Sleep timer"), [this] { open_sleep(); }, sleep_.on() ? strf("%d min", sleep_.minutes_left(mono_ms())) : ""));
  s->select(0);
  push(s);
}
// From the present song on, however long the queue is
void App::open_server_queue() { open_page(tr("Queue"), {"status", "menu:menu", "useContextMenu:1"}, server_.index); }
// The knob on the playing screen: what comes next from the server, or the other favourites of a station.
void App::open_next() {
  if (mode_ == Mode::Server) { open_server_queue(); return; }
  if (mode_ != Mode::Radio) return;
  open_local(tr("Favourites"), "favs");
  auto favs = stations("favs");
  for (size_t i = 0; i < favs.size(); i++) if (favs[i].url == radio_.station.url) if (auto l = dynamic_cast<ListScreen*>(top())) l->select((int)i);
}
void App::open_presets() {
  auto s = list(tr("Save on button"));
  for (int i = 1; i <= 6; i++) {
    std::string n = preset_name(i);
    if (n.empty()) n = tr("free");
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
    if (device::kTouch) r.icon = (int)i == cur ? Icon::Check : Icon::Count;
    else r.mark = (int)i == cur;  // on the right, so that all names begin at the same place
    r.ok = [this, f, i] { back(); f((int)i); dirty_ = true; };
    s->rows.push_back(r);
  }
  s->select(std::max(0, cur));
  push(s);
}
void App::open_sleep() {
  static const int m[] = {0, 15, 30, 45, 60, 90};
  choose(sleep_.on() ? strf(tr("Off in %d minutes"), sleep_.minutes_left(mono_ms())) : tr("Sleep timer"), {tr("Off"), tr("15 minutes"), tr("30 minutes"), tr("45 minutes"), tr("1 hour"), tr("1½ hours")}, sleep_.on() ? -1 : 0, [this](int i) { set_sleep(m[i]); show_now(); });
}

// ---- Alarms ----
static const char* kRepeat[] = {"Every day", "Monday to Friday", "Weekend", "Once"};
void App::open_alarms() {
  auto s = list(tr("Alarm"));
  for (size_t i = 0; i < clock_.list.size(); i++) {
    Row r = row(Icon::Alarm, hhmm(clock_.list[i].minutes), [this, i] { open_alarm((int)i); });
    r.sub = tr(kRepeat[clock_.list[i].repeat & 3]);
    r.value = clock_.list[i].on ? tr("On") : tr("Off");
    s->rows.push_back(r);
  }
  s->rows.push_back(row(Icon::Plus, tr("New alarm"), [this] {
    push(std::make_shared<TimeScreen>(tr("New alarm"), 7 * 60, [this](int m) {
      AlarmEntry a;
      a.minutes = m;
      clock_.list.push_back(a);
      save_alarms();
      stack_.pop_back();
      stack_.pop_back();
      open_alarms();
      open_alarm((int)clock_.list.size() - 1);
      toast(tr("Alarm on: ") + hhmm(m), Icon::Alarm);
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
  auto s = list(tr("Alarm ") + hhmm(a.minutes));
  Row on;
  on.icon = Icon::Alarm; on.text = tr("Alarm"); on.check = a.on;
  on.ok = [change] { change([](AlarmEntry& e) { e.on = !e.on; }); };
  s->rows.push_back(on);
  s->rows.push_back(row(Icon::Count, tr("Time"), [this, a, change] {
    push(std::make_shared<TimeScreen>(tr("Alarm time"), a.minutes, [this, change](int m) { stack_.pop_back(); change([m](AlarmEntry& e) { e.minutes = m; e.on = true; }); }));
  }, hhmm(a.minutes)));
  s->rows.push_back(row(Icon::Count, tr("Repeat"), [this, a, change] {
    choose(tr("Repeat"), {tr(kRepeat[0]), tr(kRepeat[1]), tr(kRepeat[2]), tr(kRepeat[3])}, a.repeat, [change](int r) { change([r](AlarmEntry& e) { e.repeat = r; }); });
  }, tr(kRepeat[a.repeat & 3])));
  std::vector<std::string> names = {tr("Last station")};
  std::vector<int> id = {0};
  if (device::kTouch) { names.push_back(tr("Beep from the built-in speaker")); id.push_back(-1); }
  for (int p = 1; p <= 6; p++) {
    std::string n = preset_name(p);
    if (n.empty() || starts_with(st_.get("preset" + std::to_string(p)), "blu|")) continue;  // it has to ring here
    names.push_back(n);
    id.push_back(p);
  }
  int cur = 0;
  for (size_t k = 0; k < id.size(); k++) if (id[k] == a.preset) cur = (int)k;
  s->rows.push_back(row(Icon::Count, tr("Wake up with"), [this, names, id, cur, change] {
    choose(tr("Wake up with"), names, cur, [change, id](int k) { int p = id[k]; change([p](AlarmEntry& e) { e.preset = p; }); });
  }, names[cur]));
  int vol = st_.geti("alarm_volume", 40);
  s->rows.push_back(row(Icon::Count, tr("Volume"), [this, vol, change] {
    static const int v[] = {20, 30, 40, 55, 70};
    int c = 0;
    for (int k = 0; k < 5; k++) if (v[k] <= vol) c = k;
    choose(tr("Alarm volume"), {tr("Very quiet"), tr("Quiet"), tr("Medium"), tr("Loud"), tr("Very loud")}, c, [this, change](int k) { st_.seti("alarm_volume", v[k]); change([](AlarmEntry&) {}); });
  }, vol < 30 ? tr("Very quiet") : vol < 40 ? tr("Quiet") : vol < 55 ? tr("Medium") : vol < 70 ? tr("Loud") : tr("Very loud")));
  Row del = row(Icon::Delete, tr("Delete this alarm"), [this, i, a] {
    push(std::make_shared<NoteScreen>(tr("Delete this alarm"), hhmm(a.minutes) + ", " + lower(tr(kRepeat[a.repeat & 3])), Icon::Alarm, [this, i] {
      clock_.list.erase(clock_.list.begin() + i);
      save_alarms();
      for (int k = 0; k < 3; k++) stack_.pop_back();  // the question, the alarm and the old list
      open_alarms();
    }, tr("Delete")));
  });
  del.arrow = false;
  s->rows.push_back(del);
  s->select(0);
  push(s);
}

// ---- Settings ----
#if !SB_TOUCH
// The clock itself instead of a list of names: turn to see the next one, press to keep it, Back to leave it as it was.
class ClockPick : public Screen {
 public:
  ClockPick(bool font, int at, std::function<void(int)> done) : font_(font), at_(at), done_(std::move(done)) {}
  void draw(Canvas& c, App& a) override {
    time_t t = time(nullptr);
    ClockInfo i;
    localtime_r(&t, &i.now);
    i.time = hhmm(i.now.tm_hour * 60 + i.now.tm_min);
    i.font = font_ ? clock_fonts()[at_].code : a.store().get("clock_font");
    draw_clock(c, font_ ? digits_face(a.store()) : clock_faces()[at_].code, i);
    for (int n = count(), k = 0; k < n; k++) c.circle(160 - (n - 1) * 7 + k * 14, 232, k == at_ ? 4 : 3, k == at_ ? theme::accent : theme::faint);
  }
  bool event(const Event& e, App&) override {
    if (e.type == Event::Turn) { if (e.delta) at_ = (at_ + (e.delta > 0 ? 1 : count() - 1)) % count(); return true; }
    if (e.type == Event::Click && (e.key == Key::Ok || e.key == Key::Right)) { auto f = done_; f(at_); return true; }
    return false;
  }
  // A font is shown on the present face, or on the digital one when that has no digits.
  static std::string digits_face(Store& st) {
    std::string f = st.get("clock_face", "digital");
    return f == "analog" || f == "duo" ? "digital" : f;
  }

 private:
  int count() const { return (int)(font_ ? clock_fonts().size() : clock_faces().size()); }
  bool font_;
  int at_;
  std::function<void(int)> done_;
};
#endif

// The Radio groups the settings by what they are about. The Touch has room for all of them in one list.
void App::open_settings(Settings g) {
  static const char* const kTitle[] = {"Settings", "Playback", "Standby", "Display", "System"};
  auto s = list(tr(kTitle[(int)g]));
  auto in = [g](Settings x) { return device::kTouch || g == x; };
  // After a change the list is drawn again, with the same line chosen
  auto again = [this, g](int at) {
    open_settings(g);
    if (auto l = dynamic_cast<ListScreen*>(top())) l->select(at);
  };
  if (!device::kTouch && g == Settings::All) {
    s->rows.push_back(row(Icon::Play, tr("Playback"), [this] { open_settings(Settings::Playback); }));
    s->rows.push_back(row(Icon::Moon, tr("Standby"), [this] { open_settings(Settings::Standby); }));
    s->rows.push_back(row(Icon::Picture, tr("Display"), [this] { open_settings(Settings::Display); }));
  }
  if (g == Settings::All) {
    std::string net = cfg_.hardware ? wifi_.current() : "";
    s->rows.push_back(row(Icon::Wifi, tr("Network"), [this] { open_wifi(); }, net.empty() ? (online_ ? tr("Cable") : tr("Not connected")) : net));
    s->rows.back().slide = true;
  }
  if (!device::kTouch && g == Settings::All) s->rows.push_back(row(Icon::Gear, tr("System"), [this] { open_settings(Settings::System); }));
#if SB_TOUCH
  s->rows.push_back(row(Icon::Speaker, tr("Sound"), [this] { open_sound(); }, usb_output(audio_.sink())));
#endif
#if !SB_TOUCH
  if (g == Settings::Playback) s->rows.push_back(row(Icon::Speaker, tr("Equaliser"), [this] { push(make_eq_screen(*this)); }));
  if (g == Settings::Standby) {
    int at = (int)s->rows.size();
    std::string cur = st_.get("clock_face", "digital"), cn;
    int k = 0, n = 0;
    for (auto& f : clock_faces()) { if (cur == f.code) { k = n; cn = tr(f.name); } n++; }
    s->rows.push_back(row(Icon::Picture, tr("Clock face"), [this, k, again, at] {
      push(std::make_shared<ClockPick>(false, k, [this, again, at](int i) {
        st_.set("clock_face", clock_faces()[i].code);
        back();
        back();
        again(at);
      }));
    }, cn));
    cur = st_.get("clock_font");
    cn = tr(clock_fonts()[0].name);
    k = n = 0;
    for (auto& f : clock_fonts()) { if (cur == f.code) { k = n; cn = tr(f.name); } n++; }
    at++;
    s->rows.push_back(row(Icon::Tag, tr("Font"), [this, k, again, at] {
      push(std::make_shared<ClockPick>(true, k, [this, again, at](int i) {
        st_.set("clock_face", ClockPick::digits_face(st_));  // what was seen is what stays
        st_.set("clock_font", clock_fonts()[i].code);
        back();
        back();
        again(at);
      }));
    }, cn));
    s->rows.push_back(row(Icon::Moon, tr("Sleep timer"), [this] { open_sleep(); }, sleep_.on() ? strf("%d min", sleep_.minutes_left(mono_ms())) : tr("Off")));
    time_t next = next_alarm(time(nullptr));
    tm m{};
    if (next) localtime_r(&next, &m);
    s->rows.push_back(row(Icon::Alarm, tr("Alarm"), [this] { open_alarms(); }, next ? hhmm(m.tm_hour * 60 + m.tm_min) : tr("Off")));
  }
#endif
  if (in(Settings::Display)) s->rows.push_back(row(Icon::Flame, tr("Brightness"), [this] { open_brightness(); }));
  if (g == Settings::Display) {  // the Touch's own screens have no choice yet
    int at = (int)s->rows.size();
    std::string cur = st_.get("theme", "black"), cn = tr(themes()[0].name);
    std::vector<std::string> names;
    int ci = 0;
    for (auto& t : themes()) { if (cur == t.code) { ci = (int)names.size(); cn = tr(t.name); } names.push_back(tr(t.name)); }
    s->rows.push_back(row(Icon::Picture, tr("Theme"), [this, names, ci, again, at] {
      choose(tr("Theme"), names, ci, [this, again, at](int i) {
        st_.set("theme", themes()[i].code);
        apply_theme();
        home();
        open_settings();
        again(at);
      });
    }, cn));
  }
  if (g == Settings::Display) {  // shortcut: the Touch's own screens are not translated yet, show this when they are
    int at = (int)s->rows.size();
    std::string lang = st_.get("lang", "en"), ln;
    std::vector<std::string> names;
    int cur = 0;
    for (auto& l : languages()) { if (lang == l.code) { cur = (int)names.size(); ln = l.name; } names.push_back(l.name); }
    s->rows.push_back(row(Icon::Globe, tr("Language"), [this, names, cur, again, at] {
      choose(tr("Language"), names, cur, [this, again, at](int i) {
        st_.set("lang", languages()[i].code);
        set_language(languages()[i].code);
        home();
        open_settings();
        again(at);
      });
    }, ln));
  }
  if (in(Settings::System)) {
    std::string cc = st_.get("country"), cn;
    for (auto& c : countries()) if (cc == c.code) cn = tr(c.name);
    s->rows.push_back(row(Icon::Globe, tr("Country and time"), [this] {
      open_countries(true, [this](const Country& c) { st_.set("country", c.code); set_zone(c.tz); back(); std::string code = c.code; if (code == "US" || code == "CA" || code == "AU" || code == "BR") open_zone(code); });
    }, cn));
    int at = (int)s->rows.size();
    s->rows.push_back(row(Icon::Tag, tr("Name"), [this, again, at] {
      push(std::make_shared<TextScreen>(strf(tr("Name of this %s"), device::kShort), true, name(), [this, again, at](std::string t) {
        t = trim(t);
        if (t.empty()) return;
        st_.set("name", t);
        server_.rename(t);
        // AirPlay and BluOS announce the name when they start.
        if (st_.geti("airplay", 1)) air_.enable(true);
        back();
        back();
        again(at);
        toast(tr("The new name is ") + t, Icon::Check);
      }));
    }, name()));
  }
  if (g == Settings::Playback) {  // the Touch has room for the format
    Row r;
    r.icon = Icon::Disc; r.text = tr("Show the audio format"); r.check = st_.geti("format", 0);
    r.ok = [this] {
      int on = !st_.geti("format", 0);
      st_.seti("format", on);
      if (auto l = dynamic_cast<ListScreen*>(top())) l->rows[l->sel].check = on;
    };
    s->rows.push_back(r);
  }
  if (in(Settings::Playback) && air_.available()) {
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
  if (in(Settings::Playback)) s->rows.push_back(row(Icon::Music, tr("Music server"), [this] { open_servers(); }, server_.known() ? server_.label() : ""));
  if (in(Settings::System)) s->rows.push_back(row(Icon::Info, tr("About"), [this] { open_about(); }));
  s->select(0);
  push(s);
}
void App::open_brightness() {
  int m = st_.geti("brightness", 0);
  static const int v[] = {0, 5, 3, 1};
  int cur = 0;
  for (int i = 0; i < 4; i++) if (v[i] == m) cur = i;
  choose(tr("Brightness"), {tr("Automatic"), tr("Bright"), tr("Medium"), tr("Dark")}, cur, [this](int i) { st_.seti("brightness", v[i]); });
}
void App::open_servers() {
  auto s = list(tr("Music server"));
  s->loading = true;
  s->empty = tr("No server found in this network");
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
      add(tr("Automatic"), "auto", [this] { server_.look_now(); if (!server_.known()) toast(tr("Looking for a server"), Icon::Search); });
      for (auto& x : v) add(x.name, x.ip + " " + std::to_string(x.port) + " " + x.name, [this, x] { server_.connect(x.ip, x.port, x.name); });
      add(tr("None"), "off", [this] { if (mode_ == Mode::Server) take(Mode::None); server_.forget(); });
      s->select(0);
      dirty_ = true;
    };
  });
  push(s);
}
void App::open_about() {
  auto s = list(tr("About"));
  auto info = [&](const std::string& t, const std::string& v) { Row r; r.text = t; r.value = v; s->rows.push_back(r); };
  info(tr("Version"), SBRADIO_VERSION);
  for (auto& i : interfaces()) if (i.ip != "127.0.0.1") info(tr("Address"), i.ip);
  info("MAC", mac());
  if (board_.revision()) info(tr("Hardware"), strf(tr("Revision %d"), board_.revision()));
  Row o = row(Icon::Back, tr("Original software"), [this] {
    push(std::make_shared<NoteScreen>(tr("Original software"), strf(tr("The software from Logitech runs until the %s is restarted. Then this one is back."), device::kShort), Icon::Info, [this] { quit(10); }, tr("Start")));
  });
  s->rows.push_back(o);
  Row r = row(Icon::Bolt, tr("Restart"), [this] {
    push(std::make_shared<NoteScreen>(tr("Restart"), tr("The music stops until it is back."), Icon::Bolt, [this] {
      push(std::make_shared<NoteScreen>(tr("Restart"), tr("One moment"), Icon::Bolt));
      st_.flush();
      ordered([] { run_program({"/sbin/reboot"}, 10000); });
    }, tr("Restart")));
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
  choose(tr("Time zone"), names, cur, [this, tz](int i) { set_zone(tz[i]); });
}

// ---- Network ----
void App::open_wifi(std::function<void()> after) {
  auto s = list(tr("Network"));
  s->stay = (bool)after;
  s->loading = true;
  s->empty = tr("No Wi-Fi network found");
  auto done = [this, after] { if (after) after(); else { back(); back(); open_settings(); toast(tr("Connected"), Icon::Wifi); } };
  auto attempt = [this, done](const std::string& name, std::function<std::string()> f) {
    auto n = std::make_shared<NoteScreen>(tr("Network"), tr("Connecting to ") + name, Icon::Wifi);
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
        else push(std::make_shared<NoteScreen>(tr("Network"), err, Icon::Wifi, nullptr, tr("Back")));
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
            if (n.wpa3_only) { toast(strf(tr("This network allows only WPA3, which the %s's Wi-Fi chip cannot do"), device::kShort), Icon::Lock); return; }
            if (!n.secure || n.known) { attempt(n.ssid, [this, n] { return wifi_.join(n, ""); }); return; }
            push(std::make_shared<TextScreen>(tr("Password for ") + n.ssid, true, "", [this, n, attempt](std::string pw) {
              if (!n.wep && pw.size() < 8) { toast(tr("The password has at least 8 characters"), Icon::Lock); return; }
              stack_.pop_back();
              attempt(n.ssid, [this, n, pw] { return wifi_.join(n, pw); });
            }));
          });
          r.arrow = false;
          if (n.ssid == cur) r.icon = Icon::Check;
          r.value = n.signal > 66 ? tr("strong") : n.signal > 33 ? tr("good") : tr("weak");
          s->rows.push_back(r);
        }
        Row c = row(Icon::Bolt, tr("Network cable"), [this, attempt] { attempt(tr("the cable"), [this] { return wifi_.use_cable(); }); });
        c.arrow = false;
        s->rows.push_back(c);
        if (!ok) s->error = tr("Wi-Fi does not answer");
        Row a = row(Icon::Search, tr("Search again"), [this, w] { if (auto s = w.lock()) { s->rows.clear(); s->loading = true; s->retry(); } });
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
      toast(tr(device::kReady), Icon::Check);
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
