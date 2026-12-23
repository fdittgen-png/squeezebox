#include "media.h"

#include <algorithm>
#include <cmath>
#include <cstring>

#include "dsp.h"

extern "C" {
#include <libavcodec/avcodec.h>
#include <libavformat/avformat.h>
#include <libavutil/channel_layout.h>
#include <libavutil/pixdesc.h>
}

namespace {
std::string ext(const std::string& n) { size_t d = n.rfind('.'); return d == std::string::npos ? "" : lower(n.substr(d + 1)); }
bool one_of(const std::string& e, const char* list) { return !e.empty() && std::string(list).find(" " + e + " ") != std::string::npos; }

struct Input {
  AVFormatContext* f = nullptr;
  ~Input() { avformat_close_input(&f); }
  bool open(const std::string& path, bool whole = false) {  // whole: without what the edit list of an MP4 cuts off
    static std::once_flag quiet;
    std::call_once(quiet, [] { av_log_set_level(AV_LOG_QUIET); });
    // "file:" keeps names with a colon from being taken for an address
    AVDictionary* o = nullptr;
    if (whole) av_dict_set(&o, "ignore_editlist", "1", 0);
    int r = avformat_open_input(&f, ("file:" + path).c_str(), nullptr, &o);
    av_dict_free(&o);
    return r >= 0;
  }
  int audio() const {
    for (unsigned i = 0; i < f->nb_streams; i++) if (f->streams[i]->codecpar->codec_type == AVMEDIA_TYPE_AUDIO) return (int)i;
    return -1;
  }
  std::string tag(const char* k) const {
    AVDictionaryEntry* e = av_dict_get(f->metadata, k, nullptr, 0);
    int a = audio();
    if (!e && a >= 0) e = av_dict_get(f->streams[a]->metadata, k, nullptr, 0);  // Ogg keeps them there
    return e ? trim(to_utf8(e->value)) : "";
  }
};
int number(const std::string& s) { return std::max(0, atoi(s.c_str())); }  // "3/12" is 3

const char* codec_name(AVCodecID id) {
  switch (id) {
    case AV_CODEC_ID_MP3: return "MP3";
    case AV_CODEC_ID_AAC: return "AAC";
    case AV_CODEC_ID_ALAC: return "ALAC";
    case AV_CODEC_ID_FLAC: return "FLAC";
    case AV_CODEC_ID_VORBIS: return "Vorbis";
    case AV_CODEC_ID_OPUS: return "Opus";
    case AV_CODEC_ID_APE: return "Monkey's Audio";
    case AV_CODEC_ID_WAVPACK: return "WavPack";
    case AV_CODEC_ID_WMAV1: case AV_CODEC_ID_WMAV2: case AV_CODEC_ID_WMAPRO: case AV_CODEC_ID_WMAVOICE: return "WMA";
    case AV_CODEC_ID_WMALOSSLESS: return "WMA Lossless";
    case AV_CODEC_ID_DSD_LSBF: case AV_CODEC_ID_DSD_MSBF: case AV_CODEC_ID_DSD_LSBF_PLANAR: case AV_CODEC_ID_DSD_MSBF_PLANAR: return "DSD";
    case AV_CODEC_ID_TTA: return "TTA";
    case AV_CODEC_ID_TAK: return "TAK";
    case AV_CODEC_ID_MUSEPACK7: case AV_CODEC_ID_MUSEPACK8: return "Musepack";
    case AV_CODEC_ID_AC3: case AV_CODEC_ID_EAC3: return "AC-3";
    case AV_CODEC_ID_DTS: return "DTS";
    case AV_CODEC_ID_MP2: return "MP2";
    default: return "PCM";
  }
}

class File : public MediaFile {
 public:
  ~File() override {
    av_packet_free(&pk_);
    av_frame_free(&fr_);
    avcodec_free_context(&c_);
  }
  bool start(const std::string& path, int at_ms, Gain gain, std::string* err) {
    auto no = [&](const char* m) { if (err) *err = m; return false; };
    if (!in_.open(path)) return no("This file cannot be read");
    // Raw MP3 and similar say little in their head. A short look inside is enough and keeps the start quick.
    in_.f->probesize = 200000;
    in_.f->max_analyze_duration = AV_TIME_BASE / 2;
    avformat_find_stream_info(in_.f, nullptr);
    st_ = in_.audio();
    if (st_ < 0) return no("There is no sound in this file");
    AVStream* s = in_.f->streams[st_];
    for (unsigned i = 0; i < in_.f->nb_streams; i++) if ((int)i != st_) in_.f->streams[i]->discard = AVDISCARD_ALL;
    const AVCodec* d = avcodec_find_decoder(s->codecpar->codec_id);
    if (!d) return no("This kind of file is not supported");
    c_ = avcodec_alloc_context3(d);
    pk_ = av_packet_alloc();
    fr_ = av_frame_alloc();
    if (avcodec_parameters_to_context(c_, s->codecpar) < 0) return no("This file is damaged");
    c_->pkt_timebase = s->time_base;
    if (avcodec_open2(c_, d, nullptr) < 0) return no("This file is damaged or protected");
    codec = codec_name(s->codecpar->codec_id);
    if (codec == "DSD") codec = strf("DSD%d", s->codecpar->sample_rate * 8 / 44100);
    dur_ = in_.f->duration > 0 ? (int)(in_.f->duration / 1000) : 0;
    int64_t br = s->codecpar->bit_rate > 0 ? s->codecpar->bit_rate : in_.f->bit_rate;
    bitrate = (int)((br + 500) / 1000);
    title = in_.tag("title");
    set_gain(gain);
    // MP4 stores whole AAC frames. The table of times, or a note iTunes leaves, says where the music ends in the last one.
    unsigned samples = 0;
    if (strstr(in_.f->iformat->name, "mp4") && s->codecpar->sample_rate > 0) {
      first_ = s->start_time == AV_NOPTS_VALUE ? 0 : s->start_time;
      if (sscanf(in_.tag("iTunSMPB").c_str(), "%*x %*x %*x %x", &samples) == 1 && samples > 0) end_ = samples;
      else if (s->duration > 0) {
        end_ = s->duration;
        // The edit list often counts in milliseconds and then cuts off up to 48 samples too much. In that case
        // the lengths of the frames are right.
        Input all;
        const AVIndexEntry* i = avformat_index_get_entry(s, 0);
        if (all.open(path, true) && all.audio() >= 0 && i) {
          int64_t e = all.f->streams[all.audio()]->duration + std::min<int64_t>(0, i->timestamp - first_);
          if (e > end_ && av_rescale_q(e - end_, s->time_base, {1, 100000}) <= 105) end_ = e;
        }
        end_ = av_rescale_q(end_, s->time_base, {1, s->codecpar->sample_rate});
      }
    }
    if (at_ms > 0) seek(at_ms);
    return true;
  }
  int duration_ms() const override { return dur_; }
  bool decode(PcmBlock& o) override {
    for (int bad = 0; bad < 500;) {
      int r = avcodec_receive_frame(c_, fr_);
      if (r == 0) {
        convert(o);
        av_frame_unref(fr_);
        if (o.frames()) return true;
        continue;
      }
      if (r == AVERROR_EOF) return false;
      if (r != AVERROR(EAGAIN)) { bad++; }
      r = av_read_frame(in_.f, pk_);
      if (r < 0) { if (ended_) return false; ended_ = true; avcodec_send_packet(c_, nullptr); continue; }
      if (pk_->stream_index == st_ && avcodec_send_packet(c_, pk_) < 0) bad++;
      av_packet_unref(pk_);
    }
    return false;
  }

