"""Tests for tools/deploy/health_check.py — post-deployment verification."""

from __future__ import annotations

import time
from dataclasses import dataclass
from unittest import mock

import pytest

from tools.deploy.health_check import (
    DeviceHealthChecker,
    HealthCheck,
    _parse_meminfo,
    format_health_report,
)


# ---------------------------------------------------------------------------
# Helpers — fake SSH connection
# ---------------------------------------------------------------------------

def _make_checker() -> DeviceHealthChecker:
    """Create a DeviceHealthChecker with a mocked DeviceConnection."""
    checker = DeviceHealthChecker.__new__(DeviceHealthChecker)
    checker._conn = mock.MagicMock()
    return checker


def _ok(stdout: str = "", stderr: str = "", rc: int = 0):
    """Shorthand for a successful SSH command return tuple."""
    return (stdout, stderr, rc)


def _fail(stderr: str = "error", rc: int = 1):
    return ("", stderr, rc)


# ---------------------------------------------------------------------------
# HealthCheck dataclass
# ---------------------------------------------------------------------------

class TestHealthCheckDataclass:
    def test_defaults(self):
        hc = HealthCheck(name="test", status="pass", message="ok")
        assert hc.name == "test"
        assert hc.status == "pass"
        assert hc.message == "ok"
        assert hc.details == ""

    def test_with_details(self):
        hc = HealthCheck(name="x", status="fail", message="bad", details="d")
        assert hc.details == "d"


# ---------------------------------------------------------------------------
# Constructor
# ---------------------------------------------------------------------------

class TestConstructor:
    def test_init_creates_connection(self):
        with mock.patch("tools.deploy.health_check.DeviceConnection") as mock_dc:
            checker = DeviceHealthChecker("192.168.1.10", port=2222, user="admin", password="pw")
        mock_dc.assert_called_once()
        config = mock_dc.call_args[0][0]
        assert config.host == "192.168.1.10"
        assert config.port == 2222
        assert config.user == "admin"

    def test_init_empty_password_becomes_none(self):
        with mock.patch("tools.deploy.health_check.DeviceConnection") as mock_dc:
            checker = DeviceHealthChecker("host", password="")
        config = mock_dc.call_args[0][0]
        assert config.password is None


# ---------------------------------------------------------------------------
# check_connectivity
# ---------------------------------------------------------------------------

class TestCheckConnectivity:
    def test_pass(self):
        checker = _make_checker()
        status = mock.MagicMock()
        status.connected = True
        status.latency_ms = 50.0
        status.uptime_seconds = 3600
        checker._conn.test_connection.return_value = status

        result = checker.check_connectivity()
        assert result.status == "pass"
        assert "SSH OK" in result.message

    def test_fail_unreachable(self):
        checker = _make_checker()
        status = mock.MagicMock()
        status.connected = False
        status.error = "refused"
        status.latency_ms = 100.0
        checker._conn.test_connection.return_value = status

        result = checker.check_connectivity()
        assert result.status == "fail"
        assert "unreachable" in result.message.lower()

    def test_warn_high_latency(self):
        checker = _make_checker()
        status = mock.MagicMock()
        status.connected = True
        status.latency_ms = 3000.0
        status.uptime_seconds = 100
        checker._conn.test_connection.return_value = status

        result = checker.check_connectivity()
        assert result.status == "warn"

    def test_fail_exception(self):
        checker = _make_checker()
        checker._conn.test_connection.side_effect = OSError("boom")

        result = checker.check_connectivity()
        assert result.status == "fail"
        assert "boom" in result.message


# ---------------------------------------------------------------------------
# check_firmware_version
# ---------------------------------------------------------------------------

