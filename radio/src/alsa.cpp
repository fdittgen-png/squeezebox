#include "alsa.h"

#include <cerrno>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <linux/types.h>
#include <sound/asound.h>
#include <sys/ioctl.h>
#include <unistd.h>

#include "util.h"

static snd_mask& mask(snd_pcm_hw_params& p, int k) { return p.masks[k - SNDRV_PCM_HW_PARAM_FIRST_MASK]; }
static snd_interval& ival(snd_pcm_hw_params& p, int k) { return p.intervals[k - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL]; }
static void only(snd_pcm_hw_params& p, int k, unsigned v) {
  auto& m = mask(p, k);
  memset(&m, 0, sizeof m);
  m.bits[v >> 5] = 1u << (v & 31);
}
static void fix(snd_pcm_hw_params& p, int k, unsigned v) {
  auto& i = ival(p, k);
  i.min = i.max = v;
  i.openmin = i.openmax = 0;
  i.integer = 1;
}

static void any(snd_pcm_hw_params& hw) {
  memset(&hw, 0, sizeof hw);
  for (auto& m : hw.masks) memset(&m, 0xFF, sizeof m);
  for (auto& i : hw.intervals) { i.min = 0; i.max = ~0u; }
  hw.rmask = hw.info = ~0u;
}
static unsigned kernel_format(SampleFormat f) {
  return (unsigned)(f == SampleFormat::S16 ? SNDRV_PCM_FORMAT_S16_LE : f == SampleFormat::S24 ? SNDRV_PCM_FORMAT_S24_LE
                    : f == SampleFormat::S24_3 ? SNDRV_PCM_FORMAT_S24_3LE : SNDRV_PCM_FORMAT_S32_LE);
}
bool Pcm::probe(const char* dev, Caps& out) {
  out = Caps();
  int fd = ::open(dev, O_WRONLY | O_NONBLOCK | O_CLOEXEC);
  if (fd < 0) return false;
  auto fits = [&](SampleFormat f, int rate) {
    snd_pcm_hw_params hw;
    any(hw);
    only(hw, SNDRV_PCM_HW_PARAM_ACCESS, (unsigned)SNDRV_PCM_ACCESS_RW_INTERLEAVED);
    only(hw, SNDRV_PCM_HW_PARAM_FORMAT, kernel_format(f));
    fix(hw, SNDRV_PCM_HW_PARAM_CHANNELS, 2);
    if (rate) fix(hw, SNDRV_PCM_HW_PARAM_RATE, rate);
    return ioctl(fd, SNDRV_PCM_IOCTL_HW_REFINE, &hw) >= 0;
  };
  for (SampleFormat f : {SampleFormat::S32, SampleFormat::S24, SampleFormat::S24_3, SampleFormat::S16}) if (fits(f, 0)) out.formats.push_back(f);
  if (!out.formats.empty())
    for (int r : {32000, 44100, 48000, 88200, 96000, 176400, 192000, 352800, 384000}) if (fits(out.formats[0], r)) out.rates.push_back(r);
  ::close(fd);
  return !out.rates.empty();
}

