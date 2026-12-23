#!/bin/sh
# Fetches the third-party sources at fixed revisions into third_party/ (not part of this repository).
#   fetch-deps.sh [touch]
set -eu
cd "$(dirname "$0")"
mkdir -p third_party
get() { # directory, repository, commit
  d=third_party/$1
  [ "$(git -C "$d" rev-parse HEAD 2>/dev/null)" = "$3" ] && [ -e "$d/.git" ] && return
  rm -rf "$d"
  git init -q "$d"
  git -C "$d" remote add origin "https://github.com/$2"
  git -C "$d" fetch -q --depth 1 origin "$3"
  git -C "$d" checkout -q FETCH_HEAD
  if [ -f "$d/.gitmodules" ] && [ "$1" != freetype ] && [ "$1" != inter ]; then git -C "$d" submodule update -q --init --depth 1; fi
  echo "fetched $1"
}
get mbedtls  Mbed-TLS/mbedtls  107ea89daaefb9867ea9121002fbbdf926780e98  # 3.6.2
get fdk-aac  mstorsjo/fdk-aac  716f4394641d53f0d79c9ddac3fa93b03a49f278  # 2.0.3
get dr_libs  mackron/dr_libs   dfbebc36e7a17a0f9511798c1bd77d96f0e74413
get stb      nothings/stb      21866938dc8288aec83f31bb02e655a0d3847cd7
get freetype freetype/freetype 42608f77f20749dd6ddc9e0536788eaad70ea4b5  # 2.13.3
get opus     xiph/opus         ddbe48383984d56acd9e1ab6a090c54ca6b735a6  # 1.5.2
get ogg      xiph/ogg          e1774cd77f471443541596e09078e78fdc342e4f  # 1.3.5
get tremor   sezero/tremor     18a673fc97d95dffff3ccdeea7d493b2a6ab4481
get libmad   markjeee/libmad   c2f96fa4166446ac99449bdf6905f4218fb7d6b5
get inter    rsms/inter        2ce9119398be143fa289c3e180824db1b7ed803e  # 4.0, for the font
# For the Touch, which plays files from memory cards and USB drives
[ "${1:-}" != touch ] || get ffmpeg FFmpeg/FFmpeg b591b1fc0f69af869a2462963b96ef8aeeb456b6  # 8.1.4
# For the AirPlay receiver, a program of its own
get shairport-sync mikebrady/shairport-sync  0b1c4391ffd398e7b145eb4b98416261380adeea  # 4.3.7
get libconfig      hyperrealm/libconfig      a211339ea575bb1253e3e24eee47089249f6bda1  # 1.8.3
get popt           rpm-software-management/popt 9ebcf8f6cbd599002176f97850ddebf60a35bc42  # 1.19
get certifi        certifi/python-certifi         bf6a4859116b0cba96673893e394298bbe529b1f  # Mozilla's CA certificates
