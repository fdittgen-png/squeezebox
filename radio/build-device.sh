#!/bin/sh
# Cross-compiles for the Radio in a container. Result: out/sbradio and out/shairport-sync
# (both static).
set -eu
cd "$(dirname "$0")"
./fetch-deps.sh
IMAGE=${SBRADIO_TOOLCHAIN:-dockcross/linux-armv5-musl:latest}
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/work" -w /work --entrypoint /bin/sh "$IMAGE" -ec '
  P=/usr/xcc/armv5-unknown-linux-musleabi/bin/armv5-unknown-linux-musleabi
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
  cmake -B build-device -G Ninja -DCMAKE_TOOLCHAIN_FILE=/tmp/tc.cmake -DSBRADIO_DEVICE=ON -DSBRADIO_TESTS=ON
  ninja -C build-device
  mkdir -p out
  $P-strip -o out/sbradio build-device/sbradio
  [ out/shairport-sync -nt airplay-build.sh ] || ./airplay-build.sh $P- build-device/third_party/mbedtls /work/out/shairport-sync "-mcpu=arm926ej-s -marm"
'
ls -l out
