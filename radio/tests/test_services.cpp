#include <cstdlib>
#include <cstring>
#include <ctime>
#include <linux/input.h>

#include "../src/app.h"
#include "test.h"

static std::string kinds(InputLogic& l) {
  std::string r;
  for (auto& e : l.out) r += strf("%c%d%s ", "PCHTV"[e.type], (int)(e.type == Event::Turn || e.type == Event::Volume ? e.delta : (int)e.key), e.remote ? "r" : "");
  l.out.clear();
  return r;
}
static void buttons() {
  InputLogic l;
  int play = (int)Key::Play, pre = (int)Key::Preset3;
  l.raw(EV_KEY, KEY_PLAY, 1, 1000); l.tick(1100); l.raw(EV_KEY, KEY_PLAY, 0, 1200);
  CHECK_EQ(kinds(l), strf("P%d C%d ", play, play));
  l.raw(EV_KEY, KEY_F3, 1, 2000); l.tick(2500); l.tick(4000); l.tick(4500); l.raw(EV_KEY, KEY_F3, 0, 5000);
  CHECK_EQ(kinds(l), strf("P%d H%d ", pre, pre));  // held: no click on release
  l.raw(EV_REL, REL_WHEEL, -1, 6000); l.raw(EV_REL, REL_MISC, 2, 6000);
  CHECK_EQ(kinds(l), std::string("T1 V-2 "));
  // Remote control: one short press, and a volume button that repeats while held
  l.raw(EV_MSC, MSC_RAW, 0x768910ef, 7000); l.tick(7100); l.tick(7600);
  CHECK_EQ(kinds(l), strf("P%dr C%dr ", play, play));
  l.raw(EV_MSC, MSC_RAW, 0x7689807f, 8000);
  for (int t = 8050; t < 9500; t += 50) { l.raw(EV_MSC, MSC_RAW, 0, t); l.tick(t); }
  CHECK((int)l.out.size() > 4);
  l.tick(10000);
  CHECK(!l.busy());
  l.out.clear();
  for (int c : {KEY_PLAY, KEY_PLAYPAUSE, KEY_PREVIOUSSONG, KEY_NEXTSONG, KEY_LEFT, KEY_HOME, KEY_KPPLUS, KEY_SLEEP, KEY_POWER, KEY_MUTE, KEY_RIGHT, KEY_F1, KEY_F2, KEY_F3, KEY_F4, KEY_F5, KEY_F6})
    CHECK(InputLogic::from_code(c) != Key::None);
}
static void wifi() {
  auto v = Wifi::parse_scan("bssid / frequency / signal level / flags / ssid\n00:11:22:33:44:55\t2412\t40\t[WPA2-PSK-CCMP][ESS]\tHeim Netz\n00:11:22:33:44:56\t2437\t20\t[WPA2-PSK-CCMP][ESS]\tHeim Netz\n"
                            "00:11:22:33:44:57\t2437\t50\t[ESS]\tCaf\\xc3\\xa9\n00:11:22:33:44:58\t2437\t10\t[WPA2-SAE-CCMP][ESS]\tNeu\n00:11:22:33:44:59\t2437\t10\t[ESS]\t\n");
  CHECK_EQ((int)v.size(), 3);
  CHECK_EQ(v[0].ssid, std::string("Café"));
  CHECK(!v[0].secure);
  CHECK(v[1].secure && v[1].signal == 80);
  CHECK(v[2].wpa3_only);
  std::string f = "auto lo\niface lo inet loopback\n\nauto eth0\niface eth0 inet dhcp\n\tscript /etc/network/udhcpc_action\n";
  std::string g = Wifi::edit_interfaces(f, "eth1", "Heim Netz");
  CHECK(g.find("auto lo\n") != std::string::npos);
  CHECK(g.find("auto eth0") == std::string::npos);
  CHECK(g.find("auto eth1=Heim_Netz\niface Heim_Netz inet dhcp") != std::string::npos);
  CHECK_EQ(Wifi::edit_interfaces(g, "eth1", "Heim Netz"), g);  // nothing piles up
  std::string h = Wifi::edit_interfaces(g, "eth0", "");
  CHECK(h.find("auto eth0\niface eth0") != std::string::npos && h.find("auto eth1") == std::string::npos);
  CHECK_EQ(Wifi::edit_interfaces(h, "eth1", "Heim Netz"), g);
}
static void bluos() {
  // The query is spelled out byte by byte from the published description of LSDP.
  lsdp::Announce a;
  a.id = "\x90\x56\x3f\x01\x02\x03";
  a.ip = "192.168.1.5";
  a.rec.push_back({1, {{"name", "Küche"}, {"port", "11000"}}});
  lsdp::Packet p;
  CHECK(lsdp::parse(lsdp::make_announce(a), p));
  CHECK_EQ((int)p.announce.size(), 1);
  CHECK_EQ(p.announce[0].ip, a.ip);
  CHECK_EQ(p.announce[0].rec[0].txt["name"], std::string("Küche"));
  p = lsdp::Packet();
  CHECK_EQ(lsdp::make_query({1}), std::string("\x06LSDP\x01\x05\x51\x01\x00\x01", 11));
  CHECK(lsdp::parse(lsdp::make_query({1, 0xFFFF}), p) && p.query.size() == 2);
  p = lsdp::Packet();
  CHECK(lsdp::parse(lsdp::make_delete(a.id, {1}), p) && p.gone.size() == 1);
  // Damaged packets must neither crash nor loop
  std::string s = lsdp::make_announce(a);
  srand(1);
  for (int i = 0; i < 20000; i++) {
    std::string d = s.substr(0, rand() % (s.size() + 1));
    for (int k = rand() % 4; k > 0 && !d.empty(); k--) d[rand() % d.size()] = (char)rand();
    lsdp::Packet q;
    lsdp::parse(d, q);
  }
  std::string cmd;
  Bluos b;
  BluSelf self;
  self.name = "Radio & Co";
  self.mac = "00:04:20:aa:bb:cc";
  self.status = [] { BluStatus t; t.ok = true; t.state = "stream"; t.title1 = "A<B"; t.volume = 33; t.prid = "5"; return t; };
  self.presets = [] { return std::vector<BluSelf::Preset>{{2, "R&B", "http://x/?a=1&b=2", ""}}; };
  self.command = [&](const std::string& c, const std::string& v) { cmd += c + "=" + v + ";"; };
  b.start(self, false);
  BluStatus t = BluStatus::parse(b.handle("GET", "/Status"));
  CHECK(t.ok && t.playing());
  CHECK_EQ(t.title1, std::string("A<B"));
  CHECK_EQ(t.volume, 33);
  CHECK(!t.etag.empty());
  int64_t t0 = mono_ms();
  b.handle("GET", "/Status?timeout=1&etag=" + t.etag);
  CHECK(mono_ms() - t0 >= 900);  // long poll: nothing changed
  t0 = mono_ms();
  b.handle("GET", "/Status?timeout=5&etag=old");
  CHECK(mono_ms() - t0 < 500);
  b.handle("GET", "/Volume?level=12"); b.handle("GET", "/Pause?toggle=1"); b.handle("GET", "/Play?url=http%3A%2F%2Fx%2Fy"); b.handle("GET", "/Preset?id=2"); b.handle("GET", "/Skip");
  CHECK_EQ(cmd, std::string("volume=12;toggle=;url=http://x/y;preset=2;skip=;"));
  BluPage g = BluPage::parse(b.handle("GET", "/Presets"));
  CHECK_EQ((int)g.items.size(), 1);
  CHECK_EQ(g.items[0].text, std::string("R&B"));
  Xml x;
  CHECK(Xml::parse(b.handle("GET", "/SyncStatus"), x) && x.a("name") == "Radio & Co");
}
static void airplay() {
  AirMeta m;
  std::string s = "<item><type>636f7265</type><code>6d696e6d</code><length>5</length>\n<data encoding=\"base64\">\nTGllZCE=</data></item>\n<item><type>73736e63</type><code>70656e64</code><length>0</length></item>\n";
  std::vector<AirMeta::Item> all;
  for (char c : s) for (auto& i : m.feed(&c, 1)) all.push_back(i);  // arrives in any pieces
  CHECK_EQ((int)all.size(), 2);
  CHECK_EQ(all[0].type + all[0].code, std::string("coreminm"));
  CHECK_EQ(all[0].data, std::string("Lied!"));
  CHECK_EQ(all[1].code, std::string("pend"));
  std::string n = "iTunes_Ctrl_AB._dacp._tcp.local", q = mdns_query(n);
  std::string r = q;
  r[2] = (char)0x84; r[5] = 0; r[7] = 1;  // same name as an answer
  r += std::string("\0\0\0\x78\0\x08\0\0\0\0\x0d\x2a\xc0\x0c", 14);
  CHECK_EQ(mdns_parse_srv(r, n), 0x0d2a);
  CHECK_EQ(mdns_parse_srv(r, "x" + n), 0);
  srand(2);
  for (int i = 0; i < 20000; i++) { std::string d = r; d[rand() % d.size()] = (char)rand(); mdns_parse_srv(d.substr(0, rand() % (d.size() + 1)), n); }
}
static void stations() {
  auto v = Directory::parse(Json::parse("[{\"stationuuid\":\"1\",\"name\":\" Sender A \",\"url_resolved\":\"http://a/48\",\"codec\":\"MP3\",\"bitrate\":48,\"countrycode\":\"DE\",\"favicon\":\"http://a/l.png\"},"
                                        "{\"stationuuid\":\"2\",\"name\":\"Sender-A\",\"url_resolved\":\"http://a/192\",\"codec\":\"MP3\",\"bitrate\":192,\"countrycode\":\"DE\",\"favicon\":\"\"},"
                                        "{\"stationuuid\":\"3\",\"name\":\"Video\",\"url_resolved\":\"http://v\",\"codec\":\"AAC,H.264\",\"bitrate\":1000}]"));
  CHECK_EQ((int)v.size(), 1);
  CHECK_EQ(v[0].url, std::string("http://a/192"));
  CHECK_EQ(v[0].logo, std::string("http://a/l.png"));
  Station s = v[0];
  s.name = "a|b\nc";
  CHECK_EQ(Station::load(s.dump()).name, s.name);
  CHECK(Station::load("x|y").url.empty());
  auto sp = [](const char* t) { std::string r; for (auto& x : Directory::spellings(t)) r += x + ";"; return r; };
  CHECK_EQ(sp("radio grand sud"), std::string("radio grand sud;grand sud;"));
  CHECK_EQ(sp(" RTL2 "), std::string("RTL2;RTL 2;"));
  CHECK_EQ(sp("rtl 2 fm"), std::string("rtl 2 fm;rtl 2;rtl2;"));
  CHECK_EQ(sp("radio"), std::string("radio;"));
  CHECK_EQ(sp("SWR3"), std::string("SWR3;SWR 3;"));
  CHECK_EQ(sp(""), std::string(""));
}
static void server() {
  SlimPage p = Lms::parse(Json::parse("{\"count\":2,\"offset\":0,\"base\":{\"actions\":{\"go\":{\"cmd\":[\"artists\"],\"params\":{\"menu\":\"album\"},\"itemsParams\":\"params\"},\"play\":{\"cmd\":[\"playlistcontrol\"],\"params\":{\"cmd\":\"load\"},\"itemsParams\":\"params\"}}},"
                                      "\"item_loop\":[{\"text\":\"Eins\\nZwei\",\"params\":{\"artist_id\":7}},{\"text\":\"Suche\",\"input\":{\"len\":1},\"actions\":{\"go\":{\"cmd\":[\"s\"],\"params\":{\"search\":\"__TAGGEDINPUT__\"}}}}]}"));
  CHECK_EQ((int)p.items.size(), 2);
  CHECK_EQ(p.items[0].sub, std::string("Zwei"));
  std::string j;
  for (auto& c : Lms::action(p, p.items[0], "play")) j += c + " ";
  CHECK_EQ(j, std::string("playlistcontrol cmd:load artist_id:7 "));
  j.clear();
  for (auto& c : Lms::action(p, p.items[1], "go", "Bach")) j += c + " ";
  CHECK_EQ(j, std::string("s search:Bach "));
  CHECK(p.items[1].input && !p.items[1].playable);
  // Lines that are buttons, as Lyrion sends them for an album and for an episode
  p = Lms::parse(Json::parse("{\"count\":5,\"item_loop\":["
    "{\"text\":\"Add to end\",\"type\":\"text\",\"style\":\"item_add\",\"actions\":{\"go\":{\"cmd\":[\"playlistcontrol\"],\"params\":{\"cmd\":\"add\"},\"nextWindow\":\"parent\"}}},"
    "{\"text\":\"Play next\",\"style\":\"item_insert\",\"actions\":{\"go\":{\"cmd\":[\"x\"]}}},"
    "{\"text\":\"Play\",\"style\":\"item_play\",\"actions\":{\"go\":{\"cmd\":[\"x\"]}}},"
    "{\"text\":\"Play\",\"type\":\"text\",\"style\":\"itemplay\",\"actions\":{\"play\":{\"cmd\":[\"x\"]}}},"
    "{\"text\":\"A song\",\"type\":\"audio\",\"style\":\"itemplay\",\"actions\":{\"play\":{\"cmd\":[\"x\"]}}}]}"));
  std::string orders;
  for (auto& it : p.items) { orders += it.order + ";"; CHECK(it.playable && !it.opens); }
  CHECK_EQ(orders, std::string("add;insert;play;play;;"));
  // Going on with the album or playlist from this song comes first, so it is what a second press does
  p = Lms::parse(Json::parse("{\"count\":3,\"item_loop\":["
    "{\"text\":\"Add to end\",\"style\":\"item_add\",\"actions\":{\"go\":{\"cmd\":[\"x\"]}}},"
    "{\"text\":\"Play this song\",\"style\":\"item_play\",\"actions\":{\"go\":{\"cmd\":[\"x\"]}}},"
    "{\"text\":\"Play all songs\",\"style\":\"item_playall\",\"actions\":{\"go\":{\"cmd\":[\"app\",\"playlist\",\"playall\"],\"params\":{\"playIndex\":\"3\"}}}}]}"));
  std::string texts;
  for (auto& it : p.items) texts += it.text + ";";
  CHECK_EQ(texts, std::string("Play all songs;Add to end;Play this song;"));
  j.clear();
  for (auto& c : Lms::action(p, p.items[0], "go")) j += c + " ";
  CHECK_EQ(j, std::string("app playlist playall playIndex:3 "));
  p = Lms::parse(Json::parse("{\"count\":1,\"item_loop\":[{\"text\":\"App\",\"window\":{\"icon-id\":\"plugins/a.png\"},\"actions\":{\"go\":{\"cmd\":[\"a\",\"items\"]}}}]}"));
  CHECK_EQ(p.items[0].icon, std::string("plugins/a.png"));
}
static void server_menu() {
  std::string l;
  auto add = [&](const char* id, const char* node, int weight, bool group = false) {
    l += strf("%s{\"id\":\"%s\",\"text\":\"%s\",\"node\":\"%s\",\"weight\":%d,%s}", l.empty() ? "" : ",", id, id, node, weight, group ? "\"isANode\":1" : "\"actions\":{\"go\":{\"cmd\":[\"x\"]}}");
  };
  add("favorites", "home", 100); add("opmlmyapps", "home", 80); add("opmlapplepodcasts", "", 25); add("opmlsounds", "", 26);
  add("globalSearch", "home", 22); add("radios", "home", 20); add("opmllocal", "radios", 20); add("myMusic", "home", 11, true);
  add("myMusicArtistsAlbumArtists", "myMusic", 9); add("myMusicArtistsAllArtists", "myMusic", 11); add("myMusicAlbums", "myMusic", 20);
  add("randomplay", "myMusic", 60, true); add("randomtracks", "randomplay", 10); add("empty", "home", 1, true);
  add("settingsAudio", "settings", 35, true); add("settingsXfade", "settingsAudio", 30); add("stray", "elsewhere", 1);
  SlimPage all = Lms::parse(Json::parse("{\"count\":17,\"item_loop\":[" + l + "]}"));
  auto menu = [&](const char* folder) { std::string s; for (auto& i : Lms::arrange(all, folder).items) { s += i.text + " "; CHECK(i.opens); } return s; };
  CHECK_EQ(menu("home"), std::string("myMusic myMusicAlbums myMusicArtistsAlbumArtists radios globalSearch opmlapplepodcasts opmlmyapps favorites stray "));
  CHECK_EQ(menu("myMusic"), std::string("myMusicArtistsAlbumArtists myMusicArtistsAllArtists myMusicAlbums randomplay "));
  CHECK_EQ(menu("randomplay"), std::string("randomtracks "));
}
static void alarms() {
  setenv("TZ", "CET-1CEST,M3.5.0,M10.5.0/3", 1);
  tzset();
  auto at = [](int y, int mo, int d, int h, int m) { tm t{}; t.tm_year = y - 1900; t.tm_mon = mo - 1; t.tm_mday = d; t.tm_hour = h; t.tm_min = m; t.tm_isdst = -1; return mktime(&t); };
  AlarmEntry a;
  a.minutes = 7 * 60 + 30;
  CHECK_EQ(a.next(at(2026, 12, 23, 7, 0)), at(2026, 12, 23, 7, 30));
  CHECK_EQ(a.next(at(2026, 12, 23, 7, 30)), at(2026, 12, 24, 7, 30));
  CHECK_EQ(a.next(at(2026, 3, 28, 8, 0)), at(2026, 3, 29, 7, 30));  // the night summer time begins
  a.repeat = 1;
  CHECK_EQ(a.next(at(2026, 12, 25, 8, 0)), at(2026, 12, 28, 7, 30));  // Friday to Monday
  a.repeat = 2;
  CHECK_EQ(a.next(at(2026, 12, 23, 8, 0)), at(2026, 12, 26, 7, 30));
  AlarmEntry b = AlarmEntry::load(a.dump());
  CHECK(b.repeat == 2 && b.minutes == a.minutes && b.on);
  a.on = false;
  CHECK_EQ(a.next(0), (time_t)0);
  // Offsets of countries that are easy to get the wrong way round
  auto noon = [&](const char* cc) { for (auto& c : countries()) if (!strcmp(c.code, cc)) { setenv("TZ", c.tz, 1); tzset(); time_t t = at(2026, 7, 1, 12, 0); tm u; gmtime_r(&t, &u); return u.tm_hour; } return -1; };
  CHECK_EQ(noon("DE"), 10); CHECK_EQ(noon("GB"), 11); CHECK_EQ(noon("US"), 16); CHECK_EQ(noon("AU"), 2); CHECK_EQ(noon("JP"), 3); CHECK_EQ(noon("BR"), 15);
}
void test_services() { buttons(); wifi(); bluos(); airplay(); stations(); server(); server_menu(); alarms(); }
