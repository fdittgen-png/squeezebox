#!/bin/sh
# Runs a command in a network of its own, together with the simulated house of world.py.
# Needs root and iproute2.   run-world.sh LOGFILE COMMAND...
set -e
here=$(cd "$(dirname "$0")" && pwd)
log=$1; shift
rm -f "$log"
n=$$
ip netns add world$n
ip netns add radio$n
mkdir -p /etc/netns/radio$n  # no DNS there: fail at once instead of waiting
echo 'nameserver 127.0.0.1' > /etc/netns/radio$n/resolv.conf
cleanup() { [ -z "$pid" ] || kill $pid 2>/dev/null || true; ip netns del world$n; ip netns del radio$n; rm -rf /etc/netns/radio$n; }
trap cleanup EXIT
ip link add vr$n type veth peer name vw$n
ip link set vr$n netns radio$n name eth0
ip link set vw$n netns world$n name eth0
for x in "radio$n 10.9.0.3" "world$n 10.9.0.2"; do
  ns=${x% *}; ip=${x#* }
  ip -n $ns addr add $ip/24 broadcast 10.9.0.255 dev eth0
  ip -n $ns link set lo up
  ip -n $ns link set eth0 up
  ip -n $ns route add default dev eth0
done
ip netns exec world$n env -u http_proxy -u https_proxy python3 "$here/world.py" 10.9.0.2 10.9.0.255 "$log" &
pid=$!
i=0; while ! grep -q ready "$log" 2>/dev/null; do i=$((i+1)); [ $i -lt 100 ] || exit 1; sleep 0.1; done
SBRADIO_DIRECTORY=http://10.9.0.2:8000 ip netns exec radio$n "$@"
