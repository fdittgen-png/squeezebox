#include <cstring>

#include "test.h"
int g_fail = 0, g_checks = 0;
void test_dsp(); void test_decode(); void test_stream(); void test_util(); void test_services(); void test_alarm(); void test_app();
#if !SB_TOUCH
void test_keyboard();
#endif
#if SB_TOUCH
void test_touch(); void test_media(); void test_player(); void test_gapless();
#endif
// tests [NAME...]: all of them, or only these. Parts can run side by side.
int main(int n, char** v) {
  setvbuf(stdout, nullptr, _IOLBF, 0);
  struct { const char* name; void (*run)(); } all[] = {
      {"util", test_util}, {"services", test_services}, {"dsp", test_dsp}, {"decode", test_decode}, {"stream", test_stream}, {"alarm", test_alarm}, {"app", test_app},
#if !SB_TOUCH
      {"keyboard", test_keyboard},
#endif
#if SB_TOUCH
      {"touch", test_touch}, {"media", test_media}, {"player", test_player}, {"gapless", test_gapless},
#endif
  };
  for (auto& t : all) {
    bool on = n < 2;
    for (int i = 1; i < n; i++) on |= !strcmp(v[i], t.name);
    if (on) t.run();
  }
  printf("%d checks, %d failed\n", g_checks, g_fail);
  return g_fail != 0 || !g_checks;
}
