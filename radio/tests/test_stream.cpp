#include <algorithm>
#include <cstring>

#include "../src/audio.h"
#include "../src/stream.h"
#include "../src/track.h"
#include "server.h"
#include "test.h"

static std::string slurp(NetStream& s) {
  std::string r;
  uint8_t b[1000];
  int n;
  while ((n = s.read(b, sizeof b)) > 0) r.append((char*)b, n);
  return r;
}

// A station that was playing is not given up when its server does not know it for a moment.
static void comes_back() {
  std::atomic<int> n{0};
  TestServer t([&](const std::string&, const std::string&) -> std::string {
    int i = n++;
    if (i == 1 || i == 2) return "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n";
    return "HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\n\r\n" + std::string(50000, i ? 'b' : 'a');
  });
  NetStream s(t.url("/live"));
  std::string all;
  uint8_t b[1000];
  while (all.size() < 100000) { int k = s.read(b, sizeof b); if (k <= 0) break; all.append((char*)b, k); }
  CHECK_EQ(all.size(), (size_t)100000);
  CHECK_EQ(all.back(), 'b');
  // One that never played is, and says why
  TestServer none([](const std::string&, const std::string&) { return "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n"; });
  NetStream f(none.url("/live"));
  CHECK_EQ(f.read(b, sizeof b), 0);
  CHECK_EQ((int)f.state(), (int)NetStream::Failed);
  CHECK_EQ(stream_error(f.error()), std::string("The station is no longer at this address"));
  CHECK_EQ(stream_error("Server error 503"), std::string("The station does not answer"));
  CHECK_EQ(stream_error("Server error 403"), std::string("The station does not let this device in"));
}
static void keep_alive() {
  auto answer = [](const std::string& path, const std::string&) {
    if (path == "/chunks") return std::string("HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\nabc\r\n2\r\nde\r\n0\r\n\r\n");
    return ok("text/plain", path);
  };
  HttpOpts o;
  o.keep = true;
  for (bool keep : {true, false}) {  // the second server hangs up every time, although it does not say so
    TestServer t(answer, keep);
    Http h;
    std::string b;
    CHECK(http_fetch(h, t.url("/one"), b, o, 1000) && b == "/one");
    CHECK(http_fetch(h, t.url("/chunks"), b, o, 1000) && b == "abcde");
    CHECK(http_fetch(h, t.url("/three"), b, o, 1000) && b == "/three");
    CHECK_EQ((int)t.connections, keep ? 1 : 3);
    h.close();
  }
}

