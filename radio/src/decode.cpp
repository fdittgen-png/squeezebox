#include "decode.h"

#include <algorithm>
#include <cstring>

extern "C" {
#include "libavcodec/avcodec.h"
#include "libavutil/channel_layout.h"
}
#include "ivorbiscodec.h"
#include "mad.h"
#include "opus.h"
#include "opus_multistream.h"

#define DR_FLAC_IMPLEMENTATION
#define DR_FLAC_NO_STDIO
#define DR_FLAC_NO_OGG
#include "dr_flac.h"

namespace {
// Bytes with look-ahead on top of a source.
class Reader {
 public:
  explicit Reader(ByteSource& s) : s_(s) {}
  bool need(size_t n) {  // make n bytes visible
    while (b_.size() - p_ < n) {
      if (eof_) return false;
      if (p_ > 65536) { b_.erase(b_.begin(), b_.begin() + p_); p_ = 0; }
      size_t o = b_.size();
      b_.resize(o + 4096);
      int r = s_.read(&b_[o], 4096);
      b_.resize(o + std::max(r, 0));
      if (r <= 0) eof_ = true;
    }
    return true;
  }
  const uint8_t* data() const { return b_.data() + p_; }
  size_t size() const { return b_.size() - p_; }
  void skip(size_t n) { p_ += std::min(n, size()); }
  bool discard(uint64_t n) {
    while (n) {
      if (!size() && !need(1)) return false;
      size_t k = (size_t)std::min<uint64_t>(n, size());
      p_ += k;
      n -= k;
    }
    return true;
  }
  int read(uint8_t* o, int n) {
    if (!size() && !need(1)) return 0;
    int k = (int)std::min<size_t>(n, size());
    memcpy(o, data(), k);
    p_ += k;
    return k;
  }
  bool eof() const { return eof_; }

 private:
  ByteSource& s_;
  std::vector<uint8_t> b_;
  size_t p_ = 0;
  bool eof_ = false;
};

uint32_t be(const uint8_t* p, int n) { uint32_t v = 0; while (n--) v = v << 8 | *p++; return v; }
size_t id3_size(const uint8_t* p) {
  return 10 + ((p[6] & 127) << 21 | (p[7] & 127) << 14 | (p[8] & 127) << 7 | (p[9] & 127)) + (p[5] & 16 ? 10 : 0);
}
void push16(PcmBlock& o, const int16_t* s, int frames, int ch) {
  size_t at = o.lr.size();
  o.lr.resize(at + frames * 2);
  int32_t* d = &o.lr[at];
  if (ch == 1) for (int i = 0; i < frames; i++, d += 2) d[0] = d[1] = s[i] * 4096;
  else for (int i = 0; i < frames; i++, d += 2, s += ch) { d[0] = s[0] * 4096; d[1] = s[1] * 4096; }
}

// ---- MP3 ----
class Mp3 : public Decoder {
 public:
  explicit Mp3(ByteSource& s) : r_(s) {
    codec = "MP3";
    mad_stream_init(&st_);
    mad_frame_init(&fr_);
    mad_synth_init(&sy_);
  }
  ~Mp3() override {
    mad_synth_finish(&sy_);
    mad_frame_finish(&fr_);
    mad_stream_finish(&st_);
  }
  bool decode(PcmBlock& o) override {
    for (int bad = 0; bad < 4000;) {
      if (!st_.buffer || st_.error == MAD_ERROR_BUFLEN) {
        size_t keep = st_.next_frame ? st_.bufend - st_.next_frame : 0;
        if (keep >= sizeof buf_ - MAD_BUFFER_GUARD - 1) keep = 0;
        if (keep) memmove(buf_, st_.next_frame, keep);
        int n = 0;
        if (!last_) n = r_.read(buf_ + keep, (int)(sizeof buf_ - MAD_BUFFER_GUARD - keep));
        if (n <= 0) {
          if (last_) return false;
          last_ = true;  // the decoder needs a few zero bytes to finish the final frame
          memset(buf_ + keep, 0, MAD_BUFFER_GUARD);
          n = MAD_BUFFER_GUARD;
        }
        mad_stream_buffer(&st_, buf_, keep + n);
        st_.error = MAD_ERROR_NONE;
      }
      if (mad_frame_decode(&fr_, &st_)) {
        if (st_.error == MAD_ERROR_BUFLEN) continue;
        if (!MAD_RECOVERABLE(st_.error)) return false;
        size_t left = st_.bufend - st_.this_frame;
        if (left > 10 && !memcmp(st_.this_frame, "ID3", 3)) mad_stream_skip(&st_, std::min(left, id3_size(st_.this_frame)));
        bad++;
        continue;
      }
      if (fr_.header.bitrate) {
        avg_ = avg_ ? avg_ + ((int)(fr_.header.bitrate / 100) - avg_) / 16 : fr_.header.bitrate / 100;
        bitrate = (avg_ + 5) / 10;
      }
      mad_synth_frame(&sy_, &fr_);
      o.rate = sy_.pcm.samplerate;
      size_t at = o.lr.size();
      o.lr.resize(at + sy_.pcm.length * 2);
      int32_t* d = &o.lr[at];
      const mad_fixed_t *l = sy_.pcm.samples[0], *r = sy_.pcm.samples[sy_.pcm.channels > 1];
      for (int i = 0; i < sy_.pcm.length; i++) { *d++ = *l++ >> 1; *d++ = *r++ >> 1; }
      return true;
    }
    return false;
  }

