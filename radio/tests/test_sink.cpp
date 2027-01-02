// The Radio's output, on a sound device that is only made of the calls to the kernel.
#include <cerrno>
#include <cstdarg>
#include <cstdlib>
#include <linux/ioctl.h>
#include <mutex>
#include <sound/asound.h>
#include <sys/ioctl.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "../src/audio.h"
#include "test.h"

#if !SB_TOUCH
namespace {
struct Chip {
  std::mutex m;
  int opens = 0, mixed = 0, late = 0;  // mixed: started again with what was left in the chip; late: gaps still to come
  int64_t heard = 0, lost = 0;         // frames of sound that reached the chip, and that were thrown away
  int64_t quiet = 0, longest = 0;      // frames of silence in a row
  bool used = false, running = false;
  int64_t fill = 0, size = 0, from = 0, rate = 44100, at = 0;

  void run() {
    int64_t t = mono_ms(), k = (t - at) * rate / 1000;
    if (!running || !k) return;
    at += k * 1000 / rate;
    fill -= std::min(k, fill);
  }
  int call(unsigned long request, void* arg) {
    std::unique_lock<std::mutex> l(m);
    run();
    switch (request) {
      case SNDRV_PCM_IOCTL_HW_PARAMS: {  // comes once after each opening
        auto value = [&](int k) { return (int)((snd_pcm_hw_params*)arg)->intervals[k - SNDRV_PCM_HW_PARAM_FIRST_INTERVAL].min; };
        size = value(SNDRV_PCM_HW_PARAM_BUFFER_SIZE);
        rate = value(SNDRV_PCM_HW_PARAM_RATE);
        opens++;
        used = running = false;
        fill = 0;
        return 0;
      }
      case SNDRV_PCM_IOCTL_SW_PARAMS: from = (int64_t)((snd_pcm_sw_params*)arg)->start_threshold; return 0;
      case SNDRV_PCM_IOCTL_DROP: lost += fill; running = false; fill = 0; return 0;
      case SNDRV_PCM_IOCTL_PREPARE: running = false; fill = 0; return 0;
      case SNDRV_PCM_IOCTL_DELAY: *(snd_pcm_sframes_t*)arg = fill; return 0;
      case SNDRV_PCM_IOCTL_WRITEI_FRAMES: {
        auto* x = (snd_xferi*)arg;
        if (running && late) { late--; running = false; errno = EPIPE; return -1; }
        while (fill + (int64_t)x->frames > size) { l.unlock(); sleep_ms(2); l.lock(); run(); }
        fill += x->frames;
        for (size_t i = 0; i < x->frames; i++) {
          bool sound = ((int32_t*)x->buf)[2 * i] != 0;
          heard += sound;
          longest = std::max(longest, quiet = sound ? 0 : quiet + 1);
        }
        if (!running && fill >= from) {
          if (used) mixed++;
          used = running = true;
          at = mono_ms();
        }
        x->result = (snd_pcm_sframes_t)x->frames;
        return 0;
      }
    }
    errno = ENOTTY;
    return -1;
  }
} chip;
}  // namespace

// Takes the place of the C library's in this program. Only calls to sound devices end here.
#ifdef __GLIBC__
extern "C" int ioctl(int fd, unsigned long number, ...) noexcept {
#else
extern "C" int ioctl(int fd, int number, ...) {
#endif
  va_list v;
  va_start(v, number);
  void* arg = va_arg(v, void*);
  va_end(v);
  unsigned long request = (unsigned)number;
  return _IOC_TYPE(request) == 'A' ? chip.call(request, arg) : (int)syscall(SYS_ioctl, fd, request, arg);
}

// Once the output runs, it may only start again after it was closed: see RadioSink::drop().
void test_sink() {
  AudioConfig c;
  c.pcm = "/dev/null";
  c.ctl = "/nowhere";
  Audio a(c);
  a.set_volume(100);
  a.start();
  std::vector<int32_t> s(2 * 8820);
  for (size_t i = 0; i < s.size(); i++) s[i] = i / 100 % 2 ? 1 << 24 : -(1 << 24);
  auto get = [](auto f) { std::lock_guard<std::mutex> l(chip.m); return f(); };
  // Other stations and other places in a song
  for (int i = 0; i < 10; i++) {
    uint32_t o = a.begin(44100, false, 20);
    CHECK(a.write(o, s.data(), 8820));
    sleep_ms(120);
    a.end(o);
  }
  CHECK_EQ(get([] { return chip.opens; }), 1);
  CHECK_EQ(get([] { return chip.mixed; }), 0);
  CHECK_EQ(get([] { return chip.lost; }), (int64_t)0);
  CHECK(get([] { return chip.heard; }) > 20000);
  // Headphones in; the thread that watches the plug finds none and goes back to the loudspeaker
  // with the whole queue silent in between
  uint32_t o = a.begin(44100, false, 20);
  CHECK(a.write(o, s.data(), 8820));
  sleep_ms(150);
  a.sink().headphones = true;
  { std::lock_guard<std::mutex> l(chip.m); chip.longest = chip.quiet = 0; }
  int64_t end = mono_ms() + 900;
  while (mono_ms() < end) CHECK(a.write(o, s.data(), 8820));  // never short of sound
  CHECK(!a.headphones());
  CHECK(get([] { return chip.longest; }) >= Sink::kBuffer);
  CHECK_EQ(get([] { return chip.opens; }), 1);
  CHECK_EQ(get([] { return chip.mixed; }), 0);
  // Gaps: opened again each time, and the sound goes on
  for (int i = 0; i < 3; i++) {
    CHECK(a.write(o, s.data(), 8820));
    { std::lock_guard<std::mutex> l(chip.m); chip.late = 1; chip.heard = 0; }
    CHECK(a.write(o, s.data(), 8820));
    sleep_ms(300);
    CHECK_EQ(get([] { return chip.opens; }), 2 + i);
    CHECK(get([] { return chip.heard; }) > 4000);
  }
  CHECK_EQ(get([] { return chip.mixed; }), 0);
  CHECK_EQ(a.xruns(), 3);
  a.stop();
}
#endif
