"""Tests for tools.device_test_runner — Live device test orchestration."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from tools.device_connector import DeviceConfig, DeviceConnection
from tools.device_test_runner import (
    DeviceTestConfig,
    LiveTestResult,
    deploy_and_test_config,
    export_device_test_json,
    extract_device_blobs,
    format_device_test_report,
    run_hardware_tests,
    run_memory_profile,
    run_service_health_check,
)
from tools.hardware_tester import ComponentTest, HardwareComponent, DEFAULT_TESTS
from tools.resource_profiler import SystemSnapshot


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_connection() -> DeviceConnection:
    return DeviceConnection(DeviceConfig(host="192.168.1.100"))


def _mock_run_command(outputs: list):
    """Create a side_effect function that returns outputs in order."""
    it = iter(outputs)
    def _side_effect(cmd, timeout=10):
        return next(it)
    return _side_effect


# ---------------------------------------------------------------------------
# DeviceTestConfig
# ---------------------------------------------------------------------------

class TestDeviceTestConfig:
    def test_defaults(self):
        cfg = DeviceTestConfig(connection=DeviceConfig(host="10.0.0.1"))
        assert cfg.test_categories == ["all"]
        assert cfg.save_results is True
        assert cfg.results_dir == "test_results"


class TestLiveTestResult:
    def test_creation(self):
        r = LiveTestResult(
            test_name="CPU check", category="cpu",
            passed=True, expected=r"ARM1136", actual="ARM1136 rev5",
            duration_ms=123.4, device_output="ARM1136 rev5",
        )
        assert r.passed is True
        assert r.category == "cpu"


# ---------------------------------------------------------------------------
# run_hardware_tests
# ---------------------------------------------------------------------------

class TestRunHardwareTests:
    @patch.object(DeviceConnection, "run_command")
    def test_all_pass(self, mock_cmd):
        # Provide output that matches each default test pattern
        outputs = {
            "cat /proc/cpuinfo": ("ARM1136 rev5\n", "", 0),
            "cat /proc/meminfo": ("MemTotal:  131072 kB\n", "", 0),
            "cat /proc/mtd": ("mtd0: 00100000 00020000 \"boot\"\n", "", 0),
            "iwconfig wlan0": ("Marvell SDIO WiFi\n", "", 0),
            "ifconfig eth0": ("eth0 Link\n", "", 0),
            "ls /dev/mmcblk0": ("/dev/mmcblk0\n", "", 0),
            "ls /sys/bus/usb/devices/": ("usb1\n", "", 0),
            "aplay -l": ("card 0: fab4 S/PDIF USB Audio\n", "", 0),
            "ls /dev/input/": ("event0\nevent1\n", "", 0),
        }
        mock_cmd.side_effect = lambda cmd, timeout=10: outputs.get(
            cmd, ("", "", 1)
        )
        conn = _make_connection()
        results = run_hardware_tests(conn)
        assert len(results) == len(DEFAULT_TESTS)
        # At least CPU, RAM, FLASH should pass
        cpu_result = next(r for r in results if r.test_name == "CPU identification")
        assert cpu_result.passed is True

    @patch.object(DeviceConnection, "run_command")
    def test_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "error", 1)
        conn = _make_connection()
        results = run_hardware_tests(conn)
        assert all(not r.passed for r in results)

    @patch.object(DeviceConnection, "run_command")
    def test_custom_tests(self, mock_cmd):
        mock_cmd.return_value = ("test_output\n", "", 0)
        custom = [
            ComponentTest(
                component=HardwareComponent.CPU,
                name="Custom test",
                command="echo test_output",
                expected_pattern=r"test_output",
            ),
        ]
        conn = _make_connection()
        results = run_hardware_tests(conn, tests=custom)
        assert len(results) == 1
        assert results[0].passed is True
        assert results[0].test_name == "Custom test"

    @patch.object(DeviceConnection, "run_command")
    def test_records_duration(self, mock_cmd):
        mock_cmd.return_value = ("ok", "", 0)
        conn = _make_connection()
        results = run_hardware_tests(conn, tests=[
            ComponentTest(
                component=HardwareComponent.CPU,
                name="Quick",
                command="echo ok",
                expected_pattern=r"ok",
            ),
        ])
        assert results[0].duration_ms >= 0

    @patch.object(DeviceConnection, "run_command")
    def test_records_device_output(self, mock_cmd):
        mock_cmd.return_value = ("detailed output here\n", "", 0)
        conn = _make_connection()
        results = run_hardware_tests(conn, tests=[
            ComponentTest(
                component=HardwareComponent.RAM,
                name="RAM",
                command="cat /proc/meminfo",
                expected_pattern=r"detailed",
            ),
        ])
        assert "detailed output here" in results[0].device_output


# ---------------------------------------------------------------------------
# run_memory_profile
# ---------------------------------------------------------------------------

class TestRunMemoryProfile:
    @patch("tools.device_test_runner.time.sleep")
    @patch("tools.device_test_runner.time.monotonic")
    @patch.object(DeviceConnection, "run_command")
    def test_collects_snapshots(self, mock_cmd, mock_mono, mock_sleep):
        mock_cmd.return_value = (
            "MemTotal:  131072 kB\n"
            "MemFree:    50000 kB\n"
            "Buffers:     5000 kB\n"
            "Cached:     20000 kB\n",
            "", 0,
        )
        # Simulate 3 collection iterations within 15 seconds
        mock_mono.side_effect = [0, 0, 5, 5, 10, 10, 20]
        conn = _make_connection()
        snapshots = run_memory_profile(conn, duration_seconds=15, interval=5)
        assert len(snapshots) >= 2

    @patch("tools.device_test_runner.time.sleep")
    @patch("tools.device_test_runner.time.monotonic")
    @patch.object(DeviceConnection, "run_command")
    def test_handles_failure(self, mock_cmd, mock_mono, mock_sleep):
        mock_cmd.return_value = ("", "err", 1)
        mock_mono.side_effect = [0, 0, 20]
        conn = _make_connection()
        snapshots = run_memory_profile(conn, duration_seconds=10, interval=5)
        assert len(snapshots) == 0


# ---------------------------------------------------------------------------
# run_service_health_check
# ---------------------------------------------------------------------------

class TestRunServiceHealthCheck:
    @patch.object(DeviceConnection, "run_command")
    def test_running_service(self, mock_cmd):
        mock_cmd.side_effect = [
            ("1234\n", "", 0),                              # pidof
            ("VmRSS:  8192 kB\n", "", 0),                   # proc status
            ("LISTEN 0 128 *:9090 *:* users:(\"sshd\",1234)\n", "", 0),  # ss
        ]
        conn = _make_connection()
        health = run_service_health_check(conn, ["sshd"])
        assert health["sshd"]["running"] is True
        assert health["sshd"]["pid"] == 1234
        assert health["sshd"]["memory_rss_kb"] == 8192
        assert health["sshd"]["port"] == 9090

    @patch.object(DeviceConnection, "run_command")
    def test_stopped_service(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "", 1),   # pidof fails
            ("", "", 1),   # ss finds nothing
        ]
        conn = _make_connection()
        health = run_service_health_check(conn, ["nginx"])
        assert health["nginx"]["running"] is False
        assert health["nginx"]["pid"] is None
        assert health["nginx"]["memory_rss_kb"] is None

    @patch.object(DeviceConnection, "run_command")
    def test_multiple_services(self, mock_cmd):
        mock_cmd.side_effect = [
            # Service 1: running
            ("100\n", "", 0),
            ("VmRSS:  4096 kB\n", "", 0),
            ("", "", 1),
            # Service 2: stopped
            ("", "", 1),
            ("", "", 1),
        ]
        conn = _make_connection()
        health = run_service_health_check(conn, ["svc1", "svc2"])
        assert health["svc1"]["running"] is True
        assert health["svc2"]["running"] is False

    @patch.object(DeviceConnection, "run_command")
    def test_no_memory_info(self, mock_cmd):
        mock_cmd.side_effect = [
            ("555\n", "", 0),  # pidof
            ("", "err", 1),    # proc status fails
            ("", "", 1),       # ss
        ]
        conn = _make_connection()
        health = run_service_health_check(conn, ["myproc"])
        assert health["myproc"]["running"] is True
        assert health["myproc"]["memory_rss_kb"] is None


# ---------------------------------------------------------------------------
# extract_device_blobs
# ---------------------------------------------------------------------------

class TestExtractDeviceBlobs:
    @patch("tools.device_test_runner.Path.read_bytes", return_value=b"blobdata")
    @patch.object(DeviceConnection, "download_file")
    def test_success(self, mock_dl, mock_read, tmp_path):
        mock_dl.return_value = True
        conn = _make_connection()
        result = extract_device_blobs(conn, str(tmp_path))
        # Should have entries for each KNOWN_BLOB
        from tools.binary_blob_manager import KNOWN_BLOBS
        for blob in KNOWN_BLOBS:
            assert blob.name in result
            assert f"{blob.name}_sha256" in result

    @patch.object(DeviceConnection, "download_file")
    def test_download_failure(self, mock_dl, tmp_path):
        mock_dl.return_value = False
        conn = _make_connection()
        result = extract_device_blobs(conn, str(tmp_path))
        from tools.binary_blob_manager import KNOWN_BLOBS
        for blob in KNOWN_BLOBS:
            assert result[blob.name] == "download_failed"

    @patch("tools.device_test_runner.Path.read_bytes", return_value=b"test")
    @patch.object(DeviceConnection, "download_file", return_value=True)
    def test_sha256_computed(self, mock_dl, mock_read, tmp_path):
        import hashlib
        expected_sha = hashlib.sha256(b"test").hexdigest()
        conn = _make_connection()
        result = extract_device_blobs(conn, str(tmp_path))
        from tools.binary_blob_manager import KNOWN_BLOBS
        sha_key = f"{KNOWN_BLOBS[0].name}_sha256"
        assert result[sha_key] == expected_sha


# ---------------------------------------------------------------------------
# deploy_and_test_config
# ---------------------------------------------------------------------------

class TestDeployAndTestConfig:
    @patch.object(DeviceConnection, "run_command")
    def test_success(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "", 0),           # write
            ("ok\n", "", 0),       # validate
        ]
        conn = _make_connection()
        result = deploy_and_test_config(conn, "alsa", "pcm.default { }")
        assert result["deployed"] is True
        assert result["validated"] is True

    @patch.object(DeviceConnection, "run_command")
    def test_write_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "Permission denied", 1)
        conn = _make_connection()
        result = deploy_and_test_config(conn, "alsa", "content")
        assert result["deployed"] is False
        assert "Permission denied" in result["error"]

    @patch.object(DeviceConnection, "run_command")
    def test_validation_failure(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "", 0),                    # write succeeds
            ("", "syntax error", 1),        # validate fails
        ]
        conn = _make_connection()
        result = deploy_and_test_config(conn, "alsa", "bad content")
        assert result["deployed"] is True
        assert result["validated"] is False

    @patch.object(DeviceConnection, "run_command")
    def test_unknown_config_uses_tmp(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "", 0),
            ("ok\n", "", 0),
        ]
        conn = _make_connection()
        result = deploy_and_test_config(conn, "custom_cfg", "data")
        assert result["deployed"] is True
        # The write command should target /tmp/custom_cfg
        write_call = mock_cmd.call_args_list[0]
        assert "/tmp/custom_cfg" in write_call[0][0]

    @patch.object(DeviceConnection, "run_command")
    def test_logrotate_config(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "", 0),
            ("reading config\n", "", 0),
        ]
        conn = _make_connection()
        result = deploy_and_test_config(conn, "logrotate", "/var/log {}")
        assert result["deployed"] is True


# ---------------------------------------------------------------------------
# format_device_test_report
# ---------------------------------------------------------------------------

class TestFormatDeviceTestReport:
    def _sample_results(self):
        return [
            LiveTestResult("CPU", "cpu", True, r"ARM", "ARM1136", 50, "ARM1136"),
            LiveTestResult("RAM", "ram", False, r"MemTotal", "", 30, ""),
        ]

    def _sample_info(self):
        return {
            "firmware_version": "2.6.26",
            "board_revision": "0003",
            "mac": "00:04:20:aa:bb:cc",
            "uptime": 3600,
        }

    def test_basic_report(self):
        report = format_device_test_report(
            self._sample_results(), self._sample_info()
        )
        assert "DEVICE TEST REPORT" in report
        assert "PASS" in report
        assert "FAIL" in report
        assert "2.6.26" in report
        assert "Passed: 1" in report
        assert "Failed: 1" in report

    def test_with_memory_profile(self):
        snapshots = [
            SystemSnapshot(
                timestamp=time.time(), cpu_percent=10.0,
                mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            ),
            SystemSnapshot(
                timestamp=time.time(), cpu_percent=15.0,
                mem_total_mb=128.0, mem_used_mb=90.0, mem_free_mb=38.0,
            ),
        ]
        report = format_device_test_report(
            self._sample_results(), self._sample_info(),
            memory_snapshots=snapshots,
        )
        assert "Memory Profile" in report
        assert "128.0" in report

    def test_with_service_health(self):
        health = {
            "sshd": {"running": True, "pid": 100, "memory_rss_kb": 4096, "port": 22},
            "nginx": {"running": False, "pid": None, "memory_rss_kb": None, "port": None},
        }
        report = format_device_test_report(
            self._sample_results(), self._sample_info(),
            service_health=health,
        )
        assert "Service Health" in report
        assert "RUNNING" in report
        assert "STOPPED" in report

    def test_with_blob_results(self):
        blobs = {
            "WiFi firmware": "/tmp/sd8686.bin",
            "WiFi firmware_sha256": "abc123",
            "Touch driver": "download_failed",
        }
        report = format_device_test_report(
            self._sample_results(), self._sample_info(),
            blob_results=blobs,
        )
        assert "Binary Blob Verification" in report
        assert "OK" in report
        assert "FAILED" in report

    def test_empty_results(self):
        report = format_device_test_report([], self._sample_info())
        assert "Total: 0" in report

    def test_failed_test_shows_expected(self):
        results = [
            LiveTestResult("fail", "cpu", False, r"ARM", "nothing", 10, "nothing"),
        ]
        report = format_device_test_report(results, self._sample_info())
        assert "Expected:" in report
        assert "Got:" in report


# ---------------------------------------------------------------------------
# export_device_test_json
# ---------------------------------------------------------------------------

class TestExportDeviceTestJson:
    def test_basic_export(self, tmp_path):
        results = [
            LiveTestResult("CPU", "cpu", True, r"ARM", "ARM1136", 50, "ARM1136"),
        ]
        info = {"firmware_version": "2.6.26"}
        path = str(tmp_path / "report.json")
        export_device_test_json(results, info, path)
        data = json.loads(Path(path).read_text())
        assert data["device_info"]["firmware_version"] == "2.6.26"
        assert data["summary"]["total"] == 1
        assert data["summary"]["passed"] == 1
        assert "hardware_tests" in data
        assert data["hardware_tests"][0]["test_name"] == "CPU"

    def test_with_memory(self, tmp_path):
        snapshots = [
            SystemSnapshot(
                timestamp=1.0, cpu_percent=5.0,
                mem_total_mb=128, mem_used_mb=80, mem_free_mb=48,
            ),
        ]
        path = str(tmp_path / "report.json")
        export_device_test_json([], {}, path, memory_snapshots=snapshots)
        data = json.loads(Path(path).read_text())
        assert "memory_profile" in data
        assert data["memory_profile"]["total_mb"] == 128

    def test_with_service_health(self, tmp_path):
        health = {"sshd": {"running": True}}
        path = str(tmp_path / "report.json")
        export_device_test_json([], {}, path, service_health=health)
        data = json.loads(Path(path).read_text())
        assert "service_health" in data

    def test_with_blobs(self, tmp_path):
        blobs = {"wifi": "/tmp/fw.bin", "wifi_sha256": "aabb"}
        path = str(tmp_path / "report.json")
        export_device_test_json([], {}, path, blob_results=blobs)
        data = json.loads(Path(path).read_text())
        assert "blob_verification" in data

    def test_creates_parent_dirs(self, tmp_path):
        path = str(tmp_path / "subdir" / "report.json")
        export_device_test_json([], {}, path)
        assert Path(path).exists()

    def test_timestamp_present(self, tmp_path):
        path = str(tmp_path / "report.json")
        export_device_test_json([], {}, path)
        data = json.loads(Path(path).read_text())
        assert "timestamp" in data
        assert isinstance(data["timestamp"], float)

    def test_multiple_results(self, tmp_path):
        results = [
            LiveTestResult("T1", "cpu", True, "p1", "a1", 10, "a1"),
            LiveTestResult("T2", "ram", False, "p2", "a2", 20, "a2"),
            LiveTestResult("T3", "flash", True, "p3", "a3", 30, "a3"),
        ]
        path = str(tmp_path / "report.json")
        export_device_test_json(results, {}, path)
        data = json.loads(Path(path).read_text())
        assert data["summary"]["total"] == 3
        assert data["summary"]["passed"] == 2
        assert data["summary"]["failed"] == 1
