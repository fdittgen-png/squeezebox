#!/bin/bash
set -euo pipefail

# Master cross-compilation script for Squeezebox Touch third-party packages.
#
# Usage: ./build/cross-compile.sh [shairport-sync|snapclient|gmrender|all]
#
# Environment:
#   TOOLCHAIN_DIR   - path to toolchain (default: /opt/poky/sysroots/x86_64-pokysdk-linux/usr/bin/armv6-poky-linux-gnueabi)
#   SYSROOT         - path to ARM sysroot (default: /opt/poky/sysroots/armv6-poky-linux-gnueabi)
#   WORK_DIR        - build working directory (default: /tmp/squeezebox-build)
#   STAGING_DIR     - output staging directory (default: /tmp/squeezebox-staging)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RECIPE_DIR="${SCRIPT_DIR}/recipes"

# Toolchain defaults
TOOLCHAIN_DIR="${TOOLCHAIN_DIR:-/opt/poky/sysroots/x86_64-pokysdk-linux/usr/bin/armv6-poky-linux-gnueabi}"
SYSROOT="${SYSROOT:-/opt/poky/sysroots/armv6-poky-linux-gnueabi}"
WORK_DIR="${WORK_DIR:-/tmp/squeezebox-build}"
STAGING_DIR="${STAGING_DIR:-/tmp/squeezebox-staging}"
CROSS_PREFIX="arm-poky-linux-gnueabi-"
ARCH_FLAGS="-march=armv6j -mtune=arm1136jf-s -mfpu=vfp -mfloat-abi=softfp"

export TOOLCHAIN_DIR SYSROOT WORK_DIR STAGING_DIR CROSS_PREFIX ARCH_FLAGS

# Source toolchain environment
setup_toolchain_env() {
    export CC="${TOOLCHAIN_DIR}/${CROSS_PREFIX}gcc"
    export CXX="${TOOLCHAIN_DIR}/${CROSS_PREFIX}g++"
    export AR="${TOOLCHAIN_DIR}/${CROSS_PREFIX}ar"
    export RANLIB="${TOOLCHAIN_DIR}/${CROSS_PREFIX}ranlib"
    export STRIP="${TOOLCHAIN_DIR}/${CROSS_PREFIX}strip"
    export CFLAGS="${ARCH_FLAGS} --sysroot=${SYSROOT}"
    export CXXFLAGS="${ARCH_FLAGS} --sysroot=${SYSROOT}"
    export LDFLAGS="--sysroot=${SYSROOT}"
    export PKG_CONFIG_SYSROOT_DIR="${SYSROOT}"
    export PKG_CONFIG_PATH="${SYSROOT}/usr/lib/pkgconfig"
    export PATH="${TOOLCHAIN_DIR}:${PATH}"
}

# Clone a source repository
clone_source() {
    local repo_url="$1"
    local branch="$2"
    local dest="$3"

    echo "Cloning ${repo_url} (branch: ${branch})..."
    if [ -d "${dest}" ]; then
        echo "  Source directory exists, pulling latest..."
        git -C "${dest}" pull --ff-only || true
    else
        git clone --branch "${branch}" --depth 1 "${repo_url}" "${dest}"
    fi
}

# Strip binary and report size
strip_and_report() {
    local binary="$1"
    local name="$2"

    if [ ! -f "${binary}" ]; then
        echo "ERROR: Binary not found: ${binary}"
        return 1
    fi

    local orig_size
    orig_size=$(stat -c%s "${binary}" 2>/dev/null || stat -f%z "${binary}" 2>/dev/null)
    echo "  Original size: $(( orig_size / 1024 )) KB"

    "${STRIP}" "${binary}"

    local stripped_size
    stripped_size=$(stat -c%s "${binary}" 2>/dev/null || stat -f%z "${binary}" 2>/dev/null)
    echo "  Stripped size: $(( stripped_size / 1024 )) KB"
    echo "  Saved: $(( (orig_size - stripped_size) / 1024 )) KB"
}

# Optionally verify binary with qemu-arm
verify_with_qemu() {
    local binary="$1"

    if command -v qemu-arm >/dev/null 2>&1; then
        echo "  Verifying with QEMU..."
        qemu-arm -cpu arm1136 -L "${SYSROOT}" "${binary}" --version 2>&1 || true
    elif command -v qemu-arm-static >/dev/null 2>&1; then
        echo "  Verifying with QEMU (static)..."
        qemu-arm-static -cpu arm1136 -L "${SYSROOT}" "${binary}" --version 2>&1 || true
    else
        echo "  QEMU not available, skipping binary verification."
    fi
}

# Build a single package
build_package() {
    local package="$1"
    local recipe="${RECIPE_DIR}/${package}.sh"

    if [ ! -f "${recipe}" ]; then
        echo "ERROR: No recipe found for '${package}' at ${recipe}"
        exit 1
    fi

    echo "========================================="
    echo "Building: ${package}"
    echo "========================================="

    mkdir -p "${WORK_DIR}" "${STAGING_DIR}"
    setup_toolchain_env

    # Source the recipe (it defines build_<package> function)
    source "${recipe}"

    echo ""
    echo "Build complete: ${package}"
    echo ""
}

# Print usage
usage() {
    echo "Usage: $0 [shairport-sync|snapclient|gmrender|all]"
    echo ""
    echo "Cross-compile third-party packages for Squeezebox Touch."
    echo ""
    echo "Packages:"
    echo "  shairport-sync  - AirPlay receiver"
    echo "  snapclient      - Snapcast client for Music Assistant"
    echo "  gmrender        - UPnP/DLNA renderer (gmrender-resurrect)"
    echo "  all             - Build all packages"
    echo ""
    echo "Environment variables:"
    echo "  TOOLCHAIN_DIR   - Path to cross-compiler binaries"
    echo "  SYSROOT         - Path to ARM sysroot"
    echo "  WORK_DIR        - Build working directory"
    echo "  STAGING_DIR     - Output staging directory"
}

# Main
if [ $# -lt 1 ]; then
    usage
    exit 1
fi

TARGET="$1"

case "${TARGET}" in
    shairport-sync)
        build_package "shairport-sync"
        ;;
    snapclient)
        build_package "snapclient"
        ;;
    gmrender)
        build_package "gmrender"
        ;;
    all)
        build_package "shairport-sync"
        build_package "snapclient"
        build_package "gmrender"
        ;;
    -h|--help)
        usage
        exit 0
        ;;
    *)
        echo "Unknown package: ${TARGET}"
        usage
        exit 1
        ;;
esac

echo "========================================="
echo "All requested builds completed."
echo "Staging directory: ${STAGING_DIR}"
echo "========================================="
