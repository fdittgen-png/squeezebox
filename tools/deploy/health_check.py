"""Post-deployment health check for Squeezebox Touch devices.

Runs a comprehensive suite of checks against a live device over SSH,
producing a pass/fail/warn report suitable for post-deploy verification.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import List, Optional

from tools.device.connector import DeviceConfig, DeviceConnection


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class HealthCheck:
    """Result of a single health check."""
    name: str
    status: str  # "pass", "fail", "warn"
    message: str
    details: str = ""


# ---------------------------------------------------------------------------
# DeviceHealthChecker
# ---------------------------------------------------------------------------

class DeviceHealthChecker:
    """Run health checks against a Squeezebox Touch device over SSH."""

    # Services we expect to be running on a healthy device.
    EXPECTED_SERVICES = [
        "squeezeboxserver",
        "squeezeslave",
        "squeezeplay",
    ]

    # Mounts that should be tmpfs to reduce flash wear.
    EXPECTED_TMPFS = ["/var/log", "/tmp", "/var/run"]

    def __init__(
        self,
        host: str,
        port: int = 22,
        user: str = "root",
        password: str = "",
    ) -> None:
        config = DeviceConfig(
            host=host,
            port=port,
            user=user,
            password=password or None,
        )
        self._conn = DeviceConnection(config)

    # -- orchestrator ------------------------------------------------------

    def run_all_checks(self) -> List[HealthCheck]:
        """Run all health checks and return results."""
        checks: List[HealthCheck] = []
        checks.append(self.check_connectivity())
        checks.append(self.check_firmware_version())
        checks.append(self.check_memory_usage())
        checks.append(self.check_disk_usage())
        checks.append(self.check_tmpfs_mounts())
        checks.append(self.check_running_services())
        checks.append(self.check_audio_device())
        checks.append(self.check_network())
        checks.append(self.check_ntp_sync())
        checks.append(self.check_flash_wear())
        return checks

    # -- individual checks -------------------------------------------------

    def check_connectivity(self) -> HealthCheck:
        """SSH connection + latency."""
        start = time.monotonic()
        try:
            status = self._conn.test_connection()
            latency = (time.monotonic() - start) * 1000.0
        except Exception as exc:
            return HealthCheck(
                name="connectivity",
                status="fail",
                message=f"Connection error: {exc}",
            )

        if not status.connected:
            return HealthCheck(
                name="connectivity",
                status="fail",
                message=f"SSH unreachable: {status.error}",
            )

        if status.latency_ms > 2000:
            return HealthCheck(
                name="connectivity",
                status="warn",
                message=f"High latency: {status.latency_ms:.0f}ms",
                details=f"uptime={status.uptime_seconds}s",
            )

        return HealthCheck(
            name="connectivity",
            status="pass",
            message=f"SSH OK, latency {status.latency_ms:.0f}ms",
            details=f"uptime={status.uptime_seconds}s",
        )

    def check_firmware_version(self) -> HealthCheck:
        """Read /etc/squeezeos.version or equivalent."""
        stdout, stderr, rc = self._conn.run_command(
            "cat /etc/squeezeos.version 2>/dev/null || uname -r"
        )
        if rc != 0:
            return HealthCheck(
                name="firmware_version",
                status="fail",
                message="Could not read firmware version",
                details=stderr.strip(),
            )
        version = stdout.strip()
        if not version:
            return HealthCheck(
                name="firmware_version",
                status="warn",
                message="Firmware version is empty",
            )
        return HealthCheck(
            name="firmware_version",
            status="pass",
            message=f"Firmware: {version}",
            details=version,
        )

    def check_memory_usage(self) -> HealthCheck:
        """Parse /proc/meminfo. Warn if <20MB free, fail if <10MB."""
        stdout, stderr, rc = self._conn.run_command("cat /proc/meminfo")
        if rc != 0:
            return HealthCheck(
                name="memory_usage",
                status="fail",
                message="Could not read /proc/meminfo",
                details=stderr.strip(),
            )

        mem = _parse_meminfo(stdout)
        free_mb = mem.get("free_mb", 0.0)

        if free_mb < 10:
            return HealthCheck(
                name="memory_usage",
                status="fail",
                message=f"Critical: only {free_mb:.1f}MB free",
                details=f"total={mem.get('total_mb', 0):.1f}MB",
            )
        if free_mb < 20:
            return HealthCheck(
                name="memory_usage",
                status="warn",
                message=f"Low memory: {free_mb:.1f}MB free",
                details=f"total={mem.get('total_mb', 0):.1f}MB",
            )
        return HealthCheck(
            name="memory_usage",
            status="pass",
            message=f"Memory OK: {free_mb:.1f}MB free",
            details=f"total={mem.get('total_mb', 0):.1f}MB",
        )

    def check_disk_usage(self) -> HealthCheck:
        """Check NAND and tmpfs usage."""
        stdout, stderr, rc = self._conn.run_command("df")
        if rc != 0:
            return HealthCheck(
                name="disk_usage",
                status="fail",
                message="Could not run df",
                details=stderr.strip(),
            )

        high_usage: list[str] = []
        for line in stdout.strip().splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 5:
                pct_str = parts[4].rstrip("%")
                try:
                    pct = int(pct_str)
                except ValueError:
                    continue
                mount = parts[5] if len(parts) >= 6 else parts[0]
                if pct >= 95:
                    high_usage.append(f"{mount} {pct}%")

        if high_usage:
            return HealthCheck(
                name="disk_usage",
                status="fail" if any("100%" in h for h in high_usage) else "warn",
                message=f"High disk usage: {', '.join(high_usage)}",
                details=stdout.strip(),
            )

        return HealthCheck(
            name="disk_usage",
            status="pass",
            message="Disk usage OK",
            details=stdout.strip(),
        )

    def check_tmpfs_mounts(self) -> HealthCheck:
        """Verify /var/log, /tmp, /var/run are tmpfs."""
        stdout, stderr, rc = self._conn.run_command("mount")
        if rc != 0:
            return HealthCheck(
                name="tmpfs_mounts",
                status="fail",
                message="Could not read mount table",
                details=stderr.strip(),
            )

        missing: list[str] = []
        for path in self.EXPECTED_TMPFS:
            pattern = rf"tmpfs on {re.escape(path)}\b"
            if not re.search(pattern, stdout):
                missing.append(path)

        if missing:
            return HealthCheck(
                name="tmpfs_mounts",
                status="warn",
                message=f"Not tmpfs: {', '.join(missing)}",
                details="Flash wear may be higher than expected",
            )

        return HealthCheck(
            name="tmpfs_mounts",
            status="pass",
            message="All expected tmpfs mounts present",
        )

    def check_running_services(self) -> HealthCheck:
        """Check expected services are running."""
        stdout, stderr, rc = self._conn.run_command("ps aux 2>/dev/null || ps")
        if rc != 0:
            return HealthCheck(
                name="running_services",
                status="fail",
                message="Could not list processes",
                details=stderr.strip(),
            )

        missing: list[str] = []
        for svc in self.EXPECTED_SERVICES:
            if svc not in stdout:
                missing.append(svc)

        if missing:
            return HealthCheck(
                name="running_services",
                status="warn",
                message=f"Services not found: {', '.join(missing)}",
                details="Some expected services may not be running",
            )

        return HealthCheck(
            name="running_services",
            status="pass",
            message="All expected services running",
        )

    def check_audio_device(self) -> HealthCheck:
        """Verify ALSA devices visible (aplay -l)."""
        stdout, stderr, rc = self._conn.run_command("aplay -l 2>&1")
        if rc != 0:
            return HealthCheck(
                name="audio_device",
                status="fail",
                message="aplay -l failed",
                details=stderr.strip() or stdout.strip(),
            )

        if "card" not in stdout.lower():
            return HealthCheck(
                name="audio_device",
                status="fail",
                message="No audio devices found",
                details=stdout.strip(),
            )

        # Count cards
        cards = re.findall(r"card \d+:", stdout)
        return HealthCheck(
            name="audio_device",
            status="pass",
            message=f"Audio OK: {len(cards)} device(s) found",
            details=stdout.strip(),
        )

    def check_network(self) -> HealthCheck:
        """Check network interfaces, IP, DNS resolution."""
        stdout, stderr, rc = self._conn.run_command(
            "ip addr show 2>/dev/null || ifconfig"
        )
        if rc != 0:
            return HealthCheck(
                name="network",
                status="fail",
                message="Could not query network interfaces",
                details=stderr.strip(),
            )

        has_ip = bool(re.search(r"inet [\d.]+", stdout))
        if not has_ip:
            return HealthCheck(
                name="network",
                status="fail",
                message="No IPv4 address found",
                details=stdout.strip(),
            )

        # DNS check
        dns_out, _, dns_rc = self._conn.run_command(
            "nslookup mysqueezebox.com 2>/dev/null || echo dns_unavailable"
        )
        if dns_rc != 0 or "dns_unavailable" in dns_out:
            return HealthCheck(
                name="network",
                status="warn",
                message="Network up but DNS resolution failed",
                details=stdout.strip(),
            )

        return HealthCheck(
            name="network",
            status="pass",
            message="Network OK with DNS",
            details=stdout.strip(),
        )

    def check_ntp_sync(self) -> HealthCheck:
        """Verify time is synchronized."""
        stdout, stderr, rc = self._conn.run_command("date +%s")
        if rc != 0:
            return HealthCheck(
                name="ntp_sync",
                status="fail",
                message="Could not read device time",
                details=stderr.strip(),
            )

        try:
            device_time = int(stdout.strip())
        except ValueError:
            return HealthCheck(
                name="ntp_sync",
                status="fail",
                message=f"Invalid time output: {stdout.strip()!r}",
            )

        local_time = int(time.time())
        drift = abs(device_time - local_time)

        if drift > 300:
            return HealthCheck(
                name="ntp_sync",
                status="fail",
                message=f"Time drift: {drift}s",
                details="Device clock may not be NTP-synced",
            )
        if drift > 30:
            return HealthCheck(
                name="ntp_sync",
                status="warn",
                message=f"Time drift: {drift}s",
                details="Minor clock skew detected",
            )

        return HealthCheck(
            name="ntp_sync",
            status="pass",
            message=f"Time in sync (drift {drift}s)",
        )

    def check_flash_wear(self) -> HealthCheck:
        """Check NAND write stats if available."""
        stdout, stderr, rc = self._conn.run_command("cat /proc/mtd")
        if rc != 0:
            return HealthCheck(
                name="flash_wear",
                status="warn",
                message="Could not read /proc/mtd",
                details=stderr.strip(),
            )

        if not stdout.strip():
            return HealthCheck(
                name="flash_wear",
                status="warn",
                message="No MTD partition info available",
            )

        partitions = re.findall(r"mtd\d+", stdout)

        # Try to read ECC stats from sysfs
        ecc_stdout, _, ecc_rc = self._conn.run_command(
            "cat /sys/class/mtd/mtd0/ecc_stats 2>/dev/null || echo none"
        )
        ecc_info = ""
        if ecc_rc == 0 and "none" not in ecc_stdout:
            ecc_info = ecc_stdout.strip()

        return HealthCheck(
            name="flash_wear",
            status="pass",
            message=f"Flash: {len(partitions)} MTD partition(s)",
            details=ecc_info or stdout.strip(),
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_meminfo(text: str) -> dict:
    """Parse /proc/meminfo into a dict with total_mb and free_mb."""
    result: dict = {}
    for line in text.strip().splitlines():
        parts = line.split(":", 1)
        if len(parts) != 2:
            continue
        key = parts[0].strip()
        val = parts[1].strip()
        match = re.match(r"(\d+)", val)
        if match:
            result[key] = int(match.group(1))

    total_kb = result.get("MemTotal", 0)
    free_kb = result.get("MemFree", 0) + result.get("Buffers", 0) + result.get("Cached", 0)
    return {
        "total_mb": total_kb / 1024.0,
        "free_mb": free_kb / 1024.0,
        "raw": result,
    }


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

_STATUS_SYMBOLS = {
    "pass": "[PASS]",
    "fail": "[FAIL]",
    "warn": "[WARN]",
}


def format_health_report(checks: List[HealthCheck]) -> str:
    """Format health checks as a human-readable pass/fail/warn report."""
    lines: list[str] = []
    lines.append("Health Check Report")
    lines.append("=" * 60)

    for check in checks:
        symbol = _STATUS_SYMBOLS.get(check.status, "[????]")
        lines.append(f"  {symbol} {check.name}: {check.message}")
        if check.details:
            for detail_line in check.details.splitlines()[:3]:
                lines.append(f"         {detail_line}")

    lines.append("=" * 60)

    total = len(checks)
    passed = sum(1 for c in checks if c.status == "pass")
    warned = sum(1 for c in checks if c.status == "warn")
    failed = sum(1 for c in checks if c.status == "fail")
    lines.append(f"Total: {total}  Pass: {passed}  Warn: {warned}  Fail: {failed}")

    if failed > 0:
        lines.append("Overall: UNHEALTHY")
    elif warned > 0:
        lines.append("Overall: DEGRADED")
    else:
        lines.append("Overall: HEALTHY")

    return "\n".join(lines)
