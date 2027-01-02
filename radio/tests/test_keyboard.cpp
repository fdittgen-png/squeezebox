// The letters that the big knob offers in the search.
#include <cstdlib>

#include "../src/app.h"
#include "test.h"

#if !SB_TOUCH
void test_keyboard() {
  char dir[] = "/tmp/keytestXXXXXX";
  AppConfig c;
  c.data = c.tmp = mkdtemp(dir);
  c.share = TEST_DATA "/../../assets";
  c.audio.wav = c.data + "/out.wav";
  c.hardware = c.services = false;
  {
    App a(c);
    std::string got;
    TextScreen t("", false, "", [&](std::string s) { got = s; });
    t.event({Event::Press, Key::Preset3}, a);  // the space, then: . - & ä ö ü é è à ç
    t.event({Event::Turn, Key::None, 7}, a);
    for (int i = 0; i < 4; i++) { t.event({Event::Click, Key::Ok}, a); t.event({Event::Turn, Key::None, 1}, a); }
    t.event({Event::Click, Key::Play}, a);
    CHECK_EQ(got, std::string("éèàç"));
    t.event({Event::Click, Key::Back}, a);     // takes the whole letter away, not half of it
    t.event({Event::Click, Key::Play}, a);
    CHECK_EQ(got, std::string("éèà"));
  }
  if (system(("rm -rf " + c.data).c_str())) {}
}
#endif
