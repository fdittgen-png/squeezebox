// The Touch's outputs. The analogue output (AK4420) and the digital one (S/PDIF, which feeds the optical and
// the coaxial socket) are two sound cards that run from the same oscillator; they get the same samples and
// start together. A USB converter takes over when one is plugged in. None of them has a volume control in
// hardware, so the volume is applied here with 24 bit results. At full volume every sample passes unchanged.
#include "sink_touch.h"

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>

#include "alsa.h"
#include "dsp.h"
#include "util.h"

std::vector<SoundCard> parse_cards(const std::string& text) {
  // " 0 [TXRX           ]: TXRX - TXRX" followed by a line with the long name
  std::vector<SoundCard> v;
  for (auto& l : split(text, '\n')) {
    size_t a = l.find('['), b = l.find(']');
    if (a != std::string::npos && b != std::string::npos && a < b && a < 5 && isdigit((unsigned char)trim(l)[0])) {
      SoundCard c;
      c.index = atoi(l.c_str());
      c.id = trim(l.substr(a + 1, b - a - 1));
      size_t d = l.find(" - ", b);
      c.name = d == std::string::npos ? c.id : trim(l.substr(d + 3));
      v.push_back(c);
    }
  }
  return v;
}
int best_rate(int in, const std::vector<int>& have) {
  if (have.empty()) return 48000;
  int up = 0, down = 0;
  for (int r : have) {
    if (r == in) return r;
    if (r > in && r % in == 0 && !up) up = r;     // twice, four times...: nothing is lost
    if (r < in && in % r == 0) down = r;           // half of it, as high as possible
  }
  // Doubling is exact, but above 48 kHz it only costs time: 22.05 kHz becomes 44.1, not 176.4.
  if (up) return up;
  if (down) return down;
  int family = in % 11025 == 0 ? 44100 : 48000, best = 0;
  for (int r : have) if (r % family == 0 && r >= in && (!best || r < best)) best = r;
  if (!best) for (int r : have) if (r % family == 0) best = std::max(best, r);
  if (!best) for (int r : have) if (!best || std::abs(r - in) < std::abs(best - in)) best = r;
  return best;
}
void pack_samples(const int32_t* in, void* out, int n, SampleFormat f) {  // in: 24 bit in the low bits
  uint8_t* o = (uint8_t*)out;
  switch (f) {
    case SampleFormat::S24: if (in != out) memcpy(out, in, n * 4u); break;
    case SampleFormat::S32: for (int32_t* q = (int32_t*)out; n--;) *q++ = (int32_t)((uint32_t)*in++ << 8); break;
    case SampleFormat::S24_3: for (; n--; in++, o += 3) { o[0] = (uint8_t)*in; o[1] = (uint8_t)(*in >> 8); o[2] = (uint8_t)(*in >> 16); } break;
    case SampleFormat::S16: break;  // needs dither, see TouchSink::play
  }
}
bool usb_needs_help(const std::string& s) {
  // "... at usb-fsl-ehci.0-1, full speed": plugged in directly, without a hub, and with its own clock
  size_t at = s.find("usb-fsl-ehci.");
  if (at == std::string::npos) return false;
  size_t c = s.find(',', at);
  std::string where = s.substr(at + 13, c == std::string::npos ? 0 : c - at - 13);
  return where == "0-1" && s.find("full speed") != std::string::npos && s.find("(ASYNC)") != std::string::npos;
}

namespace {
class TouchSink : public Sink {
 public:
  explicit TouchSink(const AudioConfig& c) : cfg_(c) { bits = 24; }

