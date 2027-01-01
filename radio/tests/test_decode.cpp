#include <algorithm>
#include <cmath>
#include <cstring>

#include "ogg/ogg.h"

#include "../src/decode.h"
#include "../src/dsp.h"
#include "../src/util.h"
#include "test.h"

struct MemSource : ByteSource {
  std::string d;
  size_t p = 0, step;
  explicit MemSource(std::string s, size_t st = 700) : d(std::move(s)), step(st) {}
  int read(uint8_t* b, int n) override {
    size_t k = std::min({(size_t)n, step, d.size() - p});
    memcpy(b, d.data() + p, k);
    p += k;
    return (int)k;
  }
};
struct Got { int frames = 0, rate = 0; double level = 0, noise = 0; std::string codec, title; int bitrate = 0; };
static Got play(const std::string& data, const std::string& hint) {
  MemSource s(data);
  auto d = make_decoder(s, hint);
  Got g;
  PcmBlock b;
  std::vector<int32_t> all;
  while (d->decode(b)) {
    g.rate = b.rate;
    all.insert(all.end(), b.lr.begin(), b.lr.end());
    b.clear();
  }
  g.frames = (int)all.size() / 2;
  g.codec = d->codec;
  g.title = d->title;
  g.bitrate = d->bitrate;
  // Fit the 1 kHz tone on a stretch in the middle: its level, and what is left over.
  int a = g.frames / 3, n = g.rate ? std::min(g.frames / 3, g.rate / 2) : 0;
  n -= n % (g.rate ? g.rate / 100 : 1);
  double c = 0, q = 0;
  for (int i = 0; i < n; i++) { double p = 2 * M_PI * 1000 * i / g.rate, v = all[2 * (a + i) + 1] / (double)dsp::kFs; c += v * cos(p); q += v * sin(p); }
  c = 2 * c / n; q = 2 * q / n;
  for (int i = 0; i < n; i++) { double p = 2 * M_PI * 1000 * i / g.rate, v = all[2 * (a + i) + 1] / (double)dsp::kFs - c * cos(p) - q * sin(p); g.noise += v * v; }
  g.level = 20 * log10(hypot(c, q));
  g.noise = 10 * log10(g.noise / n + 1e-15);
  return g;
}

// An Opus stream with these comments and a moment of silence
static std::string opus(const std::vector<std::string>& comments) {
  auto le = [](size_t n) { return std::string{(char)n, (char)(n >> 8), 0, 0}; };
  std::string tags = "OpusTags" + le(0) + le(comments.size()), out;
  for (auto& c : comments) tags += le(c.size()) + c;
  std::string packets[] = {std::string("OpusHead\1\1\0\0\x80\xBB\0\0\0\0\0", 19), tags, "\xF8\xFF\xFE"};
  ogg_stream_state st;
  ogg_stream_init(&st, 1);
  for (int i = 0; i < 3; i++) {
    ogg_packet p{};
    p.packet = (unsigned char*)&packets[i][0];
    p.bytes = (long)packets[i].size();
    p.b_o_s = i == 0;
    p.packetno = i;
    ogg_stream_packetin(&st, &p);
    ogg_page g;
    while (ogg_stream_flush(&st, &g)) out.append((char*)g.header, g.header_len).append((char*)g.body, g.body_len);
  }
  ogg_stream_clear(&st);
  return out;
}

void test_decode() {
  struct { const char* f; const char* hint; const char* codec; int rate; double noise; } t[] = {
      {"tone.mp3", "audio/mpeg", "MP3", 44100, -70},   {"tone.aac", "audio/aacp", "AAC", 44100, -43},
      {"tone.m4a", "audio/mp4", "AAC", 44100, -43},    {"tone-frag.mp4", "mp4", "AAC", 44100, -43},
      {"tone.ogg", "application/ogg", "Vorbis", 44100, -46}, {"tone.opus", "audio/ogg", "Opus", 48000, -50},
      {"tone.flac", "", "FLAC", 44100, -88},           {"tone.oga", "application/ogg", "FLAC", 44100, -88},
      {"tone.wav", "", "WAV", 48000, -88},
      {"tone-he.aac", "audio/aacp", "HE-AAC", 44100, -65}, {"tone-he2.loas", "latm", "HE-AAC", 48000, -65}};
  for (auto& x : t) {
    std::string d = read_file(std::string(TEST_DATA "/") + x.f, 1 << 22);
    Got g = play(d, x.hint);
    CHECK_EQ(g.codec, std::string(x.codec));
    CHECK_EQ(g.rate, x.rate);
    CHECK(fabs(g.level + 6) < 0.5);
    CHECK(g.noise < x.noise);
    if (g.noise >= x.noise || fabs(g.level + 6) >= 0.5) printf("  %s: %.1f dB, residue %.1f dB\n", x.f, g.level, g.noise);
    CHECK(abs(g.frames - (std::string(x.f) == "tone.wav" ? 14400 : 2 * x.rate)) < 5000);
    // A wrong label must not matter, joining in the middle must work, and damage must not crash.
    if (std::string(x.hint) != "") CHECK_EQ(play(d, "audio/flac").codec, std::string(x.codec));
    if (x.f == std::string("tone.mp3") || x.f == std::string("tone.aac")) CHECK(play(d.substr(5001), x.hint).frames > 50000);
    if (x.f == std::string("tone-he.aac") || x.f == std::string("tone-he2.loas")) CHECK(play(d.substr(3001), x.hint).frames > 40000);
    std::string bad = d;
    unsigned seed = 7;
    for (int i = 0; i < 60; i++) bad[rand_r(&seed) % bad.size()] = (char)rand_r(&seed);
    play(bad, x.hint);
    play(d.substr(0, d.size() / 2), x.hint);
  }
  // A sound description that is too short for its version: nothing behind it may be read
  auto box = [](const char* type, const std::string& body) { size_t n = body.size() + 8; return std::string{0, 0, (char)(n >> 8), (char)n} + type + body; };
  std::string entry(36, '\0');
  entry[9] = 1;
  std::string far("\x7F\xFF\xFF\xF0" "free", 8);
  CHECK_EQ(play(box("ftyp", "M4A 0000") + box("moov", box("stbl", box("stsd", std::string(8, '\0') + box("mp4a", entry))) + box("free", "") + far), "mp4").frames, 0);
  // Two songs back to back in one Ogg stream, as Icecast sends them.
  std::string a = read_file(TEST_DATA "/tone.ogg"), b = read_file(TEST_DATA "/tone.oga", 1 << 22), c = read_file(TEST_DATA "/tone.opus");
  Got g = play(a + b + c, "ogg");
  CHECK_EQ(g.codec, std::string("Opus"));
  CHECK_EQ(g.title, std::string("Test - Tone"));
  CHECK(g.frames > 260000);
  // Comments without "=" are passed over
  g = play(opus({"TITLE", "artist", "title=Right"}), "ogg");
  CHECK_EQ(g.title, std::string("Right"));
  CHECK_EQ(g.frames, 960);
  CHECK_EQ(play("<html>not audio at all</html>", "text/html").frames, 0);
}
