#!/bin/bash
# Build recipe: gmrender-resurrect (UPnP/DLNA renderer)
# Repo: https://github.com/hzeller/gmrender-resurrect
# Build system: autotools
# Issues: #59

GMRENDER_REPO="https://github.com/hzeller/gmrender-resurrect"
GMRENDER_BRANCH="master"
GMRENDER_SRC="${WORK_DIR}/gmrender-resurrect"
GMRENDER_STAGING="${STAGING_DIR}/gmrender"

# Clone source
clone_source "${GMRENDER_REPO}" "${GMRENDER_BRANCH}" "${GMRENDER_SRC}"

# Cross-compile gmrender-resurrect
echo "Cross-compiling gmrender-resurrect..."
pushd "${GMRENDER_SRC}" >/dev/null

autoreconf -i -f

./configure \
    --host=arm-poky-linux-gnueabi \
    --prefix=/usr \
    CFLAGS="${CFLAGS}" \
    LDFLAGS="${LDFLAGS}" \
    PKG_CONFIG_PATH="${SYSROOT}/usr/lib/pkgconfig"

make -j"$(nproc)"

popd >/dev/null

# Strip binary
strip_and_report "${GMRENDER_SRC}/src/gmediarender" "gmrender"

# Stage output
mkdir -p "${GMRENDER_STAGING}/usr/bin"
mkdir -p "${GMRENDER_STAGING}/etc/init.d"

cp "${GMRENDER_SRC}/src/gmediarender" "${GMRENDER_STAGING}/usr/bin/gmrender"

# Create init script
cat > "${GMRENDER_STAGING}/etc/init.d/upnp-renderer" << 'INIT'
#!/bin/sh
### BEGIN INIT INFO
# Provides:          upnp-renderer
# Required-Start:    $network $remote_fs
# Required-Stop:     $network $remote_fs
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Description:       UPnP/DLNA renderer for Squeezebox Touch
### END INIT INFO

DAEMON=/usr/bin/gmrender
PIDFILE=/var/run/upnp-renderer.pid
NAME=upnp-renderer
FRIENDLY_NAME="Squeezebox Touch"

case "$1" in
    start)
        echo "Starting ${NAME}..."
        start-stop-daemon --start --background --make-pidfile \
            --pidfile "${PIDFILE}" --exec "${DAEMON}" -- \
            -f "${FRIENDLY_NAME}" --gstout-audiosink=alsasink
        ;;
    stop)
        echo "Stopping ${NAME}..."
        start-stop-daemon --stop --pidfile "${PIDFILE}" --retry 10
        rm -f "${PIDFILE}"
        ;;
    restart)
        $0 stop
        sleep 1
        $0 start
        ;;
    status)
        if [ -f "${PIDFILE}" ] && kill -0 "$(cat "${PIDFILE}")" 2>/dev/null; then
            echo "${NAME} is running (PID $(cat "${PIDFILE}"))"
        else
            echo "${NAME} is not running"
            exit 1
        fi
        ;;
    *)
        echo "Usage: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac
exit 0
INIT
chmod +x "${GMRENDER_STAGING}/etc/init.d/upnp-renderer"

# Verify with QEMU if available
verify_with_qemu "${GMRENDER_STAGING}/usr/bin/gmrender"

echo "gmrender-resurrect staged to: ${GMRENDER_STAGING}"