  void start() override { look(); }
  bool open(int rate) override {
    close();
    std::lock_guard<std::mutex> l(m_);
    now_ = plan_;
    rate_ = rate;
    format_ = SampleFormat::S24;
    bits = 24;
    if (!cfg_.wav.empty()) {
      if (!wav_.open(cfg_.wav, rate)) return false;
    } else if (now_.usb >= 0) {
      if (!open_usb(rate)) return false;
    } else {
      bool dig = now_.digital >= 0 && out_.open(dev(now_.digital).c_str(), false, rate, format_, kPeriod, kBuffer);
      bool ana = now_.analogue >= 0 && ana_.open(dev(now_.analogue).c_str(), false, rate, format_, kPeriod, kBuffer);
      if (!dig && !ana) return false;
      if (dig && ana && !ana_.link(out_)) logf("audio: outputs are not linked, they may start up to a period apart");
    }
    lim_.init(rate, 2, 1.0);
    set_gain(true);
    // Receivers need a moment to lock to a new signal and would swallow the first notes.
    if (cfg_.wav.empty()) {
      std::vector<int32_t> zero(kPeriod * 2, 0);
      for (int left = rate * 3 / 10; left > 0; left -= kPeriod) if (!send(zero.data(), kPeriod)) return false;
    }
    return true;
  }
  void close() override {
    ana_.close();
    out_.close();
    wav_.close();
    level = 0;
  }
  void drop() override {
    ana_.drop();
    out_.drop();
    lim_.reset();
    gain_.jump(0);
  }
  int delay() override { return wav_ ? 0 : (out_.is_open() ? out_ : ana_).delay(); }
  bool stale() override { std::lock_guard<std::mutex> l(m_); return !(plan_ == now_); }
  int rate_for(int in) override { std::lock_guard<std::mutex> l(m_); return best_rate(in, plan_.rates); }
  bool play(int32_t* lr, int frames) override {
    set_gain(false);
    measure(lr, frames);
    gain_.run(lr, frames, 2);
    // Lossy music can come out of the decoder above full scale. The limiter only acts then; everything else
    // goes through it unchanged.
    lim_.run(lr, frames);
    if (format_ == SampleFormat::S16) to16_.run(lr, (int16_t*)lr, frames * 2);
    else dsp::to_s24(lr, lr, frames * 2);
    return send(lr, frames);
  }
  void watch(std::atomic<bool>& stop) override {
    while (!stop) {
      for (int i = 0; i < 10 && !stop; i++) sleep_ms(100);
      if (look() && on_change) on_change();
    }
  }
  void configure(int outputs, bool usb, bool fixed) {
    { std::lock_guard<std::mutex> l(m_); outputs_ = outputs; use_usb_ = usb; }
    fixed_ = fixed;
    look();
  }
  std::string describe() {
    std::lock_guard<std::mutex> l(m_);
    return plan_.usb >= 0 ? plan_.name : "";
  }
  bool usb_there() { std::lock_guard<std::mutex> l(m_); return usb_seen_ >= 0; }

 private:
  struct Plan {
    int digital = -1, analogue = -1, usb = -1;
    std::string name;
    std::vector<int> rates;
    std::vector<SampleFormat> formats;
    bool operator==(const Plan& o) const { return digital == o.digital && analogue == o.analogue && usb == o.usb && name == o.name; }
  };
  std::string dev(int card) const { return cfg_.snd + strf("/pcmC%dD0p", card); }

