#!/bin/sh
# Runs sbradio on a real Squeezebox Radio, or sbtouch on a real Touch, without installing anything. Everything
# goes to the memory disk; a restart (Radio: hold the power button, Touch: pull the plug) brings the normal
# software back, whatever happened.
# On the device first: Settings > Advanced > Remote Login > on. The password is 1234 unless you changed it.
#   tools/try-on-device.sh ADDRESS [radio|touch]
set -eu
cd "$(dirname "$0")/.."
case ${2:-radio} in
  radio) name=sbradio out=out board=baby ;;
  touch) name=sbtouch out=out/touch board=fab4 ;;
  *) set -- ;;
esac
[ $# -ge 1 ] || { sed -n '2,6p' "$0"; exit 2; }
for f in $out/$name $out/shairport-sync third_party/certifi/certifi/cacert.pem; do [ -f $f ] || { echo "$f is missing: run ./build-device.sh ${2:-radio} first"; exit 1; }; done

w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
mkdir -p "$w/sb/share/fonts"
cp $out/$name $out/shairport-sync "$w/sb/"
cp image/files/usr/sbin/sbradio-run "$w/sb/$name-run"
cp assets/fonts/*.ttf "$w/sb/share/fonts/"
cp third_party/certifi/certifi/cacert.pem "$w/sb/share/ca-bundle.crt"
printf '#!/bin/sh\nname=%s board=%s device=%s\n' $name $board "${2:-radio}" > "$w/sb/go"
cat >> "$w/sb/go" <<'X'
grep -qi $board /proc/cpuinfo || { echo "This is not a Squeezebox of the kind \"$device\""; exit 1; }
[ -f /etc/init.d/squeezeplay ] || { echo "Unexpected software on this device"; exit 1; }
/etc/init.d/squeezeplay stopwdog   # keeps the hardware watchdog content while we change over
killall jive 2>/dev/null           # the script stops only its shell
sleep 2
killall -9 jive jive_alsa 2>/dev/null
export SB_BIN=/tmp/sb SB_SHARE=/tmp/sb/share SB_DATA=/tmp/sb/data
old=$(cat /var/run/squeezeplay.pid)
/tmp/sb/$name-run < /dev/null > /dev/null 2>&1 &
echo $! > /var/run/squeezeplay.pid
kill $old
sleep 8
echo "Running. The last messages:"
grep $name /var/log/messages | tail -15
X
chmod 755 "$w"/sb/go "$w"/sb/$name* "$w/sb/shairport-sync"
echo "Copying $(du -sm "$w" | cut -f1) MB to $1 and starting. The device asks for its password."
# Older firmware only knows old key types.
tar -C "$w" -cf - sb | ssh -oHostKeyAlgorithms=+ssh-rsa -oPubkeyAcceptedAlgorithms=+ssh-rsa -oStrictHostKeyChecking=accept-new "root@$1" \
  'cd /tmp && rm -rf sb && tar xf - && ./sb/go'
echo "To end the trial, restart the device."