 private:
  Reader r_;
  mad_stream st_;
  mad_frame fr_;
  mad_synth sy_;
  uint8_t buf_[8192 + MAD_BUFFER_GUARD];
  bool last_ = false;
  int avg_ = 0;
};

// ---- AAC, HE-AAC ----
struct Bits {  // most significant bit first; zeros after the end
  const uint8_t* p;
  size_t n, i = 0;
  uint32_t get(int k) { uint32_t v = 0; while (k--) { v = v << 1 | (i < n * 8 ? p[i / 8] >> (7 - i % 8) & 1 : 0); i++; } return v; }
  bool over() const { return i > n * 8; }
};
struct AscInfo { int type = 0; bool sbr = false, ps = false, ok = false; };
// AudioSpecificConfig: moves b to its end. Extensions that are signalled backwards compatibly are left to the decoder.
AscInfo read_asc(Bits& b) {
  AscInfo a;
  auto type = [&] { int t = b.get(5); return t == 31 ? 32 + (int)b.get(6) : t; };
  auto rate = [&] { if (b.get(4) == 15) b.get(24); };
  a.type = type();
  rate();
  int ch = b.get(4);
  if (a.type == 5 || a.type == 29) { a.sbr = true; a.ps = a.type == 29; rate(); a.type = type(); }
  if (a.type != 1 && a.type != 2 && a.type != 4) return a;
  b.get(1);
  if (b.get(1)) b.get(14);
  bool ext = b.get(1);
  if (!ch) {  // program config element
    b.get(10);
    int f = b.get(4), s = b.get(4), k = b.get(4), l = b.get(2), d = b.get(3), c = b.get(4);
    if (b.get(1)) b.get(4);
    if (b.get(1)) b.get(4);
    if (b.get(1)) b.get(3);
    for (int i = 0; i < f + s + k + c; i++) b.get(5);
    for (int i = 0; i < l + d; i++) b.get(4);
    while (b.i % 8 && !b.over()) b.get(1);
    for (int i = b.get(8); i > 0 && !b.over(); i--) b.get(8);
  }
  if (ext) b.get(1);
  a.ok = !b.over();
  return a;
}

class Aac : public Decoder {
 public:
  enum Kind { Adts, Latm, Raw };
  Aac(Reader* r, Kind k, const std::vector<uint8_t>& asc = {}) : r_(r), kind_(k) {
    codec = "AAC";
    av_log_set_level(AV_LOG_QUIET);
    pkt_ = av_packet_alloc();
    fr_ = av_frame_alloc();
    if (k == Adts || !asc.empty()) open(asc);
  }
  ~Aac() override {
    avcodec_free_context(&c_);
    av_packet_free(&pkt_);
    av_frame_free(&fr_);
  }
  // One access unit, for ADTS with its header. What comes out is appended.
  void unit(const uint8_t* p, size_t n, PcmBlock& o) {
    if (!c_ || !n) return;
    buf_.assign(p, p + n);
    buf_.resize(n + AV_INPUT_BUFFER_PADDING_SIZE);
    pkt_->data = buf_.data();
    pkt_->size = (int)n;
    if (avcodec_send_packet(c_, pkt_) < 0) { bad_++; return; }
    while (avcodec_receive_frame(c_, fr_) >= 0) {
      if (fr_->format != AV_SAMPLE_FMT_S32P || fr_->sample_rate <= 0 || fr_->nb_samples <= 0) continue;
      bad_ = 0;
      o.rate = fr_->sample_rate;
      codec = c_->profile == AV_PROFILE_AAC_HE || c_->profile == AV_PROFILE_AAC_HE_V2 ? "HE-AAC" : "AAC";
      int now = (int)((int64_t)n * 8 * fr_->sample_rate / fr_->nb_samples / 100);
      avg_ = avg_ ? avg_ + (now - avg_) / 32 : now;
      bitrate = (avg_ + 5) / 10;
      mix(o);
    }
  }
  bool decode(PcmBlock& o) override {
    while (bad_ < 500) {
      size_t at = o.lr.size();
      const int head = kind_ == Adts ? 7 : 3;
      if (!r_->need(head)) return false;
      const uint8_t* p = r_->data();
      // HLS and some servers put ID3 tags between frames.
      if (!memcmp(p, "ID3", 3) && r_->need(10)) { r_->discard(id3_size(r_->data())); continue; }
      size_t n = length(p);
      if (!n) { lost(); continue; }
      // Something that looks like a header can be found within the sound: until one has worked, the next must follow.
      if (!synced_ && r_->need(n + head) && !length(r_->data() + n)) { lost(); continue; }
      if (!r_->need(n)) return false;
      synced_ = true;
      if (kind_ == Adts) unit(r_->data(), n, o); else loas(r_->data() + 3, n - 3, o);
      r_->skip(n);
      if (o.lr.size() > at) return true;
    }
    return false;
  }
  bool ok() const { return c_; }
  std::unique_ptr<Reader> own;

