#!/bin/bash
# Build recipe: snapclient (Snapcast client)
# Repo: https://github.com/badaix/snapcast
# Build system: cmake
# Issues: #58

SNAPCLIENT_REPO="https://github.com/badaix/snapcast"
SNAPCLIENT_BRANCH="master"
SNAPCLIENT_SRC="${WORK_DIR}/snapcast"
SNAPCLIENT_STAGING="${STAGING_DIR}/snapclient"

# Create CMake toolchain file for ARM cross-compilation
create_cmake_toolchain() {
    local toolchain_file="${WORK_DIR}/arm-toolchain.cmake"

    cat > "${toolchain_file}" << CMAKE
# CMake toolchain file for Squeezebox Touch (ARM1136JF-S)
set(CMAKE_SYSTEM_NAME Linux)
set(CMAKE_SYSTEM_PROCESSOR arm)

set(CMAKE_SYSROOT ${SYSROOT})

set(CMAKE_C_COMPILER ${TOOLCHAIN_DIR}/${CROSS_PREFIX}gcc)
set(CMAKE_CXX_COMPILER ${TOOLCHAIN_DIR}/${CROSS_PREFIX}g++)
set(CMAKE_AR ${TOOLCHAIN_DIR}/${CROSS_PREFIX}ar)
set(CMAKE_RANLIB ${TOOLCHAIN_DIR}/${CROSS_PREFIX}ranlib)
set(CMAKE_STRIP ${TOOLCHAIN_DIR}/${CROSS_PREFIX}strip)

set(CMAKE_C_FLAGS "${ARCH_FLAGS}" CACHE STRING "" FORCE)
set(CMAKE_CXX_FLAGS "${ARCH_FLAGS}" CACHE STRING "" FORCE)

set(CMAKE_FIND_ROOT_PATH ${SYSROOT})
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
CMAKE

    echo "${toolchain_file}"
}

# Clone source
clone_source "${SNAPCLIENT_REPO}" "${SNAPCLIENT_BRANCH}" "${SNAPCLIENT_SRC}"

# Create toolchain file
TOOLCHAIN_FILE="$(create_cmake_toolchain)"
echo "Using CMake toolchain: ${TOOLCHAIN_FILE}"

# Cross-compile snapclient
echo "Cross-compiling snapclient..."
pushd "${SNAPCLIENT_SRC}" >/dev/null

mkdir -p build
cd build

cmake \
    -DCMAKE_TOOLCHAIN_FILE="${TOOLCHAIN_FILE}" \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DBUILD_SERVER=OFF \
    -DBUILD_WITH_AVAHI=ON \
    -DBUILD_WITH_PULSE=OFF \
    ..

make -j"$(nproc)"

popd >/dev/null

# Strip binary
strip_and_report "${SNAPCLIENT_SRC}/build/bin/snapclient" "snapclient"

# Stage output
mkdir -p "${SNAPCLIENT_STAGING}/usr/bin"
mkdir -p "${SNAPCLIENT_STAGING}/etc/init.d"
mkdir -p "${SNAPCLIENT_STAGING}/etc/default"

cp "${SNAPCLIENT_SRC}/build/bin/snapclient" "${SNAPCLIENT_STAGING}/usr/bin/"

# Create default config
cat > "${SNAPCLIENT_STAGING}/etc/default/snapclient" << 'CONF'
# Snapclient defaults for Squeezebox Touch
SNAPCLIENT_OPTS="--host=<server_ip> --soundcard=default --player=alsa"
CONF

# Create init script
cat > "${SNAPCLIENT_STAGING}/etc/init.d/snapclient" << 'INIT'
#!/bin/sh
### BEGIN INIT INFO
# Provides:          snapclient
# Required-Start:    $network $remote_fs
# Required-Stop:     $network $remote_fs
# Default-Start:     2 3 4 5
# Default-Stop:      0 1 6
# Description:       Snapcast client for Squeezebox Touch
### END INIT INFO

DAEMON=/usr/bin/snapclient
PIDFILE=/var/run/snapclient.pid
DEFAULTS=/etc/default/snapclient
NAME=snapclient

# Source defaults
[ -f "${DEFAULTS}" ] && . "${DEFAULTS}"

case "$1" in
    start)
        echo "Starting ${NAME}..."
        start-stop-daemon --start --background --make-pidfile \
            --pidfile "${PIDFILE}" --exec "${DAEMON}" -- ${SNAPCLIENT_OPTS}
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
chmod +x "${SNAPCLIENT_STAGING}/etc/init.d/snapclient"

# Verify with QEMU if available
verify_with_qemu "${SNAPCLIENT_STAGING}/usr/bin/snapclient"

echo "snapclient staged to: ${SNAPCLIENT_STAGING}"
