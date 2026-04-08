"""Shared fixtures for integration tests.

Provides session-scoped fixtures that check for external service
availability and skip tests when services are not reachable.
"""

from __future__ import annotations

import socket
import time

import pytest

from tools.lms_client import LMSConfig


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_port_open(host: str, port: int, timeout: float = 2.0) -> bool:
    """Return True if a TCP connection to *host*:*port* succeeds."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except (OSError, ConnectionRefusedError):
        return False


def wait_for_lms(
    host: str = "localhost",
    cli_port: int = 9090,
    timeout: float = 60.0,
    poll_interval: float = 2.0,
) -> bool:
    """Block until LMS CLI port is reachable or *timeout* expires.

    Returns True if LMS became reachable, False on timeout.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if _is_port_open(host, cli_port):
            return True
        time.sleep(poll_interval)
    return False


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def lms_available() -> bool:
    """Check once per session whether LMS is reachable on localhost:9090.

    Integration tests that need a live LMS should depend on this fixture
    and will be skipped automatically when LMS is not running.
    """
    available = _is_port_open("localhost", 9090)
    if not available:
        pytest.skip(
            "LMS is not running on localhost:9090. "
            "Start it with: docker compose -f build/docker-compose.test.yml up -d"
        )
    return available


@pytest.fixture(scope="session")
def lms_config() -> LMSConfig:
    """Return an LMSConfig pointing at the local integration-test LMS."""
    return LMSConfig(host="localhost", cli_port=9090, http_port=9000)