  // Finds the cards and decides where the sound goes. True when that has changed.
  bool look() {
    Plan p;
    if (!cfg_.wav.empty()) {
      for (int r : {44100, 48000, 88200, 96000}) p.rates.push_back(r);
      std::lock_guard<std::mutex> l(m_);
      plan_ = p;
      return false;
    }
    int txrx = -1, fab4 = -1, usb = -1;
    std::string usb_id, usb_name;
    for (auto& c : parse_cards(read_file(cfg_.proc + "/cards"))) {
      if (c.id == "TXRX") txrx = c.index;
      else if (c.id == "fab4") fab4 = c.index;
      else if (c.id != "fab4_1" && usb < 0) { usb = c.index; usb_id = c.id; usb_name = c.name; }
    }
    int want;
    bool use;
    std::string known;
    Plan old;
    {
      std::lock_guard<std::mutex> l(m_);
      want = outputs_; use = use_usb_;
      known = usb_known_; old = plan_;
      usb_seen_ = usb;
    }
    if (use && usb >= 0) {
      p.usb = usb;
      p.name = usb_name;
      if (old.usb == usb && old.name == usb_name) return false;  // it can only be asked while it is not playing
      if (known != usb_id) prepare_usb(usb_id);
      Pcm::Caps c;
      for (int i = 0; i < 10 && !Pcm::probe(dev(usb).c_str(), c); i++) sleep_ms(100);  // the node may come later than the card
      if (c.rates.empty()) p.usb = -1;
      p.rates = c.rates;
      p.formats = c.formats;
    }
    if (p.usb < 0) {
      p.name.clear();
      if (want != 2) p.digital = txrx;
      if (want != 1) p.analogue = fab4;
      p.rates = want == 1 ? std::vector<int>{32000, 44100, 48000, 88200, 96000, 176400, 192000} : std::vector<int>{44100, 48000, 88200, 96000};
    }
    std::lock_guard<std::mutex> l(m_);
    usb_known_ = usb_id;
    bool changed = !(p == plan_);
    plan_ = p;
    if (changed) logf("audio: output is %s", p.usb >= 0 ? p.name.c_str() : want == 1 ? "optical and coaxial" : want == 2 ? "analogue" : "analogue, optical and coaxial");
    return changed;
  }
  // The Touch's USB controller loses data with old converters that have their own clock and hang directly on
  // its socket. Its driver has a workaround that has to be on before the converter is opened.
  void prepare_usb(const std::string& id) {
    bool help = usb_needs_help(read_file(cfg_.proc + "/" + id + "/stream0"));
    const char* f = "/sys/module/snd_usb_audio/parameters/async_embedded_tt_hack";
    if (FILE* h = fopen(f, "w")) { fputs(help ? "1" : "0", h); fclose(h); }
  }
  bool open_usb(int rate) {
    // USB sends in steps of a millisecond or less, so take a round buffer in time and let it be larger.
    for (SampleFormat f : now_.formats)
      for (int buffer : {8192, 4096, 16384})
        if (out_.open(dev(now_.usb).c_str(), false, rate, f, buffer / 8, buffer)) {
          format_ = f;
          bits = f == SampleFormat::S16 ? 16 : 24;
          return true;
        }
    return false;
  }
  bool send(int32_t* lr, int frames) {
    if (wav_) { wav_.write(lr, frames * 8, frames); return true; }
    if (format_ != SampleFormat::S16) pack_samples(lr, lr, frames * 2, format_);
    if (ana_.is_open() && ana_.write(lr, frames) < 0) return false;
    int before = out_.xruns;
    if (out_.is_open() && out_.write(lr, frames) < 0) return false;
    if (ana_.is_open() && out_.xruns != before) {  // recovering threw away what the other one had just got
      ana_.drop();
      out_.drop();
    }
    xruns = out_.xruns + ana_.xruns;
    return true;
  }
  void set_gain(bool force) {
    int v = mute ? 0 : fixed_ ? 100 : (int)volume;
    // Louder than the original is not possible without a converter behind it that could do it, so the gain of a
    // quiet record only makes up for what the volume control takes away.
    double db = std::min(0.0, volume_db(v) + track_db / 100.0);
    int32_t g = v == 0 ? 0 : dsp::db_to_q28(db);
    if (force) gain_.jump(g);
    else gain_.set(g);
  }

  AudioConfig cfg_;
  Pcm out_, ana_;  // out_ sets the pace
  WavOut wav_;
  std::mutex m_;
  Plan plan_, now_;
  int outputs_ = 0, usb_seen_ = -1;
  bool use_usb_ = true;
  std::string usb_known_;
  std::atomic<bool> fixed_{false};
  int rate_ = 0;
  SampleFormat format_ = SampleFormat::S24;
  dsp::Gain gain_;
  dsp::Limiter lim_;
  dsp::To16 to16_;
};
}  // namespace

std::unique_ptr<Sink> Sink::make(const AudioConfig& c) { return std::unique_ptr<Sink>(new TouchSink(c)); }
void Sink::restore(const AudioConfig&) {}
void configure_outputs(Sink& s, int outputs, bool usb, bool fixed) { static_cast<TouchSink&>(s).configure(outputs, usb, fixed); }
std::string usb_output(Sink& s) { return static_cast<TouchSink&>(s).describe(); }
bool usb_present(Sink& s) { return static_cast<TouchSink&>(s).usb_there(); }

bool SpeakerOut::open(const AudioConfig& c) {
  if (!c.wav.empty()) return false;
  for (auto& k : parse_cards(read_file(c.proc + "/cards")))
    if (k.id == "fab4_1") {
      Mixer m;
      if (m.open((c.snd + strf("/controlC%d", k.index)).c_str())) { m.set("Speaker Playback Volume", 63); m.set("PCM Volume", 127); }
      return pcm_.open((c.snd + strf("/pcmC%dD0p", k.index)).c_str(), false, 44100, SampleFormat::S16, 512, 4096);
    }
  return false;
}
bool SpeakerOut::write(const int16_t* lr, int frames) { return pcm_.write(lr, frames) == frames; }
