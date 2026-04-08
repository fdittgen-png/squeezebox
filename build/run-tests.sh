#!/bin/bash
# Test runner for Squeezebox Touch custom firmware project.
#
# Usage: ./build/run-tests.sh [unit|integration|emulation|all]
#
# Modes:
#   unit         Run pytest unit tests (no Docker needed)
#   integration  Start LMS via Docker, run integration tests
#   emulation    Build Dockerfile.test, run emulation tests (QEMU, CramFS)
#   all          Run all test suites sequentially
#
# Default: unit

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_DIR"

MODE="${1:-unit}"

run_unit() {
    echo "=== Running unit tests ==="
    python3 -m pytest tests/ -v --ignore=tests/integration
    echo "=== Unit tests complete ==="
}

run_integration() {
    echo "=== Starting LMS for integration tests ==="
    docker compose -f build/docker-compose.test.yml up -d
    echo "Waiting for LMS to become healthy..."

    # Wait up to 120 seconds for LMS health check
    TIMEOUT=120
    ELAPSED=0
    while [ "$ELAPSED" -lt "$TIMEOUT" ]; do
        if docker compose -f build/docker-compose.test.yml ps | grep -q "healthy"; then
            break
        fi
        sleep 5
        ELAPSED=$((ELAPSED + 5))
        echo "  Waiting... ($ELAPSED/${TIMEOUT}s)"
    done

    if [ "$ELAPSED" -ge "$TIMEOUT" ]; then
        echo "ERROR: LMS did not become healthy within ${TIMEOUT}s"
        docker compose -f build/docker-compose.test.yml down
        exit 1
    fi

    echo "LMS is ready. Running integration tests..."
    python3 -m pytest tests/integration/ -v -m integration || RESULT=$?

    echo "Stopping LMS..."
    docker compose -f build/docker-compose.test.yml down

    if [ "${RESULT:-0}" -ne 0 ]; then
        echo "=== Integration tests FAILED ==="
        exit "$RESULT"
    fi
    echo "=== Integration tests complete ==="
}

run_emulation() {
    echo "=== Building test Docker image ==="
    docker build -t squeezebox-test -f build/Dockerfile.test .

    echo "=== Running emulation tests ==="
    docker run --rm --privileged squeezebox-test \
        python3 -m pytest tests/ -v -k "emulation or cramfs or qemu"
    echo "=== Emulation tests complete ==="
}

case "$MODE" in
    unit)
        run_unit
        ;;
    integration)
        run_integration
        ;;
    emulation)
        run_emulation
        ;;
    all)
        run_unit
        run_integration
        run_emulation
        echo ""
        echo "=== All test suites passed ==="
        ;;
    *)
        echo "Usage: $0 [unit|integration|emulation|all]"
        echo ""
        echo "Modes:"
        echo "  unit          Run pytest unit tests (no Docker needed)"
        echo "  integration   Start LMS via Docker, run integration tests"
        echo "  emulation     Build Dockerfile.test, run emulation tests (QEMU, CramFS)"
        echo "  all           Run all test suites sequentially"
        exit 1
        ;;
esac
