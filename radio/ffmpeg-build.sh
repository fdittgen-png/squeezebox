#!/bin/sh
# Builds the few parts of FFmpeg that play files from a memory card or a USB drive. Everything here is under the
# LGPL 2.1 or later.   ffmpeg-build.sh TOOL_PREFIX OUTPUT_DIR [CPU]      (an empty prefix builds for this computer)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
prefix=$1; out=$(mkdir -p "$2" && cd "$2" && pwd); cpu=${3:-}
decoders=alac,ape,wavpack,wmav1,wmav2,wmapro,wmalossless,wmavoice,flac,mp1,mp2,mp3,aac,vorbis,opus,tta,tak,mpc7,mpc8,shorten
decoders=$decoders,dsd_lsbf,dsd_msbf,dsd_lsbf_planar,dsd_msbf_planar,adpcm_ms,adpcm_ima_wav,adpcm_ima_qt,pcm_alaw,pcm_mulaw,pcm_u8,pcm_s8
decoders=$decoders,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be,pcm_s32le,pcm_s32be,pcm_f32le,pcm_f32be,pcm_f64le,pcm_f64be,ac3,eac3,dca,mjpeg
demuxers=aac,ac3,eac3,dts,aiff,ape,asf,au,caf,dsf,flac,iff,matroska,mov,mp3,mpc,mpc8,ogg,shorten,tak,tta,w64,wav,wv
parsers=aac,ac3,dca,flac,mpegaudio,opus,tak,vorbis
stamp="$(git -C "$here/third_party/ffmpeg" rev-parse HEAD) 2 $cpu $decoders $demuxers $parsers"
[ "$(cat "$out/stamp" 2>/dev/null)" = "$stamp" ] && exit 0
set -- --prefix="$out" --disable-everything --disable-autodetect --disable-programs --disable-doc --disable-network --disable-debug \
  --disable-avdevice --disable-avfilter --disable-swscale --enable-decoder=$decoders --enable-demuxer=$demuxers --enable-parser=$parsers --enable-protocol=file
if [ -n "$prefix" ]; then set -- "$@" --enable-cross-compile --cross-prefix="$prefix" --arch=arm --target-os=linux --cpu="$cpu" --disable-neon --disable-thumb --extra-cflags="-marm -fno-pie -ffunction-sections -fdata-sections"
else set -- "$@" --disable-x86asm; fi
b=$out/build; rm -rf "$b"; mkdir -p "$b"; cd "$b"
"$here/third_party/ffmpeg/configure" "$@" > configure.log 2>&1 || { tail -30 configure.log ffbuild/config.log; exit 1; }
make -j"$(nproc)" install > make.log 2>&1 || { grep -m5 -B2 -A5 "error" make.log; exit 1; }
cd "$out"; rm -rf "$b"
echo "$stamp" > "$out/stamp"
