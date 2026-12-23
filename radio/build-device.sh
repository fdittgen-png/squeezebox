#!/bin/sh
# Cross-compiles for the device in a container.   build-device.sh [radio|touch]
# Result: out/sbradio and out/shairport-sync, or out/touch/sbtouch and out/touch/shairport-sync (all static).
set -eu
cd "$(dirname "$0")"
case ${1:-radio} in
  radio) image=linux-armv5-musl; tools=armv5-unknown-linux-musleabi/bin/armv5-unknown-linux-musleabi; cpu=arm926ej-s; name=sbradio; build=build-device; out=out; touch=OFF; ./fetch-deps.sh ;;
  touch) image=linux-armv6-musl; tools=armv6-linux-musleabihf-cross/bin/armv6-linux-musleabihf; cpu=arm1136jf-s; name=sbtouch; build=build-device-touch; out=out/touch; touch=ON; ./fetch-deps.sh touch ;;
  *) sed -n 2,3p "$0"; exit 2 ;;
esac
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/work" -w /work --entrypoint /bin/sh "${SBRADIO_TOOLCHAIN:-dockcross/$image:latest}" -ec '
  P=/usr/xcc/$0 cpu=$1 name=$2 B=$3 O=$4 touch=$5
  cat > /tmp/tc.cmake <<EOF
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR arm)
set(CMAKE_C_COMPILER $P-gcc)
set(CMAKE_CXX_COMPILER $P-g++)
set(CMAKE_ASM_COMPILER $P-gcc)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
EOF
  [ $touch = OFF ] || ./ffmpeg-build.sh $P- $B/ffmpeg $cpu
  cmake -B $B -G Ninja -DCMAKE_TOOLCHAIN_FILE=/tmp/tc.cmake -DSBRADIO_DEVICE=ON -DSBRADIO_TESTS=ON -DSB_TOUCH=$touch
  ninja -C $B
  mkdir -p $O
  extra=; [ $touch = OFF ] || extra="-fno-pie -no-pie"
  $P-strip -o $O/$name $B/$name
  [ $O/shairport-sync -nt airplay-build.sh ] || ./airplay-build.sh $P- $B/third_party/mbedtls /work/$O/shairport-sync "-mcpu=$cpu -marm $extra"
' "$tools" "$cpu" "$name" "$build" "$out" "$touch"
ls -l "$out"