 private:
  void seek(int ms) {
    AVStream* s = in_.f->streams[st_];
    int64_t t = av_rescale_q(ms, {1, 1000}, s->time_base) + (s->start_time == AV_NOPTS_VALUE ? 0 : s->start_time);
    // Lossy formats need the frames before: MP3 borrows space from them, all of them overlap.
    int64_t early = av_rescale_q(250, {1, 1000}, s->time_base);
    if (av_seek_frame(in_.f, st_, std::max<int64_t>(0, t - early), AVSEEK_FLAG_BACKWARD) < 0) return;
    avcodec_flush_buffers(c_);
    want_ = t;
  }
  void set_gain(Gain g) {
    if (g == Off) return;
    std::string v = in_.tag(g == Album ? "REPLAYGAIN_ALBUM_GAIN" : "REPLAYGAIN_TRACK_GAIN"), p = in_.tag(g == Album ? "REPLAYGAIN_ALBUM_PEAK" : "REPLAYGAIN_TRACK_PEAK");
    if (v.empty()) { v = in_.tag("REPLAYGAIN_TRACK_GAIN"); p = in_.tag("REPLAYGAIN_TRACK_PEAK"); }
    if (v.empty()) return;
    double db = std::max(-30.0, std::min(15.0, atof(v.c_str()))), peak = atof(p.c_str());
    // Never louder than the loudest place allows
    db = std::min(db, peak > 0 ? -20 * log10(peak) : 0.0);
    if (fabs(db) > 0.01) gain_ = dsp::db_to_q28(db);
  }
  // Left, right and what goes into them from the other channels, in 1/32768
  void matrix(const AVChannelLayout& l) {
    int n = l.nb_channels;
    ml_.assign(n, 0);
    mr_.assign(n, 0);
    if (n == 1) { ml_[0] = mr_[0] = 32768; return; }
    double sl = 0, sr = 0;
    std::vector<double> a(n), b(n);
    for (int i = 0; i < n; i++) {
      switch (av_channel_layout_channel_from_index(&l, i)) {
        case AV_CHAN_FRONT_LEFT: a[i] = 1; break;
        case AV_CHAN_FRONT_RIGHT: b[i] = 1; break;
        case AV_CHAN_FRONT_CENTER: a[i] = b[i] = .7071; break;
        case AV_CHAN_BACK_CENTER: a[i] = b[i] = .5; break;
        case AV_CHAN_LOW_FREQUENCY: break;
        case AV_CHAN_SIDE_LEFT: case AV_CHAN_BACK_LEFT: case AV_CHAN_FRONT_LEFT_OF_CENTER: a[i] = .7071; break;
        case AV_CHAN_SIDE_RIGHT: case AV_CHAN_BACK_RIGHT: case AV_CHAN_FRONT_RIGHT_OF_CENTER: b[i] = .7071; break;
        default: if (n == 2) { a[i] = i == 0; b[i] = i == 1; }
      }
      sl += a[i];
      sr += b[i];
    }
    double s = std::max(1.0, std::max(sl, sr));
    for (int i = 0; i < n; i++) { ml_[i] = (int)lrint(a[i] / s * 32768); mr_[i] = (int)lrint(b[i] / s * 32768); }
  }
  static int32_t from_float(double v) { v *= dsp::kFs; return v > 1073741823.0 ? 1073741823 : v < -1073741823.0 ? -1073741823 : (int32_t)lrint(v); }
  int32_t sample(int ch, int i) const {
    bool pl = av_sample_fmt_is_planar((AVSampleFormat)fr_->format);
    const uint8_t* p = fr_->extended_data[pl ? ch : 0];
    int k = pl ? i : i * fr_->ch_layout.nb_channels + ch;
    switch (av_get_packed_sample_fmt((AVSampleFormat)fr_->format)) {
      case AV_SAMPLE_FMT_U8: return ((int32_t)p[k] - 128) << 20;
      case AV_SAMPLE_FMT_S16: return ((const int16_t*)p)[k] * 4096;
      case AV_SAMPLE_FMT_S32: return ((const int32_t*)p)[k] >> 4;
      case AV_SAMPLE_FMT_FLT: return from_float(((const float*)p)[k]);
      case AV_SAMPLE_FMT_DBL: return from_float(((const double*)p)[k]);
      default: return 0;
    }
  }
  void convert(PcmBlock& o) {
    int n = fr_->nb_samples, ch = fr_->ch_layout.nb_channels, from = 0;
    if (n <= 0 || ch < 1) return;
    if (end_ > 0 && fr_->best_effort_timestamp != AV_NOPTS_VALUE) {
      int64_t at = av_rescale_q(fr_->best_effort_timestamp - first_, in_.f->streams[st_]->time_base, {1, fr_->sample_rate});
      int64_t e = av_rescale(end_, fr_->sample_rate, in_.f->streams[st_]->codecpar->sample_rate);
      if (at >= e) return;
      n = (int)std::min<int64_t>(n, e - at);
    }
    if (want_ >= 0) {  // after a jump the file starts a little too early
      int64_t t = fr_->best_effort_timestamp;
      if (t != AV_NOPTS_VALUE) {
        int64_t skip = av_rescale_q(want_ - t, in_.f->streams[st_]->time_base, {1, fr_->sample_rate});
        if (skip >= n) return;
        from = (int)std::max<int64_t>(0, skip);
      }
      want_ = -1;
    }
    if (ch != channels_) { channels_ = ch; matrix(fr_->ch_layout); }
    o.rate = fr_->sample_rate;
    size_t at = o.lr.size();
    o.lr.resize(at + (size_t)(n - from) * 2);
    int32_t* d = &o.lr[at];
    if (ch <= 2) {
      int r = ch - 1;
      if (fr_->format == AV_SAMPLE_FMT_S16P) {
        const int16_t *a = (const int16_t*)fr_->extended_data[0], *b = (const int16_t*)fr_->extended_data[r];
        for (int i = from; i < n; i++) { *d++ = a[i] * 4096; *d++ = b[i] * 4096; }
      } else if (fr_->format == AV_SAMPLE_FMT_S32P) {
        const int32_t *a = (const int32_t*)fr_->extended_data[0], *b = (const int32_t*)fr_->extended_data[r];
        for (int i = from; i < n; i++) { *d++ = a[i] >> 4; *d++ = b[i] >> 4; }
      } else if (fr_->format == AV_SAMPLE_FMT_FLTP) {
        const float *a = (const float*)fr_->extended_data[0], *b = (const float*)fr_->extended_data[r];
        // Single precision keeps 24 bits and the processor does it in hardware.
        for (int i = from; i < n; i++) { *d++ = quick(a[i]); *d++ = quick(b[i]); }
      } else for (int i = from; i < n; i++) { *d++ = sample(0, i); *d++ = sample(r, i); }
    } else {
      for (int i = from; i < n; i++) {
        int64_t l = 0, r = 0;
        for (int c = 0; c < ch; c++) { int32_t v = sample(c, i); l += (int64_t)v * ml_[c]; r += (int64_t)v * mr_[c]; }
        *d++ = (int32_t)(l >> 15);
        *d++ = (int32_t)(r >> 15);
      }
    }
    if (gain_ != 1 << 28) for (size_t i = at; i < o.lr.size(); i++) o.lr[i] = dsp::mulq(o.lr[i], gain_, 28);
  }
  static int32_t quick(float v) { v = v > 7.9f ? 7.9f : v < -7.9f ? -7.9f : v; return (int32_t)(v * (float)dsp::kFs); }

