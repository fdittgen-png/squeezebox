#!/bin/bash
# Build recipe: shairport-sync (AirPlay receiver)
# Repo: https://github.com/mikebrady/shairport-sync
# Build system: autotools
# Issues: #57

SHAIRPORT_REPO="https://github.com/mikebrady/shairport-sync"
SHAIRPORT_BRANCH="master"
SHAIRPORT_SRC="${WORK_DIR}/shairport-sync"
SHAIRPORT_STAGING="${STAGING_DIR}/shairport-sync"

# Build cross-compile dependencies if they are not in the sysroot
build_shairport_deps() {
    echo "Checking shairport-sync dependencies..."

    local deps_dir="${WORK_DIR}/shairport-deps"
    mkdir -p "${deps_dir}"

    # libconfig
    if [ ! -f "${SYSROOT}/usr/lib/libconfig.so" ]; then
        echo "  Building libconfig..."
        local libconfig_dir="${deps_dir}/libconfig"
        if [ ! -d "${libconfig_dir}" ]; then
            git clone --depth 1 https://github.com/hyperrealm/libconfig "${libconfig_dir}"
        fi
        pushd "${libconfig_dir}" >/dev/null
        autoreconf -i -f
        ./configure --host=arm-poky-linux-gnueabi --prefix=/usr \
            CFLAGS="${CFLAGS}" LDFLAGS="${LDFLAGS}"
        make -j"$(nproc)"
        make install DESTDIR="${SYSROOT}"
        popd >/dev/null
    fi

    # libpopt
    if [ ! -f "${SYSROOT}/usr/lib/libpopt.so" ]; then
        echo "  Building libpopt..."
        local popt_dir="${deps_dir}/popt"
        if [ ! -d "${popt_dir}" ]; then
            git clone --depth 1 https://github.com/rpm-software-management/popt "${popt_dir}"
        fi
        pushd "${popt_dir}" >/dev/null
        autoreconf -i -f
        ./configure --host=arm-poky-linux-gnueabi --prefix=/usr \
            CFLAGS="${CFLAGS}" LDFLAGS="${LDFLAGS}"
        make -j"$(nproc)"
        make install DESTDIR="${SYSROOT}"
        popd >/dev/null
    fi

    # libsoxr (optional, for interpolation)
    if [ ! -f "${SYSROOT}/usr/lib/libsoxr.so" ]; then
        echo "  Building libsoxr..."
        local soxr_dir="${deps_dir}/soxr"
        if [ ! -d "${soxr_dir}" ]; then
            git clone --depth 1 https://github.com/chirlu/soxr "${soxr_dir}"
        fi
        pushd "${soxr_dir}" >/dev/null
        mkdir -p build && cd build
        cmake \
            -DCMAKE_C_COMPILER="${CC}" \
            -DCMAKE_SYSROOT="${SYSROOT}" \
            -DCMAKE_C_FLAGS="${ARCH_FLAGS}" \
            -DCMAKE_INSTALL_PREFIX=/usr \
            -DBUILD_SHARED_LIBS=ON \
            -DWITH_OPENMP=OFF \
            ..
        make -j"$(nproc)"
        make install DESTDIR="${SYSROOT}"
        popd >/dev/null
    fi
}

# Clone source
clone_source "${SHAIRPORT_REPO}" "${SHAIRPORT_BRANCH}" "${SHAIRPORT_SRC}"

# Build dependencies
build_shairport_deps

# Cross-compile shairport-sync
echo "Cross-compiling shairport-sync..."
pushd "${SHAIRPORT_SRC}" >/dev/null

autoreconf -i -f
./configure \
    --host=arm-poky-linux-gnueabi \
    --with-alsa \
    --with-avahi \
    --with-ssl=openssl \
    --prefix=/usr \
    CFLAGS="${CFLAGS}" \
    LDFLAGS="${LDFLAGS}"

make -j"$(nproc)"

popd >/dev/null

# Strip binary
strip_and_report "${SHAIRPORT_SRC}/shairport-sync" "shairport-sync"

# Stage output
mkdir -p "${SHAIRPORT_STAGING}/usr/bin"
mkdir -p "${SHAIRPORT_STAGING}/etc/init.d"
mkdir -p "${SHAIRPORT_STAGING}/etc"

cp "${SHAIRPORT_SRC}/shairport-sync" "${SHAIRPORT_STAGING}/usr/bin/"

# Create default config
cat > "${SHAIRPORT_STAGING}/etc/shairport-sync.conf" << 'CONF'
// shairport-sync configuration for Squeezebox Touch
general = {
    name = "Squeezebox Touch";
    interpolation = "basic";
    output_backend = "alsa";
    mdns_backend = "avahi";
    port = 5000;
    drift_tolerance_in_seconds = 0.002;
};

alsa = {
    output_device = "default";
    mixer_control_name = "DAC";
    mixer_device = "default";
};

metadata = {
    enabled = "yes";
    include_cover_art = "yes";
    pipe_name = "/tmp/shairport-sync-metadata";
};
CONF

# Create init script
cat > "${SHAIRPORT_STAGING}/etc/init.d/shairport-sync" << 'INIT'
#!/bin/sh
### BEGIN INIT INFO
# Provides:          shairport-sync
# Required-Start:    $network $remote_fs
# Required-Stop:     $network $remote_fs
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Description:       AirPlay receiver for Squeezebox Touch
### END INIT INFO

DAEMON=/usr/bin/shairport-sync
PIDFILE=/var/run/shairport-sync.pid
CONF=/etc/shairport-sync.conf
NAME=shairport-sync

case "$1" in
    start)
        echo "Starting ${NAME}..."
        start-stop-daemon --start --background --make-pidfile \
            --pidfile "${PIDFILE}" --exec "${DAEMON}" -- -c "${CONF}"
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
chmod +x "${SHAIRPORT_STAGING}/etc/init.d/shairport-sync"

# Verify with QEMU if available
verify_with_qemu "${SHAIRPORT_STAGING}/usr/bin/shairport-sync"

echo "shairport-sync staged to: ${SHAIRPORT_STAGING}"
