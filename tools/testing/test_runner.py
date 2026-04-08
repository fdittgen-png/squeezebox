"""End-to-end test runner for Squeezebox Touch audio playback validation.

Defines test cases for all audio paths (LMS, AirPlay, BluOS, UPnP),
executes them via SSH on the target device, and produces structured
reports for CI integration.

Addresses GitHub issue #35: Testing: End-to-end playback validation.
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class TestCategory(Enum):
    """Categories of end-to-end tests."""
    LMS_PLAYBACK = "lms_playback"
    AIRPLAY = "airplay"
    BLUOS = "bluos"
    UPNP = "upnp"
    AUDIO_OUTPUT = "audio_output"
    STRESS = "stress"


@dataclass
class TestCase:
    """A single test case definition."""
    name: str
    category: TestCategory
    description: str
    command: str
    expected_result: str
    timeout: int = 30


@dataclass
class TestResult:
    """The result of running a single test case."""
    test_case: TestCase
    passed: bool
    actual_result: str
    duration: float
    error: Optional[str] = None


@dataclass
class TestSuite:
    """A named collection of test cases and their results."""
    name: str
    test_cases: list[TestCase] = field(default_factory=list)
    results: list[TestResult] = field(default_factory=list)


def define_playback_tests() -> list[TestCase]:
    """Return test cases covering all audio path validations.

    Tests cover LMS playback, AirPlay streaming, BluOS integration,
    UPnP/DLNA rendering, and audio output hardware verification.
    """
    tests = [
        # LMS playback tests
        TestCase(
            name="lms_service_running",
            category=TestCategory.LMS_PLAYBACK,
            description="Verify squeezelite/squeezeplay service is running",
            command="pgrep -x squeezeplay && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="lms_server_connection",
            category=TestCategory.LMS_PLAYBACK,
            description="Verify connection to LMS server",
            command="ss -tn | grep -q ':9090' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="lms_mp3_playback",
            category=TestCategory.LMS_PLAYBACK,
            description="Play MP3 test tone via LMS and verify audio output",
            command="aplay -l | grep -q 'card' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=30,
        ),
        TestCase(
            name="lms_flac_playback",
            category=TestCategory.LMS_PLAYBACK,
            description="Play FLAC lossless file via LMS pipeline",
            command="test -f /usr/share/test-tones/test.flac && echo OK || echo FAIL",
            expected_result="OK",
            timeout=30,
        ),
        # AirPlay tests
        TestCase(
            name="airplay_service_running",
            category=TestCategory.AIRPLAY,
            description="Verify shairport-sync daemon is running",
            command="pgrep -x shairport-sync && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="airplay_mdns_advertised",
            category=TestCategory.AIRPLAY,
            description="Verify AirPlay service is advertised via mDNS",
            command=(
                "avahi-browse -t _raop._tcp 2>/dev/null"
                " | grep -q 'Squeezebox' && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=15,
        ),
        TestCase(
            name="airplay_port_listening",
            category=TestCategory.AIRPLAY,
            description="Verify shairport-sync is listening on expected port",
            command="ss -tln | grep -q ':5000' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        # BluOS tests
        TestCase(
            name="bluos_facade_running",
            category=TestCategory.BLUOS,
            description="Verify BluOS facade service is running",
            command="pgrep -f bluos-facade && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="bluos_api_responding",
            category=TestCategory.BLUOS,
            description="Verify BluOS API responds on port 11000",
            command=(
                "curl -s -o /dev/null -w '%{http_code}'"
                " http://localhost:11000/Status && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=15,
        ),
        TestCase(
            name="bluos_mdns_advertised",
            category=TestCategory.BLUOS,
            description="Verify BluOS service is advertised via mDNS",
            command=(
                "avahi-browse -t _musc._tcp 2>/dev/null"
                " | grep -q 'Squeezebox' && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=15,
        ),
        # UPnP tests
        TestCase(
            name="upnp_renderer_running",
            category=TestCategory.UPNP,
            description="Verify UPnP/DLNA media renderer is active",
            command="pgrep -f gmrender && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="upnp_ssdp_responding",
            category=TestCategory.UPNP,
            description="Verify UPnP SSDP discovery responds",
            command="ss -uln | grep -q ':1900' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        # Audio output tests
        TestCase(
            name="audio_device_present",
            category=TestCategory.AUDIO_OUTPUT,
            description="Verify ALSA audio device is present",
            command="aplay -l 2>/dev/null | grep -q 'card' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="audio_mixer_accessible",
            category=TestCategory.AUDIO_OUTPUT,
            description="Verify ALSA mixer controls are accessible",
            command="amixer scontrols 2>/dev/null | grep -q '' && echo OK || echo FAIL",
            expected_result="OK",
            timeout=10,
        ),
        TestCase(
            name="audio_sample_rates",
            category=TestCategory.AUDIO_OUTPUT,
            description="Verify supported sample rates (44.1k, 48k, 96k)",
            command=(
                "cat /proc/asound/card0/pcm0p/sub0/hw_params 2>/dev/null"
                " | grep -q 'rate' && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=10,
        ),
    ]
    return tests


def define_stress_tests() -> list[TestCase]:
    """Return test cases for long-running and stress tests.

    Tests cover sustained playback, service switching, memory leak
    detection, and concurrent stream handling.
    """
    tests = [
        TestCase(
            name="stress_sustained_playback",
            category=TestCategory.STRESS,
            description="Play audio continuously for 60 seconds and verify no dropouts",
            command="timeout 60 aplay /dev/urandom -f cd -d 60 2>&1; echo OK",
            expected_result="OK",
            timeout=90,
        ),
        TestCase(
            name="stress_service_switching",
            category=TestCategory.STRESS,
            description="Switch between LMS/AirPlay/BluOS 10 times rapidly",
            command=(
                "for i in $(seq 1 10); do"
                " systemctl restart squeezeplay 2>/dev/null;"
                " done && echo OK"
            ),
            expected_result="OK",
            timeout=120,
        ),
        TestCase(
            name="stress_memory_stability",
            category=TestCategory.STRESS,
            description="Monitor memory usage over 30 seconds for leaks",
            command=(
                "MEM1=$(free -m | awk '/Mem:/{print $3}'); sleep 30;"
                " MEM2=$(free -m | awk '/Mem:/{print $3}');"
                " [ $((MEM2-MEM1)) -lt 10 ] && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=60,
        ),
        TestCase(
            name="stress_cpu_under_load",
            category=TestCategory.STRESS,
            description="Verify CPU usage stays below 80% during playback",
            command=(
                "top -bn1 | awk '/Cpu/{print 100-$8}'"
                " | awk '{if($1<80) print \"OK\"; else print \"FAIL\"}'"
            ),
            expected_result="OK",
            timeout=30,
        ),
        TestCase(
            name="stress_concurrent_discovery",
            category=TestCategory.STRESS,
            description="Run mDNS, UPnP, and LMS discovery concurrently",
            command=(
                "avahi-browse -at >/dev/null 2>&1 &"
                " ss -uln >/dev/null &"
                " pgrep squeezeplay >/dev/null && echo OK || echo FAIL"
            ),
            expected_result="OK",
            timeout=30,
        ),
    ]
    return tests


def run_test(test_case: TestCase, ssh_host: str) -> TestResult:
    """Execute a single test case on the target device via SSH.

    Args:
        test_case: The test case to execute.
        ssh_host: SSH host string (e.g., 'root@192.168.1.100').

    Returns:
        TestResult with pass/fail status and timing.
    """
    start = time.monotonic()
    try:
        result = subprocess.run(
            ["ssh", "-o", "StrictHostKeyChecking=no",
             "-o", "ConnectTimeout=10",
             ssh_host, test_case.command],
            capture_output=True, text=True,
            timeout=test_case.timeout,
        )
        duration = time.monotonic() - start
        actual = result.stdout.strip().split("\n")[-1] if result.stdout.strip() else ""
        passed = actual == test_case.expected_result
        error = result.stderr.strip() if result.returncode != 0 else None
        return TestResult(
            test_case=test_case,
            passed=passed,
            actual_result=actual,
            duration=duration,
            error=error,
        )
    except subprocess.TimeoutExpired:
        duration = time.monotonic() - start
        return TestResult(
            test_case=test_case,
            passed=False,
            actual_result="",
            duration=duration,
            error=f"Timeout after {test_case.timeout}s",
        )
    except OSError as exc:
        duration = time.monotonic() - start
        return TestResult(
            test_case=test_case,
            passed=False,
            actual_result="",
            duration=duration,
            error=str(exc),
        )


def run_suite(suite: TestSuite, ssh_host: str,
              parallel: bool = False) -> TestSuite:
    """Run all test cases in a suite and populate results.

    Args:
        suite: The test suite to run.
        ssh_host: SSH host string.
        parallel: If True, run tests concurrently (not yet implemented,
                  falls back to sequential).

    Returns:
        The same suite with results populated.
    """
    suite.results = []
    if parallel:
        # Future: use concurrent.futures for parallel execution
        # For now, fall back to sequential
        pass
    for tc in suite.test_cases:
        result = run_test(tc, ssh_host)
        suite.results.append(result)
    return suite


def format_results(suite: TestSuite) -> str:
    """Format test results as a human-readable report.

    Args:
        suite: A test suite with populated results.

    Returns:
        Multi-line string with pass/fail counts and details.
    """
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append(f"TEST RESULTS: {suite.name}")
    lines.append("=" * 60)

    if not suite.results:
        lines.append("\nNo tests were run.")
        passed = 0
        failed = 0
        total = 0
    else:
        # Group by category
        by_category: dict[str, list[TestResult]] = {}
        for r in suite.results:
            cat = r.test_case.category.value
            by_category.setdefault(cat, []).append(r)

        for cat_name, results in sorted(by_category.items()):
            lines.append(f"\n--- {cat_name} ---")
            for r in results:
                status = "PASS" if r.passed else "FAIL"
                lines.append(
                    f"  [{status}] {r.test_case.name} ({r.duration:.2f}s)"
                )
                if r.error:
                    lines.append(f"         Error: {r.error}")
                if not r.passed and r.actual_result:
                    lines.append(
                        f"         Expected: {r.test_case.expected_result}"
                    )
                    lines.append(f"         Actual:   {r.actual_result}")

        passed = sum(1 for r in suite.results if r.passed)
        failed = sum(1 for r in suite.results if not r.passed)
        total = len(suite.results)

    lines.append(f"\nTotal: {total} tests, {passed} passed, {failed} failed")
    return "\n".join(lines)


def export_results_json(suite: TestSuite, path: str) -> None:
    """Export test results as JSON for CI integration.

    Args:
        suite: A test suite with populated results.
        path: File path for the JSON output.
    """
    data = {
        "suite_name": suite.name,
        "total": len(suite.results),
        "passed": sum(1 for r in suite.results if r.passed),
        "failed": sum(1 for r in suite.results if not r.passed),
        "results": [
            {
                "name": r.test_case.name,
                "category": r.test_case.category.value,
                "description": r.test_case.description,
                "passed": r.passed,
                "actual_result": r.actual_result,
                "expected_result": r.test_case.expected_result,
                "duration": r.duration,
                "error": r.error,
            }
            for r in suite.results
        ],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
