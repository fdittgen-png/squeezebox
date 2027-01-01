// Settings of the Touch's outputs, and the pieces that are tested on their own.
#pragma once
#include "alsa.h"
#include "sink.h"

// outputs: 0 all sockets, up to 96 kHz; 1 optical and coaxial only, up to 192 kHz; 2 analogue only.
// fixed: full volume, for amplifiers with their own control.
void configure_outputs(Sink& s, int outputs, bool usb, bool fixed);
std::string usb_output(Sink& s);  // name of the USB converter in use, or ""
bool usb_present(Sink& s);

// The small loudspeaker inside. It can wake somebody up while the amplifier is off.
class SpeakerOut {
 public:
  bool open(const AudioConfig& c);  // 44.1 kHz stereo
  bool write(const int16_t* lr, int frames);
 private:
  Pcm pcm_;
};

struct SoundCard { int index = 0; std::string id, name; };
std::vector<SoundCard> parse_cards(const std::string& proc_asound_cards);
int best_rate(int in, const std::vector<int>& ascending);
void pack_samples(const int32_t* in, void* out, int n, SampleFormat f);
bool usb_needs_help(const std::string& stream0);