 private:
  void open(const std::vector<uint8_t>& asc) {
    avcodec_free_context(&c_);
    const AVCodec* d = avcodec_find_decoder_by_name("aac_fixed");
    if (!d || !(c_ = avcodec_alloc_context3(d))) return;
    c_->thread_count = 1;
    if (!asc.empty()) {
      c_->extradata = (uint8_t*)av_mallocz(asc.size() + AV_INPUT_BUFFER_PADDING_SIZE);
      if (c_->extradata) { memcpy(c_->extradata, asc.data(), asc.size()); c_->extradata_size = (int)asc.size(); }
    }
    if (avcodec_open2(c_, d, nullptr) < 0) avcodec_free_context(&c_);
  }
  size_t length(const uint8_t* p) const {  // of the whole frame, 0 when none starts here
    if (kind_ == Adts) {
      size_t n = (p[3] & 3) << 11 | p[4] << 3 | p[5] >> 5;
      return p[0] == 0xFF && (p[1] & 0xF6) == 0xF0 && (p[2] >> 2 & 15) < 13 && n > 7 ? n : 0;
    }
    return p[0] == 0x56 && (p[1] & 0xE0) == 0xE0 ? 3 + ((p[1] & 31) << 8 | p[2]) : 0;
  }
  void lost() { synced_ = false; r_->skip(1); if (++junk_ % 256 == 0) bad_++; }
  // AudioMuxElement with one program and one layer, which is all that broadcasters use
  void loas(const uint8_t* p, size_t n, PcmBlock& o) {
    Bits b{p, n};
    if (!b.get(1)) {
      bool v1 = b.get(1);
      if (v1 && b.get(1)) { bad_++; return; }
      auto value = [&] { uint32_t v = 0; for (int k = b.get(2) + 1; k > 0; k--) v = v << 8 | b.get(8); return v; };
      if (v1) value();
      b.get(1);
      frames_ = b.get(6) + 1;
      if (b.get(4) || b.get(3)) { bad_++; return; }
      size_t len = v1 ? value() : 0, from = b.i;
      AscInfo a = read_asc(b);
      if (!a.ok || b.i - from > 512 || (v1 && b.i - from > len)) { bad_++; return; }
      if (v1) b.i = from + len; else len = b.i - from;
      if (len > 512) { bad_++; return; }
      std::vector<uint8_t> asc((len + 7) / 8);
      Bits c{p, n, from};
      for (size_t i = 0; i < len; i++) asc[i / 8] |= c.get(1) << (7 - i % 8);
      if (b.get(3)) { bad_++; return; }  // frame lengths in another form
      b.get(8);
      if (b.get(1)) { if (v1) value(); else while (!b.over()) { bool more = b.get(1); b.get(8); if (!more) break; } }
      if (b.get(1)) b.get(8);
      if (asc != asc_ || !c_) { asc_ = asc; open(asc); }
    }
    std::vector<uint8_t> u;
    for (int f = 0; c_ && f < frames_ && !b.over(); f++) {
      size_t len = 0;
      for (uint32_t t = 255; t == 255 && !b.over();) len += t = b.get(8);
      if (b.i + len * 8 > n * 8) { bad_++; return; }
      u.resize(len);
      for (auto& x : u) x = b.get(8);
      unit(u.data(), u.size(), o);
    }
  }
  // Two channels out of any number. Full scale is 2^29 here, see ffmpeg-build.sh.
  void mix(PcmBlock& o) {
    int ch = std::min(fr_->ch_layout.nb_channels, 8), n = fr_->nb_samples;
    size_t at = o.lr.size();
    o.lr.resize(at + n * 2);
    int32_t* d = &o.lr[at];
    auto in = [&](int c) { return (const int32_t*)fr_->extended_data[c]; };
    if (ch <= 2) {
      const int32_t *l = in(0), *r = in(ch - 1);
      for (int i = 0; i < n; i++) { *d++ = l[i] >> 2; *d++ = r[i] >> 2; }
      return;
    }
    int l[8], r[8];  // in 1/256, and 3 dB less in the end; the limiter takes care of the rare peak above full scale
    for (int c = 0; c < ch; c++) {
      l[c] = r[c] = 0;
      switch (av_channel_layout_channel_from_index(&fr_->ch_layout, c)) {
        case AV_CHAN_FRONT_LEFT: l[c] = 256; break;
        case AV_CHAN_FRONT_RIGHT: r[c] = 256; break;
        case AV_CHAN_FRONT_CENTER: case AV_CHAN_BACK_CENTER: l[c] = r[c] = 181; break;
        case AV_CHAN_LOW_FREQUENCY: break;
        case AV_CHAN_BACK_LEFT: case AV_CHAN_SIDE_LEFT: case AV_CHAN_FRONT_LEFT_OF_CENTER: l[c] = 181; break;
        case AV_CHAN_BACK_RIGHT: case AV_CHAN_SIDE_RIGHT: case AV_CHAN_FRONT_RIGHT_OF_CENTER: r[c] = 181; break;
        default: break;
      }
    }
    for (int i = 0; i < n; i++) {
      int64_t a = 0, b = 0;
      for (int c = 0; c < ch; c++) { int32_t v = in(c)[i] >> 2; a += (int64_t)v * l[c]; b += (int64_t)v * r[c]; }
      *d++ = (int32_t)(a / 362);
      *d++ = (int32_t)(b / 362);
    }
  }
  Reader* r_;
  Kind kind_;
  AVCodecContext* c_ = nullptr;
  AVPacket* pkt_ = nullptr;
  AVFrame* fr_ = nullptr;
  std::vector<uint8_t> buf_, asc_;
  int bad_ = 0, junk_ = 0, avg_ = 0, frames_ = 1;
  bool synced_ = false;
};

// ---- MP4: a file with its index first, or fragments as in HLS ----
class Mp4 : public Decoder {
 public:
  explicit Mp4(ByteSource& s) : r_(s) { codec = "AAC"; }
  bool decode(PcmBlock& o) override {
    for (;;) {
      if (in_mdat_) {
        if (next_ >= sizes_.size()) { in_mdat_ = false; if (!r_.discard(mdat_left_)) return false; continue; }
        uint32_t skip = 0, n = sizes_[next_];
        if (next_ < skips_.size()) skip = skips_[next_];
        next_++;
        if ((uint64_t)n + skip > mdat_left_ || n > (1 << 20)) return false;
        if (!r_.discard(skip) || !r_.need(n)) return false;
        size_t at = o.lr.size();
        aac_->unit(r_.data(), n, o);
        r_.skip(n);
        mdat_left_ -= n + skip;
        if (o.lr.size() == at) continue;
        codec = aac_->codec;
        bitrate = aac_->bitrate;
        return true;
      }
      if (!r_.need(8)) return false;
      uint64_t sz = be(r_.data(), 4);
      std::string type((const char*)r_.data() + 4, 4);
      size_t hd = 8;
      if (sz == 1) { if (!r_.need(16)) return false; sz = (uint64_t)be(r_.data() + 8, 4) << 32 | be(r_.data() + 12, 4); hd = 16; }
      if (sz == 0) sz = ~0ull >> 1;
      if (sz < hd) return false;
      r_.skip(hd);
      pos_ += hd;
      sz -= hd;
      if (type == "moov" || type == "moof") {
        if (sz > (8 << 20) || !r_.need((size_t)sz)) return false;
        if (type == "moof") { sizes_.clear(); skips_.clear(); }
        std::vector<uint32_t> co;
        boxes(r_.data(), (size_t)sz, co);
        if (type == "moov") { layout(co); if (!aac_ || !aac_->ok()) return false; }
        next_ = 0;
        r_.skip((size_t)sz);
        pos_ += sz;
      } else if (type == "mdat" && aac_ && !sizes_.empty()) {
        in_mdat_ = true;
        mdat_left_ = sz;
        if (!chunk_.empty() && chunk_[0] > pos_ && chunk_[0] - pos_ < sz) {  // samples start later in the box
          r_.discard(chunk_[0] - pos_);
          mdat_left_ -= chunk_[0] - pos_;
        }
        chunk_.clear();
        pos_ += sz;
      } else {
        if (type == "mdat") logf("mp4: the index is at the end of the file, cannot stream it");
        if (type == "mdat" || !r_.discard(sz)) return false;
        pos_ += sz;
      }
    }
  }

