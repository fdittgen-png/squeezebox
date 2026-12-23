#!/bin/sh
# Runs on the device, in /tmp/sb: changes over from the software that runs to ours, until the next restart.
#   go PROGRAM HARDWARE     for example: go sbradio baby
P=$1
grep -qi "^Hardware.*$2" /proc/cpuinfo || { echo "This is another device"; exit 1; }
[ -f /etc/init.d/squeezeplay ] || { echo "Unexpected software on this device"; exit 1; }
cd /tmp/sb || exit 1
/etc/init.d/squeezeplay stopwdog   # keeps the hardware watchdog content while we change over
killall jive 2>/dev/null           # the script stops only its shell
sleep 2
killall -9 jive jive_alsa 2>/dev/null
killall -9 $P shairport-sync 2>/dev/null
export SB_BIN=/tmp/sb SB_SHARE=/tmp/sb/share SB_DATA=/tmp/sb/data
old=$(cat /var/run/squeezeplay.pid)
/tmp/sb/$P-run < /dev/null > /dev/null 2>&1 &
echo $! > /var/run/squeezeplay.pid
kill $old
sleep 8
if [ -f /tmp/$P.alive ]; then echo "RUNNING"; else echo "NOT RUNNING"; fi
grep $P /var/log/messages | tail -15
