"""Firmware validation and verification for Squeezebox Touch.

Validates community firmware installations by checking SSH access,
LMS connectivity, audio output, and A/B partition failover.

Related: Issue #13 - Install and test community firmware 9.0.1
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FirmwareInfo:
    """Information about an installed firmware image."""
    version: str
    board_revision: str
    partition_active: str  # "A" or "B"
    ssh_enabled: bool
    services: List[str] = field(default_factory=list)


@dataclass
class PartitionLayout:
    """Describes a single partition on the Squeezebox Touch."""
    name: str
    mount_point: str
    filesystem: str
    size_mb: float
    usage_mb: float
    writable: bool


# ---------------------------------------------------------------------------
# Default partition layout for standard SqueezeOS
# ---------------------------------------------------------------------------

DEFAULT_PARTITION_LAYOUT: List[PartitionLayout] = [
    PartitionLayout(
        name="/dev/mtdblock0",
        mount_point="u-boot",
        filesystem="raw",
        size_mb=0.2,
        usage_mb=0.2,
        writable=False,
    ),
    PartitionLayout(
        name="/dev/mtdblock2",
        mount_point="kernel+cramfs A",
        filesystem="cramfs",
        size_mb=22.0,
        usage_mb=18.0,
        writable=False,
    ),
    PartitionLayout(
        name="/dev/mtdblock3",
        mount_point="kernel+cramfs B",
        filesystem="cramfs",
        size_mb=22.0,
        usage_mb=18.0,
        writable=False,
    ),
    PartitionLayout(
        name="/dev/ubi0_0",
        mount_point="overlay",
        filesystem="ubifs",
        size_mb=20.0,
        usage_mb=5.0,
        writable=True,
    ),
]


# ---------------------------------------------------------------------------
# Firmware version parsing
# ---------------------------------------------------------------------------

def parse_firmware_version(version_str: str) -> Tuple[int, int, int, int]:
    """Parse a firmware version string into (major, minor, patch, revision).

    Supports formats like:
        "9.0.1_r17084"
        "9.0.1 r17084"
        "9.0.1-r17084"
        "9.0.1"  (revision defaults to 0)

    Raises:
        ValueError: If the version string cannot be parsed.
    """
    pattern = r"^(\d+)\.(\d+)\.(\d+)(?:[_\s\-]r?(\d+))?$"
    match = re.match(pattern, version_str.strip())
    if not match:
        raise ValueError(f"Cannot parse firmware version: {version_str!r}")
    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3))
    revision = int(match.group(4)) if match.group(4) else 0
    return (major, minor, patch, revision)


# ---------------------------------------------------------------------------
# Validation functions
# ---------------------------------------------------------------------------

def validate_ssh_access(host: str) -> bool:
    """Check whether SSH access is available on the target host.

    Attempts an SSH connection to port 22 using subprocess.
    Returns True if reachable, False otherwise.
    """
    try:
        result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
             f"root@{host}", "echo ok"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False


def validate_lms_connectivity(
    host: str,
    lms_host: str,
    lms_port: int = 9090,
) -> bool:
    """Check whether the Squeezebox can reach the LMS server.

    Uses SSH to run a connectivity check from the device.
    Returns True if LMS is reachable from the device.
    """
    try:
        cmd = f"echo exit | nc -w 3 {lms_host} {lms_port}"
        result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
             f"root@{host}", cmd],
            capture_output=True, text=True, timeout=15,
        )
        return result.returncode == 0
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False


def validate_audio_output(host: str) -> bool:
    """Check whether audio output hardware is available on the device.

    Uses SSH to verify ALSA device presence.
    Returns True if audio hardware is detected.
    """
    try:
        result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
             f"root@{host}", "cat /proc/asound/cards"],
            capture_output=True, text=True, timeout=10,
        )
        return result.returncode == 0 and len(result.stdout.strip()) > 0
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return False


def check_ab_failover(host: str) -> dict:
    """Check A/B partition failover status.

    Reads the active partition slot and verifies the backup slot is intact.

    Returns:
        Dict with keys:
            active_partition: "A" or "B"
            backup_status: "ok" or "degraded"
            details: human-readable description
    """
    try:
        result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
             f"root@{host}", "cat /proc/cmdline"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0:
            return {
                "active_partition": "unknown",
                "backup_status": "unknown",
                "details": "Could not read /proc/cmdline",
            }

        cmdline = result.stdout.strip()
        if "mtdblock2" in cmdline:
            active = "A"
        elif "mtdblock3" in cmdline:
            active = "B"
        else:
            return {
                "active_partition": "unknown",
                "backup_status": "unknown",
                "details": "Could not determine active partition from cmdline",
            }

        # Check backup partition is readable
        backup_block = "mtdblock3" if active == "A" else "mtdblock2"
        verify_result = subprocess.run(
            ["ssh", "-o", "ConnectTimeout=5", "-o", "BatchMode=yes",
             f"root@{host}",
             f"dd if=/dev/{backup_block} bs=1 count=4 2>/dev/null | od -x"],
            capture_output=True, text=True, timeout=10,
        )
        backup_status = "ok" if verify_result.returncode == 0 else "degraded"

        return {
            "active_partition": active,
            "backup_status": backup_status,
            "details": (
                f"Active slot: {active}, "
                f"Backup ({backup_block}): {backup_status}"
            ),
        }
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return {
            "active_partition": "unknown",
            "backup_status": "unknown",
            "details": "SSH connection failed",
        }


# ---------------------------------------------------------------------------
# Validation suite
# ---------------------------------------------------------------------------

def run_validation_suite(host: str, lms_host: str = "localhost",
                         lms_port: int = 9090) -> List[Tuple[str, bool, str]]:
    """Run the full firmware validation suite against a device.

    Args:
        host: Target Squeezebox Touch hostname/IP.
        lms_host: LMS server hostname/IP.
        lms_port: LMS CLI port (default 9090).

    Returns:
        List of (test_name, passed, details) tuples.
    """
    results: List[Tuple[str, bool, str]] = []

    # 1. SSH access
    ssh_ok = validate_ssh_access(host)
    results.append((
        "SSH Access",
        ssh_ok,
        "SSH connection successful" if ssh_ok else "SSH connection failed",
    ))

    if not ssh_ok:
        # Can't run remaining tests without SSH
        results.append(("LMS Connectivity", False, "Skipped (no SSH)"))
        results.append(("Audio Output", False, "Skipped (no SSH)"))
        results.append(("A/B Failover", False, "Skipped (no SSH)"))
        return results

    # 2. LMS connectivity
    lms_ok = validate_lms_connectivity(host, lms_host, lms_port)
    results.append((
        "LMS Connectivity",
        lms_ok,
        f"LMS reachable at {lms_host}:{lms_port}" if lms_ok
        else f"LMS unreachable at {lms_host}:{lms_port}",
    ))

    # 3. Audio output
    audio_ok = validate_audio_output(host)
    results.append((
        "Audio Output",
        audio_ok,
        "Audio hardware detected" if audio_ok else "No audio hardware found",
    ))

    # 4. A/B failover
    failover = check_ab_failover(host)
    failover_ok = failover["active_partition"] != "unknown"
    results.append((
        "A/B Failover",
        failover_ok,
        failover["details"],
    ))

    return results


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def format_validation_report(
    results: List[Tuple[str, bool, str]],
) -> str:
    """Format validation results as a human-readable report.

    Args:
        results: List of (test_name, passed, details) tuples.

    Returns:
        Formatted report string.
    """
    lines = [
        "=" * 60,
        "FIRMWARE VALIDATION REPORT",
        "=" * 60,
        "",
        f"{'Test':<25} {'Result':<10} {'Details'}",
        "-" * 60,
    ]

    passed_count = 0
    total_count = len(results)

    for test_name, passed, details in results:
        status = "PASS" if passed else "FAIL"
        lines.append(f"{test_name:<25} {status:<10} {details}")
        if passed:
            passed_count += 1

    lines.extend([
        "-" * 60,
        f"Total: {passed_count}/{total_count} tests passed",
        "=" * 60,
    ])

    return "\n".join(lines)
