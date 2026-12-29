#!/bin/sh
# Runs on the device: puts our programs next to the original software, or takes them away again.
#   place.sh install|remove PROGRAM
# Nothing of the original system is overwritten: all files go to the part of the flash memory that a factory reset
# clears. /etc/squeezeos.version must stay as it is, because the device removes added files when it differs.
# The start script is changed last, when everything else is in place and compared. ROOT is only for tests.
set -e
R=${ROOT:-} P=$2
start=$R/etc/init.d/squeezeplay
original=$R/usr/sbin/squeezeplay-original
fail() { echo "$1" >&2; exit 1; }
is_original() { grep -q '/usr/bin/jive) &' "$1" 2>/dev/null; }
put() { # FROM TO MODE
	cp "$1" "$2.new" && chmod $3 "$2.new" && mv "$2.new" "$2" || { rm -f "$2.new"; fail "The flash memory could not be written"; }
}

case $1 in
install)
	cd "${0%/*}/files"
	md5sum -c ../sums > /dev/null 2>&1 || fail "The files did not arrive completely"
	need=5000
	[ -f "$R/usr/bin/$P" ] && need=3700  # an update replaces one file after the other
	[ "$(df -k "$R/" | tail -1 | awk '{print $4}')" -ge $need ] || fail "There is not enough room in the flash memory"
	is_original "$start" && put "$start" "$original" 755
	is_original "$original" || fail "The start script is not the one that was expected"
	mkdir -p "$R/usr/share/$P/fonts" "$R/etc/$P"
	for f in $(find usr -type f); do
		if [ -x $f ]; then put $f "$R/$f" 755; else put $f "$R/$f" 644; fi
	done
	sync
	for f in $(find usr -type f); do
		[ "$(md5sum < $f)" = "$(md5sum < "$R/$f")" ] || fail "What was written reads back differently"
	done
	"$R/usr/bin/$P" --version > /dev/null || fail "The program does not run on this device"
	# What was set during the trial
	if [ -f "$R/tmp/sb/data/settings" ] && [ ! -f "$R/etc/$P/settings" ]; then
		put "$R/tmp/sb/data/settings" "$R/etc/$P/settings" 600
	fi
	put etc/init.d/squeezeplay "$start" 755
	sync
	echo PLACED ;;
remove)
	is_original "$original" || fail "The original start script is missing"
	put "$original" "$start" 755
	sync
	rm -f "$R/usr/bin/$P" "$R/usr/bin/shairport-sync" "$R/usr/sbin/$P-run"
	rm -rf "$R/usr/share/$P"
	sync
	echo REMOVED ;;
*) exit 2 ;;
esac
