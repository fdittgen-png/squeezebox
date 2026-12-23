#include <algorithm>
#include <cstring>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>

#include "../src/audio.h"
#include "../src/stream.h"
#include "../src/track.h"
#include "test.h"

// A tiny web server for the tests: path -> whole response.
class TestServer {
 public:
  using Handler = std::function<std::string(const std::string& path, const std::string& request)>;
  explicit TestServer(Handler h) : h_(std::move(h)) {
    for (port = 18000; (fd_ = tcp_listen(port)) < 0; port++) {}
    th_ = std::thread([this] {
      while (!stop_) {
        pollfd p{fd_, POLLIN, 0};
        if (poll(&p, 1, 50) <= 0) continue;
        int c = accept(fd_, nullptr, nullptr);
        std::string r;
        char b[4096];
        ssize_t n;
        while (r.find("\r\n\r\n") == std::string::npos && (n = recv(c, b, sizeof b, 0)) > 0) r.append(b, n);
        std::string path = r.substr(4, r.find(' ', 4) - 4), out = h_(path, r);
        for (size_t o = 0; o < out.size();) { n = send(c, out.data() + o, out.size() - o, MSG_NOSIGNAL); if (n <= 0) break; o += n; }
        close(c);
      }
      close(fd_);
    });
  }
  ~TestServer() { stop_ = true; th_.join(); }
  std::string url(const std::string& p) { return "http://127.0.0.1:" + std::to_string(port) + p; }
  int port;
 private:
  Handler h_;
  int fd_;
  std::atomic<bool> stop_{false};
  std::thread th_;
};
static std::string ok(const std::string& type, const std::string& body, const std::string& extra = "") {
  return "HTTP/1.1 200 OK\r\nContent-Type: " + type + "\r\nContent-Length: " + std::to_string(body.size()) + "\r\n" + extra + "\r\n" + body;
}
static std::string slurp(NetStream& s) {
  std::string r;
  uint8_t b[1000];
  int n;
  while ((n = s.read(b, sizeof b)) > 0) r.append((char*)b, n);
  return r;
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
}
