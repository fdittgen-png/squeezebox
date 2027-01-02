// Building blocks of the user interface. The Radio draws them in ui_radio.cpp, the Touch in ui_touch.cpp.
// The rules are the same everywhere. Radio: turn to move, press to choose, Back goes back, Play plays what is
// marked, + keeps it. Touch: swipe to move, tap to choose, the arrow goes back, the three dots show what else
// can be done.
#pragma once
#include "gfx.h"
#include "hw.h"
#include "lang.h"

class App;

struct Action { Icon icon; std::string text; std::function<void()> run; };
struct Row {
  Icon icon = Icon::Count;
  std::string text, sub;
  std::string image;              // address of a logo, shown instead of the icon once it is there
  std::string value;              // small text on the right
  int check = -1;                 // -1 none, 0/1
  bool arrow = false, heading = false;
  bool mark = false;              // Radio: the present choice, a tick on the right
  bool slide = false;             // Radio: the value begins at a fixed place and slides when it is too long
  std::function<void()> ok, play, add;
  std::string add_text;           // Touch: what `add` does, in words
  std::vector<Action> acts;       // Touch: further things to do with it
};

class Screen {
 public:
  virtual ~Screen() {}
  virtual void draw(Canvas& c, App& a) = 0;
  virtual bool event(const Event& e, App& a) = 0;  // false: not used here
  virtual bool animated() { return false; }        // wants to be redrawn all the time
  virtual bool keep() { return false; }            // do not leave this screen after a while without input
  virtual bool is_now() { return false; }
  virtual bool watches_spectrum() { return false; }  // the equaliser: the Radio feeds the spectrum while it is shown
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
  bool tiles = false;                 // Touch: large squares instead of lines
  bool sorted = false;                // Touch: in alphabetical order, so letters can be jumped to
  void select(int i);
  void move(int d);
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool animated() override { return loading || sliding_; }
  bool keep() override { return stay; }
 private:
#if SB_TOUCH
  int row_height() const;
  int span() const;                   // height of everything
  int row_at(int y) const;
  void settle();
  void scroll_to_sel();
  void draw_tiles(Canvas& c, App& a);
  void draw_row(Canvas& c, App& a, Row& r, int i, int y, int h);
  void draw_index(Canvas& c);
  bool has_index() const;
  static bool has_menu(const Row& r);
  void choose(int i, App& a);
  double pos_ = 0, speed_ = 0;        // pixels, pixels per second
  int64_t moved_at_ = 0;
  int press_ = -1;                    // line under the finger
  bool jump_ = false, big_ = false;
#endif
  bool sliding_ = false;
  int64_t sel_time_ = 0;
};

class TextScreen : public Screen {
 public:
  TextScreen(std::string t, bool full_set, std::string start, std::function<void(std::string)> done);
  void draw(Canvas& c, App& a) override;
  bool event(const Event& e, App& a) override;
  bool keep() override { return true; }
#if SB_TOUCH
  bool animated() override { return true; }  // the cursor
#endif
 private:
  std::string title_, text_;
  bool full_;
#if SB_TOUCH
  void type(const std::string& s);
  void del();
  void finish();
  int page_ = 0;                      // letters, digits and signs, more signs
  bool shift_ = false, lock_ = false;
  Key tap_key_ = Key::None;           // remote control: the same digit again gives the next letter
  int tap_n_ = 0;
  int64_t tap_at_ = 0, shift_at_ = 0;
#endif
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
#if SB_TOUCH
  int digits_ = 0;
#endif
  int min_, field_ = 0;
  std::function<void(int)> done_;
};

// Plain information with an optional action, which `action` names.
class NoteScreen : public Screen {
 public:
  NoteScreen(std::string t, std::string body, Icon i = Icon::Info, std::function<void()> ok = nullptr, std::string action = "") : title_(std::move(t)), body_(std::move(body)), hint_(std::move(action)), icon_(i), ok_(std::move(ok)) {}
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