 private:
  // Walk the boxes that matter and collect sample sizes and the decoder configuration.
  void boxes(const uint8_t* p, size_t n, std::vector<uint32_t>& co) {
    while (n >= 8) {
      size_t sz = be(p, 4);
      if (sz < 8 || sz > n) return;
      std::string t((const char*)p + 4, 4);
      const uint8_t* q = p + 8;
      size_t m = sz - 8;
      if (t == "trak" || t == "mdia" || t == "minf" || t == "stbl" || t == "traf") {
        if (t == "trak") { audio_ = false; }
        boxes(q, m, co);
      } else if (t == "hdlr" && m >= 12) audio_ = !memcmp(q + 8, "soun", 4);
      else if (t == "stsd" && audio_ && m >= 16) boxes(q + 8, m - 8, co);
      else if (t == "mp4a" && m > 28) {
        size_t head = be(q + 8, 2) == 1 ? 44 : 28;  // version 1 has 16 bytes more
        if (m > head) boxes(q + head, m - head, co);
      }
      else if (t == "esds" && m > 4) esds(q + 4, m - 4);
      else if (t == "stsz" && audio_ && m >= 12) {
        uint32_t fixed = be(q + 4, 4), c = be(q + 8, 4);
        sizes_.clear();
        for (uint32_t i = 0; i < c && (fixed || 12 + 4 * (i + 1) <= m) && i < 4000000; i++) sizes_.push_back(fixed ? fixed : be(q + 12 + 4 * i, 4));
      } else if (t == "stsc" && audio_ && m >= 8) {
        stsc_.clear();
        for (uint32_t i = 0, c = be(q + 4, 4); i < c && 8 + 12 * (i + 1) <= m; i++) stsc_.push_back({be(q + 8 + 12 * i, 4), be(q + 12 + 12 * i, 4)});
      } else if (t == "stco" && audio_ && m >= 8) {
        co.clear();
        for (uint32_t i = 0, c = be(q + 4, 4); i < c && 8 + 4 * (i + 1) <= m; i++) co.push_back(be(q + 8 + 4 * i, 4));
      } else if (t == "tfhd" && m >= 8) {
        uint32_t f = be(q, 4) & 0xFFFFFF;
        size_t o = 8 + (f & 1 ? 8 : 0) + (f & 2 ? 4 : 0) + (f & 8 ? 4 : 0);
        def_ = f & 16 && o + 4 <= m ? be(q + o, 4) : trex_;
      } else if (t == "mvex") boxes(q, m, co);
      else if (t == "trex" && m >= 20) trex_ = be(q + 16, 4);
      else if (t == "trun" && m >= 8) {
        uint32_t f = be(q, 4) & 0xFFFFFF, c = be(q + 4, 4);
        size_t o = 8 + (f & 1 ? 4 : 0) + (f & 4 ? 4 : 0);
        size_t each = (f & 0x100 ? 4 : 0) + (f & 0x200 ? 4 : 0) + (f & 0x400 ? 4 : 0) + (f & 0x800 ? 4 : 0);
        for (uint32_t i = 0; i < c && o + each <= m && i < 100000; i++, o += each)
          sizes_.push_back(f & 0x200 ? be(q + o + (f & 0x100 ? 4 : 0), 4) : def_);
      }
      p += sz;
      n -= sz;
    }
  }
  void esds(const uint8_t* p, size_t n) {
    // Nested descriptors: ES (3) > DecoderConfig (4) > DecoderSpecificInfo (5) = AudioSpecificConfig
    size_t i = 0;
    while (i + 2 <= n) {
      int tag = p[i++];
      size_t len = 0;
      for (int k = 0; k < 4 && i < n; k++) { uint8_t c = p[i++]; len = len << 7 | (c & 127); if (!(c & 128)) break; }
      if (tag == 3) { if (i + 3 > n) return; uint8_t f = p[i + 2]; i += 3 + (f & 128 ? 2 : 0) + (f & 32 ? 2 : 0); if (f & 64 && i < n) i += 1 + p[i]; }
      else if (tag == 4) i += 13;
      else if (tag == 5) {
        if (len && i + len <= n) aac_.reset(new Aac(&r_, Aac::Raw, std::vector<uint8_t>(p + i, p + i + len)));
        return;
      } else i += len;
    }
  }
  // Video or other tracks may be interleaved: compute how many bytes to skip before each sample.
  void layout(const std::vector<uint32_t>& co) {
    chunk_ = co;
    skips_.clear();
    if (co.size() < 2 || stsc_.empty()) return;
    skips_.assign(sizes_.size(), 0);
    size_t s = 0, e = 0;
    uint64_t end = co[0];
    for (size_t c = 0; c < co.size() && s < sizes_.size(); c++) {
      while (e + 1 < stsc_.size() && stsc_[e + 1].first <= c + 1) e++;
      if (co[c] < end) { skips_.clear(); return; }
      skips_[s] = (uint32_t)(co[c] - end);
      end = co[c];
      for (uint32_t k = 0; k < stsc_[e].second && s < sizes_.size(); k++) end += sizes_[s++];
    }
  }
  Reader r_;
  std::unique_ptr<Aac> aac_;
  std::vector<uint32_t> sizes_, skips_, chunk_;
  std::vector<std::pair<uint32_t, uint32_t>> stsc_;
  size_t next_ = 0;
  uint64_t pos_ = 0, mdat_left_ = 0;
  uint32_t def_ = 0, trex_ = 0;
  bool in_mdat_ = false, audio_ = true;
};

// ---- FLAC ----
class Flac : public Decoder {
 public:
  explicit Flac(ByteSource& s) : s_(s) {
    codec = "FLAC";
    f_ = drflac_open_relaxed(rd, sk, tl, drflac_container_native, this, nullptr);
  }
  ~Flac() override { if (f_) drflac_close(f_); }
  bool decode(PcmBlock& o) override {
    if (!f_) return false;
    int ch = f_->channels;
    tmp_.resize(1152 * ch);
    int n = (int)drflac_read_pcm_frames_s32(f_, 1152, tmp_.data());
    if (n <= 0) return false;
    o.rate = f_->sampleRate;
    int64_t now = f_->currentPCMFrame;
    if (now > 0 && pos_ > 200000) bitrate = (int)(pos_ * 8 * f_->sampleRate / now / 1000);
    size_t at = o.lr.size();
    o.lr.resize(at + n * 2);
    int32_t* d = &o.lr[at];
    const int32_t* s = tmp_.data();
    for (int i = 0; i < n; i++, s += ch) { *d++ = s[0] >> 4; *d++ = s[ch > 1] >> 4; }
    return true;
  }

