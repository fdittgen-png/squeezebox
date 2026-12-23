#include "library.h"

#include <algorithm>
#include <cstring>
#include <dirent.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#include "process.h"

namespace {
constexpr size_t kMaxSongs = 60000;
constexpr const char* kFormat = "sbtouch-library-1";
std::string base(const std::string& p) { size_t s = p.rfind('/'); return s == std::string::npos ? p : p.substr(s + 1); }
std::string clean(std::string s) { for (auto& c : s) if (c == '\t' || c == '\n' || c == '\r') c = ' '; return s; }
}  // namespace

std::string sort_key(const std::string& s) {
  std::string r;
  size_t i = 0;
  while (i < s.size() && !isalnum((unsigned char)s[i]) && !(s[i] & 0x80)) i++;
  if (i == s.size()) i = 0;
  std::string l = lower(s.substr(i, 5));
  if (starts_with(l, "the ") && s.size() > i + 4) i += 4;
  static const char* plain =  // U+00C0 .. U+00FF without accents
      "aaaaaaaceeeeiiiidnooooo ouuuuytsaaaaaaaceeeeiiiidnooooo ouuuuyty";
  for (; i < s.size(); i++) {
    unsigned char c = s[i];
    if (c == 0xC3 && i + 1 < s.size()) { r += plain[(unsigned char)s[++i] & 63]; continue; }
    r += (char)(c < 0x80 ? tolower(c) : c);
  }
  return r;
}
bool matches(const std::string& t, const std::vector<std::string>& w) {
  for (auto& x : w) if (t.find(x) == std::string::npos) return false;
  return true;
}

void Catalog::arrange() {
  albums.clear(); artists.clear(); genres.clear(); titles.clear();
  // An album is its name together with its artist. Without an album artist, one folder with several artists is
  // taken for a compilation instead of one album for each song.
  std::map<std::string, std::string> folder;  // folder and album: the artist, or "" when there are several
  auto key = [](const Song& s) { return s.path.substr(0, s.path.rfind('/')) + "\n" + s.album; };
  for (auto& s : songs) if (s.album_artist.empty() && !s.album.empty()) {
    auto r = folder.emplace(key(s), s.artist);
    if (!r.second && r.first->second != s.artist) r.first->second = "";
  }
  std::map<std::string, int> al;
  std::map<std::string, std::pair<std::string, std::vector<int>>> ge;
  for (size_t i = 0; i < songs.size(); i++) {
    Song& s = songs[i];
    titles.push_back((int)i);
    if (!s.genre.empty()) { auto& g = ge[sort_key(s.genre)]; if (g.first.empty()) g.first = s.genre; g.second.push_back((int)i); }
    if (s.album.empty()) continue;
    std::string who = !s.album_artist.empty() ? s.album_artist : folder[key(s)];
    if (who.empty() || s.compilation) who = who.empty() || s.album_artist.empty() ? "Various artists" : who;
    auto r = al.emplace(sort_key(s.album) + "\n" + sort_key(who), (int)albums.size());
    if (r.second) albums.push_back({s.album, who, 0, {}});
    Album& a = albums[r.first->second];
    a.songs.push_back((int)i);
    if (s.year && (!a.year || s.year < a.year)) a.year = s.year;
  }
  for (auto& a : albums)
    std::sort(a.songs.begin(), a.songs.end(), [&](int x, int y) {
      const Song &p = songs[x], &q = songs[y];
      if (p.disc != q.disc) return p.disc < q.disc;
      if (p.track != q.track) return p.track < q.track;
      return p.path < q.path;
    });
  std::vector<std::pair<std::string, Album>> k;
  for (auto& a : albums) k.push_back({sort_key(a.name) + "\n" + sort_key(a.artist), std::move(a)});
  std::sort(k.begin(), k.end(), [](auto& a, auto& b) { return a.first < b.first; });
  albums.clear();
  for (auto& x : k) albums.push_back(std::move(x.second));
  std::map<std::string, std::pair<std::string, std::vector<int>>> ar;
  for (size_t i = 0; i < albums.size(); i++) { auto& a = ar[sort_key(albums[i].artist)]; if (a.first.empty()) a.first = albums[i].artist; a.second.push_back((int)i); }
  // Songs without an album still have to be found under their artist
  for (auto& s : songs) if (s.album.empty() && !s.by().empty()) { auto& a = ar[sort_key(s.by())]; if (a.first.empty()) a.first = s.by(); }
  for (auto& a : ar) {
    std::stable_sort(a.second.second.begin(), a.second.second.end(), [&](int x, int y) { return albums[x].year < albums[y].year; });
    artists.push_back(std::move(a.second));
  }
  for (auto& g : ge) genres.push_back(std::move(g.second));
  std::vector<std::string> tk;
  for (auto& s : songs) tk.push_back(sort_key(s.title));
  std::sort(titles.begin(), titles.end(), [&](int a, int b) { return tk[a] != tk[b] ? tk[a] < tk[b] : a < b; });
  std::sort(playlists.begin(), playlists.end(), [](auto& a, auto& b) { return sort_key(base(a)) < sort_key(base(b)); });
  std::sort(picture_dirs.begin(), picture_dirs.end());
}

