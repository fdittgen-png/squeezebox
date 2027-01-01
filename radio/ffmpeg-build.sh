#!/bin/sh
# Builds FFmpeg's libavcodec and libavutil, and libavformat if demuxers are named, as small static libraries
# with nothing but the named parts. Everything stays under the LGPL 2.1 or later: no --enable-gpl, no --enable-nonfree.
#   ffmpeg-build.sh PREFIX OUTPUT_DIR "CFLAGS" CPU DECODERS [DEMUXERS PARSERS]
# PREFIX: tool prefix with a trailing dash, or "". CPU: for GCC, or "". The others: comma separated names. With demuxers
# it can also open files.
# Result: OUTPUT_DIR/lib and OUTPUT_DIR/include. Nothing is done when they are already there for the same arguments.
set -eu
top=$(cd "$(dirname "$0")" && pwd)
P=$1 CF=$3 CPU=$4 DEC=$5 DEM=${6:-} PAR=${7:-}
mkdir -p "$2"; OUT=$(cd "$2" && pwd)
key="$P|$CF|$CPU|$DEC|$DEM|$PAR|$(cksum < "$top/ffmpeg-build.sh")|$(cksum < "$top/fetch-deps.sh")"
[ "$(cat "$OUT/built" 2>/dev/null)" = "$key" ] && exit 0
B=$(mktemp -d); trap 'rm -rf "$B"' EXIT
# aac_fixed cuts off what exceeds full scale. Encoded music often does, a little. Leave 12 dB of room, so that the
# player's limiter can treat it: full scale is 2^29 instead of 2^31. Also drop an offset meant for 16 bit output.
(cd "$top/third_party/ffmpeg" && tar --exclude=.git -cf - .) | tar -xf - -C "$B"
cd "$B"
f=libavcodec/aac/aacdec_dsp_template.c
[ "$(grep -c 'output_fixed\[j\]\*128,' $f)" = 2 ] && [ "$(grep -c 'INT32_MIN, INT32_MAX-0x8000)+0x8000;' $f)" = 2 ]
sed -i 's/output_fixed\[j\]\*128,/output_fixed[j]*32,/; s/INT32_MIN, INT32_MAX-0x8000)+0x8000;/INT32_MIN, INT32_MAX);/' $f
set -- --prefix="$OUT" --cc="${P}gcc" --ar="${P}ar" --ranlib="${P}ranlib" --nm="${P}nm" --strip="${P}strip" \
  --disable-everything --disable-autodetect --disable-programs --disable-doc --disable-network --disable-debug \
  --disable-avdevice --disable-avfilter --disable-swscale --disable-x86asm --disable-runtime-cpudetect \
  --enable-static --disable-shared --optflags=-O2 --enable-decoder="$DEC" --extra-cflags="$CF"
if [ -n "$DEM" ]; then set -- "$@" --enable-demuxer="$DEM" --enable-parser="$PAR" --enable-protocol=file --enable-swresample;  # the last one for Opus
else set -- "$@" --disable-avformat --disable-swresample; fi
if [ -n "$P" ]; then set -- "$@" --enable-cross-compile --cross-prefix="$P" --target-os=linux --arch=arm --cpu="$CPU" --disable-neon --disable-thumb; fi
./configure "$@" > log 2>&1 || { tail -5 log; tail -20 ffbuild/config.log; exit 1; }
grep -q '^#define CONFIG_GPL 0' config.h && grep -q '^#define CONFIG_NONFREE 0' config.h
make -j"$(nproc)" install >> log 2>&1 || { grep -E "error" log | head -20; exit 1; }
printf %s "$key" > "$OUT/built"
ls -l "$OUT/lib/"*.a
