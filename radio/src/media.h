// Files on a memory card or USB drive: decoding with exact seeking and without gaps, tags, covers, pictures.
#pragma once
#include "decode.h"
#include "gfx.h"

struct Tags {
  std::string title, artist, album_artist, album, genre;
  int track = 0, disc = 0, year = 0, seconds = 0;
  bool compilation = false;
};
bool is_audio_file(const std::string& name);
bool is_picture_file(const std::string& name);
bool is_playlist_file(const std::string& name);
bool read_tags(const std::string& path, Tags& out);
std::string embedded_cover(const std::string& path);  // the picture file inside a music file, or ""
// Decodes a picture in a size close to the wanted one, so that a photo of 20 megapixels fits into memory, and
// turns it the way the camera was held. Not limited to files: covers come as data.
Image decode_picture(const std::string& data, int max_w, int max_h);

class MediaFile : public Decoder {
 public:
  enum Gain { Off, Track, Album };  // play everything equally loud, as far as the file knows how loud it is
  static std::unique_ptr<MediaFile> open(const std::string& path, int start_ms = 0, Gain gain = Off, std::string* error = nullptr);
  virtual int duration_ms() const = 0;
};