// ---- Drives and folders ----
std::vector<Drive> Library::parse_mounts(const std::string& m, const std::string& media) {
  std::vector<Drive> v;
  for (auto& l : split(m, '\n')) {
    auto f = split(l, ' ');
    if (f.size() < 3 || !starts_with(f[1], media + "/")) continue;
    Drive d;
    d.mount = f[1];
    for (size_t p; (p = d.mount.find("\\040")) != std::string::npos;) d.mount.replace(p, 4, " ");
    d.usb = f[0].find("mmcblk") == std::string::npos;
    v.push_back(d);
  }
  // With one of a kind the kind is name enough
  for (size_t i = 0; i < v.size(); i++) {
    int same = 0, no = 0;
    for (size_t k = 0; k < v.size(); k++) if (v[k].usb == v[i].usb) { same++; if (k <= i) no++; }
    v[i].name = std::string(v[i].usb ? "USB drive" : "SD card") + (same > 1 ? strf(" %d", no) : "");
  }
  return v;
}
std::vector<Library::Entry> Library::list(const std::string& dir) {
  std::vector<Entry> v;
  DIR* d = opendir(dir.c_str());
  if (!d) return v;
  while (dirent* e = readdir(d)) {
    std::string n = e->d_name;
    if (n[0] == '.' || n[0] == '$' || n == "System Volume Information" || n == "lost+found") continue;
    std::string p = dir + "/" + n;
    bool sub = e->d_type == DT_DIR;
    if (e->d_type == DT_UNKNOWN || e->d_type == DT_LNK) { struct stat s; sub = !stat(p.c_str(), &s) && S_ISDIR(s.st_mode); }
    if (sub || is_audio_file(n) || is_picture_file(n) || is_playlist_file(n)) v.push_back({n, p, sub});
  }
  closedir(d);
  // 2 before 10, as people number their files
  std::sort(v.begin(), v.end(), [](const Entry& a, const Entry& b) {
    if (a.dir != b.dir) return a.dir;
    std::string x = lower(a.name), y = lower(b.name);
    int c = strverscmp(x.c_str(), y.c_str());
    return c ? c < 0 : a.name < b.name;
  });
  return v;
}
std::vector<std::string> Library::read_playlist(const std::string& path) {
  std::vector<std::string> v;
  std::string dir = path.substr(0, path.rfind('/')), text = read_file(path, 4 << 20);
  bool pls = ends_with(lower(path), ".pls");
  if (starts_with(text, "\xEF\xBB\xBF")) text.erase(0, 3);
  for (auto& l0 : split(text, '\n')) {
    std::string l = trim(l0);
    if (l.empty() || l[0] == '#') continue;
    if (pls) { size_t e = l.find('='); if (!starts_with(lower(l), "file") || e == std::string::npos) continue; l = trim(l.substr(e + 1)); }
    if (l.find("://") != std::string::npos) { if (starts_with(l, "http")) v.push_back(l); continue; }
    std::replace(l.begin(), l.end(), '\\', '/');
    if (l.size() > 2 && l[1] == ':') l.erase(0, 2);  // C:\Music\...: try it from the top of the drive
    std::string p = l[0] == '/' ? l : dir + "/" + l;
    if (access(p.c_str(), R_OK) && access((p = to_utf8(p)).c_str(), R_OK)) {
      // Written on another computer: look for the longest end of the path that exists above the list
      bool ok = false;
      for (std::string up = dir; !ok && up.size() > 6; up = up.substr(0, up.rfind('/')))
        for (size_t s = 0; !ok && s != std::string::npos; s = l.find('/', s + 1)) { p = up + (l[s] == '/' ? "" : "/") + l.substr(s); ok = !access(p.c_str(), R_OK); }
      if (!ok) continue;
    }
    if (is_audio_file(base(p))) v.push_back(p);
  }
  return v;
}
std::string Library::folder_cover(const std::string& dir) {
  std::string best;
  int rank = 0;
  DIR* d = opendir(dir.c_str());
  if (!d) return "";
  while (dirent* e = readdir(d)) {
    std::string n = e->d_name;
    if (!is_picture_file(n)) continue;
    std::string l = lower(n);
    l = l.substr(0, l.rfind('.'));
    int r = l == "cover" ? 5 : l == "folder" ? 4 : l == "front" || l == "album" ? 3 : l.find("cover") != std::string::npos || l.find("front") != std::string::npos ? 2 : 1;
    if (r > rank || (r == rank && dir + "/" + n < best)) { rank = r; best = dir + "/" + n; }
  }
  closedir(d);
  return best;
}

