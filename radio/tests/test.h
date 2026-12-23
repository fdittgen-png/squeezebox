#pragma once
#include <cstdio>
extern int g_fail, g_checks;
#define CHECK(c) do { g_checks++; if (!(c)) { g_fail++; printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); } } while (0)
#define CHECK_EQ(a, b) do { g_checks++; auto va = (a); decltype(va) vb = (b); if (!(va == vb)) { g_fail++; printf("FAIL %s:%d: %s != %s\n", __FILE__, __LINE__, #a, #b); show(va); show(vb); } } while (0)
#include <string>
inline void show(const std::string& s) { printf("   \"%s\"\n", s.c_str()); }
template <class T> void show(const T& v) { printf("   %g\n", (double)v); }