  Input in_;
  AVCodecContext* c_ = nullptr;
  AVPacket* pk_ = nullptr;
  AVFrame* fr_ = nullptr;
  int st_ = -1, dur_ = 0, channels_ = 0;
  bool ended_ = false;
  int64_t want_ = -1, first_ = 0, end_ = 0;
  int32_t gain_ = 1 << 28;
  std::vector<int> ml_, mr_;
};

// Orientation from the EXIF block of a JPEG, 1..8
int orientation(const std::string& d) {
  const uint8_t* p = (const uint8_t*)d.data();
  size_t n = d.size(), i = 2;
  while (i + 4 < n && p[i] == 0xFF && p[i + 1] != 0xDA) {
    size_t l = p[i + 2] << 8 | p[i + 3], b = i + 4;
    if (p[i + 1] == 0xE1 && l > 16 && b + l <= n + 2 && !memcmp(p + b, "Exif\0\0", 6)) {
      const uint8_t *t = p + b + 6, *e = p + std::min(n, b + l - 2);
      bool le = t[0] == 'I';
      auto u16 = [&](size_t o) { return t + o + 2 > e ? 0 : le ? t[o] | t[o + 1] << 8 : t[o] << 8 | t[o + 1]; };
      auto u32 = [&](size_t o) { return le ? (uint32_t)u16(o) | (uint32_t)u16(o + 2) << 16 : (uint32_t)u16(o) << 16 | (uint32_t)u16(o + 2); };
      size_t ifd = u32(4);
      if (ifd > l) return 1;
      for (int k = 0, m = u16(ifd); k < m && k < 200; k++) if (u16(ifd + 2 + k * 12) == 0x0112) { int o = u16(ifd + 2 + k * 12 + 8); return o >= 1 && o <= 8 ? o : 1; }
      return 1;
    }
    i += 2 + l;
  }
  return 1;
}
bool jpeg_size(const std::string& d, int& w, int& h) {
  const uint8_t* p = (const uint8_t*)d.data();
  for (size_t i = 2; i + 9 < d.size() && p[i] == 0xFF;) {
    int m = p[i + 1];
    if (m == 0xFF) { i++; continue; }
    if (m >= 0xC0 && m <= 0xCF && m != 0xC4 && m != 0xC8 && m != 0xCC) { h = p[i + 5] << 8 | p[i + 6]; w = p[i + 7] << 8 | p[i + 8]; return w > 0 && h > 0; }
    i += 2 + (p[i + 2] << 8 | p[i + 3]);
  }
  return false;
}
Image turn(const Image& in, int o) {
  if (o <= 1 || !in) return in;
  Image r;
  bool swap = o >= 5;
  r.w = swap ? in.h : in.w;
  r.h = swap ? in.w : in.h;
  r.rgba.resize(in.rgba.size());
  for (int y = 0; y < r.h; y++)
    for (int x = 0; x < r.w; x++) {
      int a = swap ? y : x, b = swap ? x : y;  // place in the source before mirroring
      bool fx = o == 2 || o == 3 || o == 7 || o == 8, fy = o == 3 || o == 4 || o == 6 || o == 7;
      if (fx) a = in.w - 1 - a;
      if (fy) b = in.h - 1 - b;
      memcpy(&r.rgba[((size_t)y * r.w + x) * 4], &in.rgba[((size_t)b * in.w + a) * 4], 4);
    }
  return r;
}
}  // namespace

