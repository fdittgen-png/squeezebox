// Music and pictures on memory cards and USB drives: menus and what connects them to the player.
#include <algorithm>
#include <cmath>
#include <ctime>
#include <unistd.h>

#include "app.h"
#include "sink_touch.h"

namespace {
using List = std::shared_ptr<ListScreen>;
List list(const std::string& t) { auto s = std::make_shared<ListScreen>(t); return s; }
Row row(Icon i, const std::string& t, std::function<void()> ok, const std::string& value = "") {
  Row r;
  r.icon = i;
  r.text = t;
  r.value = value;
  r.arrow = true;
  r.ok = std::move(ok);
  return r;
}
Row heading(const std::string& t) { Row r; r.text = t; r.heading = true; return r; }
std::string mmss(int s) { return s >= 3600 ? strf("%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60) : strf("%d:%02d", s / 60, s % 60); }
std::string count(size_t n, const char* one, const char* many) { return strf("%d %s", (int)n, n == 1 ? one : many); }
std::string base(const std::string& p) { size_t s = p.rfind('/'); return s == std::string::npos ? p : p.substr(s + 1); }
std::string stem(const std::string& p) { std::string b = base(p); size_t d = b.rfind('.'); return d == std::string::npos || !d ? b : b.substr(0, d); }
std::vector<Song> pick(const Catalog& c, const std::vector<int>& ids) { std::vector<Song> v; v.reserve(ids.size()); for (int i : ids) v.push_back(c.songs[i]); return v; }
std::vector<Song> songs_of(const Catalog& c, int artist) {
  std::vector<Song> v;
  for (int a : c.artists[artist].second) for (int i : c.albums[a].songs) v.push_back(c.songs[i]);
  std::string k = sort_key(c.artists[artist].first);
  for (auto& s : c.songs) if (s.album.empty() && sort_key(s.by()) == k) v.push_back(s);
  return v;
}
// Songs for files that the search may not have reached yet
std::vector<Song> look_up(const Catalog& c, const std::vector<std::string>& paths) {
  std::map<std::string, const Song*> m;
  for (auto& p : paths) m[p] = nullptr;
  for (auto& s : c.songs) { auto f = m.find(s.path); if (f != m.end()) f->second = &s; }
  std::vector<Song> v;
  for (auto& p : paths) {
    if (m[p]) { v.push_back(*m[p]); continue; }
    Song s;
    s.path = p;
    s.title = stem(p);
    v.push_back(s);
  }
  return v;
}
}  // namespace

// ---- Player ----
LocalSource::LocalSource(App& a) : Source(a, Mode::Local), player(a.audio()) {
  player.trash = [this](std::shared_ptr<void> p) { a_.trash(std::move(p)); };
  player.set_gain((MediaFile::Gain)a_.store().geti("levelling", 0));
}
void LocalSource::save() { if (player.song()) write_file_atomic(a_.config().data + "/queue", player.dump()); }
void LocalSource::background() {
  if (!player.tick()) return;
  a_.redraw();
  if (a_.mode() == mode) a_.publish();
}
void LocalSource::toggle() {
  player.toggle();
  if (!player.playing()) save();
  a_.publish();
}
void LocalSource::skip(bool next) { player.step(next ? 1 : -1); a_.publish(); }
void LocalSource::seek(int s) { player.seek(s); a_.publish(); }
void LocalSource::play(std::vector<Song> v, int at) {
  if (v.empty()) { a_.toast("There is no music here", Icon::Music); return; }
  a_.take(mode);
  loaded_ = true;
  a_.store().set("source", "local");
  player.play(std::move(v), at);
  save();
  a_.show_now();
  a_.publish();
}
void LocalSource::add(std::vector<Song> v, bool next) {
  if (!player.song()) { play(std::move(v), 0); return; }
  player.add(std::move(v), next);
  save();
  a_.toast(next ? "Comes next" : "Added to the queue", Icon::Check);
}
void LocalSource::jump(int i) { a_.take(mode); player.jump(i); save(); a_.show_now(); a_.publish(); }
void LocalSource::remove(int i) { player.remove(i); save(); a_.publish(); }
void LocalSource::cycle(bool shuffle) {
  if (shuffle) { player.set_shuffle(!player.shuffle()); a_.toast(player.shuffle() ? "Shuffle on" : "Shuffle off", Icon::Shuffle); return; }
  static const char* t[] = {"Repeat off", "Repeat everything", "Repeat this song"};
  player.set_repeat((LocalPlayer::Repeat)((player.repeat() + 1) % 3));
  a_.toast(t[player.repeat()], Icon::Repeat);
}
void LocalSource::library_changed(const std::vector<Drive>& gone) {
  for (auto& d : gone) player.use_drive_gone(d.mount);
  if (!gone.empty() && a_.mode() == mode && !player.active()) a_.publish();
  auto c = a_.catalog();
  if (loaded_ || c->songs.empty() || player.song()) return;
  loaded_ = true;
  player.restore(read_file(a_.config().data + "/queue", 4 << 20), *c);
}
std::string LocalSource::bookmark(std::string& name) {
  const Song* s = player.song();
  if (!s) return "";
  name = s->album.empty() ? s->title : s->album;
  return "local|" + url_encode(name) + "|" + url_encode(s->path);
}
void LocalSource::recall(const std::string& b) {
  auto f = split(b, '|');
  if (f.size() < 2) return;
  std::string path = url_decode(f[1]);
  auto c = a_.catalog();
  for (auto& a : c->albums)
    for (int i : a.songs) if (c->songs[i].path == path) { play_all(pick(*c, a.songs)); return; }
  for (auto& s : c->songs) if (s.path == path) { play({s}, 0); return; }
  // The search may not have come this far yet: play the folder.
  a_.async([this, path, c]() -> std::function<void()> {
    std::vector<std::string> f;
    if (!access(path.c_str(), R_OK)) for (auto& e : Library::list(path.substr(0, path.rfind('/')))) if (!e.dir && is_audio_file(e.name)) f.push_back(e.path);
    int at = (int)(std::find(f.begin(), f.end(), path) - f.begin());
    auto v = std::make_shared<std::vector<Song>>(look_up(*c, f));
    return [this, v, at] { if (v->empty()) a_.toast("The card with this music is not there", Icon::Card); else play(*v, player.shuffle() ? -1 : at); };
  });
}
void LocalSource::now(NowPlaying& n) {
  n.source = "My music";
  n.error = player.error();
  const Song* s = player.song();
  if (!s) return;
  TrackInfo i = player.info();
  for (auto& d : a_.drives()) if (starts_with(s->path, d.mount + "/")) n.source = d.name;
  n.title = s->title;
  n.line2 = s->artist.empty() ? s->album_artist : s->artist;
  n.line3 = s->album + (s->year && !s->album.empty() ? strf(" (%d)", s->year) : "");
  n.image = "cover:" + s->path;
  n.playing = player.playing();
  n.waiting = n.playing && !player.sounding();
  n.total = player.total();
  n.secs = player.seconds();
  n.can_skip = player.queue().size() > 1;
  n.can_seek = n.total > 0;
  if (!i.codec.empty()) n.quality = i.codec + strf("  \xC2\xB7  %g kHz", i.rate / 1000.0) + (i.bitrate ? strf("  \xC2\xB7  %d kbit/s", i.bitrate) : "");
}

// ---- Cards and drives ----
void App::start_library() {
  srand((unsigned)(time(nullptr) ^ mono_ms()));
  lib_.reset(new Library(cfg_.media, cfg_.data));
  lib_->on_change = [this] { post([this] { library_changed(); }); };
  lib_->start();
}
void App::library_changed() {
  auto d = lib_->drives();
  bool more = d.size() > drives_.size(), less = d.size() < drives_.size();
  std::vector<Drive> gone;
  for (auto& o : drives_) if (std::none_of(d.begin(), d.end(), [&](const Drive& x) { return x.mount == o.mount; })) gone.push_back(o);
  if (last_tick_ && mono_ms() > 30000 && (more || less)) toast(more ? d.back().name + " found" : "Drive removed", more && !d.back().usb ? Icon::Card : Icon::Usb);
  drives_ = d;
  local_.library_changed(gone);
  dirty_ = true;
  refresh_home();
}
std::string App::cover_data(const std::string& url) {
  std::string p = url.substr(6), b = embedded_cover(p);
  if (!b.empty()) return b;
  std::string dir = p.substr(0, p.rfind('/')), f = Library::folder_cover(dir);
  // CD 1, CD 2: the picture is often one level up
  if (f.empty() && (starts_with(lower(base(dir)), "cd") || starts_with(lower(base(dir)), "dis"))) f = Library::folder_cover(dir.substr(0, dir.rfind('/')));
  return f.empty() ? "" : read_file(f, 24 << 20);
}

// ---- Menus ----
void App::add_acts(Row& r, std::function<std::vector<Song>()> songs) {
  r.acts.push_back({Icon::Next, "Play next", [this, songs] { local_.add(songs(), true); }});
  r.acts.push_back({Icon::Queue, "Add to the queue", [this, songs] { local_.add(songs(), false); }});
}
Row App::song_row(const Song& s) {
  Row r;
  r.icon = Icon::Music;
  r.text = s.title;
  r.sub = s.artist.empty() ? s.album_artist : s.artist;
  if (s.seconds) r.value = mmss((int)s.seconds);
  add_acts(r, [s] { return std::vector<Song>{s}; });
  return r;
}
Row App::album_row(const Cat& c, int i) {
  const Album& a = c->albums[i];
  Row r = row(Icon::Disc, a.name, [this, c, i] { open_album(c, i); });
  r.sub = a.artist + (a.year ? strf("  \xC2\xB7  %d", a.year) : "");
  r.image = "cover:" + c->songs[a.songs[0]].path;
  r.play = [this, c, i] { local_.play_all(pick(*c, c->albums[i].songs)); };
  add_acts(r, [c, i] { return pick(*c, c->albums[i].songs); });
  return r;
}
void App::home_tiles(std::vector<Row>& rows) {
  if (drives_.empty()) return;
  bool usb = drives_.size() == 1 && drives_[0].usb;
  rows.push_back(row(usb ? Icon::Usb : Icon::Card, "My music", [this] { open_music(); }));
  if (!lib_->catalog()->picture_dirs.empty()) rows.push_back(row(Icon::Picture, "Pictures", [this] { open_pictures(); }));
}
void App::open_music() {
  auto c = lib_->catalog();
  auto s = list("My music");
  if (lib_->searching()) s->rows.push_back(heading(lib_->found() ? strf("Reading the music: %d songs so far", lib_->found()) : "Reading the music"));
  if (!c->songs.empty()) {
    if (!c->artists.empty()) s->rows.push_back(row(Icon::Person, "Artists", [this] { open_artists(); }, std::to_string(c->artists.size())));
    if (!c->albums.empty()) s->rows.push_back(row(Icon::Disc, "Albums", [this] { open_albums(); }, std::to_string(c->albums.size())));
    s->rows.push_back(row(Icon::Music, "Songs", [this] { open_all_songs(); }, std::to_string(c->songs.size())));
    s->rows.push_back(row(Icon::Search, "Search", [this] { search_music(); }));
    if (c->genres.size() > 1) s->rows.push_back(row(Icon::Tag, "Genres", [this] { open_genre_list(); }));
    if (!c->playlists.empty()) s->rows.push_back(row(Icon::Queue, "Playlists", [this] { open_playlists(); }));
    Row m = row(Icon::Shuffle, "Shuffle everything", [this] {
      auto c = lib_->catalog();
      local_.player.set_shuffle(true);
      std::vector<Song> v = c->songs;
      if (v.size() > 5000) {  // enough for two weeks
        for (size_t i = v.size(); i > 1; i--) std::swap(v[i - 1], v[(size_t)(rand() / (RAND_MAX + 1.0) * (double)i)]);
        v.resize(5000);
      }
      local_.play(std::move(v), -1);
    });
    m.arrow = false;
    s->rows.push_back(m);
  }
  if (drives_.size() == 1) { Drive d = drives_[0]; s->rows.push_back(row(Icon::Folder, "Folders", [this, d] { open_folder(d.mount, d.name); })); }
  else for (auto& d : drives_) s->rows.push_back(row(Icon::Folder, "Folders on " + d.name, [this, d] { open_folder(d.mount, d.name); }));
  for (auto& d : drives_) {
    Row e = row(Icon::Eject, "Take out " + d.name, [this, d] {
      if (local_.player.song() && starts_with(local_.player.song()->path, d.mount + "/")) { if (mode_ == Mode::Local) take(Mode::None); local_.player.stop(); }
      async([this, d]() -> std::function<void()> {
        sleep_ms(700);  // the player lets go of its file
        bool ok = lib_->eject(d);
        return [this, ok, d] { toast(ok ? d.name + " can be taken out now" : d.name + " is still in use. Try again in a moment", ok ? Icon::Check : Icon::Info); if (ok) home(); };
      });
    });
    e.arrow = false;
    s->rows.push_back(e);
  }
  s->select(0);
  push(s);
}
void App::open_artists() {
  auto c = lib_->catalog();
  auto s = list("Artists");
  s->sorted = true;
  for (size_t i = 0; i < c->artists.size(); i++) {
    auto& a = c->artists[i];
    Row r = row(Icon::Person, a.first, [this, c, i] { open_artist(c, (int)i); });
    if (!a.second.empty()) { r.sub = count(a.second.size(), "album", "albums"); r.image = "cover:" + c->songs[c->albums[a.second.back()].songs[0]].path; }
    r.play = [this, c, i] { local_.play_all(songs_of(*c, (int)i)); };
    add_acts(r, [c, i] { return songs_of(*c, (int)i); });
    s->rows.push_back(std::move(r));
  }
  push(s);
}
void App::open_artist(Cat c, int i) {
  auto& a = c->artists[i];
  if (a.second.empty()) { open_songs(a.first, songs_of(*c, i), false, false); return; }
  auto s = list(a.first);
  Row all = row(Icon::Play, "Play everything", [this, c, i] { local_.play_all(songs_of(*c, i)); });
  all.arrow = false;
  s->rows.push_back(all);
  for (int k : a.second) { Row r = album_row(c, k); r.sub = (c->albums[k].year ? strf("%d  \xC2\xB7  ", c->albums[k].year) : "") + count(c->albums[k].songs.size(), "song", "songs"); s->rows.push_back(std::move(r)); }
  std::vector<Song> rest;
  std::string k = sort_key(a.first);
  for (auto& x : c->songs) if (x.album.empty() && sort_key(x.by()) == k) rest.push_back(x);
  if (!rest.empty()) { std::string n = a.first; s->rows.push_back(row(Icon::Music, "Single songs", [this, n, rest] { open_songs(n, rest, false, false); }, std::to_string(rest.size()))); }
  s->select(0);
  push(s);
}
void App::open_albums() {
  auto c = lib_->catalog();
  auto s = list("Albums");
  s->sorted = true;
  for (size_t i = 0; i < c->albums.size(); i++) s->rows.push_back(album_row(c, (int)i));
  push(s);
}
void App::open_album(Cat c, int i) { open_songs(c->albums[i].name, pick(*c, c->albums[i].songs), false, true); }
void App::open_songs(const std::string& title, std::vector<Song> v, bool sorted, bool numbers) {
  auto s = list(title);
  s->sorted = sorted;
  auto all = std::make_shared<std::vector<Song>>(std::move(v));
  if (!sorted && all->size() > 1) {
    Row p = row(Icon::Play, "Play everything", [this, all] { local_.player.set_shuffle(false); local_.play(*all, 0); }), m = row(Icon::Shuffle, "Shuffle", [this, all] { local_.player.set_shuffle(true); local_.play(*all, -1); });
    p.arrow = m.arrow = false;
    p.sub = count(all->size(), "song", "songs");
    int t = 0;
    for (auto& x : *all) t += (int)x.seconds;
    if (t) p.sub += "  \xC2\xB7  " + mmss(t);
    s->rows.push_back(p);
    s->rows.push_back(m);
  }
  bool discs = numbers && !all->empty() && all->back().disc > 1;
  int disc = 0;
  for (size_t i = 0; i < all->size(); i++) {
    const Song& x = (*all)[i];
    if (discs && x.disc != disc) { disc = x.disc; s->rows.push_back(heading(strf("CD %d", disc))); }
    Row r = song_row(x);
    if (numbers) {
      r.icon = Icon::Count;
      r.text = (x.track ? strf("%d  ", x.track) : "") + x.title;
      if (x.artist == x.by() || x.album_artist.empty()) r.sub.clear();
    }
    r.ok = [this, all, i] { local_.play(*all, (int)i); };
    s->rows.push_back(std::move(r));
  }
  s->select(0);
  push(s);
}
void App::open_all_songs() {
  auto c = lib_->catalog();
  open_songs("Songs", pick(*c, c->titles), true, false);
}
void App::open_genre_list() {
  auto c = lib_->catalog();
  auto s = list("Genres");
  s->sorted = true;
  for (size_t i = 0; i < c->genres.size(); i++) {
    Row r = row(Icon::Tag, c->genres[i].first, [this, c, i] {
      // The albums that belong to it, then the songs
      auto s = list(c->genres[i].first);
      auto all = std::make_shared<std::vector<int>>(c->genres[i].second);
      Row m = row(Icon::Shuffle, "Shuffle", [this, c, all] { local_.player.set_shuffle(true); local_.play(pick(*c, *all), -1); });
      m.arrow = false;
      m.sub = count(all->size(), "song", "songs");
      s->rows.push_back(m);
      std::vector<char> in(c->songs.size());
      for (int k : *all) in[k] = 1;
      for (size_t a = 0; a < c->albums.size(); a++) if (std::any_of(c->albums[a].songs.begin(), c->albums[a].songs.end(), [&](int k) { return in[k]; })) s->rows.push_back(album_row(c, (int)a));
      s->rows.push_back(row(Icon::Music, "All songs", [this, c, i, all] { open_songs(c->genres[i].first, pick(*c, *all), false, false); }));
      s->select(0);
      push(s);
    });
    r.sub = count(c->genres[i].second.size(), "song", "songs");
    s->rows.push_back(std::move(r));
  }
  push(s);
}
void App::open_folder(const std::string& dir, const std::string& title) {
  auto s = list(title);
  s->loading = true;
  s->empty = "There is no music in this folder";
  std::weak_ptr<ListScreen> w = s;
  auto c = lib_->catalog();
  async([this, w, dir, c]() -> std::function<void()> {  // a sleeping hard disk takes seconds
    auto v = Library::list(dir);
    std::vector<std::string> files;
    std::string first;
    for (auto& e : v) if (!e.dir) { if (is_audio_file(e.name)) files.push_back(e.path); else if (is_picture_file(e.name) && first.empty()) first = e.path; }
    auto songs = std::make_shared<std::vector<Song>>(look_up(*c, files));
    return [this, w, v, songs, dir, first] {
      auto s = w.lock();
      if (!s) return;
      s->loading = false;
      for (auto& e : v) if (e.dir) s->rows.push_back(row(Icon::Folder, e.name, [this, e] { open_folder(e.path, e.name); }));
      for (auto& e : v) if (!e.dir && is_playlist_file(e.name)) s->rows.push_back(row(Icon::Queue, stem(e.name), [this, e] { open_playlist(e.path); }));
      for (size_t i = 0; i < songs->size(); i++) {
        Row r = song_row((*songs)[i]);
        r.text = stem((*songs)[i].path);  // in a folder one looks for the name of the file
        r.sub.clear();
        r.ok = [this, songs, i] { local_.play(*songs, (int)i); };
        s->rows.push_back(std::move(r));
      }
      if (!first.empty()) { Row p = row(Icon::Picture, "Show the pictures", [this, dir] { show_pictures(dir, ""); }); s->rows.push_back(p); }
      s->select(0);
      dirty_ = true;
    };
  });
  push(s);
}
void App::open_playlist(const std::string& path) {
  auto v = Library::read_playlist(path);
  std::vector<std::string> files;
  for (auto& p : v) {
    if (starts_with(p, "http")) { if (v.size() == 1) { play_url(p, stem(path)); return; } continue; }
    files.push_back(p);
  }
  if (files.empty()) { toast("None of its songs are on this card", Icon::Queue); return; }
  open_songs(stem(path), look_up(*lib_->catalog(), files), false, false);
}
void App::open_playlists() {
  auto c = lib_->catalog();
  auto s = list("Playlists");
  s->sorted = true;
  for (auto& p : c->playlists) s->rows.push_back(row(Icon::Queue, stem(p), [this, p] { open_playlist(p); }));
  push(s);
}
void App::search_music() {
  push(std::make_shared<TextScreen>("Search my music", false, "", [this](std::string t) {
    std::vector<std::string> words;
    for (auto& x : split(sort_key(trim(t)), ' ')) if (!x.empty()) words.push_back(x);
    if (words.empty()) return;
    stack_.pop_back();
    auto c = lib_->catalog();
    auto s = list(trim(t));
    s->empty = "Nothing found";
    size_t shown = 0;
    for (size_t i = 0; i < c->artists.size() && shown < 30; i++)
      if (matches(sort_key(c->artists[i].first), words)) {
        if (!shown++) s->rows.push_back(heading("Artists"));
        s->rows.push_back(row(Icon::Person, c->artists[i].first, [this, c, i] { open_artist(c, (int)i); }));
      }
    shown = 0;
    for (size_t i = 0; i < c->albums.size() && shown < 60; i++)
      if (matches(sort_key(c->albums[i].name + " " + c->albums[i].artist), words)) { if (!shown++) s->rows.push_back(heading("Albums")); s->rows.push_back(album_row(c, (int)i)); }
    shown = 0;
    auto hits = std::make_shared<std::vector<Song>>();
    for (int i : c->titles) if (hits->size() < 200 && matches(sort_key(c->songs[i].title + " " + c->songs[i].artist), words)) hits->push_back(c->songs[i]);
    for (size_t i = 0; i < hits->size(); i++) {
      if (!shown++) s->rows.push_back(heading("Songs"));
      Row r = song_row((*hits)[i]);
      r.ok = [this, hits, i] { local_.play(*hits, (int)i); };
      s->rows.push_back(std::move(r));
    }
    s->select(0);
    push(s);
  }));
}
void App::open_queue() {
  auto s = list("Queue");
  s->empty = "The queue is empty";
  auto& q = local_.player.queue();
  for (size_t i = 0; i < q.size(); i++) {
    Row r;
    bool cur = (int)i == local_.player.index();
    r.icon = cur ? Icon::Play : Icon::Count;
    r.text = q[i].title;
    r.sub = q[i].artist;
    if (q[i].seconds) r.value = mmss((int)q[i].seconds);
    r.ok = [this, i] { local_.jump((int)i); };
    r.acts.push_back({Icon::Delete, "Remove from the queue", [this, i] { local_.remove((int)i); back(); open_queue(); }});
    s->rows.push_back(std::move(r));
  }
  s->select(std::max(0, local_.player.index()));
  push(s);
}

// ---- Pictures ----
namespace {
class PictureScreen : public Screen {
 public:
  PictureScreen(std::vector<std::string> f, int at) : files_(std::move(f)), at_(at) {}
  bool keep() override { return true; }
  bool animated() override { return true; }
  void draw(Canvas& c, App& a) override {
    a.stay_awake();
    int64_t now = mono_ms();
    if (want_ != at_) {
      want_ = at_;
      auto box = box_;
      std::string f = files_[at_];
      int id = ++box->id;
      a.async([f, box, id]() -> std::function<void()> {
        Image im = decode_picture(read_file(f, 24 << 20), Canvas::W, Canvas::H);
        return [box, id, im] { if (box->id == id) { box->im = im; box->ready = true; } };
      });
    }
    if (box_->ready) { box_->ready = false; old_ = std::move(cur_); cur_ = box_->im; since_ = now; if (!cur_) at_ = (at_ + 1) % (int)files_.size(); }
    auto put = [&](const Image& i) { if (i) c.image(i, (Canvas::W - i.w) / 2, (Canvas::H - i.h) / 2); };
    int64_t t = now - since_;
    put(cur_);
    if (t < 400) c.rect(0, 0, Canvas::W, Canvas::H, theme::bg, 255 - (int)(255 * t / 400));  // comes up out of the dark
    if (!cur_ && !since_) draw_spinner(c, Canvas::W / 2, Canvas::H / 2, 20);
    if (cur_ && t > 9000 && files_.size() > 1 && want_ == at_) at_ = (at_ + 1) % (int)files_.size();
  }
  bool event(const Event& e, App& a) override {
    int n = (int)files_.size();
    if (e.type == Event::Tap) { a.back(); return true; }
    if (e.type == Event::Up) { if (dist_ < -40) at_ = (at_ + 1) % n; else if (dist_ > 40) at_ = (at_ + n - 1) % n; dist_ = 0; return true; }
    if (e.type == Event::Drag) { dist_ += e.dx; return true; }
    if (e.touch()) return true;
    if (e.type == Event::Click && (e.key == Key::Right || e.key == Key::Down)) { at_ = (at_ + 1) % n; return true; }
    if (e.type == Event::Click && e.key == Key::Up) { at_ = (at_ + n - 1) % n; return true; }
    return false;
  }
 private:
  struct Box { std::atomic<int> id{0}; bool ready = false; Image im; };
  std::vector<std::string> files_;
  int at_, want_ = -1, dist_ = 0;
  std::shared_ptr<Box> box_ = std::make_shared<Box>();
  Image cur_, old_;
  int64_t since_ = 0;
};
}  // namespace
void App::show_pictures(const std::string& dir, const std::string& first) {
  std::vector<std::string> f;
  int at = 0;
  for (auto& e : Library::list(dir)) if (!e.dir && is_picture_file(e.name)) { if (e.path == first) at = (int)f.size(); f.push_back(e.path); }
  if (f.empty()) { toast("There are no pictures here", Icon::Picture); return; }
  push(std::make_shared<PictureScreen>(f, at));
}
void App::open_pictures() {
  auto c = lib_->catalog();
  if (c->picture_dirs.size() == 1) { show_pictures(c->picture_dirs[0], ""); return; }
  auto s = list("Pictures");
  for (auto& d : c->picture_dirs) {
    std::string n = base(d);
    for (auto& x : drives_) if (x.mount == d) n = x.name;
    s->rows.push_back(row(Icon::Picture, n, [this, d] { show_pictures(d, ""); }));
  }
  push(s);
}

// ---- Alarm on the built-in speaker ----
// Rings there when the alarm is set to it, and joins in after a minute without an answer: the amplifier on the
// outputs may be switched off, and the Touch cannot know.
void App::speaker_alarm() {
  if (beeper_ || (clock_.entry().preset >= 0 && clock_.ringing_for(mono_ms()) < 60000)) return;
  beeper_ = std::make_shared<Beeper>();
  Beeper* b = beeper_.get();
  AudioConfig cfg = cfg_.audio;
  b->th = std::thread([b, cfg] {
    SpeakerOut out;
    if (!out.open(cfg)) return;
    logf("alarm: ringing on the built-in speaker");
    std::vector<int16_t> s(441 * 2);
    for (int t = 0; !b->stop; t++) {  // four short notes a second and a rest, louder for half a minute
      int in = t % 200;
      bool on = in < 80 && in % 20 < 11;
      double amp = std::min(26000.0, 1500 + t * 8.0);
      for (int i = 0; i < 441; i++) {
        double env = !on ? 0 : in % 20 == 0 ? i / 441.0 : in % 20 == 10 ? 1 - i / 441.0 : 1;
        s[2 * i] = s[2 * i + 1] = (int16_t)(env > 0 ? amp * env * sin(2 * M_PI * 1760 * ((t * 441 + i) % 44100) / 44100) : 0);
      }
      if (!out.write(s.data(), 441)) return;
    }
  });
}
