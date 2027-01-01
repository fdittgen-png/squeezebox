// Decoders behind one interface. All of them are integer implementations.
#pragma once
#include <memory>
#include <string>
#include <vector>

#include "util.h"

// Compressed bytes. read() blocks; 0 is the end, negative an error.
struct ByteSource {
  virtual ~ByteSource() {}
  virtual int read(uint8_t* b, int n) = 0;
};

struct PcmBlock {
  std::vector<int32_t> lr;  // stereo, full scale 2^27
  int rate = 0;
  void clear() { lr.clear(); }
  int frames() const { return (int)lr.size() / 2; }
};

struct RawPcm { int rate = 44100, bits = 16, channels = 2; bool big_endian = false; };

class Decoder {
 public:
  virtual ~Decoder() {}
  virtual bool decode(PcmBlock& out) = 0;  // false at the end or on a fatal error
  std::string codec;                        // "MP3", "AAC", ... for display
  int bitrate = 0;                          // kbit/s when known
  std::string title;                        // from Vorbis comments, changes when a new song starts
};

// hint: codec name, file extension or MIME type; the data itself is looked at when the hint is unknown.
std::unique_ptr<Decoder> make_decoder(ByteSource& src, const std::string& hint);
std::unique_ptr<Decoder> make_pcm_decoder(ByteSource& src, const RawPcm& f);
// "mp3", "aac", "ogg", "flac", "wav", "mp4" or ""
std::string codec_from_hint(const std::string& hint);
