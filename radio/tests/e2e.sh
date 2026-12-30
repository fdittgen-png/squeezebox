#!/bin/sh
# Drives the whole program through the simulated house and checks what the other side saw.
# Needs root and iproute2.   e2e.sh PATH_TO_SBRADIO [PICTURE_DIR]
#                            e2e.sh PATH_TO_SBTOUCH [PICTURE_DIR]    with SBTOUCH_CARD, made by card.py
here=$(cd "$(dirname "$0")" && pwd)
bin=$(realpath "$1"); pics=${2:-}
t=$(mktemp -d); mkdir -p "$t/share" "$t/tmp"; ln -s "$here/../assets/fonts" "$t/share/fonts"
[ -n "$pics" ] || pics=$t
mkdir -p "$pics"
house=house.txt more=
if [ "$(basename "$bin")" = sbtouch ]; then
  house=house_touch.txt more="--media $(dirname "$SBTOUCH_CARD")"
  export SBTOUCH_MOUNTS="/dev/mmcblk0p1 $SBTOUCH_CARD vfat rw"
fi
sed "s#PICS#$pics#" "$here/$house" > "$t/script"
"$here/run-world.sh" "$t/log" "$bin" --no-hardware --data "$t/data" --share "$t/share" --tmp "$t/tmp" --wav "$t/out" --script "$t/script" $more 2> "$t/err" || { echo "FAIL: exit code"; tail -20 "$t/err"; exit 1; }
bad=0
grep "script: " "$t/err" && bad=1
want() { if grep -Eq "$2" "$t/log"; then echo "ok    $1"; else echo "FAIL  $1"; bad=1; fi; }
want "finds stations of the country"      'radio /json/stations/search\?countrycode=DE'
want "plays a station"                    'radio /stream/2'
want "tells the directory"                'radio /json/url/u2'
want "signs in at the music server"       'slim HELO device 12'
want "searches there with typed text"     'lms search items 0 100 menu:search search:ch'
want "plays from there"                   'slim STAT STMs'
want "sends the volume"                   'lms mixer volume 46'  # 40 at the server, then 6 clicks
want "skips"                              'lms button jump_fwd'
want "pauses"                             'slim STAT STMp'
want "resumes"                            'slim STAT STMr'
want "stops the server for another source" 'lms stop'
want "finds the BluOS player and its services" 'blu /Browse$'
want "starts music there"                 'blu /Add\?id=7&playnow=1'
if [ "$(grep -c 'blu /Add?id=7&playnow=1' "$t/log")" -ge 2 ]; then echo "ok    a preset starts it there again"; else echo "FAIL  a preset starts it there again"; bad=1; fi
want "sets the volume there"              'blu /Volume\?level=30'
want "follows its state"                  'blu /Status\?timeout=60&etag='
want "a preset returns to the server"     'lms playlist play file:///music/'
want "the alarm plays the last station"   'radio /stream/2'
if [ "$house" = house.txt ]; then
  want "shows the picture of an entry"    'lms GET /plugins/episode_'
  for v in add insert play; do want "$v is a button" "lms episode playlist $v\$"; done
fi
want "shows itself in the network"        'lsdp A'
if [ "$more" ]; then
  if grep -q "Second/CD1/1.flac" "$t/data/queue"; then echo "ok    plays from the card"; else echo "FAIL  plays from the card"; bad=1; fi
fi
air=$(dirname "$bin")/shairport-sync
if [ -x "$air" ]; then
  cp "$t/log" "$t/log1"
  printf 'wait 7000\nshot %s/50-airplay.ppm\nclick pause\nwait 4000\nquit x\n' "$pics" > "$t/script"
  WORLD_PHONE=10.9.0.3 "$here/run-world.sh" "$t/log" "$bin" $more --no-hardware --airplay "$air" --data "$t/data" --share "$t/share" --tmp "$t/tmp" --wav "$t/air" --script "$t/script" || bad=1
  want "a phone connects by AirPlay"      'phone RECORD RTSP/1.0 200'
  want "pause reaches the phone"          'remote /ctrl-int/1/playpause 99'
  if python3 -I "$here/tone.py" "$t/air" 500; then echo "ok    its sound arrives clean"; else echo "FAIL  its sound arrives clean"; bad=1; fi
fi
[ $bad = 0 ] || sed -n 1,200p "$t/log" | grep -v lsdp
[ "$pics" = "$t" ] || echo "pictures in $pics"
rm -rf "$t"
exit $bad
