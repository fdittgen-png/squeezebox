"""Hardware validation and testing tools for Squeezebox Touch.

Provides component-level hardware tests that run over SSH on a Squeezebox Touch
device, parse results, and generate human-readable and JSON reports.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import List, Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class BoardRevision(Enum):
    """Known Squeezebox Touch board revisions."""
    REV_0002 = "0002"
    REV_0003 = "0003"
    REV_0004 = "0004"
    REV_0005 = "0005"
    UNKNOWN = "unknown"

    @property
    def supports_redboot(self) -> bool:
        """Early revisions (0002, 0003) use RedBoot; later use U-Boot."""
        return self in (BoardRevision.REV_0002, BoardRevision.REV_0003)


class HardwareComponent(Enum):
    """Hardware components present on the Squeezebox Touch."""
    CPU = "cpu"
    RAM = "ram"
    FLASH = "flash"
    WIFI = "wifi"
    ETHERNET = "ethernet"
    SD_CARD = "sd_card"
    USB = "usb"
    AUDIO_ANALOG = "audio_analog"
    AUDIO_SPDIF = "audio_spdif"
    AUDIO_USB = "audio_usb"
    TOUCHSCREEN = "touchscreen"
    IR_RECEIVER = "ir_receiver"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class ComponentTest:
    """Definition of a single hardware component test."""
    component: HardwareComponent
    name: str
    command: str
    expected_pattern: str
    timeout: int = 10


@dataclass
class ComponentResult:
    """Result of running a single component test."""
    test: ComponentTest
    passed: bool
    output: str
    duration: float


@dataclass
class DeviceInfo:
    """Information about the Squeezebox Touch device."""
    hostname: str
    board_revision: BoardRevision
    serial_number: str
    mac_address: str
    firmware_version: str
    kernel_version: str
    uptime_seconds: float


# ---------------------------------------------------------------------------
# Default test definitions
# ---------------------------------------------------------------------------

DEFAULT_TESTS: List[ComponentTest] = [
    ComponentTest(
        component=HardwareComponent.CPU,
        name="CPU identification",
        command="cat /proc/cpuinfo",
        expected_pattern=r"ARM1136",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.RAM,
        name="RAM size check",
        command="cat /proc/meminfo",
        expected_pattern=r"MemTotal:\s+\d+\s+kB",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.FLASH,
        name="Flash partitions",
        command="cat /proc/mtd",
        expected_pattern=r"mtd\d+",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.WIFI,
        name="WiFi adapter",
        command="iwconfig wlan0",
        expected_pattern=r"Marvell",
        timeout=10,
    ),
    ComponentTest(
        component=HardwareComponent.ETHERNET,
        name="Ethernet interface",
        command="ifconfig eth0",
        expected_pattern=r"eth0",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.SD_CARD,
        name="SD card slot",
        command="ls /dev/mmcblk0",
        expected_pattern=r"mmcblk0",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.USB,
        name="USB host",
        command="ls /sys/bus/usb/devices/",
        expected_pattern=r"usb\d+",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.AUDIO_ANALOG,
        name="Audio analog output",
        command="aplay -l",
        expected_pattern=r"card\s+\d+",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.AUDIO_SPDIF,
        name="Audio S/PDIF output",
        command="aplay -l",
        expected_pattern=r"S/?PDIF|IEC958|spdif",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.TOUCHSCREEN,
        name="Touchscreen input",
        command="ls /dev/input/",
        expected_pattern=r"event\d+",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.IR_RECEIVER,
        name="IR receiver",
        command="ls /dev/input/",
        expected_pattern=r"event\d+",
        timeout=5,
    ),
    ComponentTest(
        component=HardwareComponent.AUDIO_USB,
        name="USB audio device",
        command="aplay -l",
        expected_pattern=r"USB Audio|usb",
        timeout=5,
    ),
]


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def parse_device_info(
    cpuinfo: str,
    meminfo: str,
    version: str,
    ifconfig: str,
) -> DeviceInfo:
    """Parse device information from raw /proc and system outputs.

    Args:
        cpuinfo: Contents of /proc/cpuinfo.
        meminfo: Contents of /proc/meminfo (unused beyond validation).
        version: Contents of /proc/version or firmware version string.
        ifconfig: Output of ifconfig (used to extract MAC address).

    Returns:
        DeviceInfo populated with parsed fields.
    """
    # Hostname from cpuinfo or fallback
    hostname_match = re.search(r"Hardware\s*:\s*(.+)", cpuinfo)
    hostname = hostname_match.group(1).strip() if hostname_match else "squeezebox"

    # Board revision
    board_revision = detect_board_revision(cpuinfo)

    # Serial number
    serial_match = re.search(r"Serial\s*:\s*(\S+)", cpuinfo)
    serial_number = serial_match.group(1) if serial_match else "unknown"

    # MAC address from ifconfig
    mac_match = re.search(r"HWaddr\s+([0-9a-fA-F:]{17})", ifconfig)
    if not mac_match:
        mac_match = re.search(r"ether\s+([0-9a-fA-F:]{17})", ifconfig)
    mac_address = mac_match.group(1) if mac_match else "00:00:00:00:00:00"

    # Kernel version (extract first so we can skip it for firmware)
    kernel_match = re.search(r"Linux version\s+(\S+)", version)
    kernel_version = kernel_match.group(1) if kernel_match else "unknown"

    # Firmware version — find a dotted version that is NOT the kernel version
    firmware_version = "unknown"
    for m in re.finditer(r"(\d+\.\d+\.\d+)", version):
        candidate = m.group(1)
        if kernel_version == "unknown" or candidate not in kernel_version:
            firmware_version = candidate
            break

    # Uptime (not available in these outputs, default 0)
    uptime_seconds = 0.0

    return DeviceInfo(
        hostname=hostname,
        board_revision=board_revision,
        serial_number=serial_number,
        mac_address=mac_address,
        firmware_version=firmware_version,
        kernel_version=kernel_version,
        uptime_seconds=uptime_seconds,
    )


def detect_board_revision(cpuinfo_or_revision_file: str) -> BoardRevision:
    """Detect the board revision from cpuinfo or revision file content.

    Args:
        cpuinfo_or_revision_file: Content of /proc/cpuinfo or
            /sys/firmware/board_revision.

    Returns:
        The detected BoardRevision enum member.
    """
    # Try to find Revision field in cpuinfo
    rev_match = re.search(r"Revision\s*:\s*(\S+)", cpuinfo_or_revision_file)
    if rev_match:
        rev_str = rev_match.group(1).strip().lower()
    else:
        # Treat the entire input as a raw revision string
        rev_str = cpuinfo_or_revision_file.strip().lower()

    for member in BoardRevision:
        if member == BoardRevision.UNKNOWN:
            continue
        if member.value == rev_str:
            return member

    return BoardRevision.UNKNOWN


# ---------------------------------------------------------------------------
# Test execution
# ---------------------------------------------------------------------------

def run_hardware_test(
    test: ComponentTest,
    ssh_host: str,
    ssh_user: str = "root",
    ssh_port: int = 22,
) -> ComponentResult:
    """Run a single hardware test on the device via SSH.

    Args:
        test: The ComponentTest to execute.
        ssh_host: Hostname or IP of the Squeezebox Touch.
        ssh_user: SSH username (default: root).
        ssh_port: SSH port (default: 22).

    Returns:
        ComponentResult with pass/fail status and output.
    """
    start = time.monotonic()
    try:
        result = subprocess.run(
            [
                "ssh",
                "-o", "StrictHostKeyChecking=no",
                "-o", "ConnectTimeout=5",
                "-p", str(ssh_port),
                f"{ssh_user}@{ssh_host}",
                test.command,
            ],
            capture_output=True,
            text=True,
            timeout=test.timeout,
        )
        duration = time.monotonic() - start
        output = result.stdout + result.stderr
        passed = bool(re.search(test.expected_pattern, output))
        return ComponentResult(
            test=test, passed=passed, output=output.strip(), duration=duration
        )
    except subprocess.TimeoutExpired:
        duration = time.monotonic() - start
        return ComponentResult(
            test=test, passed=False, output="TIMEOUT", duration=duration
        )
    except OSError as exc:
        duration = time.monotonic() - start
        return ComponentResult(
            test=test, passed=False, output=f"ERROR: {exc}", duration=duration
        )


def run_all_tests(
    ssh_host: str,
    ssh_user: str = "root",
    ssh_port: int = 22,
    tests: Optional[List[ComponentTest]] = None,
) -> List[ComponentResult]:
    """Run all hardware tests on the device.

    Args:
        ssh_host: Hostname or IP of the Squeezebox Touch.
        ssh_user: SSH username (default: root).
        ssh_port: SSH port (default: 22).
        tests: Optional list of tests; defaults to DEFAULT_TESTS.

    Returns:
        List of ComponentResult for each test.
    """
    if tests is None:
        tests = DEFAULT_TESTS
    results: List[ComponentResult] = []
    for test in tests:
        result = run_hardware_test(test, ssh_host, ssh_user, ssh_port)
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_hardware_report(
    device_info: DeviceInfo,
    results: List[ComponentResult],
) -> str:
    """Format a human-readable hardware validation report.

    Args:
        device_info: Parsed device information.
        results: List of component test results.

    Returns:
        Multi-line report string.
    """
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("HARDWARE VALIDATION REPORT")
    lines.append("=" * 60)
    lines.append("")
    lines.append("Device Information")
    lines.append("-" * 40)
    lines.append(f"  Hostname:         {device_info.hostname}")
    lines.append(f"  Board Revision:   {device_info.board_revision.value}")
    lines.append(f"  Serial Number:    {device_info.serial_number}")
    lines.append(f"  MAC Address:      {device_info.mac_address}")
    lines.append(f"  Firmware Version: {device_info.firmware_version}")
    lines.append(f"  Kernel Version:   {device_info.kernel_version}")
    lines.append(f"  Uptime:           {device_info.uptime_seconds:.0f}s")
    lines.append("")
    lines.append("Component Tests")
    lines.append("-" * 40)

    passed_count = 0
    failed_count = 0
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        if r.passed:
            passed_count += 1
        else:
            failed_count += 1
        lines.append(f"  [{status}] {r.test.name} ({r.duration:.2f}s)")

    lines.append("")
    lines.append("-" * 40)
    lines.append(
        f"Total: {len(results)} tests, "
        f"{passed_count} passed, {failed_count} failed"
    )
    lines.append("=" * 60)
    return "\n".join(lines)


def export_hardware_report_json(
    device_info: DeviceInfo,
    results: List[ComponentResult],
    path: str,
) -> None:
    """Export hardware validation report as JSON.

    Args:
        device_info: Parsed device information.
        results: List of component test results.
        path: File path to write JSON output.
    """
    data = _build_report_dict(device_info, results)
    Path(path).write_text(json.dumps(data, indent=2))


def _build_report_dict(
    device_info: DeviceInfo,
    results: List[ComponentResult],
) -> dict:
    """Build a dictionary representation of the report."""
    return {
        "device_info": {
            "hostname": device_info.hostname,
            "board_revision": device_info.board_revision.value,
            "serial_number": device_info.serial_number,
            "mac_address": device_info.mac_address,
            "firmware_version": device_info.firmware_version,
            "kernel_version": device_info.kernel_version,
            "uptime_seconds": device_info.uptime_seconds,
        },
        "results": [
            {
                "component": r.test.component.value,
                "name": r.test.name,
                "passed": r.passed,
                "output": r.output,
                "duration": r.duration,
            }
            for r in results
        ],
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r.passed),
            "failed": sum(1 for r in results if not r.passed),
        },
    }


# ---------------------------------------------------------------------------
# Minimum requirements checker
# ---------------------------------------------------------------------------

def check_minimum_requirements(device_info: DeviceInfo) -> List[str]:
    """Check that the device meets minimum requirements for custom firmware.

    Args:
        device_info: Parsed device information.

    Returns:
        List of issue descriptions. Empty list means all checks passed.
    """
    issues: List[str] = []

    if device_info.board_revision == BoardRevision.UNKNOWN:
        issues.append("Unknown board revision; cannot verify compatibility")

    if device_info.serial_number == "unknown":
        issues.append("Serial number not detected")

    if device_info.mac_address == "00:00:00:00:00:00":
        issues.append("MAC address not detected; network may be unavailable")

    if device_info.firmware_version == "unknown":
        issues.append("Firmware version not detected")

    if device_info.kernel_version == "unknown":
        issues.append("Kernel version not detected")

    return issues