bool is_audio_file(const std::string& n) {
  return n[0] != '.' && one_of(ext(n), " mp3 mp2 flac fla ogg oga opus m4a m4b mp4 aac wav aif aiff aifc wma asf ape wv dsf dff tta tak mpc mp+ mka au w64 caf shn ");
}
bool is_picture_file(const std::string& n) { return n[0] != '.' && one_of(ext(n), " jpg jpeg png bmp gif "); }
bool is_playlist_file(const std::string& n) { return n[0] != '.' && one_of(ext(n), " m3u m3u8 pls "); }

std::unique_ptr<MediaFile> MediaFile::open(const std::string& path, int at, Gain g, std::string* err) {
  std::unique_ptr<File> f(new File);
  if (!f->start(path, at, g, err)) return nullptr;
  return f;
}
bool read_tags(const std::string& path, Tags& t) {
  Input in;
  if (!in.open(path)) return false;
  bool look = in.f->duration <= 0 || in.audio() < 0;
  if (look) {
    in.f->probesize = 65536;
    in.f->max_analyze_duration = AV_TIME_BASE / 4;
    avformat_find_stream_info(in.f, nullptr);
  }
  int a = in.audio();
  if (a < 0) return false;
  t.title = in.tag("title");
  t.artist = in.tag("artist");
  t.album_artist = in.tag("album_artist");
  t.album = in.tag("album");
  t.genre = in.tag("genre");
  t.track = number(in.tag("track"));
  t.disc = number(in.tag("disc"));
  std::string y = in.tag("date");
  if (y.empty()) y = in.tag("year");
  for (size_t i = 0; i + 4 <= y.size() && !t.year; i++) { int v = atoi(y.substr(i, 4).c_str()); if (v >= 1000 && v < 3000) t.year = v; }
  t.compilation = number(in.tag("compilation")) == 1;
  int64_t d = in.f->duration;
  AVStream* s = in.f->streams[a];
  if (d <= 0 && s->duration > 0) d = av_rescale_q(s->duration, s->time_base, {1, AV_TIME_BASE});
  t.seconds = d > 0 ? (int)(d / AV_TIME_BASE) : 0;
  return true;
}
std::string embedded_cover(const std::string& path) {
  Input in;
  if (!in.open(path)) return "";
  std::string best;
  for (unsigned i = 0; i < in.f->nb_streams; i++) {
    AVStream* s = in.f->streams[i];
    if (!(s->disposition & AV_DISPOSITION_ATTACHED_PIC) || !s->attached_pic.data) continue;
    AVDictionaryEntry* e = av_dict_get(s->metadata, "comment", nullptr, 0);
    if (best.empty() || (e && !strcmp(e->value, "Cover (front)"))) best.assign((const char*)s->attached_pic.data, s->attached_pic.size);
  }
  return best;
}