// ---- Index ----
// The name of the file on flash belongs to the card, so that a card that comes back is there at once.
std::string Library::index_file(const Drive& d) const {
  std::string id = base(d.mount);
  if (DIR* u = opendir("/dev/disk/by-uuid")) {
    while (dirent* e = readdir(u)) {
      char t[256];
      ssize_t n = readlink((std::string("/dev/disk/by-uuid/") + e->d_name).c_str(), t, sizeof t);
      if (n > 0 && base(std::string(t, n)) == base(d.mount)) id = e->d_name;
    }
    closedir(u);
  }
  for (auto& c : id) if (!isalnum((unsigned char)c) && c != '-') c = '_';
  return data_ + "/library/" + id;
}
std::string Library::save(const std::vector<Song>& v, const std::string& mount, const Catalog& c) {
  std::string s = std::string(kFormat) + "\n";
  for (auto& x : v)
    s += clean(x.path.substr(mount.size() + 1)) + "\t" + clean(x.title) + "\t" + clean(x.artist) + "\t" + clean(x.album_artist) + "\t" + clean(x.album) + "\t" + clean(x.genre) +
         strf("\t%d\t%d\t%d\t%u\t%u\t%u\t%d\n", x.track, x.disc, x.year, x.seconds, x.size, x.mtime, (int)x.compilation);
  for (auto& p : c.playlists) if (starts_with(p, mount + "/")) s += "L\t" + p.substr(mount.size() + 1) + "\n";
  for (auto& p : c.picture_dirs) if (starts_with(p + "/", mount + "/")) s += "P\t" + (p.size() > mount.size() ? p.substr(mount.size() + 1) : "") + "\n";
  return s;
}
void Library::load(const std::string& s, const std::string& mount, Catalog& c) {
  auto lines = split(s, '\n');
  if (lines.empty() || lines[0] != kFormat) return;
  for (size_t i = 1; i < lines.size(); i++) {
    auto f = split(lines[i], '\t');
    if (f.size() == 2 && f[0] == "L") c.playlists.push_back(mount + "/" + f[1]);
    if (f.size() == 2 && f[0] == "P") c.picture_dirs.push_back(f[1].empty() ? mount : mount + "/" + f[1]);
    if (f.size() < 13) continue;
    Song x;
    x.path = mount + "/" + f[0];
    x.title = f[1]; x.artist = f[2]; x.album_artist = f[3]; x.album = f[4]; x.genre = f[5];
    x.track = (uint16_t)atoi(f[6].c_str()); x.disc = (uint16_t)atoi(f[7].c_str()); x.year = (uint16_t)atoi(f[8].c_str());
    x.seconds = (uint32_t)strtoul(f[9].c_str(), nullptr, 10); x.size = (uint32_t)strtoul(f[10].c_str(), nullptr, 10); x.mtime = (uint32_t)strtoul(f[11].c_str(), nullptr, 10);
    x.compilation = f[12] == "1";
    c.songs.push_back(std::move(x));
  }
}

