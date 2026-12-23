#!/bin/sh
# Runs sbradio on a real Squeezebox Radio without installing anything. Everything goes to the memory disk;
# restarting the Radio (hold the power button) brings the normal software back, whatever happened.
#
# On the Radio first: Settings > Advanced > Remote Login > on. The password is 1234 unless you changed it.
#   tools/try-on-radio.sh ADDRESS_OF_THE_RADIO
set -eu
cd "$(dirname "$0")/.."
[ $# = 1 ] || { sed -n '2,7p' "$0"; exit 2; }
for f in out/sbradio out/shairport-sync third_party/certifi/certifi/cacert.pem; do [ -f $f ] || { echo "$f is missing: run ./build-device.sh first"; exit 1; }; done

w=$(mktemp -d)
trap 'rm -rf "$w"' EXIT
mkdir -p "$w/sb/share/fonts"
cp out/sbradio out/shairport-sync image/files/usr/sbin/sbradio-run "$w/sb/"
cp assets/fonts/*.ttf "$w/sb/share/fonts/"
cp third_party/certifi/certifi/cacert.pem "$w/sb/share/ca-bundle.crt"
cat > "$w/sb/go" <<'X'
#!/bin/sh
grep -qi baby /proc/cpuinfo || { echo "This is not a Squeezebox Radio"; exit 1; }
[ -f /etc/init.d/squeezeplay ] || { echo "Unexpected software on this Radio"; exit 1; }
/etc/init.d/squeezeplay stopwdog   # keeps the hardware watchdog content while we change over
killall jive 2>/dev/null           # the script stops only its shell
sleep 2
killall -9 jive jive_alsa 2>/dev/null
export SB_BIN=/tmp/sb SB_SHARE=/tmp/sb/share SB_DATA=/tmp/sb/data
old=$(cat /var/run/squeezeplay.pid)
/tmp/sb/sbradio-run < /dev/null > /dev/null 2>&1 &
echo $! > /var/run/squeezeplay.pid
kill $old
sleep 8
echo "Running. The last messages:"
grep sbradio /var/log/messages | tail -15
X
chmod 755 "$w"/sb/go "$w"/sb/sbradio* "$w/sb/shairport-sync"
echo "Copying 4 MB to $1 and starting. The Radio asks for its password."
# Older firmware only knows old key types.
tar -C "$w" -cf - sb | ssh -oHostKeyAlgorithms=+ssh-rsa -oPubkeyAcceptedAlgorithms=+ssh-rsa -oStrictHostKeyChecking=accept-new "root@$1" \
  'cd /tmp && rm -rf sb && tar xf - && ./sb/go'
echo "To end the trial, restart the Radio."