 private:
  static size_t rd(void* u, void* b, size_t n) {
    auto* t = (Flac*)u;
    size_t got = 0;
    while (got < n) {
      int r = t->s_.read((uint8_t*)b + got, (int)(n - got));
      if (r <= 0) break;
      got += r;
    }
    t->pos_ += got;
    return got;
  }
  static drflac_bool32 sk(void* u, int off, drflac_seek_origin o) {
    auto* t = (Flac*)u;
    int64_t skip = o == DRFLAC_SEEK_CUR ? off : off - t->pos_;
    if (skip < 0 || o == DRFLAC_SEEK_END) return 0;
    uint8_t b[1024];
    while (skip > 0) {
      size_t r = rd(u, b, (size_t)std::min<int64_t>(skip, sizeof b));
      if (!r) return 0;
      skip -= r;
    }
    return 1;
  }
  static drflac_bool32 tl(void* u, drflac_int64* c) { *c = ((Flac*)u)->pos_; return 1; }
  ByteSource& s_;
  drflac* f_ = nullptr;
  int64_t pos_ = 0;
  std::vector<int32_t> tmp_;
};

// ---- Ogg: Vorbis, Opus and FLAC, including chained streams where every song is a new logical stream ----
class Ogg : public Decoder {
 public:
  explicit Ogg(ByteSource& s) : r_(s) { ogg_sync_init(&oy_); codec = "Ogg"; }
  ~Ogg() override {
    close_stream();
    ogg_sync_clear(&oy_);
  }
  bool decode(PcmBlock& o) override {
    size_t at = o.lr.size();
    for (;;) {
      if (type_ == FlacT) {
        // The FLAC decoder pulls its own packets until the logical stream ends.
        if (flac_->decode(o)) { codec = "FLAC"; bitrate = flac_->bitrate; return true; }
        close_stream();
        if (done_) return false;
        continue;
      }
      if (type_ == Vorbis && vorbis_out(o)) return true;
      ogg_packet p;
      if (!packet(p)) return false;
      handle(p, o);
      if (o.lr.size() > at) return true;
    }
  }