bool Pcm::open(const char* dev, bool capture, int rate, SampleFormat format, int period, int buffer) {
  close();
  cap_ = capture;
  fd_ = ::open(dev, (capture ? O_RDONLY : O_WRONLY) | O_CLOEXEC);
  if (fd_ < 0) { logf("alsa: %s: %s", dev, strerror(errno)); return false; }
  snd_pcm_hw_params hw;
  any(hw);
  only(hw, SNDRV_PCM_HW_PARAM_ACCESS, (unsigned)SNDRV_PCM_ACCESS_RW_INTERLEAVED);
  only(hw, SNDRV_PCM_HW_PARAM_FORMAT, kernel_format(format));
  only(hw, SNDRV_PCM_HW_PARAM_SUBFORMAT, (unsigned)SNDRV_PCM_SUBFORMAT_STD);
  fix(hw, SNDRV_PCM_HW_PARAM_CHANNELS, 2);
  fix(hw, SNDRV_PCM_HW_PARAM_RATE, rate);
  fix(hw, SNDRV_PCM_HW_PARAM_PERIOD_SIZE, period);
  fix(hw, SNDRV_PCM_HW_PARAM_BUFFER_SIZE, buffer);
  frame_ = 2 * sample_bytes(format);
  period_ = period;
  buffer_ = buffer;
  if (ioctl(fd_, SNDRV_PCM_IOCTL_HW_PARAMS, &hw) < 0) {
    logf("alsa: %s does not take %d Hz, format %u: %s", dev, rate, kernel_format(format), strerror(errno));
    close();
    return false;
  }
  if (!software(false) || ioctl(fd_, SNDRV_PCM_IOCTL_PREPARE) < 0) {
    logf("alsa: %s: %s", dev, strerror(errno));
    close();
    return false;
  }
  return true;
}
bool Pcm::software(bool wait) {
  snd_pcm_sw_params sw{};
  sw.period_step = 1;
  sw.avail_min = period_;
  sw.start_threshold = cap_ ? 1 : buffer_ - period_;
  sw.stop_threshold = buffer_;
  sw.boundary = buffer_;
  while (sw.boundary * 2 <= 0x7FFFFFFFul - buffer_) sw.boundary *= 2;
  if (wait) sw.start_threshold = sw.boundary;
  return ioctl(fd_, SNDRV_PCM_IOCTL_SW_PARAMS, &sw) >= 0;
}
bool Pcm::link(Pcm& leader) {
  if (fd_ < 0 || leader.fd_ < 0 || ioctl(leader.fd_, SNDRV_PCM_IOCTL_LINK, fd_) < 0) return false;
  if (software(true)) return true;
  ioctl(fd_, SNDRV_PCM_IOCTL_UNLINK);
  return false;
}
void Pcm::close() {
  if (fd_ >= 0) ::close(fd_);
  fd_ = -1;
}
int Pcm::write(const void* data, int frames) {
  const char* p = (const char*)data;
  int left = frames;
  while (left > 0) {
    snd_xferi x{0, (void*)p, (snd_pcm_uframes_t)left};
    if (ioctl(fd_, SNDRV_PCM_IOCTL_WRITEI_FRAMES, &x) < 0) {
      if (errno == EINTR) continue;
      if (errno != EPIPE && errno != ESTRPIPE) { logf("alsa: write: %s", strerror(errno)); return -1; }
      xruns++;
      if (ioctl(fd_, SNDRV_PCM_IOCTL_PREPARE) < 0) return -1;
      continue;
    }
    left -= (int)x.result;
    p += x.result * frame_;
  }
  return frames;
}
int Pcm::read(void* data, int frames) {
  for (int tries = 0; tries < 5; tries++) {
    snd_xferi x{0, data, (snd_pcm_uframes_t)frames};
    if (ioctl(fd_, SNDRV_PCM_IOCTL_READI_FRAMES, &x) == 0) return (int)x.result;
    if (errno == EINTR) continue;
    if (errno != EPIPE || ioctl(fd_, SNDRV_PCM_IOCTL_PREPARE) < 0) return -1;
    xruns++;
  }
  return -1;
}
int Pcm::delay() {
  snd_pcm_sframes_t d = 0;
  return fd_ >= 0 && ioctl(fd_, SNDRV_PCM_IOCTL_DELAY, &d) == 0 && d > 0 ? (int)d : 0;
}
void Pcm::drop() {
  if (fd_ >= 0) { ioctl(fd_, SNDRV_PCM_IOCTL_DROP); ioctl(fd_, SNDRV_PCM_IOCTL_PREPARE); }
}

Mixer::~Mixer() {
  if (fd_ >= 0) ::close(fd_);
  if (efd_ >= 0) ::close(efd_);
}
bool Mixer::open(const char* dev) {
  dev_ = dev;
  fd_ = ::open(dev, O_RDWR | O_CLOEXEC);
  return fd_ >= 0;
}
static void name_id(snd_ctl_elem_id& id, const char* n) {
  id.iface = SNDRV_CTL_ELEM_IFACE_MIXER;
  strncpy((char*)id.name, n, sizeof id.name - 1);
}
bool Mixer::set(const char* name, long v) {
  snd_ctl_elem_info in{};
  name_id(in.id, name);
  if (fd_ < 0 || ioctl(fd_, SNDRV_CTL_IOCTL_ELEM_INFO, &in) < 0) return false;
  snd_ctl_elem_value ev{};
  ev.id = in.id;
  for (unsigned i = 0; i < in.count && i < 2; i++) {
    if (in.type == SNDRV_CTL_ELEM_TYPE_ENUMERATED) ev.value.enumerated.item[i] = (unsigned)v;
    else ev.value.integer.value[i] = v;
  }
  bool ok = ioctl(fd_, SNDRV_CTL_IOCTL_ELEM_WRITE, &ev) >= 0;
  if (!ok) logf("mixer: %s=%ld: %s", name, v, strerror(errno));
  return ok;
}
long Mixer::get(const char* name, long def) {
  snd_ctl_elem_value ev{};
  name_id(ev.id, name);
  if (fd_ < 0 || ioctl(fd_, SNDRV_CTL_IOCTL_ELEM_READ, &ev) < 0) return def;
  return ev.value.integer.value[0];
}
bool Mixer::set_enum(const char* name, const char* item) {
  for (unsigned i = 0; i < 32; i++) {
    snd_ctl_elem_info in{};
    name_id(in.id, name);
    in.value.enumerated.item = i;
    if (fd_ < 0 || ioctl(fd_, SNDRV_CTL_IOCTL_ELEM_INFO, &in) < 0 || i >= in.value.enumerated.items) return false;
    if (!strcmp(in.value.enumerated.name, item)) return set(name, i);
  }
  return false;
}
int Mixer::event_fd() {
  if (efd_ < 0) {
    efd_ = ::open(dev_.c_str(), O_RDWR | O_NONBLOCK | O_CLOEXEC);
    int on = 1;
    if (efd_ >= 0) ioctl(efd_, SNDRV_CTL_IOCTL_SUBSCRIBE_EVENTS, &on);
  }
  return efd_;
}
std::string Mixer::next_event() {
  snd_ctl_event e;
  while (efd_ >= 0 && read(efd_, &e, sizeof e) == (ssize_t)sizeof e)
    if (e.type == SNDRV_CTL_EVENT_ELEM && e.data.elem.mask != SNDRV_CTL_EVENT_MASK_REMOVE)
      return (const char*)e.data.elem.id.name;
  return "";
}