// ---- Search ----
void Library::start() { th_ = std::thread([this] { run(); }); }
void Library::stop() {
  stop_ = true;
  if (th_.joinable()) th_.join();
}
std::shared_ptr<const Catalog> Library::catalog() { std::lock_guard<std::mutex> l(m_); return cat_; }
std::vector<Drive> Library::drives() { std::lock_guard<std::mutex> l(m_); return drives_; }
void Library::publish(const Catalog& c) {
  auto n = std::make_shared<Catalog>(c);
  n->arrange();
  { std::lock_guard<std::mutex> l(m_); cat_ = n; }
  if (on_change) on_change();
}
void Library::run() {
  setpriority(PRIO_PROCESS, 0, 15);  // on Linux this is only this thread; music and touch come first
  while (!stop_) {
    std::vector<Drive> ds = media_.empty() ? std::vector<Drive>() : getenv("SBTOUCH_MOUNTS") ? parse_mounts(getenv("SBTOUCH_MOUNTS"), media_) : parse_mounts(read_file("/proc/mounts", 65536), media_);
    bool changed;
    {
      std::lock_guard<std::mutex> l(m_);
      changed = ds.size() != drives_.size() || !std::equal(ds.begin(), ds.end(), drives_.begin(), [](const Drive& a, const Drive& b) { return a.mount == b.mount; });
      if (changed) drives_ = ds;
    }
    if (again_.exchange(false) || changed) scan(ds);
    for (int i = 0; i < 15 && !stop_ && !again_; i++) sleep_ms(100);
  }
}
void Library::walk(const std::string& dir, int depth, Catalog& c, const std::map<std::string, const Song*>& known) {
  if (depth > 12) return;
  auto v = list(dir);
  int pictures = 0, music = 0;
  for (auto& e : v) {
    if (stop_ || again_ || c.songs.size() >= kMaxSongs) return;
    if (e.dir) { walk(e.path, depth + 1, c, known); continue; }
    if (is_picture_file(e.name)) { pictures++; continue; }
    if (is_playlist_file(e.name)) { c.playlists.push_back(e.path); continue; }
    music++;
    struct stat st;
    if (stat(e.path.c_str(), &st)) continue;
    auto k = known.find(e.path);
    if (k != known.end() && k->second->size == (uint32_t)st.st_size && k->second->mtime == (uint32_t)st.st_mtime) c.songs.push_back(*k->second);
    else {
      Song s;
      Tags t;
      read_tags(e.path, t);
      s.path = e.path;
      s.title = t.title.empty() ? e.name.substr(0, e.name.rfind('.')) : t.title;
      s.artist = t.artist; s.album_artist = t.album_artist; s.album = t.album; s.genre = t.genre;
      s.track = (uint16_t)t.track; s.disc = (uint16_t)t.disc; s.year = (uint16_t)t.year;
      s.seconds = (uint32_t)t.seconds; s.size = (uint32_t)st.st_size; s.mtime = (uint32_t)st.st_mtime; s.compilation = t.compilation;
      c.songs.push_back(std::move(s));
    }
    found_ = (int)c.songs.size();
    if (c.songs.size() >= next_publish_) { next_publish_ = c.songs.size() * 2; publish(c); }  // large cards take minutes: show what is there
  }
  if (pictures > (music ? 6 : 0)) c.picture_dirs.push_back(dir);  // a few pictures beside music are covers
}
void Library::scan(const std::vector<Drive>& ds) {
  busy_ = true;
  found_ = 0;
  Catalog old;
  for (auto& d : ds) load(read_file(index_file(d), 32 << 20), d.mount, old);
  publish(old);  // what was there the last time, at once
  std::map<std::string, const Song*> known;
  for (auto& s : old.songs) known[s.path] = &s;
  Catalog c;
  // With a remembered index nothing is published before the end, or the lists would shrink first.
  next_publish_ = old.songs.empty() ? 200 : kMaxSongs + 1;
  mkdir((data_ + "/library").c_str(), 0755);
  for (auto& d : ds) {
    size_t from = c.songs.size();
    walk(d.mount, 0, c, known);
    if (stop_ || again_) { busy_ = false; return; }
    std::string f = index_file(d), s = save({c.songs.begin() + (long)from, c.songs.end()}, d.mount, c);
    if (s != read_file(f, 32 << 20)) write_file_atomic(f, s);
  }
  // Flash is small: only the five cards used last are remembered.
  std::vector<std::pair<time_t, std::string>> all;
  if (DIR* u = opendir((data_ + "/library").c_str())) {
    while (dirent* e = readdir(u)) { struct stat st; std::string p = data_ + "/library/" + e->d_name; if (e->d_name[0] != '.' && !stat(p.c_str(), &st)) all.push_back({st.st_mtime, p}); }
    closedir(u);
  }
  std::sort(all.rbegin(), all.rend());
  for (size_t i = 5; i < all.size(); i++) unlink(all[i].second.c_str());
  busy_ = false;
  publish(c);
  logf("library: %d songs, %d albums", (int)c.songs.size(), (int)catalog()->albums.size());
}
bool Library::eject(const Drive& d) {
  sync();
  return run_program({"/bin/umount", d.mount}, 20000) == 0;
}