 private:
  enum T { None, Vorbis, Opus, FlacT };
  struct FlacSource : ByteSource {
    Ogg* o;
    std::vector<uint8_t> b;
    size_t p = 0;
    int read(uint8_t* d, int n) override {
      while (p >= b.size()) {
        ogg_packet k;
        if (!o->packet(k, true)) return 0;
        b.assign(k.packet, k.packet + k.bytes);
        p = 0;
      }
      int k = (int)std::min<size_t>(n, b.size() - p);
      memcpy(d, &b[p], k);
      p += k;
      return k;
    }
  };

  bool page() {
    for (;;) {
      int r = ogg_sync_pageout(&oy_, &og_);
      if (r > 0) return true;
      if (r < 0) continue;
      char* b = ogg_sync_buffer(&oy_, 4096);
      int n = r_.read((uint8_t*)b, 4096);
      if (n <= 0) { done_ = true; return false; }
      ogg_sync_wrote(&oy_, n);
      if ((bytes_ += n) > 1 << 20 && type_ == None) { done_ = true; return false; }
    }
  }
  // Next packet of the current logical stream. With `same`, stops at the start of the next one.
  bool packet(ogg_packet& p, bool same = false) {
    for (;;) {
      if (open_) {
        int r = ogg_stream_packetout(&os_, &p);
        if (r > 0) return true;
        if (r < 0) continue;
      }
      if (held_) held_ = false;
      else if (!page()) return false;
      if (ogg_page_bos(&og_)) {
        // Take the first stream of a chain link; ignore others that start alongside it (cover art, video).
        if (open_ && same) { held_ = true; return false; }
        if (open_ && fresh_) continue;
        close_stream();
        ogg_stream_init(&os_, ogg_page_serialno(&og_));
        open_ = fresh_ = true;
      } else fresh_ = false;
      if (open_ && ogg_page_serialno(&og_) == os_.serialno) ogg_stream_pagein(&os_, &og_);
    }
  }
  void close_stream() {
    if (vd_) { vorbis_block_clear(&vb_); vorbis_dsp_clear(&vdsp_); vd_ = false; }
    if (type_ == Vorbis) { vorbis_comment_clear(&vc_); vorbis_info_clear(&vi_); }
    if (od_) { opus_multistream_decoder_destroy(od_); od_ = nullptr; }
    flac_.reset();
    if (open_) ogg_stream_clear(&os_);
    open_ = false;
    type_ = None;
    n_ = 0;
  }
  void comments(const uint8_t* p, size_t n) {
    if (n < 4) return;
    auto le = [&](size_t o) { return (size_t)(p[o] | p[o + 1] << 8 | p[o + 2] << 16 | (uint32_t)p[o + 3] << 24); };
    size_t o = 4 + le(0);
    if (o + 4 > n || o < 4) return;
    size_t c = le(o);
    o += 4;
    std::string artist, t;
    while (c-- && o + 4 <= n) {
      size_t l = le(o);
      o += 4;
      if (l > n - o) break;
      std::string s((const char*)p + o, l), k = lower(s.substr(0, s.find('=')));
      o += l;
      if (k.size() == s.size()) continue;  // no "=": not a comment
      if (k == "title") t = s.substr(6);
      if (k == "artist") artist = s.substr(7);
    }
    if (!t.empty()) title = artist.empty() ? t : artist + " - " + t;
  }
  void handle(ogg_packet& p, PcmBlock& o) {
    n_++;
    if (n_ == 1) {
      if (p.bytes >= 7 && !memcmp(p.packet, "\1vorbis", 7)) {
        type_ = Vorbis;
        codec = "Vorbis";
        vorbis_info_init(&vi_);
        vorbis_comment_init(&vc_);
        vorbis_synthesis_headerin(&vi_, &vc_, &p);
      } else if (p.bytes >= 19 && !memcmp(p.packet, "OpusHead", 8)) {
        const uint8_t* h = p.packet;
        type_ = Opus;
        codec = "Opus";
        och_ = h[9];
        skip_ = h[10] | h[11] << 8;
        ogain_ = (int16_t)(h[16] | h[17] << 8);
        uint8_t map[2] = {0, 1};
        int streams = 1, coupled = och_ > 1, err = 0;
        const uint8_t* m = map;
        if (h[18] && p.bytes >= 21 + och_) { streams = h[19]; coupled = h[20]; m = h + 21; }
        od_ = opus_multistream_decoder_create(48000, och_, streams, coupled, m, &err);
        if (!od_) type_ = None;
        else opus_multistream_decoder_ctl(od_, OPUS_SET_GAIN(ogain_));
      } else if (p.bytes >= 13 + 38 && !memcmp(p.packet, "\177FLAC", 5)) {
        type_ = FlacT;
        fs_.o = this;
        fs_.p = 0;
        fs_.b.assign(p.packet + 9, p.packet + p.bytes);  // "fLaC" and the first metadata block
        flac_.reset(new Flac(fs_));
      }
      return;
    }
    if (type_ == Vorbis) {
      if (n_ <= 3) {
        vorbis_synthesis_headerin(&vi_, &vc_, &p);
        if (n_ == 2 && p.bytes > 7) comments(p.packet + 7, p.bytes - 7);
        if (n_ == 3) {
          if (vi_.rate > 0 && vorbis_synthesis_init(&vdsp_, &vi_) == 0) { vorbis_block_init(&vdsp_, &vb_); vd_ = true; }
          bitrate = (int)(vi_.bitrate_nominal / 1000);
        }
      } else if (vd_ && vorbis_synthesis(&vb_, &p) == 0) {
        vorbis_synthesis_blockin(&vdsp_, &vb_);
        vorbis_out(o);
      }
    } else if (type_ == Opus && od_) {
      if (n_ == 2) { if (p.bytes > 8) comments(p.packet + 8, p.bytes - 8); return; }
      pcm_.resize(5760 * och_);
      int f = opus_multistream_decode(od_, p.packet, (opus_int32)p.bytes, pcm_.data(), 5760, 0);
      if (f <= 0) return;
      obytes_ += p.bytes;
      oframes_ += f;
      if (oframes_ > 96000) { bitrate = (int)(obytes_ * 8 * 48 / oframes_); obytes_ /= 2; oframes_ /= 2; }
      int s = std::min(f, skip_);
      skip_ -= s;
      o.rate = 48000;
      push16(o, pcm_.data() + s * och_, f - s, och_);
    }
  }
  bool vorbis_out(PcmBlock& o) {
    ogg_int32_t** pcm;
    int n;
    if (!vd_ || (n = vorbis_synthesis_pcmout(&vdsp_, &pcm)) <= 0) return false;
    size_t at = o.lr.size();
    o.lr.resize(at + n * 2);
    int32_t* d = &o.lr[at];
    const ogg_int32_t *l = pcm[0], *r = pcm[vi_.channels > 1];
    for (int i = 0; i < n; i++) { *d++ = l[i] * 8; *d++ = r[i] * 8; }  // Tremor's full scale is 2^24
    o.rate = (int)vi_.rate;
    vorbis_synthesis_read(&vdsp_, n);
    return true;
  }

