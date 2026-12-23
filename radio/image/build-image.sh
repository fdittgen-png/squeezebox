#!/bin/sh
# Builds the firmware image for the Squeezebox Radio ("baby").
#
# The kernel, the drivers and the original software are proprietary in part and are not in this repository.
# They come from the community's firmware image, which is downloaded and checked. This script adds sbradio
# and changes one start script; everything else stays as it is. The boot loader is not touched at all.
#
# Needs: root or fakeroot, util-linux (fsck.cramfs, mkfs.cramfs), curl, unzip, python3.
# Before: ./build-device.sh     Result: out/custom.baby.bin and out/custom.baby.version
set -eu
cd "$(dirname "$0")/.."
if [ "$(id -u)" != 0 ]; then exec fakeroot -- "$0" "$@"; fi

NAME=baby_9.0.2_r17164
URL=https://downloads.sourceforge.net/project/lmsclients/squeezeos/$NAME.zip
SHA=465c81c258d8fb9058d8f6581887c7ab3eb666a506a1957bbe49bcc6837555dd
for f in out/sbradio out/shairport-sync third_party/certifi/certifi/cacert.pem; do
  [ -f "$f" ] || { echo "$f is missing: run ./build-device.sh first"; exit 1; }
done
version=$(sed -n 's/^#define SBRADIO_VERSION "\(.*\)"/\1/p' src/app.h)

mkdir -p download out
zip=download/$NAME.zip
[ -f $zip ] || curl -fL --retry 3 -A sbradio-build -o $zip "$URL"
echo "$SHA  $zip" | sha256sum -c -

w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
unzip -q $zip $NAME.bin -d "$w"
mkdir "$w/img"
unzip -q "$w/$NAME.bin" -d "$w/img"
(cd "$w/img" && tr -d '\r' < upgrade.md5 | md5sum -c -)

fsck.cramfs --extract="$w/root" "$w/img/root.cramfs"
r=$w/root
# Only ever change files that are known: a different base image must not be patched blindly.
grep -q '/usr/bin/jive) &' "$r/etc/init.d/squeezeplay"
grep -q '/etc/init.d/squeezeplay start' "$r/etc/init.d/rcS"
grep -q 'squeezeplay.pid' "$r/etc/watchdog.conf"

mv "$r/etc/init.d/squeezeplay" "$r/usr/sbin/squeezeplay-original"
install -m 755 image/files/etc/init.d/squeezeplay "$r/etc/init.d/squeezeplay"
install -m 755 image/files/usr/sbin/sbradio-run "$r/usr/sbin/sbradio-run"
install -m 755 out/sbradio out/shairport-sync "$r/usr/bin/"
install -d "$r/usr/share/sbradio/fonts"
install -m 644 assets/fonts/* "$r/usr/share/sbradio/fonts/"
install -m 644 third_party/certifi/certifi/cacert.pem "$r/usr/share/sbradio/ca-bundle.crt"
# The first line stays, because servers and the original software compare it. Any difference in the rest
# makes the Radio treat the first start as an upgrade, which clears old copies of system files.
echo "sbradio $version $(sha256sum out/sbradio | cut -c1-12)" >> "$r/etc/squeezeos.version"

# Same time for everything, so that the same input gives the same image
find "$r" -exec touch -h -d @1700000000 {} +
mkfs.cramfs -n Compressed "$r" "$w/img/root.cramfs"
fsck.cramfs "$w/img/root.cramfs"
size=$(stat -c %s "$w/img/root.cramfs")
[ "$size" -lt $((30 * 1024 * 1024)) ] || { echo "The root file system is too large for the flash volume"; exit 1; }

(cd "$w/img" && md5sum zImage root.cramfs > upgrade.md5 && cp "$r/etc/squeezeos.version" jive.version)
# The Radio unpacks while it downloads: the order matters, and extra fields are not understood.
python3 -I - "$w/img" out/custom.baby.bin <<'PY'
import sys, zipfile
src, dst = sys.argv[1:]
with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
    for n in ("jive.version", "board.version", "upgrade.md5", "zImage", "root.cramfs"):
        i = zipfile.ZipInfo(n, (2023, 11, 14, 0, 0, 0))
        i.compress_type = zipfile.ZIP_DEFLATED
        with open(src + "/" + n, "rb") as f:
            z.writestr(i, f.read())
PY
cp "$r/etc/squeezeos.version" out/custom.baby.version
(cd out && sha256sum custom.baby.bin custom.baby.version > SHA256SUMS)
ls -l out/custom.baby.*
echo "Root file system: $((size / 1024)) KB. How to install: docs/install.md"
