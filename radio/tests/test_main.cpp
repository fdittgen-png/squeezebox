#include "test.h"
int g_fail = 0, g_checks = 0;
void test_dsp(); void test_decode(); void test_stream(); void test_util(); void test_services();
int main() {
  test_util();
  test_services();
  test_dsp();
  test_decode();
  test_stream();
  printf("%d checks, %d failed\n", g_checks, g_fail);
  return g_fail != 0;
}
