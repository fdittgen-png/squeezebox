"""SD card boot script testing on a real Squeezebox Touch device.

Provides functions to write boot scripts to an SD card, then verify
their execution on the device via SSH (marker files, log entries,
NFS mounts, debug logging).

References:
- Issue #73
- tools.sd_card_manager for script generation and SD writing
- tools.device_connector for DeviceConnection / DeviceConfig
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List, Optional

from tools.sd_card_manager import (
    BootScript,
    BootScriptType,
    generate_boot_script,
    generate_deploy_script,
    generate_nfs_mount_script,
    generate_debug_script,
    write_sd_card,
)
from tools.device_connector import DeviceConnection


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class SDCardTestResult:
    """Result of a single SD card test."""

    test_name: str
    passed: bool
    script_name: str
    device_output: str
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Prepare SD card
# ---------------------------------------------------------------------------

def prepare_sd_card(
    sd_mount_path: str,
    scripts: List[BootScript],
) -> bool:
    """Write boot scripts to the SD card mount point.

    Delegates to ``sd_card_manager.write_sd_card()``.

    Args:
        sd_mount_path: Path to the mounted SD card.
        scripts: Boot scripts to write.

    Returns:
        True if all scripts were written successfully.
    """
    try:
        written = write_sd_card(scripts, sd_mount_path)
        return len(written) == len(scripts)
    except (FileNotFoundError, OSError):
        return False


# ---------------------------------------------------------------------------
# Test: boot script execution
# ---------------------------------------------------------------------------

def test_boot_script_execution(
    connection: DeviceConnection,
    script_name: str,
) -> SDCardTestResult:
    """Check whether a boot script ran on the device.

    Looks for either:
    - A marker file ``/tmp/.boot_script_<name>_done``
    - A log entry in ``/var/log/squeezeos-boot.log`` containing the
      script name or "Boot script completed".

    Args:
        connection: Active device connection.
        script_name: Name of the script to check.

    Returns:
        SDCardTestResult with pass/fail and device output.
    """
    # Check marker file
    marker = f"/tmp/.boot_script_{script_name}_done"
    stdout, stderr, rc = connection.run_command(f"test -f {marker} && echo FOUND || echo MISSING")

    if rc == 0 and "FOUND" in stdout:
        return SDCardTestResult(
            test_name=f"boot_script_execution_{script_name}",
            passed=True,
            script_name=script_name,
            device_output=stdout.strip(),
        )

    # Fallback: check boot log
    stdout, stderr, rc = connection.run_command(
        "cat /var/log/squeezeos-boot.log 2>/dev/null"
    )

    if rc == 0 and "Boot script completed" in stdout:
        return SDCardTestResult(
            test_name=f"boot_script_execution_{script_name}",
            passed=True,
            script_name=script_name,
            device_output=stdout.strip(),
        )

    return SDCardTestResult(
        test_name=f"boot_script_execution_{script_name}",
        passed=False,
        script_name=script_name,
        device_output=stdout.strip() if stdout else "",
        error=stderr.strip() if stderr else "No marker file or log entry found",
    )


# ---------------------------------------------------------------------------
# Test: deploy script
# ---------------------------------------------------------------------------

def test_deploy_script(
    connection: DeviceConnection,
    binary_name: str,
    target_path: str,
) -> SDCardTestResult:
    """Deploy a test file and verify it appears on the device.

    Args:
        connection: Active device connection.
        binary_name: Name of the binary on the SD card.
        target_path: Expected path on the device after deployment.

    Returns:
        SDCardTestResult indicating whether the file was deployed.
    """
    stdout, stderr, rc = connection.run_command(
        f"test -f {target_path} && echo FOUND || echo MISSING"
    )

    found = rc == 0 and "FOUND" in stdout

    return SDCardTestResult(
        test_name=f"deploy_script_{binary_name}",
        passed=found,
        script_name=f"deploy_{binary_name}",
        device_output=stdout.strip(),
        error=None if found else f"{target_path} not found on device",
    )


# ---------------------------------------------------------------------------
# Test: NFS mount
# ---------------------------------------------------------------------------

def test_nfs_mount(
    connection: DeviceConnection,
    nfs_server: str,
    nfs_path: str,
) -> SDCardTestResult:
    """Verify that an NFS mount is accessible on the device.

    Checks ``mount`` output for the NFS server and export path.

    Args:
        connection: Active device connection.
        nfs_server: Expected NFS server hostname/IP.
        nfs_path: Expected NFS export path.

    Returns:
        SDCardTestResult for the NFS mount check.
    """
    stdout, stderr, rc = connection.run_command("mount")

    nfs_entry = f"{nfs_server}:{nfs_path}"
    mounted = rc == 0 and nfs_entry in stdout

    return SDCardTestResult(
        test_name=f"nfs_mount_{nfs_server}",
        passed=mounted,
        script_name="nfs_mount",
        device_output=stdout.strip(),
        error=None if mounted else f"NFS mount {nfs_entry} not found in mount output",
    )


# ---------------------------------------------------------------------------
# Test: debug logging
# ---------------------------------------------------------------------------

def test_debug_logging(
    connection: DeviceConnection,
    service_name: str,
) -> SDCardTestResult:
    """Enable debug logging for a service and check log output.

    Reads ``/etc/<service_name>.conf`` and verifies ``log_level=debug``
    is present.

    Args:
        connection: Active device connection.
        service_name: Name of the service to check.

    Returns:
        SDCardTestResult for the debug logging check.
    """
    stdout, stderr, rc = connection.run_command(
        f"cat /etc/{service_name}.conf 2>/dev/null"
    )

    has_debug = rc == 0 and "log_level=debug" in stdout

    return SDCardTestResult(
        test_name=f"debug_logging_{service_name}",
        passed=has_debug,
        script_name=f"debug_{service_name}",
        device_output=stdout.strip(),
        error=None if has_debug else f"Debug logging not configured for {service_name}",
    )


# ---------------------------------------------------------------------------
# Test suite
# ---------------------------------------------------------------------------

def run_sd_card_test_suite(
    connection: DeviceConnection,
    sd_mount_path: str,
) -> List[SDCardTestResult]:
    """Run the full SD card test suite.

    1. Prepares the SD card with a standard boot script.
    2. Tests boot script execution.
    3. Tests deploy script verification.
    4. Tests NFS mount.
    5. Tests debug logging.

    Args:
        connection: Active device connection.
        sd_mount_path: Path to the mounted SD card.

    Returns:
        List of all SDCardTestResult objects.
    """
    results: List[SDCardTestResult] = []

    # Prepare SD card with a basic boot script
    boot_script = BootScript(
        name="squeezeos-boot.sh",
        content=generate_boot_script(["squeezeplay"], debug_logging=True),
        description="Test boot script",
        run_on=BootScriptType.EVERY_BOOT,
    )

    prepared = prepare_sd_card(sd_mount_path, [boot_script])
    results.append(SDCardTestResult(
        test_name="prepare_sd_card",
        passed=prepared,
        script_name="squeezeos-boot.sh",
        device_output="SD card prepared" if prepared else "",
        error=None if prepared else "Failed to write scripts to SD card",
    ))

    # Test boot script execution
    results.append(test_boot_script_execution(connection, "squeezeos-boot.sh"))

    # Test deploy script
    results.append(test_deploy_script(
        connection, "test-binary", "/usr/bin/test-binary",
    ))

    # Test NFS mount
    results.append(test_nfs_mount(
        connection, "192.168.1.100", "/exports/dev",
    ))

    # Test debug logging
    results.append(test_debug_logging(connection, "squeezeplay"))

    return results


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def format_sd_card_report(results: List[SDCardTestResult]) -> str:
    """Format a human-readable SD card test report.

    Args:
        results: List of SDCardTestResult objects.

    Returns:
        Formatted report string.
    """
    lines = [
        "SD Card Boot Script Test Report",
        "=" * 35,
        "",
    ]

    passed = sum(1 for r in results if r.passed)
    failed = sum(1 for r in results if not r.passed)

    for r in results:
        status = "PASS" if r.passed else "FAIL"
        lines.append(f"  [{status}] {r.test_name} (script: {r.script_name})")
        if r.error:
            lines.append(f"         Error: {r.error}")

    lines.append("")
    lines.append(f"Total: {len(results)} | Passed: {passed} | Failed: {failed}")
    lines.append("")

    return "\n".join(lines)