  Reader r_;
  ogg_sync_state oy_;
  ogg_stream_state os_;
  ogg_page og_;
  bool open_ = false, held_ = false, fresh_ = false, done_ = false, vd_ = false;
  T type_ = None;
  int n_ = 0, och_ = 2, skip_ = 0, ogain_ = 0;
  int64_t bytes_ = 0, obytes_ = 0, oframes_ = 0;
  vorbis_info vi_;
  vorbis_comment vc_;
  vorbis_dsp_state vdsp_;
  vorbis_block vb_;
  OpusMSDecoder* od_ = nullptr;
  std::vector<opus_int16> pcm_;
  FlacSource fs_;
  std::unique_ptr<Flac> flac_;
};

// ---- PCM ----
class Raw : public Decoder {
 public:
  Raw(ByteSource& s, const RawPcm& f) : r_(s), f_(f) { init(); }
  bool decode(PcmBlock& o) override {
    int bps = f_.bits / 8, fr = bps * f_.channels;
    if (!r_.need(fr)) return false;
    int n = (int)std::min<size_t>(r_.size() / fr, 1152);
    o.rate = f_.rate;
    size_t at = o.lr.size();
    o.lr.resize(at + n * 2);
    int32_t* d = &o.lr[at];
    const uint8_t* p = r_.data();
    for (int i = 0; i < n; i++, p += fr)
      for (int c = 0; c < 2; c++) {
        const uint8_t* q = p + (c && f_.channels > 1 ? bps : 0);
        uint32_t v = 0;
        for (int k = 0; k < bps; k++) v |= (uint32_t)q[f_.big_endian ? k : bps - 1 - k] << (24 - 8 * k);
        if (bps == 1) v ^= 0x80000000u;
        *d++ = (int32_t)v >> 4;
      }
    r_.skip((size_t)n * fr);
    return true;
  }
  Reader r_;
  RawPcm f_;

 private:
  void init() { codec = "PCM"; bitrate = f_.rate * f_.bits * f_.channels / 1000; }
};
class Wav : public Decoder {
 public:
  explicit Wav(ByteSource& s) {
    raw_.reset(new Raw(s, RawPcm()));
    codec = "WAV";
    Reader& r = raw_->r_;
    if (!r.need(12)) { raw_.reset(); return; }
    r.skip(12);
    for (;;) {
      if (!r.need(8)) { raw_.reset(); return; }
      std::string t((const char*)r.data(), 4);
      auto le = [&](int o, int n) { uint32_t v = 0; for (int i = 0; i < n; i++) v |= (uint32_t)r.data()[o + i] << 8 * i; return v; };
      uint32_t n = le(4, 4);
      r.skip(8);
      if (t == "data") break;
      if (t == "fmt " && n >= 16 && n < 200 && r.need(n)) {
        raw_->f_.channels = le(2, 2);
        raw_->f_.rate = le(4, 4);
        raw_->f_.bits = le(14, 2);
        if (raw_->f_.channels < 1 || raw_->f_.channels > 8 || raw_->f_.rate < 4000 || raw_->f_.bits % 8 || raw_->f_.bits > 32 || !raw_->f_.bits) { raw_.reset(); return; }
      }
      if (!r.discard(n + (n & 1))) { raw_.reset(); return; }
    }
    bitrate = raw_->f_.rate * raw_->f_.bits * raw_->f_.channels / 1000;
  }
  bool decode(PcmBlock& o) override { return raw_ && raw_->decode(o); }

