// The music on memory cards and USB drives: finds it, remembers it, sorts it.
#pragma once
#include <condition_variable>
#include <thread>

#include "media.h"
#include "util.h"

struct Song {
  std::string path;  // complete
  std::string title, artist, album_artist, album, genre;
  uint16_t track = 0, disc = 0, year = 0;
  uint32_t seconds = 0, size = 0, mtime = 0;
  bool compilation = false;
  const std::string& by() const { return album_artist.empty() ? artist : album_artist; }
};
struct Album { std::string name, artist; int year = 0; std::vector<int> songs; };  // songs in playing order
struct Drive { std::string mount, name; bool usb = false; };

// One state of the collection. Never changes, so the menus can read it while the search goes on.
struct Catalog {
  std::vector<Song> songs;
  std::vector<Album> albums;                                  // by name
  std::vector<std::pair<std::string, std::vector<int>>> artists;  // name, albums
  std::vector<std::pair<std::string, std::vector<int>>> genres;   // name, songs
  std::vector<int> titles;                                    // songs by title
  std::vector<std::string> playlists, picture_dirs;
  void arrange();                                             // fills everything from songs
};
std::string sort_key(const std::string& s);                   // "The Beatles" and "Édith" where one looks for them
bool matches(const std::string& text, const std::vector<std::string>& words);

class Library {
 public:
  Library(std::string media, std::string data) : media_(std::move(media)), data_(std::move(data)) {}
  ~Library() { stop(); }
  void start();
  void stop();
  std::shared_ptr<const Catalog> catalog();
  std::vector<Drive> drives();
  bool searching() const { return busy_; }
  int found() const { return found_; }
  void rescan() { again_ = true; }
  bool eject(const Drive& d);                                 // false while it is in use
  std::function<void()> on_change;                            // from another thread
  // A folder, live from the drive. Folders first, then files, by name.
  struct Entry { std::string name, path; bool dir = false; };
  static std::vector<Entry> list(const std::string& dir);
  static std::vector<std::string> read_playlist(const std::string& path);
  static std::string folder_cover(const std::string& dir);    // path of a picture that looks like the cover, or ""
  static std::vector<Drive> parse_mounts(const std::string& proc_mounts, const std::string& media);

 private:
  void run();
  void scan(const std::vector<Drive>& ds);
  void walk(const std::string& dir, int depth, Catalog& c, const std::map<std::string, const Song*>& known);
  void publish(const Catalog& c);
  std::string index_file(const Drive& d) const;
  static std::string save(const std::vector<Song>& v, const std::string& mount, const Catalog& c);
  static void load(const std::string& s, const std::string& mount, Catalog& c);
  std::string media_, data_;
  std::mutex m_;
  std::shared_ptr<const Catalog> cat_ = std::make_shared<Catalog>();
  std::vector<Drive> drives_;
  std::atomic<bool> stop_{false}, busy_{false}, again_{false};
  std::atomic<int> found_{0};
  size_t next_publish_ = 0;
  std::thread th_;
};
