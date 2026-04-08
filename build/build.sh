#!/bin/bash
set -euo pipefail
# Usage: ./build/build.sh [setup|build|clean|verify]
#
# Subcommands:
#   setup   - Clone SqueezeOS repos, build Docker image
#   build   - Run BitBake inside Docker, extract and package firmware
#   clean   - Remove build artifacts and Docker volumes
#   verify  - Run toolchain verification
#   (none)  - Run setup && build

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Configuration
SQUEEZEOS_REPO="https://github.com/ralph-irving/squeezeos.git"
SQUEEZEPLAY_REPO="https://github.com/ralph-irving/squeezeos-squeezeplay.git"
SQUEEZEOS_BRANCH="public/9.0"
SOURCES_DIR="$PROJECT_ROOT/sources"
OUTPUT_DIR="$PROJECT_ROOT/output"
DOCKER_IMAGE="squeezeos-build:latest"
COMPOSE_FILE="$SCRIPT_DIR/docker-compose.yml"
IMAGE_DIR="sources/squeezeos/build/tmp/deploy/images"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

log_info() {
    echo "[INFO] $(date '+%H:%M:%S') $*"
}

log_error() {
    echo "[ERROR] $(date '+%H:%M:%S') $*" >&2
}

log_step() {
    echo ""
    echo "============================================================"
    echo "  $*"
    echo "============================================================"
}

timer_start() {
    TIMER_START=$(date +%s)
}

timer_end() {
    local label="${1:-Operation}"
    local end=$(date +%s)
    local elapsed=$((end - TIMER_START))
    local mins=$((elapsed / 60))
    local secs=$((elapsed % 60))
    log_info "$label completed in ${mins}m ${secs}s"
}

check_docker() {
    if ! command -v docker &>/dev/null; then
        log_error "Docker is not installed or not in PATH"
        return 1
    fi
    if ! docker info &>/dev/null 2>&1; then
        log_error "Docker daemon is not running"
        return 1
    fi
    return 0
}

check_compose() {
    if command -v docker-compose &>/dev/null; then
        COMPOSE_CMD="docker-compose"
        return 0
    fi
    if docker compose version &>/dev/null 2>&1; then
        COMPOSE_CMD="docker compose"
        return 0
    fi
    log_error "docker-compose is not installed"
    return 1
}

# ---------------------------------------------------------------------------
# Subcommands
# ---------------------------------------------------------------------------

cmd_setup() {
    log_step "Setup: Clone repositories and build Docker image"
    timer_start

    # Check prerequisites
    log_info "Checking prerequisites..."
    check_docker || exit 1
    check_compose || exit 1

    if ! command -v git &>/dev/null; then
        log_error "Git is not installed"
        exit 1
    fi

    # Clone SqueezeOS
    log_info "Cloning SqueezeOS sources..."
    mkdir -p "$SOURCES_DIR"

    if [ -d "$SOURCES_DIR/squeezeos" ]; then
        log_info "squeezeos already cloned, skipping"
    else
        git clone -b "$SQUEEZEOS_BRANCH" "$SQUEEZEOS_REPO" "$SOURCES_DIR/squeezeos"
        log_info "squeezeos cloned successfully"
    fi

    # Clone SqueezePlay
    if [ -d "$SOURCES_DIR/squeezeos-squeezeplay" ]; then
        log_info "squeezeos-squeezeplay already cloned, skipping"
    else
        git clone "$SQUEEZEPLAY_REPO" "$SOURCES_DIR/squeezeos-squeezeplay"
        log_info "squeezeos-squeezeplay cloned successfully"
    fi

    # Build Docker image
    log_info "Building Docker image..."
    docker build -t "$DOCKER_IMAGE" "$SCRIPT_DIR"
    log_info "Docker image built: $DOCKER_IMAGE"

    timer_end "Setup"
}

