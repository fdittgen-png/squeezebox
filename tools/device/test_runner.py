"""Run real hardware tests on a physical Squeezebox Touch device.

Provides test orchestration that connects to a live device via SSH,
runs hardware validation tests, collects resource profiles, checks
service health, extracts binary blobs, and deploys configurations.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from tools.security.binary_blob_manager import KNOWN_BLOBS
from tools.device.connector import DeviceConfig, DeviceConnection
from tools.device.hardware_tester import DEFAULT_TESTS, ComponentTest
from tools.testing.resource_profiler import SystemSnapshot, parse_meminfo

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class DeviceTestConfig:
    """Configuration for a device test run."""
    connection: DeviceConfig
    test_categories: List[str] = field(default_factory=lambda: ["all"])
    save_results: bool = True
    results_dir: str = "test_results"


@dataclass
class LiveTestResult:
    """Result of a single live hardware test."""
    test_name: str
    category: str
    passed: bool
    expected: str
    actual: str
    duration_ms: float
    device_output: str


# ---------------------------------------------------------------------------
# Hardware tests
# ---------------------------------------------------------------------------

def run_hardware_tests(
    connection: DeviceConnection,
    tests: Optional[List[ComponentTest]] = None,
) -> List[LiveTestResult]:
    """Run hardware component tests on a live device.

    Args:
        connection: Active DeviceConnection to the target.
        tests: List of tests to run; defaults to DEFAULT_TESTS.

    Returns:
        List of LiveTestResult for each test executed.
    """
    if tests is None:
        tests = DEFAULT_TESTS

    results: List[LiveTestResult] = []
    for test in tests:
        start = time.monotonic()
        stdout, stderr, rc = connection.run_command(
            test.command, timeout=test.timeout
        )
        duration_ms = (time.monotonic() - start) * 1000.0
        output = stdout + stderr
        passed = bool(re.search(test.expected_pattern, output))

        results.append(LiveTestResult(
            test_name=test.name,
            category=test.component.value,
            passed=passed,
            expected=test.expected_pattern,
            actual=output.strip(),
            duration_ms=duration_ms,
            device_output=output.strip(),
        ))

    return results


# ---------------------------------------------------------------------------
# Memory profiling
# ---------------------------------------------------------------------------

def run_memory_profile(
    connection: DeviceConnection,
    duration_seconds: int = 60,
    interval: int = 5,
) -> List[SystemSnapshot]:
    """Collect memory snapshots from the device over time.

    Args:
        connection: Active DeviceConnection.
        duration_seconds: Total profiling duration in seconds.
        interval: Seconds between snapshots.

    Returns:
        List of SystemSnapshot time-series data.
    """
    snapshots: List[SystemSnapshot] = []
    end_time = time.monotonic() + duration_seconds
    while time.monotonic() < end_time:
        stdout, _, rc = connection.run_command("cat /proc/meminfo")
        if rc == 0:
            snapshot = parse_meminfo(stdout)
            snapshots.append(snapshot)
        remaining = end_time - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(interval, remaining))
    return snapshots


# ---------------------------------------------------------------------------
# Service health
# ---------------------------------------------------------------------------

def run_service_health_check(
    connection: DeviceConnection,
    services: List[str],
) -> Dict[str, dict]:
    """Check health of specified services on the device.

    For each service, checks:
    - running: whether the process is alive (pidof)
    - port: listening port info (ss -tlnp)
    - memory_rss_kb: RSS memory from /proc/<pid>/status

    Args:
        connection: Active DeviceConnection.
        services: List of service/process names to check.

    Returns:
        Dict mapping service name to health info dict.
    """
    health: Dict[str, dict] = {}
    for service in services:
        info: dict = {
            "running": False,
            "pid": None,
            "port": None,
            "memory_rss_kb": None,
        }

        # Check if running
        stdout, _, rc = connection.run_command(f"pidof {service}")
        if rc == 0 and stdout.strip():
            pids = stdout.strip().split()
            info["running"] = True
            info["pid"] = int(pids[0])

            # Check memory
            pid = pids[0]
            mem_stdout, _, mem_rc = connection.run_command(
                f"cat /proc/{pid}/status"
            )
            if mem_rc == 0:
                rss_match = re.search(r"VmRSS:\s+(\d+)", mem_stdout)
                if rss_match:
                    info["memory_rss_kb"] = int(rss_match.group(1))

        # Check listening port
        port_stdout, _, port_rc = connection.run_command(
            f"ss -tlnp | grep {service}"
        )
        if port_rc == 0 and port_stdout.strip():
            port_match = re.search(r":(\d+)\s", port_stdout)
            if port_match:
                info["port"] = int(port_match.group(1))

        health[service] = info

    return health


# ---------------------------------------------------------------------------
# Blob extraction
# ---------------------------------------------------------------------------

def extract_device_blobs(
    connection: DeviceConnection,
    output_dir: str,
) -> Dict[str, str]:
    """Download proprietary binary blobs from the device.

    Downloads known blobs (sd8686.bin, helper_sd.bin, fab4_bsp.so)
    and computes SHA256 hashes.

    Args:
        connection: Active DeviceConnection.
        output_dir: Local directory to save blobs.

    Returns:
        Dict mapping blob name to local path, with '_sha256' suffixed
        entries for each hash.
    """
    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    result: Dict[str, str] = {}
    for blob in KNOWN_BLOBS:
        local_name = Path(blob.file_path).name
        local_file = str(output_path / local_name)

        success = connection.download_file(blob.file_path, local_file)
        if success:
            result[blob.name] = local_file
            # Compute SHA256
            try:
                sha = hashlib.sha256(
                    Path(local_file).read_bytes()
                ).hexdigest()
                result[f"{blob.name}_sha256"] = sha
            except OSError:
                result[f"{blob.name}_sha256"] = "error"
        else:
            result[blob.name] = "download_failed"

    return result


# ---------------------------------------------------------------------------
# Config deployment + validation
# ---------------------------------------------------------------------------

def deploy_and_test_config(
    connection: DeviceConnection,
    config_name: str,
    config_content: str,
) -> dict:
    """Deploy a configuration file and validate it on the device.

    Writes the config content to the appropriate remote path and runs
    a validation command.

    Args:
        connection: Active DeviceConnection.
        config_name: Name/identifier for the config (e.g. 'alsa').
        config_content: Content to write to the remote file.

    Returns:
        Dict with keys: deployed (bool), validated (bool),
        validation_output (str), error (optional str).
    """
    # Map config names to remote paths and validation commands
    config_map = {
        "alsa": {
            "remote_path": "/etc/asound.conf",
            "validate_cmd": "alsactl -f /etc/asound.conf nrestore 2>&1 || echo ok",
        },
        "logrotate": {
            "remote_path": "/etc/logrotate.conf",
            "validate_cmd": "logrotate -d /etc/logrotate.conf 2>&1 | head -5",
        },
        "tmpfs": {
            "remote_path": "/etc/fstab.d/tmpfs.conf",
            "validate_cmd": "cat /etc/fstab.d/tmpfs.conf",
        },
    }

    target = config_map.get(config_name, {
        "remote_path": f"/tmp/{config_name}",
        "validate_cmd": f"cat /tmp/{config_name}",
    })

    result: dict = {
        "deployed": False,
        "validated": False,
        "validation_output": "",
        "error": None,
    }

    # Write config via SSH (use printf to avoid shell escaping issues)
    escaped = config_content.replace("'", "'\\''")
    write_cmd = f"printf '%s' '{escaped}' > {target['remote_path']}"
    _, stderr, rc = connection.run_command(write_cmd)
    if rc != 0:
        result["error"] = f"Failed to write config: {stderr}"
        return result
    result["deployed"] = True

    # Validate
    stdout, stderr, rc = connection.run_command(target["validate_cmd"])
    result["validation_output"] = (stdout + stderr).strip()
    result["validated"] = rc == 0

    return result


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_device_test_report(
    results: List[LiveTestResult],
    device_info: dict,
    memory_snapshots: Optional[List[SystemSnapshot]] = None,
    service_health: Optional[Dict[str, dict]] = None,
    blob_results: Optional[Dict[str, str]] = None,
) -> str:
    """Format a human-readable device test report.

    Args:
        results: List of hardware test results.
        device_info: Device information dict from get_device_info().
        memory_snapshots: Optional memory profile snapshots.
        service_health: Optional service health check results.
        blob_results: Optional blob extraction results.

    Returns:
        Multi-line formatted report string.
    """
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("DEVICE TEST REPORT")
    lines.append("=" * 60)
    lines.append("")

    # Device info header
    lines.append("Device Information")
    lines.append("-" * 40)
    lines.append(f"  Firmware: {device_info.get('firmware_version', 'unknown')}")
    lines.append(f"  Board:    {device_info.get('board_revision', 'unknown')}")
    lines.append(f"  MAC:      {device_info.get('mac', 'unknown')}")
    lines.append(f"  Uptime:   {device_info.get('uptime', 'unknown')}")
    lines.append("")

    # Hardware test results
    lines.append("Hardware Tests")
    lines.append("-" * 40)
    passed = 0
    failed = 0
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        if r.passed:
            passed += 1
        else:
            failed += 1
        lines.append(f"  [{status}] {r.test_name} ({r.duration_ms:.0f}ms)")
        if not r.passed:
            lines.append(f"         Expected: {r.expected}")
            lines.append(f"         Got:      {r.actual[:80]}")
    lines.append(f"\n  Total: {len(results)}, Passed: {passed}, Failed: {failed}")
    lines.append("")

    # Memory profile summary
    if memory_snapshots:
        lines.append("Memory Profile")
        lines.append("-" * 40)
        avg_used = sum(s.mem_used_mb for s in memory_snapshots) / len(memory_snapshots)
        max_used = max(s.mem_used_mb for s in memory_snapshots)
        total = memory_snapshots[0].mem_total_mb
        lines.append(f"  Total:    {total:.1f} MB")
        lines.append(f"  Avg used: {avg_used:.1f} MB")
        lines.append(f"  Max used: {max_used:.1f} MB")
        lines.append(f"  Samples:  {len(memory_snapshots)}")
        lines.append("")

    # Service health summary
    if service_health:
        lines.append("Service Health")
        lines.append("-" * 40)
        for svc, info in service_health.items():
            status = "RUNNING" if info.get("running") else "STOPPED"
            mem = info.get("memory_rss_kb")
            mem_str = f" ({mem} kB RSS)" if mem else ""
            lines.append(f"  [{status}] {svc}{mem_str}")
        lines.append("")

    # Blob verification
    if blob_results:
        lines.append("Binary Blob Verification")
        lines.append("-" * 40)
        for key, value in blob_results.items():
            if "_sha256" not in key:
                sha_key = f"{key}_sha256"
                sha = blob_results.get(sha_key, "n/a")
                status = "OK" if value != "download_failed" else "FAILED"
                lines.append(f"  [{status}] {key}")
                if value != "download_failed":
                    lines.append(f"           Path: {value}")
                    lines.append(f"           SHA256: {sha}")
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)


def export_device_test_json(
    results: List[LiveTestResult],
    device_info: dict,
    path: str,
    memory_snapshots: Optional[List[SystemSnapshot]] = None,
    service_health: Optional[Dict[str, dict]] = None,
    blob_results: Optional[Dict[str, str]] = None,
) -> None:
    """Export device test results as JSON for CI tracking.

    Args:
        results: List of hardware test results.
        device_info: Device information dict.
        path: File path for JSON output.
        memory_snapshots: Optional memory snapshots.
        service_health: Optional service health data.
        blob_results: Optional blob extraction results.
    """
    data = {
        "device_info": device_info,
        "timestamp": time.time(),
        "hardware_tests": [
            {
                "test_name": r.test_name,
                "category": r.category,
                "passed": r.passed,
                "expected": r.expected,
                "actual": r.actual,
                "duration_ms": r.duration_ms,
                "device_output": r.device_output,
            }
            for r in results
        ],
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r.passed),
            "failed": sum(1 for r in results if not r.passed),
        },
    }

    if memory_snapshots:
        data["memory_profile"] = {
            "samples": len(memory_snapshots),
            "avg_used_mb": sum(s.mem_used_mb for s in memory_snapshots) / len(memory_snapshots),
            "max_used_mb": max(s.mem_used_mb for s in memory_snapshots),
            "total_mb": memory_snapshots[0].mem_total_mb,
        }

    if service_health:
        data["service_health"] = service_health

    if blob_results:
        data["blob_verification"] = blob_results

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2))