 private:
  std::unique_ptr<Raw> raw_;
};

// Looks at the first bytes, then replays them for the real decoder.
class Sniffed : public Decoder, ByteSource {
 public:
  Sniffed(ByteSource& s, const std::string& kind) : s_(s) {
    std::string k = kind;
    uint8_t b[4096];
    // Leave ID3 tags out: FLAC and AAC streams carry them too.
    while (head_.size() < 4096) {
      int r = s.read(b, (int)(4096 - head_.size()));
      if (r <= 0) break;
      head_.insert(head_.end(), b, b + r);
      if (head_.size() >= 10 && !memcmp(head_.data(), "ID3", 3)) {
        size_t n = id3_size(head_.data());
        if (n > (16 << 20)) break;
        while (head_.size() < n) {
          r = s.read(b, (int)std::min<size_t>(sizeof b, n - head_.size()));
          if (r <= 0) break;
          head_.insert(head_.end(), b, b + r);
        }
        head_.erase(head_.begin(), head_.begin() + std::min(n, head_.size()));
      }
    }
    std::string seen = sniff();
    if (!seen.empty()) k = seen;
    if (k == "mp3") d_.reset(new Mp3(*this));
    else if (k == "ogg") d_.reset(new Ogg(*this));
    else if (k == "flac") d_.reset(new Flac(*this));
    else if (k == "wav") d_.reset(new Wav(*this));
    else if (k == "mp4") d_.reset(new Mp4(*this));
    else if (k == "aac" || k == "latm") {
      std::unique_ptr<Reader> r(new Reader(*this));
      auto* a = new Aac(r.get(), k == "aac" ? Aac::Adts : Aac::Latm);
      a->own = std::move(r);
      d_.reset(a);
    }
    if (d_) codec = d_->codec;
  }
  bool decode(PcmBlock& o) override {
    if (!d_ || !d_->decode(o)) return false;
    if (codec != d_->codec) codec = d_->codec;
    bitrate = d_->bitrate;
    if (title != d_->title) title = d_->title;
    return true;
  }
  int read(uint8_t* o, int n) override {
    if (p_ < head_.size()) {
      n = (int)std::min<size_t>(n, head_.size() - p_);
      memcpy(o, &head_[p_], n);
      p_ += n;
      return n;
    }
    return s_.read(o, n);
  }

 private:
  std::string sniff() {
    const uint8_t* b = head_.data();
    size_t n = head_.size();
    if (n < 16) return "";
    if (!memcmp(b, "OggS", 4)) return "ogg";
    if (!memcmp(b, "fLaC", 4)) return "flac";
    if (!memcmp(b, "RIFF", 4) && !memcmp(b + 8, "WAVE", 4)) return "wav";
    if (!memcmp(b + 4, "ftyp", 4) || !memcmp(b + 4, "styp", 4) || !memcmp(b + 4, "moof", 4)) return "mp4";
    // A frame header only counts when the next frame is where it says.
    for (size_t i = 0; i + 7 < n; i++) {
      if (b[i] == 0x56 && (b[i + 1] & 0xE0) == 0xE0) {
        size_t l = 3 + ((b[i + 1] & 31) << 8 | b[i + 2]);
        if (i + l + 1 < n && b[i + l] == 0x56 && (b[i + l + 1] & 0xE0) == 0xE0) return "latm";
      }
      if (b[i] != 0xFF) continue;
      if ((b[i + 1] & 0xF6) == 0xF0) {
        size_t l = (b[i + 3] & 3) << 11 | b[i + 4] << 3 | b[i + 5] >> 5;
        if (l > 7 && i + l + 1 < n && b[i + l] == 0xFF && (b[i + l + 1] & 0xF6) == 0xF0) return "aac";
      } else if ((b[i + 1] & 0xE0) == 0xE0 && (b[i + 1] >> 1 & 3) && (b[i + 1] >> 3 & 3) != 1) {
        size_t l = mpeg_len(b + i);
        if (l && i + l + 1 < n && b[i + l] == 0xFF && (b[i + l + 1] & 0xFE) == (b[i + 1] & 0xFE)) return "mp3";
      }
    }
    return "";
  }
  static size_t mpeg_len(const uint8_t* h) {
    static const int v1[3][15] = {{0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448},
                                  {0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384},
                                  {0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320}};
    static const int v2[2][15] = {{0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256},
                                  {0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160}};
    static const int sr[3] = {44100, 48000, 32000};
    int ver = h[1] >> 3 & 3, layer = 4 - (h[1] >> 1 & 3), bi = h[2] >> 4, si = h[2] >> 2 & 3, pad = h[2] >> 1 & 1;
    if (bi == 0 || bi == 15 || si == 3) return 0;
    int rate = sr[si] >> (ver == 3 ? 0 : ver == 2 ? 1 : 2);
    int br = (ver == 3 ? v1[layer - 1][bi] : v2[layer > 1][bi]) * 1000;
    if (layer == 1) return (size_t)(12 * br / rate + pad) * 4;
    return (size_t)((layer == 3 && ver != 3 ? 72 : 144) * br / rate + pad);
  }
  ByteSource& s_;
  std::vector<uint8_t> head_;
  size_t p_ = 0;
  std::unique_ptr<Decoder> d_;
};
}  // namespace

std::string codec_from_hint(const std::string& hint) {
  std::string h = lower(hint);
  size_t sc = h.find(';');
  if (sc != std::string::npos) h.resize(sc);
  auto has = [&](const char* s) { return h.find(s) != std::string::npos; };
  if (has("mp4a") || has("aac")) return "aac";
  if (has("mp4") || has("m4a")) return "mp4";
  if (has("flac")) return "flac";
  if (has("ogg") || has("opus") || has("vorbis")) return "ogg";
  if (has("wav")) return "wav";
  if (has("mpeg") || has("mp3") || has("mpg")) return "mp3";
  return "";
}
std::unique_ptr<Decoder> make_decoder(ByteSource& s, const std::string& hint) {
  return std::unique_ptr<Decoder>(new Sniffed(s, codec_from_hint(hint)));
}
std::unique_ptr<Decoder> make_pcm_decoder(ByteSource& s, const RawPcm& f) { return std::unique_ptr<Decoder>(new Raw(s, f)); }
