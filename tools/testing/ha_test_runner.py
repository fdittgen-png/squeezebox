"""Home Assistant integration test runner for Squeezebox Touch.

Provides functions to validate the HA + LMS integration by exercising
the Home Assistant REST API: entity discovery, media-player controls,
and automation triggers.

References:
- Issue #71
- Home Assistant REST API documentation
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class HATestConfig:
    """Configuration for connecting to a Home Assistant instance."""

    ha_url: str = "http://localhost:8123"
    ha_token: str = ""
    lms_host: str = "localhost"
    lms_port: int = 9090


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------

@dataclass
class HATestResult:
    """Result of a single HA integration test."""

    test_name: str
    passed: bool
    response_code: int
    response_body: str
    duration_ms: float


# ---------------------------------------------------------------------------
# HTTP helpers (stdlib only)
# ---------------------------------------------------------------------------

def _ha_request(
    config: HATestConfig,
    path: str,
    *,
    method: str = "GET",
    data: Optional[dict] = None,
    timeout: int = 10,
) -> tuple[int, str]:
    """Make an HTTP request to the Home Assistant API.

    Returns:
        Tuple of (status_code, response_body).
    """
    url = f"{config.ha_url}{path}"
    headers = {
        "Authorization": f"Bearer {config.ha_token}",
        "Content-Type": "application/json",
    }

    body = json.dumps(data).encode() if data else None
    req = Request(url, data=body, headers=headers, method=method)

    try:
        with urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode()
    except HTTPError as exc:
        return exc.code, exc.read().decode() if exc.fp else str(exc)
    except URLError as exc:
        return 0, str(exc.reason)


# ---------------------------------------------------------------------------
# Availability check
# ---------------------------------------------------------------------------

def check_ha_available(config: HATestConfig) -> bool:
    """Check whether Home Assistant is reachable.

    Sends GET /api/ and expects a 200 with ``{"message": "API running."}``.

    Args:
        config: HA connection configuration.

    Returns:
        True if HA responds successfully.
    """
    try:
        code, _ = _ha_request(config, "/api/")
        return code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# LMS integration discovery
# ---------------------------------------------------------------------------

def test_lms_integration_discovery(config: HATestConfig) -> HATestResult:
    """Check that HA exposes media_player.squeezebox entities.

    Queries ``/api/states`` and filters for entity IDs starting with
    ``media_player.squeezebox``.
    """
    start = time.monotonic()
    code, body = _ha_request(config, "/api/states")
    duration = (time.monotonic() - start) * 1000.0

    if code != 200:
        return HATestResult(
            test_name="lms_integration_discovery",
            passed=False,
            response_code=code,
            response_body=body,
            duration_ms=duration,
        )

    try:
        states = json.loads(body)
    except json.JSONDecodeError:
        return HATestResult(
            test_name="lms_integration_discovery",
            passed=False,
            response_code=code,
            response_body="Invalid JSON in response",
            duration_ms=duration,
        )

    squeezebox_entities = [
        s for s in states
        if isinstance(s, dict)
        and s.get("entity_id", "").startswith("media_player.squeezebox")
    ]

    passed = len(squeezebox_entities) > 0
    return HATestResult(
        test_name="lms_integration_discovery",
        passed=passed,
        response_code=code,
        response_body=json.dumps(
            [s.get("entity_id") for s in squeezebox_entities]
        ),
        duration_ms=duration,
    )


# ---------------------------------------------------------------------------
# Media player control
# ---------------------------------------------------------------------------

_MEDIA_PLAYER_SERVICES = [
    ("media_play", {}),
    ("media_pause", {}),
    ("volume_set", {"volume_level": 0.5}),
    ("media_next_track", {}),
]


def test_media_player_control(
    config: HATestConfig,
    entity_id: str,
) -> List[HATestResult]:
    """Test play, pause, volume_set, and media_next on a media player entity.

    Args:
        config: HA connection configuration.
        entity_id: Fully-qualified entity ID (e.g. ``media_player.squeezebox_touch``).

    Returns:
        List of HATestResult, one per service call.
    """
    results: List[HATestResult] = []

    for service, extra_data in _MEDIA_PLAYER_SERVICES:
        payload: Dict[str, Any] = {"entity_id": entity_id}
        payload.update(extra_data)

        start = time.monotonic()
        code, body = _ha_request(
            config,
            f"/api/services/media_player/{service}",
            method="POST",
            data=payload,
        )
        duration = (time.monotonic() - start) * 1000.0

        results.append(HATestResult(
            test_name=f"media_player_{service}",
            passed=(code == 200),
            response_code=code,
            response_body=body,
            duration_ms=duration,
        ))

    return results


# ---------------------------------------------------------------------------
# Automation trigger
# ---------------------------------------------------------------------------

def test_automation_trigger(
    config: HATestConfig,
    automation_id: str,
) -> HATestResult:
    """Trigger an automation via the HA API.

    Posts to ``/api/services/automation/trigger``.

    Args:
        config: HA connection configuration.
        automation_id: Entity ID of the automation.

    Returns:
        HATestResult for the trigger attempt.
    """
    payload = {"entity_id": automation_id}
    start = time.monotonic()
    code, body = _ha_request(
        config,
        "/api/services/automation/trigger",
        method="POST",
        data=payload,
    )
    duration = (time.monotonic() - start) * 1000.0

    return HATestResult(
        test_name=f"automation_trigger_{automation_id}",
        passed=(code == 200),
        response_code=code,
        response_body=body,
        duration_ms=duration,
    )


# ---------------------------------------------------------------------------
# HA config generation
# ---------------------------------------------------------------------------

def generate_ha_test_config(
    lms_host: str,
    player_mac: str,
) -> dict:
    """Generate a Home Assistant configuration.yaml snippet for LMS.

    Args:
        lms_host: Hostname or IP of the LMS server.
        player_mac: MAC address of the Squeezebox Touch player.

    Returns:
        Dict representing the HA configuration structure.
    """
    return {
        "media_player": [
            {
                "platform": "squeezebox",
                "host": lms_host,
                "port": 9000,
            }
        ],
        "automation": [
            {
                "alias": "Squeezebox Touch Integration Test",
                "trigger": [
                    {
                        "platform": "state",
                        "entity_id": (
                            f"media_player.squeezebox_"
                            f"{player_mac.replace(':', '_').lower()}"
                        ),
                    }
                ],
                "action": [
                    {
                        "service": "logger.log",
                        "data": {
                            "message": "Squeezebox state changed",
                            "level": "info",
                        },
                    }
                ],
            }
        ],
    }


# ---------------------------------------------------------------------------
# Test suite runner
# ---------------------------------------------------------------------------

def run_ha_test_suite(config: HATestConfig) -> List[HATestResult]:
    """Run all HA integration tests.

    Runs availability check, LMS discovery, media player controls on the
    first discovered entity, and returns all results.

    Args:
        config: HA connection configuration.

    Returns:
        List of all HATestResult objects.
    """
    results: List[HATestResult] = []

    # 1. Availability
    start = time.monotonic()
    available = check_ha_available(config)
    duration = (time.monotonic() - start) * 1000.0
    results.append(HATestResult(
        test_name="ha_available",
        passed=available,
        response_code=200 if available else 0,
        response_body="HA is available" if available else "HA is not reachable",
        duration_ms=duration,
    ))

    if not available:
        return results

    # 2. LMS discovery
    discovery = test_lms_integration_discovery(config)
    results.append(discovery)

    # 3. Media player controls (if entities found)
    if discovery.passed:
        try:
            entities = json.loads(discovery.response_body)
            if entities:
                entity_id = entities[0]
                results.extend(test_media_player_control(config, entity_id))
        except (json.JSONDecodeError, IndexError):
            pass

    return results


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def format_ha_test_report(results: List[HATestResult]) -> str:
    """Format a human-readable test report.

    Args:
        results: List of HATestResult objects.

    Returns:
        Formatted report string.
    """
    lines = [
        "Home Assistant Integration Test Report",
        "=" * 42,
        "",
    ]

    passed = sum(1 for r in results if r.passed)
    failed = sum(1 for r in results if not r.passed)

    for r in results:
        status = "PASS" if r.passed else "FAIL"
        lines.append(
            f"  [{status}] {r.test_name} "
            f"(HTTP {r.response_code}, {r.duration_ms:.0f}ms)"
        )

    lines.append("")
    lines.append(f"Total: {len(results)} | Passed: {passed} | Failed: {failed}")
    lines.append("")

    return "\n".join(lines)
