#!/bin/sh
# Builds shairport-sync (classic AirPlay, sound on standard output) as one static program.
#   airplay-build.sh PREFIX MBEDTLS_BUILD_DIR OUTPUT [CFLAGS]     PREFIX: tool prefix with a trailing dash, or ""
set -eu
top=$(cd "$(dirname "$0")" && pwd)
P=$1 MB=$(cd "$2" && pwd) OUT=$3 CF="-O2 -ffunction-sections -fdata-sections ${4:-}"
B=$(mktemp -d); trap 'rm -rf "$B"' EXIT
mkdir -p "$B/lib" "$B/inc"
CC=${P}gcc
printf '#define PACKAGE "popt"\n#define VERSION "1.19"\n#define POPT_SYSCONFDIR "/etc"\n#define HAVE_FNMATCH_H 1\n#define HAVE_STPCPY 1\n#define HAVE_STRERROR 1\n#define HAVE_VASPRINTF 1\n' > "$B/inc/config.h"
( mkdir "$B/popt"; cd "$B/popt"; for f in popt poptconfig popthelp poptint poptparse; do $CC $CF -w -DHAVE_CONFIG_H -D_GNU_SOURCE -I"$B/inc" -c "$top/third_party/popt/src/$f.c"; done; ${P}ar rcs "$B/lib/libpopt.a" *.o )

( mkdir "$B/cfg"; cd "$B/cfg"; for f in libconfig grammar scanner scanctx strbuf strvec util wincompat; do $CC $CF -w -DLIBCONFIG_STATIC -DHAVE_NEWLOCALE -DHAVE_USELOCALE -DHAVE_FREELOCALE -D_GNU_SOURCE -I"$top/third_party/libconfig/lib" -c "$top/third_party/libconfig/lib/$f.c"; done; ${P}ar rcs "$B/lib/libconfig.a" *.o )
rm "$B/inc/config.h"
cp "$top/third_party/popt/src/popt.h" "$top/third_party/libconfig/lib/libconfig.h" "$B/inc/"
cp "$MB"/library/libmbed*.a "$MB"/3rdparty/everest/libeverest.a "$MB"/3rdparty/p256-m/libp256m.a "$B/lib/"
cp -r "$top/third_party/shairport-sync" "$B/src"
cd "$B/src"
# The Radio's kernel (2.6.26) has no CLOCK_MONOTONIC_RAW (2.6.28): the call fails and the time is garbage.
grep -q '^#ifdef CLOCK_MONOTONIC_RAW$' common.c
sed -i 's/^#ifdef CLOCK_MONOTONIC_RAW$/#if 0/' common.c
autoreconf -fi >/dev/null 2>&1
# With mbedTLS 3 the answer to Apple-Challenge is encrypted with the public key instead of signed: iPhones hang up.
e='mbedtls_rsa_pkcs1_encrypt(trsa, mbedtls_ctr_drbg_random, &ctr_drbg,'
[ "$(grep -c "$e\$" common.c)" = 1 ]
sed -i 's/mbedtls_rsa_pkcs1_encrypt(trsa, mbedtls_ctr_drbg_random, &ctr_drbg,$/mbedtls_rsa_pkcs1_sign(trsa, mbedtls_ctr_drbg_random, \&ctr_drbg, MBEDTLS_MD_NONE,/' common.c
LIBS="-lmbedtls -lmbedx509 -lmbedcrypto -leverest -lp256m -lm -lpthread" \
CC=$CC CXX=${P}g++ CFLAGS="$CF -I$B/inc -I$top/third_party/mbedtls/include" CXXFLAGS="$CF" LDFLAGS="-static -Wl,--gc-sections -L$B/lib" \
  ./configure ${P:+--host=arm-linux} --with-os=linux --without-pkg-config --with-stdout --with-metadata --with-tinysvcmdns --with-ssl=mbedtls \
  --without-configfiles --without-create-user-group --sysconfdir=/etc > "$B/log" 2>&1 || { tail -30 "$B/log"; exit 1; }
make -j"$(nproc)" >> "$B/log" 2>&1 || { grep -E "error|undefined" "$B/log" | head -20; tail -5 "$B/log"; exit 1; }
mkdir -p "$(dirname "$OUT")"
${P}strip -o "$OUT" shairport-sync
"$CC" -dumpmachine; ls -l "$OUT"
