#include <unistd.h>

#include <algorithm>
#include <cmath>

#include "../src/gfx.h"
#include "../src/lang.h"
#include "../src/util.h"
#include "test.h"
static void language() {
  set_language("fr");
  CHECK_EQ(std::string(tr("Settings")), std::string("Réglages"));
  CHECK_EQ(tr(std::string("Not in the table")), std::string("Not in the table"));
  set_language("xx");
  CHECK_EQ(std::string(tr("Settings")), std::string("Settings"));
  // A translation that takes other values than the original would crash.
  auto takes = [](const std::string& s) { std::string r; for (size_t i = 0; i + 1 < s.size(); i++) if (s[i] == '%') r += s[i + 1]; return r; };
  int n = 0;
  for (auto& l : split(read_file(TEST_DATA "/../../src/lang.cpp"), '\n')) {
    auto p = split(l, '"');
    if (p.size() != 5 || !starts_with(l, "      {\"")) continue;
    n++;
    CHECK_EQ(takes(p[1]), takes(p[3]));
  }
  CHECK(n > 200);
}
static double luminance(Color c) {
  auto f = [](int v) { double s = v / 255.0; return s <= 0.03928 ? s / 12.92 : pow((s + 0.055) / 1.055, 2.4); };
  return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
}
static double contrast(Color a, Color b) {
  double x = luminance(a), y = luminance(b);
  return (std::max(x, y) + 0.05) / (std::min(x, y) + 0.05);
}
static void colour_themes() {
  const auto& all = themes();
  CHECK_EQ(all.size(), (size_t)4);
  const char* codes[] = {"black", "light", "blue", "green"};
  const char* names[] = {"Black", "Light", "Blue", "Green"};
  for (size_t i = 0; i < std::min<size_t>(all.size(), 4); i++) {
    CHECK_EQ(std::string(all[i].code), std::string(codes[i]));
    CHECK_EQ(std::string(all[i].name), std::string(names[i]));
  }
  // Black is the colours the Radio always had
  const Theme& k = all[0];
  CHECK_EQ(k.bg.rgb888(), 0x000000u);
  CHECK_EQ(k.panel.rgb888(), 0x1A1B1Eu);
  CHECK_EQ(k.line.rgb888(), 0x303237u);
  CHECK_EQ(k.text.rgb888(), 0xFFFFFFu);
  CHECK_EQ(k.dim.rgb888(), 0xA5AAB2u);
  CHECK_EQ(k.faint.rgb888(), 0x696E76u);
  CHECK_EQ(k.accent.rgb888(), 0xFFB020u);
  CHECK_EQ(k.on_accent.rgb888(), 0x140E00u);
  CHECK_EQ(k.on_accent_dim.rgb888(), 0x463004u);
  CHECK_EQ(k.bad.rgb888(), 0xFF5C50u);
  CHECK_EQ(k.good.rgb888(), 0x5AD282u);
  // The others are readable, by the WCAG contrast ratio
  for (size_t i = 1; i < all.size(); i++) {
    const Theme& t = all[i];
    CHECK(contrast(t.text, t.bg) >= 7 && contrast(t.text, t.panel) >= 7);
    CHECK(contrast(t.dim, t.bg) >= 4.5 && contrast(t.dim, t.panel) >= 4.5);
    CHECK(contrast(t.faint, t.bg) >= 3);
    CHECK(contrast(t.accent, t.bg) >= 3 && contrast(t.bad, t.bg) >= 3 && contrast(t.good, t.bg) >= 3);
    CHECK(contrast(t.on_accent, t.accent) >= 4.5 && contrast(t.on_accent_dim, t.accent) >= 4.5);
  }
  // theme:: follows the chosen one; an unknown code is black
  theme::use("blue");
  CHECK_EQ(theme::bg.rgb888(), all[2].bg.rgb888());
  CHECK_EQ(theme::on_accent_dim.rgb888(), all[2].on_accent_dim.rgb888());
  theme::use("light");
  CHECK_EQ(theme::text.rgb888(), all[1].text.rgb888());
  theme::use("nope");
  CHECK_EQ(theme::bg.rgb888(), 0u);
  set_language("fr");
  CHECK_EQ(std::string(tr("Theme")), std::string("Thème"));
  CHECK_EQ(std::string(tr("Blue")), std::string("Bleu"));
  set_language("xx");
}
void test_util() {
  language();
  colour_themes();
  Json j = Json::parse("{\"a\":[1,2.5,\"x\\u00e9\\ud83d\\ude00\"],\"b\":{\"c\":true},\"n\":\"42\"}");
  CHECK_EQ(j["a"][2].s(), std::string("xé😀"));
  CHECK_EQ(j["n"].i(), (int64_t)42);
  CHECK(j["b"]["c"].b);
  CHECK_EQ(Json::parse(j.dump()).dump(), j.dump());
  CHECK(!Json::parse("{\"a\":[1,"));
  CHECK(!Json::parse(std::string(5000, '[')));
  Xml x;
  CHECK(Xml::parse("<?xml version=\"1.0\"?><!-- c --><status etag='1'><name>A &amp; B</name><volume db=\"-20\">15</volume><e/></status>", x));
  CHECK_EQ(x.child("name"), std::string("A & B"));
  CHECK_EQ(x.find("volume")->a("db"), std::string("-20"));
  CHECK(!Xml::parse("<a><b></a", x));
  CHECK_EQ(to_utf8("caf\xe9"), std::string("café"));
  CHECK_EQ(url_decode(url_encode("a b&ü%")), std::string("a b&ü%"));
  unlink("/tmp/sb-store");
  { Store s("/tmp/sb-store"); s.set("k", "line1\nline2\t%"); s.seti("v", 7); s.flush(); }
  Store s("/tmp/sb-store");
  CHECK_EQ(s.get("k"), std::string("line1\nline2\t%"));
  CHECK_EQ(s.geti("v", 0), 7);
}
