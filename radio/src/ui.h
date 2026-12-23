// Building blocks of the user interface. The rules are the same everywhere: turn to move, press to choose,
// Back goes back, Play plays what is marked, + keeps it.
#pragma once
#include "gfx.h"
#include "hw.h"

class App;

struct Row {
  Icon icon = Icon::Count;
  std::string text, sub;
  std::string image;              // address of a logo, shown instead of the icon once it is there
  std::string value;              // small text on the right
  int check = -1;                 // -1 none, 0/1
  bool arrow = false, heading = false;
  std::function<void()> ok, play, add;
};

class Screen {
 public:
  virtual ~Screen() {}
  virtual void draw(Canvas& c, App& a) = 0;
  virtual bool event(const Event& e, App& a) = 0;  // false: not used here
  virtual bool animated() { return false; }        // wants to be redrawn all the time
  virtual bool keep() { return false; }            // do not leave this screen after a while without input
  virtual bool is_now() { return false; }
  int64_t shown = 0;
};

class ListScreen : public Screen, public std::enable_shared_from_this<ListScreen> {
 public:
  explicit ListScreen(std::string t) : title(std::move(t)) {}
  std::string title, empty = "Nothing here", error;
  std::vector<Row> rows;
  bool loading = false;
  int sel = 0, top = 0;
  std::function<void()> retry, more;  // more: called when the end of a long list comes near
  bool stay = false;
  void select(int i);
  void move(int d);
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool animated() override { return loading || sliding_; }
  bool keep() override { return stay; }
 private:
  bool sliding_ = false;
  int64_t sel_time_ = 0;
};

class TextScreen : public Screen {
 public:
  TextScreen(std::string t, bool full_set, std::string start, std::function<void(std::string)> done);
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool keep() override { return true; }
 private:
  std::string title_, text_;
  bool full_;
  std::vector<std::string> keys_;
  std::vector<int> jump_;
  int pos_ = 2;
  std::function<void(std::string)> done_;
};

class TimeScreen : public Screen {
 public:
  TimeScreen(std::string t, int minutes, std::function<void(int)> done) : title_(std::move(t)), min_(minutes), done_(std::move(done)) {}
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool keep() override { return true; }
 private:
  std::string title_;
  int min_, field_ = 0;
  std::function<void(int)> done_;
};

// Plain information with an optional action on press.
class NoteScreen : public Screen {
 public:
  NoteScreen(std::string t, std::string body, Icon i = Icon::Info, std::function<void()> ok = nullptr, std::string hint = "") : title_(std::move(t)), body_(std::move(body)), hint_(std::move(hint)), icon_(i), ok_(std::move(ok)) {}
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool busy = false;
  bool animated() override { return busy; }
  bool keep() override { return busy; }
 private:
  std::string title_, body_, hint_;
  Icon icon_;
  std::function<void()> ok_;
};

void draw_spinner(Canvas& c, int cx, int cy, int r);