Image decode_picture(const std::string& d, int max_w, int max_h) {
  int w = 0, h = 0;
  if (d.size() < 4 || (uint8_t)d[0] != 0xFF || (uint8_t)d[1] != 0xD8 || !jpeg_size(d, w, h)) return Image::decode(d, max_w, max_h);
  int o = orientation(d), tw = o >= 5 ? max_h : max_w, th = o >= 5 ? max_w : max_h, low = 0;
  while (low < 3 && (w >> (low + 1)) >= tw && (h >> (low + 1)) >= th) low++;
  const AVCodec* dec = avcodec_find_decoder(AV_CODEC_ID_MJPEG);
  AVCodecContext* c = avcodec_alloc_context3(dec);
  AVPacket* p = av_packet_alloc();
  AVFrame* f = av_frame_alloc();
  Image out;
  c->lowres = low;
  if ((int64_t)(w >> low) * (h >> low) < 6000000 && avcodec_open2(c, dec, nullptr) >= 0 && av_new_packet(p, (int)d.size()) >= 0) {
    memcpy(p->data, d.data(), d.size());
    if (avcodec_send_packet(c, p) >= 0) avcodec_send_packet(c, nullptr);
    if (avcodec_receive_frame(c, f) >= 0) {
      const AVPixFmtDescriptor* q = av_pix_fmt_desc_get((AVPixelFormat)f->format);
      bool grey = q && q->nb_components < 3;
      if (q && q->comp[0].depth == 8 && !(q->flags & (AV_PIX_FMT_FLAG_RGB | AV_PIX_FMT_FLAG_PAL))) {
        // Shrink the light and the colour planes straight into the target
        double s = std::min((double)tw / f->width, (double)th / f->height);
        out.w = std::max(1, (int)lround(f->width * s));
        out.h = std::max(1, (int)lround(f->height * s));
        out.rgba.resize((size_t)out.w * out.h * 4);
        auto mean = [&](int k, int x, int y) {
          int sx = k ? q->log2_chroma_w : 0, sy = k ? q->log2_chroma_h : 0;
          int pw = AV_CEIL_RSHIFT(f->width, sx), ph = AV_CEIL_RSHIFT(f->height, sy);
          int x0 = (int)((int64_t)x * pw / out.w), x1 = std::max(x0 + 1, (int)((int64_t)(x + 1) * pw / out.w));
          int y0 = (int)((int64_t)y * ph / out.h), y1 = std::max(y0 + 1, (int)((int64_t)(y + 1) * ph / out.h));
          int v = 0, n = (x1 - x0) * (y1 - y0);
          for (int j = y0; j < y1; j++) { const uint8_t* l = f->data[k] + j * f->linesize[k]; for (int i = x0; i < x1; i++) v += l[i]; }
          return v / n;
        };
        auto clip = [](int v) { return (uint8_t)(v < 0 ? 0 : v > 255 ? 255 : v); };
        uint8_t* z = out.rgba.data();
        for (int y = 0; y < out.h; y++)
          for (int x = 0; x < out.w; x++, z += 4) {
            int l = mean(0, x, y), u = grey ? 0 : mean(1, x, y) - 128, v = grey ? 0 : mean(2, x, y) - 128;
            z[0] = clip(l + ((91881 * v + 32768) >> 16));
            z[1] = clip(l - ((22554 * u + 46802 * v + 32768) >> 16));
            z[2] = clip(l + ((116130 * u + 32768) >> 16));
            z[3] = 255;
          }
      }
    }
  }
  av_frame_free(&f);
  av_packet_free(&p);
  avcodec_free_context(&c);
  if (!out) return w <= 2300 && h <= 2300 ? turn(Image::decode(d, tw, th), o) : out;
  return turn(out, o);
}
