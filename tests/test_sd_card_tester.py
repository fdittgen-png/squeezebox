"""Tests for tools.sd_card_tester module.

Tests cover:
- SDCardTestResult dataclass
- prepare_sd_card (use tmp_path)
- test_boot_script_execution (mock SSH: found marker, no marker)
- test_deploy_script (mock SSH: file exists after deploy)
- test_nfs_mount (mock SSH: mount success, failure)
- test_debug_logging (mock SSH: log output with debug level)
- run_sd_card_test_suite
- format_sd_card_report
"""

from unittest.mock import MagicMock, patch

import pytest

from tools.sd_card_manager import BootScript, BootScriptType
from tools import sd_card_tester
from tools.sd_card_tester import (
    SDCardTestResult,
    prepare_sd_card,
    run_sd_card_test_suite,
    format_sd_card_report,
)

# Alias functions whose names start with "test_" to avoid pytest
# collecting them as top-level test functions.
_boot_script_execution = sd_card_tester.test_boot_script_execution
_deploy_script = sd_card_tester.test_deploy_script
_nfs_mount = sd_card_tester.test_nfs_mount
_debug_logging = sd_card_tester.test_debug_logging


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_connection(responses=None):
    """Create a mock DeviceConnection with canned run_command responses."""
    conn = MagicMock()
    if responses is not None:
        conn.run_command.side_effect = responses
    return conn


# ---------------------------------------------------------------------------
# SDCardTestResult
# ---------------------------------------------------------------------------

class TestSDCardTestResult:

    def test_creation(self):
        r = SDCardTestResult(
            test_name="test1",
            passed=True,
            script_name="boot.sh",
            device_output="OK",
        )
        assert r.test_name == "test1"
        assert r.passed is True
        assert r.script_name == "boot.sh"
        assert r.device_output == "OK"
        assert r.error is None

    def test_with_error(self):
        r = SDCardTestResult("t", False, "s", "out", error="something broke")
        assert r.error == "something broke"


# ---------------------------------------------------------------------------
# prepare_sd_card
# ---------------------------------------------------------------------------

class TestPrepareSdCard:

    def test_write_single_script(self, tmp_path):
        script = BootScript(
            name="squeezeos-boot.sh",
            content="#!/bin/sh\necho test\n",
            description="test",
            run_on=BootScriptType.EVERY_BOOT,
        )
        assert prepare_sd_card(str(tmp_path), [script]) is True
        assert (tmp_path / "squeezeos-boot.sh").exists()

    def test_write_multiple_scripts(self, tmp_path):
        scripts = [
            BootScript("a.sh", "#!/bin/sh\n", "A", BootScriptType.EVERY_BOOT),
            BootScript("b.sh", "#!/bin/sh\n", "B", BootScriptType.POST_RESET),
        ]
        assert prepare_sd_card(str(tmp_path), scripts) is True
        assert (tmp_path / "a.sh").exists()
        assert (tmp_path / "b.sh").exists()

    def test_nonexistent_path(self):
        script = BootScript("a.sh", "x", "d", BootScriptType.EVERY_BOOT)
        assert prepare_sd_card("/no/such/path/ever", [script]) is False

    def test_empty_list(self, tmp_path):
        assert prepare_sd_card(str(tmp_path), []) is True

    def test_content_written(self, tmp_path):
        script = BootScript("test.sh", "hello world", "d", BootScriptType.EVERY_BOOT)
        prepare_sd_card(str(tmp_path), [script])
        assert (tmp_path / "test.sh").read_text() == "hello world"


# ---------------------------------------------------------------------------
# test_boot_script_execution
# ---------------------------------------------------------------------------

class TestBootScriptExecution:

    def test_marker_found(self):
        conn = _make_connection([("FOUND\n", "", 0)])
        result = _boot_script_execution(conn, "squeezeos-boot.sh")
        assert result.passed is True
        assert result.script_name == "squeezeos-boot.sh"

    def test_marker_missing_but_log_present(self):
        conn = _make_connection([
            ("MISSING\n", "", 0),  # marker check
            ("Boot script completed\n", "", 0),  # log check
        ])
        result = _boot_script_execution(conn, "squeezeos-boot.sh")
        assert result.passed is True

    def test_marker_missing_no_log(self):
        conn = _make_connection([
            ("MISSING\n", "", 0),
            ("", "No such file", 1),
        ])
        result = _boot_script_execution(conn, "squeezeos-boot.sh")
        assert result.passed is False
        assert result.error is not None

    def test_marker_missing_log_without_completion(self):
        conn = _make_connection([
            ("MISSING\n", "", 0),
            ("Some other log content\n", "", 0),
        ])
        result = _boot_script_execution(conn, "squeezeos-boot.sh")
        assert result.passed is False

    def test_ssh_failure(self):
        conn = _make_connection([
            ("", "Connection refused", 1),
            ("", "Connection refused", 1),
        ])
        result = _boot_script_execution(conn, "boot.sh")
        assert result.passed is False


# ---------------------------------------------------------------------------
# test_deploy_script
# ---------------------------------------------------------------------------