cmd_build() {
    log_step "Build: Run BitBake and package firmware"
    timer_start

    check_docker || exit 1
    check_compose || exit 1

    # Verify sources exist
    if [ ! -d "$SOURCES_DIR/squeezeos" ]; then
        log_error "Sources not found. Run './build/build.sh setup' first."
        exit 1
    fi

    # Create output directory
    mkdir -p "$OUTPUT_DIR"

    # Run BitBake inside Docker
    log_info "Starting BitBake build..."
    $COMPOSE_CMD -f "$COMPOSE_FILE" run --rm build \
        /bin/bash -c "cd /build/sources/squeezeos && source poky/oe-init-build-env && bitbake fab4-image"

    # Extract build artifacts
    log_info "Extracting build artifacts..."
    DEPLOY_DIR="$PROJECT_ROOT/$IMAGE_DIR"
    if [ -d "$DEPLOY_DIR" ]; then
        ZIMAGE=$(find "$DEPLOY_DIR" -name "zImage*" -type f | head -1)
        ROOTFS=$(find "$DEPLOY_DIR" -name "*.cramfs" -type f | head -1)

        if [ -n "$ZIMAGE" ] && [ -n "$ROOTFS" ]; then
            cp "$ZIMAGE" "$OUTPUT_DIR/zImage"
            cp "$ROOTFS" "$OUTPUT_DIR/root.cramfs"
            log_info "Extracted zImage and root.cramfs to $OUTPUT_DIR"
        else
            log_error "Could not find zImage or root.cramfs in $DEPLOY_DIR"
            exit 1
        fi
    else
        log_error "Deploy directory not found: $DEPLOY_DIR"
        exit 1
    fi

    # Package firmware
    log_info "Packaging firmware..."
    if command -v python3 &>/dev/null; then
        cd "$PROJECT_ROOT"
        MANIFEST_TMP=$(mktemp /tmp/squeezeos-manifest.XXXXXX)
        trap 'rm -f "$MANIFEST_TMP"' EXIT
        cat > "$MANIFEST_TMP" <<MANIFEST
{
    "version": {"major": 9, "minor": 0, "patch": 0, "revision": 1},
    "board_type": "fab4",
    "kernel_path": "$OUTPUT_DIR/zImage",
    "rootfs_path": "$OUTPUT_DIR/root.cramfs"
}
MANIFEST
        python3 -m tools.firmware_packager pack \
            --manifest "$MANIFEST_TMP" -o "$OUTPUT_DIR/fab4-firmware.bin"
        rm -f "$MANIFEST_TMP"
        log_info "Firmware packaged: $OUTPUT_DIR/fab4-firmware.bin"
    else
        log_error "python3 not found, skipping firmware packaging"
        exit 1
    fi

    timer_end "Build"
}

cmd_clean() {
    log_step "Clean: Remove build artifacts and Docker volumes"
    timer_start

    # Remove output directory
    if [ -d "$OUTPUT_DIR" ]; then
        log_info "Removing $OUTPUT_DIR..."
        rm -rf "$OUTPUT_DIR"
    fi

    # Remove Docker volumes
    if check_compose 2>/dev/null; then
        log_info "Removing Docker volumes..."
        $COMPOSE_CMD -f "$COMPOSE_FILE" down -v 2>/dev/null || true
    fi

    # Remove generated env script
    rm -f "$PROJECT_ROOT/setup-cross-env.sh"

    # Remove temporary build files
    rm -f /tmp/test_toolchain_arm /tmp/test_alsa_link_arm
    rm -f /tmp/tc_compile_err /tmp/tc_alsa_err /tmp/test_alsa_link.c

    log_info "Clean complete"
    timer_end "Clean"
}

cmd_verify() {
    log_step "Verify: Run toolchain verification"
    timer_start

    VERIFY_SCRIPT="$SCRIPT_DIR/verify-toolchain.sh"
    if [ ! -f "$VERIFY_SCRIPT" ]; then
        log_error "Verification script not found: $VERIFY_SCRIPT"
        exit 1
    fi

    bash "$VERIFY_SCRIPT"
    local rc=$?

    timer_end "Verify"
    return $rc
}

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

show_usage() {
    echo "Usage: $0 [setup|build|clean|verify]"
    echo ""
    echo "Subcommands:"
    echo "  setup   Clone SqueezeOS repos and build Docker image"
    echo "  build   Run BitBake inside Docker, package firmware"
    echo "  clean   Remove build artifacts and Docker volumes"
    echo "  verify  Run toolchain verification"
    echo ""
    echo "Default (no arguments): run setup then build"
}

COMMAND="${1:-default}"

case "$COMMAND" in
    setup)
        cmd_setup
        ;;
    build)
        cmd_build
        ;;
    clean)
        cmd_clean
        ;;
    verify)
        cmd_verify
        ;;
    default)
        cmd_setup
        cmd_build
        ;;
    -h|--help|help)
        show_usage
        ;;
    *)
        log_error "Unknown command: $COMMAND"
        show_usage
        exit 1
        ;;
esac
