#!/bin/bash
# Verifies the ARM cross-compiler produces runnable binaries
#
# Steps:
#   1. Source toolchain env script
#   2. Compile build/test_toolchain.c with $CC $CFLAGS
#   3. Verify with file: should show "ELF 32-bit LSB executable, ARM, EABI5"
#   4. Run with qemu-arm -L $SYSROOT ./test_toolchain
#   5. Verify output contains "arch: ARM" and "arm_version: 6"
#   6. Test linking against libasound
#   7. Report pass/fail for each check
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

PASS_COUNT=0
FAIL_COUNT=0
RESULTS=()

pass() {
    local name="$1"
    PASS_COUNT=$((PASS_COUNT + 1))
    RESULTS+=("  PASS: $name")
    echo "  PASS: $name"
}

fail() {
    local name="$1"
    local reason="${2:-}"
    FAIL_COUNT=$((FAIL_COUNT + 1))
    if [ -n "$reason" ]; then
        RESULTS+=("  FAIL: $name - $reason")
        echo "  FAIL: $name - $reason"
    else
        RESULTS+=("  FAIL: $name")
        echo "  FAIL: $name"
    fi
}

echo "============================================================"
echo "Toolchain Verification"
echo "============================================================"
echo ""

# --- Step 1: Source toolchain environment ---
echo "[1/6] Sourcing toolchain environment..."
ENV_SCRIPT="$PROJECT_ROOT/setup-cross-env.sh"
if [ -f "$ENV_SCRIPT" ]; then
    # shellcheck disable=SC1090
    . "$ENV_SCRIPT"
    pass "Toolchain env script sourced"
else
    # Try generating from Python
    if command -v python3 &>/dev/null; then
        python3 -c "
from tools.toolchain import generate_env_script
print(generate_env_script())
" > "$ENV_SCRIPT" 2>/dev/null || true
        if [ -f "$ENV_SCRIPT" ]; then
            # shellcheck disable=SC1090
            . "$ENV_SCRIPT"
            pass "Toolchain env script generated and sourced"
        else
            fail "Toolchain env script" "Could not generate env script"
        fi
    else
        fail "Toolchain env script" "Not found at $ENV_SCRIPT"
    fi
fi

# --- Step 2: Compile test_toolchain.c ---
echo "[2/6] Compiling test_toolchain.c..."
TEST_SOURCE="$SCRIPT_DIR/test_toolchain.c"
TEST_BINARY="/tmp/test_toolchain_arm"

if [ ! -f "$TEST_SOURCE" ]; then
    fail "Compile test program" "Source file not found: $TEST_SOURCE"
else
    if [ -z "${CC:-}" ]; then
        fail "Compile test program" "CC not set - toolchain not configured"
    else
        if $CC "${CFLAGS:-}" -o "$TEST_BINARY" "$TEST_SOURCE" 2>/tmp/tc_compile_err; then
            pass "Compile test program"
        else
            fail "Compile test program" "Compilation failed: $(cat /tmp/tc_compile_err)"
        fi
    fi
fi

# --- Step 3: Verify binary with file command ---
echo "[3/6] Verifying binary format..."
if [ -f "$TEST_BINARY" ]; then
    FILE_OUTPUT=$(file "$TEST_BINARY" 2>/dev/null || echo "file command failed")
    if echo "$FILE_OUTPUT" | grep -q "ELF 32-bit LSB" && echo "$FILE_OUTPUT" | grep -q "ARM"; then
        pass "Binary format (ELF 32-bit ARM)"
    else
        fail "Binary format" "Expected ELF 32-bit ARM, got: $FILE_OUTPUT"
    fi
    if echo "$FILE_OUTPUT" | grep -q "EABI5"; then
        pass "Binary ABI (EABI5)"
    else
        fail "Binary ABI" "Expected EABI5 in: $FILE_OUTPUT"
    fi
else
    fail "Binary format" "Test binary not found"
    fail "Binary ABI" "Test binary not found"
fi

# --- Step 4: Run with qemu-arm ---
echo "[4/6] Running under QEMU..."
if [ -f "$TEST_BINARY" ]; then
    QEMU_CMD=""
    if command -v qemu-arm &>/dev/null; then
        QEMU_CMD="qemu-arm"
    elif command -v qemu-arm-static &>/dev/null; then
        QEMU_CMD="qemu-arm-static"
    fi

    if [ -n "$QEMU_CMD" ]; then
        QEMU_ARGS=""
        if [ -n "${SYSROOT:-}" ]; then
            QEMU_ARGS="-L ${SYSROOT}"
        fi
        QEMU_OUTPUT=$($QEMU_CMD ${QEMU_ARGS} "$TEST_BINARY" 2>&1) || true
        if [ -n "$QEMU_OUTPUT" ]; then
            pass "QEMU execution"
        else
            fail "QEMU execution" "No output from QEMU"
        fi
    else
        fail "QEMU execution" "qemu-arm not found"
    fi
else
    fail "QEMU execution" "Test binary not found"
fi

# --- Step 5: Verify output ---
echo "[5/6] Verifying output..."
if [ -n "${QEMU_OUTPUT:-}" ]; then
    if echo "$QEMU_OUTPUT" | grep -q "arch: ARM"; then
        pass "Output contains 'arch: ARM'"
    else
        fail "Output contains 'arch: ARM'" "Output: $QEMU_OUTPUT"
    fi
    if echo "$QEMU_OUTPUT" | grep -q "arm_version: 6"; then
        pass "Output contains 'arm_version: 6'"
    else
        fail "Output contains 'arm_version: 6'" "Output: $QEMU_OUTPUT"
    fi
else
    fail "Output verification" "No QEMU output to verify"
fi

# --- Step 6: Test linking against libasound ---
echo "[6/6] Testing libasound linking..."
ALSA_SOURCE="/tmp/test_alsa_link.c"
ALSA_BINARY="/tmp/test_alsa_link_arm"
cat > "$ALSA_SOURCE" << 'ALSAEOF'
#include <stdio.h>
#include <alsa/asoundlib.h>

int main() {
    printf("alsa_version: %s\n", snd_asoundlib_version());
    return 0;
}
ALSAEOF

if [ -n "${CC:-}" ]; then
    if $CC "${CFLAGS:-}" "${LDFLAGS:-}" -o "$ALSA_BINARY" "$ALSA_SOURCE" -lasound 2>/tmp/tc_alsa_err; then
        pass "Link against libasound"
    else
        fail "Link against libasound" "$(cat /tmp/tc_alsa_err)"
    fi
else
    fail "Link against libasound" "CC not set"
fi

# --- Summary ---
echo ""
echo "============================================================"
echo "Toolchain Verification Summary"
echo "============================================================"
TOTAL=$((PASS_COUNT + FAIL_COUNT))
echo "  Total: $TOTAL  Passed: $PASS_COUNT  Failed: $FAIL_COUNT"
echo ""
for r in "${RESULTS[@]}"; do
    echo "$r"
done
echo "============================================================"

if [ "$FAIL_COUNT" -gt 0 ]; then
    exit 1
fi
exit 0