class TestDeployScript:

    def test_file_found(self):
        conn = _make_connection([("FOUND\n", "", 0)])
        result = _deploy_script(conn, "shairport-sync", "/usr/bin/shairport-sync")
        assert result.passed is True
        assert "shairport-sync" in result.test_name

    def test_file_missing(self):
        conn = _make_connection([("MISSING\n", "", 0)])
        result = _deploy_script(conn, "binary", "/usr/bin/binary")
        assert result.passed is False
        assert result.error is not None
        assert "/usr/bin/binary" in result.error

    def test_ssh_error(self):
        conn = _make_connection([("", "err", 1)])
        result = _deploy_script(conn, "bin", "/usr/bin/bin")
        assert result.passed is False

    def test_script_name_format(self):
        conn = _make_connection([("FOUND\n", "", 0)])
        result = _deploy_script(conn, "my-app", "/opt/my-app")
        assert result.script_name == "deploy_my-app"


# ---------------------------------------------------------------------------
# test_nfs_mount
# ---------------------------------------------------------------------------

class TestNFSMount:

    def test_mount_success(self):
        mount_output = (
            "192.168.1.100:/exports/dev on /mnt/nfs type nfs (rw,nolock)\n"
            "/dev/root on / type ext3 (rw)\n"
        )
        conn = _make_connection([(mount_output, "", 0)])
        result = _nfs_mount(conn, "192.168.1.100", "/exports/dev")
        assert result.passed is True

    def test_mount_failure(self):
        mount_output = "/dev/root on / type ext3 (rw)\n"
        conn = _make_connection([(mount_output, "", 0)])
        result = _nfs_mount(conn, "192.168.1.100", "/exports/dev")
        assert result.passed is False
        assert "not found" in result.error

    def test_mount_command_fails(self):
        conn = _make_connection([("", "error", 1)])
        result = _nfs_mount(conn, "server", "/path")
        assert result.passed is False

    def test_script_name(self):
        conn = _make_connection([("", "", 0)])
        result = _nfs_mount(conn, "host", "/path")
        assert result.script_name == "nfs_mount"

    def test_test_name_includes_server(self):
        conn = _make_connection([("", "", 0)])
        result = _nfs_mount(conn, "myhost", "/path")
        assert "myhost" in result.test_name


# ---------------------------------------------------------------------------
# test_debug_logging
# ---------------------------------------------------------------------------

class TestDebugLogging:

    def test_debug_enabled(self):
        conn = _make_connection([("log_level=debug\nother=value\n", "", 0)])
        result = _debug_logging(conn, "squeezeplay")
        assert result.passed is True

    def test_debug_not_configured(self):
        conn = _make_connection([("log_level=info\n", "", 0)])
        result = _debug_logging(conn, "squeezeplay")
        assert result.passed is False

    def test_no_config_file(self):
        conn = _make_connection([("", "No such file", 1)])
        result = _debug_logging(conn, "squeezeplay")
        assert result.passed is False
        assert result.error is not None

    def test_test_name_includes_service(self):
        conn = _make_connection([("log_level=debug\n", "", 0)])
        result = _debug_logging(conn, "shairport-sync")
        assert "shairport-sync" in result.test_name

    def test_script_name_format(self):
        conn = _make_connection([("log_level=debug\n", "", 0)])
        result = _debug_logging(conn, "squeezeplay")
        assert result.script_name == "debug_squeezeplay"


# ---------------------------------------------------------------------------
# run_sd_card_test_suite
# ---------------------------------------------------------------------------

class TestRunSDCardTestSuite:

    def test_returns_list(self, tmp_path):
        conn = _make_connection([
            # boot script execution: marker check
            ("MISSING\n", "", 0),
            # boot script execution: log check
            ("Boot script completed\n", "", 0),
            # deploy script check
            ("MISSING\n", "", 0),
            # NFS mount check
            ("", "", 0),
            # debug logging check
            ("log_level=debug\n", "", 0),
        ])
        results = run_sd_card_test_suite(conn, str(tmp_path))
        assert isinstance(results, list)
        assert len(results) >= 5

    def test_prepare_failure(self):
        conn = _make_connection([
            ("MISSING\n", "", 0),
            ("", "", 1),
            ("MISSING\n", "", 0),
            ("", "", 0),
            ("", "", 1),
        ])
        results = run_sd_card_test_suite(conn, "/nonexistent/sd/card")
        # First result is prepare_sd_card which should fail
        assert results[0].test_name == "prepare_sd_card"
        assert results[0].passed is False


# ---------------------------------------------------------------------------
# format_sd_card_report
# ---------------------------------------------------------------------------

class TestFormatSDCardReport:

    def test_empty_results(self):
        report = format_sd_card_report([])
        assert "Boot Script Test Report" in report
        assert "Passed: 0" in report

    def test_pass_result(self):
        results = [SDCardTestResult("t1", True, "boot.sh", "OK")]
        report = format_sd_card_report(results)
        assert "[PASS]" in report
        assert "Passed: 1" in report

    def test_fail_result_with_error(self):
        results = [SDCardTestResult("t1", False, "boot.sh", "", error="boom")]
        report = format_sd_card_report(results)
        assert "[FAIL]" in report
        assert "Error: boom" in report

    def test_mixed_results(self):
        results = [
            SDCardTestResult("t1", True, "a.sh", "ok"),
            SDCardTestResult("t2", False, "b.sh", "", error="fail"),
            SDCardTestResult("t3", True, "c.sh", "ok"),
        ]
        report = format_sd_card_report(results)
        assert "Passed: 2" in report
        assert "Failed: 1" in report
        assert "Total: 3" in report

    def test_contains_script_name(self):
        results = [SDCardTestResult("t1", True, "my_script.sh", "ok")]
        report = format_sd_card_report(results)
        assert "my_script.sh" in report