void test_stream() {
  // Playlists
  auto l = parse_playlist("http://x/y/a.pls", "[playlist]\nFile1=http://a/1\nTitle1=A\nFile2=b\nLength1=-1\nNumberOfEntries=2\n");
  CHECK(l.size() == 2 && l[0] == "http://a/1" && l[1] == "http://x/y/b");
  l = parse_playlist("http://x/a.m3u", "#EXTM3U\r\n#EXTINF:-1,Name\r\nhttp://s:8000/live?x=1\r\n\r\n");
  CHECK(l.size() == 1 && l[0] == "http://s:8000/live?x=1");
  l = parse_playlist("http://x/a.asx", "<ASX version=\"3\"><Entry><Ref HREF = \"mms://s/live\"/></Entry></ASX>");
  CHECK(l.size() == 1 && l[0] == "http://s/live");
  CHECK_EQ(icy_title("StreamTitle='It's a Song';StreamUrl='';"), std::string("It's a Song"));
  CHECK_EQ(icy_title("StreamTitle='Bj\xf6rk - J\xf3ga';"), std::string("Björk - Jóga"));
  CHECK_EQ(icy_title("StreamTitle='A - text=\"B\" song_spot=\"M\"';"), std::string("A - B"));
  auto h = parse_hls("http://x/m.m3u8", "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=48000,CODECS=\"mp4a.40.5\"\nlo.m3u8\n"
                     "#EXT-X-STREAM-INF:BANDWIDTH=192000,CODECS=\"mp4a.40.2\"\nhi.m3u8\n"
                     "#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=640x360,CODECS=\"avc1,mp4a.40.2\"\nvid.m3u8\n");
  CHECK_EQ(h.variant, std::string("http://x/hi.m3u8"));
  CHECK_EQ(Url::resolve("http://h/a/b/c?x", "../d.ts?q=1"), std::string("http://h/a/d.ts?q=1"));

  std::string mp3 = read_file(TEST_DATA "/tone.mp3"), ts = read_file(TEST_DATA "/tone.ts"), aac = read_file(TEST_DATA "/tone.aac");
  TsDemux d;
  std::string es;
  for (size_t i = 0; i < ts.size(); i += 333) d.feed((const uint8_t*)&ts[i], std::min<size_t>(333, ts.size() - i), es);
  CHECK_EQ(d.kind, std::string("aac"));
  CHECK(es.size() > 15000 && (uint8_t)es[0] == 0xFF);

  std::string icy;
  int meta = 1024, k = 0;
  for (size_t i = 0; i < mp3.size(); i += meta, k++) {
    icy += mp3.substr(i, meta);
    std::string t = k == 1 ? "StreamTitle='One';" : k == 6 ? "StreamTitle='Two';" : "";
    if (i + meta <= mp3.size()) { icy += (char)((t.size() + 15) / 16); t.resize((t.size() + 15) / 16 * 16); icy += t; }
  }
  std::atomic<int> hits{0}, live_hits{0};
  TestServer srv([&](const std::string& p, const std::string& req) -> std::string {
    if (p == "/r") return "HTTP/1.1 302 Found\r\nLocation: /list.m3u\r\n\r\n";
    if (p == "/list.m3u") return ok("audio/x-mpegurl", "#EXTM3U\ndead\n/icy\n");
    if (p == "/icy") {
      CHECK(req.find("Icy-MetaData: 1") != std::string::npos);
      return hits++ ? "HTTP/1.0 404 Gone\r\n\r\n" : "ICY 200 OK\r\nicy-name: Test FM\r\ncontent-type: audio/mpeg\r\nicy-metaint: 1024\r\n\r\n" + icy;
    }
    if (p == "/chunked") {
      std::string b;
      for (size_t i = 0; i < aac.size(); i += 1500) b += strf("%zx\r\n", std::min<size_t>(1500, aac.size() - i)) + aac.substr(i, 1500) + "\r\n";
      return "HTTP/1.1 200 OK\r\nContent-Type: audio/aac\r\nTransfer-Encoding: chunked\r\n\r\n" + b + "0\r\n\r\n";
    }
    if (p == "/file.mp3") {  // breaks off half way once, then honours the range
      size_t r = req.find("bytes=");
      if (r == std::string::npos) return "HTTP/1.1 200 OK\r\nContent-Type: audio/mpeg\r\nContent-Length: " + std::to_string(mp3.size()) + "\r\n\r\n" + mp3.substr(0, 9000);
      size_t from = atoi(req.c_str() + r + 6);
      return "HTTP/1.1 206 Partial\r\nContent-Type: audio/mpeg\r\nContent-Length: " + std::to_string(mp3.size() - from) + "\r\n\r\n" + mp3.substr(from);
    }
    if (p == "/hls") return ok("application/vnd.apple.mpegurl", "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=96000\nmedia.m3u8\n");
    if (p == "/media.m3u8") {
      int n = live_hits++;
      std::string b = strf("#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXT-X-MEDIA-SEQUENCE:%d\n", n);
      for (int i = 0; i < 3; i++) b += strf("#EXTINF:1.0,Artist - Song %d\nseg%d.ts\n", n + i, n + i);
      return ok("application/x-mpegURL", b + (n >= 2 ? "#EXT-X-ENDLIST\n" : ""));
    }
    if (starts_with(p, "/seg")) return ok("video/mp2t", ts);
    if (p == "/html") return ok("text/html", "<!doctype html><html>hello</html>");
    return "HTTP/1.1 404 Not Found\r\n\r\n";
  });
  {
    NetStream s(srv.url("/r"));
    CHECK_EQ(s.hint(), std::string("audio/mpeg"));
    CHECK_EQ(s.station(), std::string("Test FM"));
    std::string got;
    uint8_t b[512];
    CHECK_EQ(s.title(), std::string(""));
    while (got.size() < mp3.size()) { int n = s.read(b, sizeof b); if (n <= 0) break; got.append((char*)b, n); if (got.size() == 4096) CHECK_EQ(s.title(), std::string("One")); }
    CHECK(got == mp3);
    CHECK_EQ(s.title(), std::string("Two"));
  }
  { NetStream s(srv.url("/chunked")); std::string g; uint8_t b[999]; int n; while (g.size() < aac.size() && (n = s.read(b, sizeof b)) > 0) g.append((char*)b, n); CHECK(g == aac); }
  { NetStream s(srv.url("/file.mp3")); CHECK(slurp(s) == mp3); CHECK(!s.live()); }
  { NetStream s(srv.url("/hls")); CHECK_EQ(s.hint(), std::string("aac")); std::string g = slurp(s); CHECK_EQ(g.size(), es.size() * 5); CHECK_EQ(s.title(), std::string("Artist - Song 4")); }
  { NetStream s(srv.url("/html")); slurp(s); CHECK_EQ(s.error(), std::string("Not a radio stream")); CHECK(s.state() == NetStream::Failed); }
  { NetStream s(srv.url("/none")); slurp(s); CHECK_EQ(s.error(), std::string("Not found")); }

  // From the network to the converter.
  AudioConfig c;
  c.wav = "/tmp/sbradio-test.raw";
  Audio a(c);
  a.set_volume(100);
  a.start();
  {
    NetStream s(srv.url("/file.mp3"));
    Track::Opts o;
    Track t(a, [&] { return make_decoder(s, s.hint()); }, o);
    int64_t end = mono_ms() + 8000;
    while (!t.finished() && mono_ms() < end) sleep_ms(10);
    CHECK(t.finished() && !t.failed());
    CHECK(t.played_ms() > 1900 && t.played_ms() < 2300);
    CHECK_EQ(t.info().bitrate, 128);
  }
  a.stop();
  std::string pcm = read_file(c.wav, 1 << 24);
  int32_t mx = 0;
  for (size_t i = 0; i + 4 <= pcm.size(); i += 4) { int32_t v; memcpy(&v, &pcm[i], 4); mx = std::max(mx, abs(v)); }
  CHECK(mx > (1 << 21) && mx < (1 << 23));
  comes_back();
  keep_alive();
}