class TestCheckFirmwareVersion:
    def test_pass(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("7.8.0-r1234\n")

        result = checker.check_firmware_version()
        assert result.status == "pass"
        assert "7.8.0" in result.message

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("no such file")

        result = checker.check_firmware_version()
        assert result.status == "fail"

    def test_warn_empty_version(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("\n")

        result = checker.check_firmware_version()
        assert result.status == "warn"


# ---------------------------------------------------------------------------
# check_memory_usage
# ---------------------------------------------------------------------------

MEMINFO_OK = """\
MemTotal:       128000 kB
MemFree:         30000 kB
Buffers:          5000 kB
Cached:          10000 kB
"""

MEMINFO_LOW = """\
MemTotal:       128000 kB
MemFree:        12000 kB
Buffers:         2000 kB
Cached:          2000 kB
"""

MEMINFO_CRITICAL = """\
MemTotal:       128000 kB
MemFree:         5000 kB
Buffers:          500 kB
Cached:           500 kB
"""


class TestCheckMemoryUsage:
    def test_pass(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(MEMINFO_OK)

        result = checker.check_memory_usage()
        assert result.status == "pass"

    def test_warn_low(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(MEMINFO_LOW)

        result = checker.check_memory_usage()
        assert result.status == "warn"

    def test_fail_critical(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(MEMINFO_CRITICAL)

        result = checker.check_memory_usage()
        assert result.status == "fail"

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_memory_usage()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_disk_usage
# ---------------------------------------------------------------------------

DF_OK = """\
Filesystem     1K-blocks  Used Available Use% Mounted on
/dev/mtdblock4     65536 32000    33536  49% /
tmpfs              64000  1200    62800   2% /tmp
"""

DF_HIGH = """\
Filesystem     1K-blocks  Used Available Use% Mounted on
/dev/mtdblock4     65536 64000     1536  98% /
tmpfs              64000  1200    62800   2% /tmp
"""


class TestCheckDiskUsage:
    def test_pass(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(DF_OK)

        result = checker.check_disk_usage()
        assert result.status == "pass"

    def test_warn_high_usage(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(DF_HIGH)

        result = checker.check_disk_usage()
        assert result.status in ("warn", "fail")

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_disk_usage()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_tmpfs_mounts
# ---------------------------------------------------------------------------

MOUNT_OK = """\
rootfs on / type rootfs (rw)
tmpfs on /var/log type tmpfs (rw,nosuid,nodev)
tmpfs on /tmp type tmpfs (rw,nosuid,nodev)
tmpfs on /var/run type tmpfs (rw,nosuid,nodev)
"""

MOUNT_MISSING = """\
rootfs on / type rootfs (rw)
tmpfs on /tmp type tmpfs (rw,nosuid,nodev)
"""


class TestCheckTmpfsMounts:
    def test_pass(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(MOUNT_OK)

        result = checker.check_tmpfs_mounts()
        assert result.status == "pass"

    def test_warn_missing(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok(MOUNT_MISSING)

        result = checker.check_tmpfs_mounts()
        assert result.status == "warn"
        assert "/var/log" in result.message

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_tmpfs_mounts()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_running_services
# ---------------------------------------------------------------------------

class TestCheckRunningServices:
    def test_pass(self):
        checker = _make_checker()
        ps_output = "root  1  squeezeboxserver\nroot 2 squeezeslave\nroot 3 squeezeplay\n"
        checker._conn.run_command.return_value = _ok(ps_output)

        result = checker.check_running_services()
        assert result.status == "pass"

    def test_warn_missing(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("root 1 bash\n")

        result = checker.check_running_services()
        assert result.status == "warn"

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_running_services()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_audio_device
# ---------------------------------------------------------------------------

class TestCheckAudioDevice:
    def test_pass(self):
        checker = _make_checker()
        aplay = "card 0: imxssi [imx-ssi], device 0: imx-pcm [imx-pcm]\n"
        checker._conn.run_command.return_value = _ok(aplay)

        result = checker.check_audio_device()
        assert result.status == "pass"
        assert "1 device" in result.message

    def test_fail_no_devices(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("no devices found\n")

        result = checker.check_audio_device()
        assert result.status == "fail"

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("aplay not found")

        result = checker.check_audio_device()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_network
# ---------------------------------------------------------------------------

class TestCheckNetwork:
    def test_pass(self):
        checker = _make_checker()
        ifconfig = "eth0: inet 192.168.1.50/24\n"
        dns = "Address: 1.2.3.4\n"
        checker._conn.run_command.side_effect = [_ok(ifconfig), _ok(dns)]

        result = checker.check_network()
        assert result.status == "pass"

    def test_fail_no_ip(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("eth0: flags=UP\n")

        result = checker.check_network()
        assert result.status == "fail"

    def test_warn_no_dns(self):
        checker = _make_checker()
        ifconfig = "eth0: inet 192.168.1.50/24\n"
        checker._conn.run_command.side_effect = [_ok(ifconfig), _ok("dns_unavailable")]

        result = checker.check_network()
        assert result.status == "warn"

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_network()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_ntp_sync
# ---------------------------------------------------------------------------

class TestCheckNtpSync:
    def test_pass(self):
        checker = _make_checker()
        now = str(int(time.time()))
        checker._conn.run_command.return_value = _ok(now + "\n")

        result = checker.check_ntp_sync()
        assert result.status == "pass"

    def test_warn_drift(self):
        checker = _make_checker()
        drifted = str(int(time.time()) - 60)
        checker._conn.run_command.return_value = _ok(drifted + "\n")

        result = checker.check_ntp_sync()
        assert result.status == "warn"

    def test_fail_large_drift(self):
        checker = _make_checker()
        old = str(int(time.time()) - 600)
        checker._conn.run_command.return_value = _ok(old + "\n")

        result = checker.check_ntp_sync()
        assert result.status == "fail"

    def test_fail_command_error(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_ntp_sync()
        assert result.status == "fail"

    def test_fail_invalid_output(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("not_a_number\n")

        result = checker.check_ntp_sync()
        assert result.status == "fail"


# ---------------------------------------------------------------------------
# check_flash_wear
# ---------------------------------------------------------------------------

MTD_OUTPUT = """\
dev:    size   erasesize  name
mtd0: 00040000 00020000 "u-boot"
mtd1: 00020000 00020000 "u-boot-env"
mtd2: 00400000 00020000 "kernel"
"""


class TestCheckFlashWear:
    def test_pass(self):
        checker = _make_checker()
        checker._conn.run_command.side_effect = [
            _ok(MTD_OUTPUT),
            _ok("corrected=0 failed=0"),
        ]

        result = checker.check_flash_wear()
        assert result.status == "pass"
        assert "3 MTD" in result.message

    def test_warn_no_mtd(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _fail("err")

        result = checker.check_flash_wear()
        assert result.status == "warn"

    def test_warn_empty_mtd(self):
        checker = _make_checker()
        checker._conn.run_command.return_value = _ok("")

        result = checker.check_flash_wear()
        assert result.status == "warn"

    def test_no_ecc_stats(self):
        checker = _make_checker()
        checker._conn.run_command.side_effect = [
            _ok(MTD_OUTPUT),
            _ok("none"),
        ]

        result = checker.check_flash_wear()
        assert result.status == "pass"


# ---------------------------------------------------------------------------
# run_all_checks
# ---------------------------------------------------------------------------

class TestRunAllChecks:
    def test_returns_ten_checks(self):
        checker = _make_checker()
        # Mock all individual check methods
        for method in [
            "check_connectivity", "check_firmware_version",
            "check_memory_usage", "check_disk_usage",
            "check_tmpfs_mounts", "check_running_services",
            "check_audio_device", "check_network",
            "check_ntp_sync", "check_flash_wear",
        ]:
            setattr(checker, method, lambda n=method: HealthCheck(
                name=n, status="pass", message="ok"
            ))

        results = checker.run_all_checks()
        assert len(results) == 10
        assert all(r.status == "pass" for r in results)


# ---------------------------------------------------------------------------
# _parse_meminfo
# ---------------------------------------------------------------------------

class TestParseMeminfo:
    def test_basic(self):
        result = _parse_meminfo(MEMINFO_OK)
        assert result["total_mb"] == pytest.approx(125.0, abs=1)
        assert result["free_mb"] > 0

    def test_empty(self):
        result = _parse_meminfo("")
        assert result["total_mb"] == 0.0
        assert result["free_mb"] == 0.0

    def test_partial(self):
        text = "MemTotal: 64000 kB\n"
        result = _parse_meminfo(text)
        assert result["total_mb"] == pytest.approx(62.5, abs=1)


# ---------------------------------------------------------------------------
# format_health_report
# ---------------------------------------------------------------------------

class TestFormatHealthReport:
    def test_all_pass(self):
        checks = [
            HealthCheck("a", "pass", "ok"),
            HealthCheck("b", "pass", "fine"),
        ]
        report = format_health_report(checks)
        assert "HEALTHY" in report
        assert "[PASS]" in report
        assert "Pass: 2" in report

    def test_with_warn(self):
        checks = [
            HealthCheck("a", "pass", "ok"),
            HealthCheck("b", "warn", "low"),
        ]
        report = format_health_report(checks)
        assert "DEGRADED" in report
        assert "[WARN]" in report

    def test_with_fail(self):
        checks = [
            HealthCheck("a", "pass", "ok"),
            HealthCheck("b", "fail", "bad"),
        ]
        report = format_health_report(checks)
        assert "UNHEALTHY" in report
        assert "[FAIL]" in report
        assert "Fail: 1" in report

    def test_details_included(self):
        checks = [
            HealthCheck("a", "pass", "ok", details="detail_line"),
        ]
        report = format_health_report(checks)
        assert "detail_line" in report

    def test_empty_checks(self):
        report = format_health_report([])
        assert "Total: 0" in report
        assert "HEALTHY" in report
