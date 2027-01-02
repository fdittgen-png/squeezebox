#include <unistd.h>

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
void test_util() {
  language();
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
