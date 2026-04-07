"""Tests for tools.hardware_tester module.

Tests cover:
- BoardRevision enum and redboot support property
- HardwareComponent enum completeness
- Default tests cover all testable components
- Device info parsing from mock /proc data
- Board revision detection (each revision + unknown)
- Hardware test execution with mocked SSH subprocess
- Passing and failing tests
- SSH timeout/error handling
- Report formatting (contains all components, pass/fail counts)
- JSON export (valid JSON, correct structure)
- Minimum requirements checker
"""

import json
import os
import tempfile
from unittest.mock import patch, MagicMock

import pytest

from tools.hardware_tester import (
    BoardRevision,
    HardwareComponent,
    ComponentTest,
    ComponentResult,
    DeviceInfo,
    DEFAULT_TESTS,
    parse_device_info,
    detect_board_revision,
    run_hardware_test,
    run_all_tests,
    format_hardware_report,
    export_hardware_report_json,
    check_minimum_requirements,
    _build_report_dict,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

MOCK_CPUINFO = """\
Processor\t: ARM1136J-S rev 1 (v6l)
BogoMIPS\t: 532.48
Hardware\t: Squeezebox Touch
Revision\t: 0004
Serial\t\t: 0000000012345678
"""

MOCK_MEMINFO = """\
MemTotal:       128256 kB
MemFree:         54000 kB
Buffers:          8000 kB
"""

MOCK_VERSION = """\
Linux version 2.6.26-squeezeplay (root@build) firmware 7.8.0
"""

MOCK_IFCONFIG = """\
eth0      Link encap:Ethernet  HWaddr 00:04:20:AB:CD:EF
          inet addr:192.168.1.100  Bcast:192.168.1.255  Mask:255.255.255.0
          UP BROADCAST RUNNING MULTICAST  MTU:1500  Metric:1
"""


def make_device_info(**overrides) -> DeviceInfo:
    defaults = dict(
        hostname="Squeezebox Touch",
        board_revision=BoardRevision.REV_0004,
        serial_number="0000000012345678",
        mac_address="00:04:20:AB:CD:EF",
        firmware_version="7.8.0",
        kernel_version="2.6.26-squeezeplay",
        uptime_seconds=0.0,
    )
    defaults.update(overrides)
    return DeviceInfo(**defaults)


def make_test(**overrides) -> ComponentTest:
    defaults = dict(
        component=HardwareComponent.CPU,
        name="CPU test",
        command="cat /proc/cpuinfo",
        expected_pattern=r"ARM1136",
        timeout=5,
    )
    defaults.update(overrides)
    return ComponentTest(**defaults)


def make_result(passed=True, output="OK", duration=0.1, test=None) -> ComponentResult:
    if test is None:
        test = make_test()
    return ComponentResult(test=test, passed=passed, output=output, duration=duration)


# ---------------------------------------------------------------------------
# BoardRevision
# ---------------------------------------------------------------------------

class TestBoardRevision:

    def test_all_known_revisions(self):
        assert BoardRevision.REV_0002.value == "0002"
        assert BoardRevision.REV_0003.value == "0003"
        assert BoardRevision.REV_0004.value == "0004"
        assert BoardRevision.REV_0005.value == "0005"
        assert BoardRevision.UNKNOWN.value == "unknown"

    def test_redboot_support_early_revisions(self):
        assert BoardRevision.REV_0002.supports_redboot is True
        assert BoardRevision.REV_0003.supports_redboot is True

    def test_redboot_not_supported_later_revisions(self):
        assert BoardRevision.REV_0004.supports_redboot is False
        assert BoardRevision.REV_0005.supports_redboot is False

    def test_redboot_not_supported_unknown(self):
        assert BoardRevision.UNKNOWN.supports_redboot is False

    def test_enum_member_count(self):
        assert len(BoardRevision) == 5


# ---------------------------------------------------------------------------
# HardwareComponent
# ---------------------------------------------------------------------------

class TestHardwareComponent:

    def test_all_components_present(self):
        expected = {
            "cpu", "ram", "flash", "wifi", "ethernet",
            "sd_card", "usb", "audio_analog", "audio_spdif",
            "audio_usb", "touchscreen", "ir_receiver",
        }
        actual = {c.value for c in HardwareComponent}
        assert actual == expected

    def test_enum_member_count(self):
        assert len(HardwareComponent) == 12


# ---------------------------------------------------------------------------
# DEFAULT_TESTS
# ---------------------------------------------------------------------------

class TestDefaultTests:

    def test_covers_all_components(self):
        tested_components = {t.component for t in DEFAULT_TESTS}
        all_components = set(HardwareComponent)
        assert tested_components == all_components

    def test_all_have_commands(self):
        for t in DEFAULT_TESTS:
            assert t.command, f"Test {t.name} has no command"

    def test_all_have_expected_patterns(self):
        for t in DEFAULT_TESTS:
            assert t.expected_pattern, f"Test {t.name} has no expected pattern"

    def test_all_have_positive_timeouts(self):
        for t in DEFAULT_TESTS:
            assert t.timeout > 0, f"Test {t.name} has non-positive timeout"


# ---------------------------------------------------------------------------
# parse_device_info
# ---------------------------------------------------------------------------

class TestParseDeviceInfo:

    def test_parses_all_fields(self):
        info = parse_device_info(MOCK_CPUINFO, MOCK_MEMINFO, MOCK_VERSION, MOCK_IFCONFIG)
        assert info.hostname == "Squeezebox Touch"
        assert info.board_revision == BoardRevision.REV_0004
        assert info.serial_number == "0000000012345678"
        assert info.mac_address == "00:04:20:AB:CD:EF"
        assert info.firmware_version == "7.8.0"
        assert info.kernel_version == "2.6.26-squeezeplay"
        assert info.uptime_seconds == 0.0

    def test_missing_hardware_field(self):
        cpuinfo = "Processor: ARM\nRevision: 0003\n"
        info = parse_device_info(cpuinfo, MOCK_MEMINFO, MOCK_VERSION, MOCK_IFCONFIG)
        assert info.hostname == "squeezebox"

    def test_missing_serial(self):
        cpuinfo = "Processor: ARM\n"
        info = parse_device_info(cpuinfo, MOCK_MEMINFO, MOCK_VERSION, MOCK_IFCONFIG)
        assert info.serial_number == "unknown"

    def test_missing_mac_address(self):
        info = parse_device_info(MOCK_CPUINFO, MOCK_MEMINFO, MOCK_VERSION, "lo: flags=73")
        assert info.mac_address == "00:00:00:00:00:00"

    def test_ether_style_mac(self):
        ifconfig = "eth0: ether 00:04:20:11:22:33 brd"
        info = parse_device_info(MOCK_CPUINFO, MOCK_MEMINFO, MOCK_VERSION, ifconfig)
        assert info.mac_address == "00:04:20:11:22:33"

    def test_missing_firmware_version(self):
        info = parse_device_info(MOCK_CPUINFO, MOCK_MEMINFO, "", MOCK_IFCONFIG)
        assert info.firmware_version == "unknown"

    def test_missing_kernel_version(self):
        info = parse_device_info(MOCK_CPUINFO, MOCK_MEMINFO, "some text", MOCK_IFCONFIG)
        assert info.kernel_version == "unknown"


# ---------------------------------------------------------------------------
# detect_board_revision
# ---------------------------------------------------------------------------

class TestDetectBoardRevision:

    def test_rev_0002(self):
        assert detect_board_revision("Revision\t: 0002\n") == BoardRevision.REV_0002

    def test_rev_0003(self):
        assert detect_board_revision("Revision\t: 0003\n") == BoardRevision.REV_0003

    def test_rev_0004(self):
        assert detect_board_revision(MOCK_CPUINFO) == BoardRevision.REV_0004

    def test_rev_0005(self):
        assert detect_board_revision("Revision\t: 0005\n") == BoardRevision.REV_0005

    def test_unknown_revision(self):
        assert detect_board_revision("Revision\t: 9999\n") == BoardRevision.UNKNOWN

    def test_no_revision_field(self):
        assert detect_board_revision("Processor: ARM\n") == BoardRevision.UNKNOWN

    def test_raw_revision_string(self):
        assert detect_board_revision("0003") == BoardRevision.REV_0003

    def test_raw_unknown_string(self):
        assert detect_board_revision("abcdef") == BoardRevision.UNKNOWN

    def test_empty_string(self):
        assert detect_board_revision("") == BoardRevision.UNKNOWN


# ---------------------------------------------------------------------------
# run_hardware_test (mocked SSH)
# ---------------------------------------------------------------------------

class TestRunHardwareTest:

    def test_passing_test(self):
        test = make_test(expected_pattern=r"ARM1136")
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="Processor: ARM1136J-S rev 1\n",
                stderr="",
            )
            result = run_hardware_test(test, "192.168.1.100")
        assert result.passed is True
        assert "ARM1136" in result.output
        assert result.duration >= 0

    def test_failing_test(self):
        test = make_test(expected_pattern=r"ARM1136")
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="MIPS something\n",
                stderr="",
            )
            result = run_hardware_test(test, "192.168.1.100")
        assert result.passed is False

    def test_timeout_handling(self):
        test = make_test(timeout=1)
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.side_effect = __import__("subprocess").TimeoutExpired(
                cmd="ssh", timeout=1
            )
            result = run_hardware_test(test, "192.168.1.100")
        assert result.passed is False
        assert result.output == "TIMEOUT"

    def test_os_error_handling(self):
        test = make_test()
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.side_effect = OSError("ssh not found")
            result = run_hardware_test(test, "192.168.1.100")
        assert result.passed is False
        assert "ERROR" in result.output

    def test_ssh_command_structure(self):
        test = make_test(command="cat /proc/cpuinfo")
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="ARM1136", stderr="")
            run_hardware_test(test, "10.0.0.1", ssh_user="admin", ssh_port=2222)
            args = mock_run.call_args[0][0]
            assert "ssh" in args
            assert "-p" in args
            assert "2222" in args
            assert "admin@10.0.0.1" in args
            assert "cat /proc/cpuinfo" in args

    def test_stderr_included_in_output(self):
        test = make_test(expected_pattern=r"warning")
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="",
                stderr="warning: something\n",
            )
            result = run_hardware_test(test, "192.168.1.100")
        assert result.passed is True
        assert "warning" in result.output


# ---------------------------------------------------------------------------
# run_all_tests
# ---------------------------------------------------------------------------

class TestRunAllTests:

    def test_runs_all_default_tests(self):
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="match", stderr="")
            results = run_all_tests("192.168.1.100")
        assert len(results) == len(DEFAULT_TESTS)

    def test_custom_test_list(self):
        custom = [make_test(name="T1"), make_test(name="T2")]
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="ARM1136", stderr="")
            results = run_all_tests("192.168.1.100", tests=custom)
        assert len(results) == 2

    def test_passes_ssh_params(self):
        custom = [make_test()]
        with patch("tools.hardware_tester.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(stdout="ARM1136", stderr="")
            run_all_tests("10.0.0.1", ssh_user="admin", ssh_port=2222, tests=custom)
            args = mock_run.call_args[0][0]
            assert "admin@10.0.0.1" in args
            assert "2222" in args


# ---------------------------------------------------------------------------
# format_hardware_report
# ---------------------------------------------------------------------------

class TestFormatHardwareReport:

    def test_contains_header(self):
        info = make_device_info()
        results = [make_result(passed=True)]
        report = format_hardware_report(info, results)
        assert "HARDWARE VALIDATION REPORT" in report

    def test_contains_device_info(self):
        info = make_device_info()
        report = format_hardware_report(info, [])
        assert "Squeezebox Touch" in report
        assert "0004" in report
        assert "0000000012345678" in report
        assert "00:04:20:AB:CD:EF" in report
        assert "7.8.0" in report

    def test_pass_fail_counts(self):
        info = make_device_info()
        results = [
            make_result(passed=True),
            make_result(passed=True),
            make_result(passed=False),
        ]
        report = format_hardware_report(info, results)
        assert "3 tests" in report
        assert "2 passed" in report
        assert "1 failed" in report

    def test_contains_test_names(self):
        info = make_device_info()
        test1 = make_test(name="CPU identification")
        test2 = make_test(name="WiFi adapter")
        results = [
            make_result(test=test1, passed=True),
            make_result(test=test2, passed=False),
        ]
        report = format_hardware_report(info, results)
        assert "CPU identification" in report
        assert "WiFi adapter" in report

    def test_pass_fail_labels(self):
        info = make_device_info()
        results = [
            make_result(passed=True),
            make_result(passed=False),
        ]
        report = format_hardware_report(info, results)
        assert "[PASS]" in report
        assert "[FAIL]" in report

    def test_empty_results(self):
        info = make_device_info()
        report = format_hardware_report(info, [])
        assert "0 tests" in report
        assert "0 passed" in report
        assert "0 failed" in report


# ---------------------------------------------------------------------------
# export_hardware_report_json
# ---------------------------------------------------------------------------

class TestExportHardwareReportJson:

    def test_valid_json(self, tmp_path):
        info = make_device_info()
        results = [make_result(passed=True), make_result(passed=False)]
        path = str(tmp_path / "report.json")
        export_hardware_report_json(info, results, path)
        with open(path) as f:
            data = json.load(f)
        assert "device_info" in data
        assert "results" in data
        assert "summary" in data

    def test_correct_structure(self, tmp_path):
        info = make_device_info()
        results = [make_result(passed=True)]
        path = str(tmp_path / "report.json")
        export_hardware_report_json(info, results, path)
        with open(path) as f:
            data = json.load(f)
        assert data["device_info"]["hostname"] == "Squeezebox Touch"
        assert data["device_info"]["board_revision"] == "0004"
        assert data["summary"]["total"] == 1
        assert data["summary"]["passed"] == 1
        assert data["summary"]["failed"] == 0

    def test_results_structure(self, tmp_path):
        info = make_device_info()
        test = make_test(name="CPU test", component=HardwareComponent.CPU)
        results = [make_result(test=test, passed=True, output="ok", duration=0.5)]
        path = str(tmp_path / "report.json")
        export_hardware_report_json(info, results, path)
        with open(path) as f:
            data = json.load(f)
        r = data["results"][0]
        assert r["component"] == "cpu"
        assert r["name"] == "CPU test"
        assert r["passed"] is True
        assert r["output"] == "ok"
        assert r["duration"] == 0.5

    def test_empty_results(self, tmp_path):
        info = make_device_info()
        path = str(tmp_path / "report.json")
        export_hardware_report_json(info, [], path)
        with open(path) as f:
            data = json.load(f)
        assert data["results"] == []
        assert data["summary"]["total"] == 0


# ---------------------------------------------------------------------------
# _build_report_dict
# ---------------------------------------------------------------------------

class TestBuildReportDict:

    def test_returns_dict(self):
        info = make_device_info()
        data = _build_report_dict(info, [])
        assert isinstance(data, dict)
        assert set(data.keys()) == {"device_info", "results", "summary"}


# ---------------------------------------------------------------------------
# check_minimum_requirements
# ---------------------------------------------------------------------------

class TestCheckMinimumRequirements:

    def test_all_good(self):
        info = make_device_info()
        issues = check_minimum_requirements(info)
        assert issues == []

    def test_unknown_revision(self):
        info = make_device_info(board_revision=BoardRevision.UNKNOWN)
        issues = check_minimum_requirements(info)
        assert any("revision" in i.lower() for i in issues)

    def test_missing_serial(self):
        info = make_device_info(serial_number="unknown")
        issues = check_minimum_requirements(info)
        assert any("serial" in i.lower() for i in issues)

    def test_missing_mac(self):
        info = make_device_info(mac_address="00:00:00:00:00:00")
        issues = check_minimum_requirements(info)
        assert any("mac" in i.lower() for i in issues)

    def test_missing_firmware(self):
        info = make_device_info(firmware_version="unknown")
        issues = check_minimum_requirements(info)
        assert any("firmware" in i.lower() for i in issues)

    def test_missing_kernel(self):
        info = make_device_info(kernel_version="unknown")
        issues = check_minimum_requirements(info)
        assert any("kernel" in i.lower() for i in issues)

    def test_multiple_issues(self):
        info = make_device_info(
            board_revision=BoardRevision.UNKNOWN,
            serial_number="unknown",
            mac_address="00:00:00:00:00:00",
            firmware_version="unknown",
            kernel_version="unknown",
        )
        issues = check_minimum_requirements(info)
        assert len(issues) == 5

    def test_known_revision_no_issue(self):
        for rev in [BoardRevision.REV_0002, BoardRevision.REV_0003,
                    BoardRevision.REV_0004, BoardRevision.REV_0005]:
            info = make_device_info(board_revision=rev)
            issues = check_minimum_requirements(info)
            assert not any("revision" in i.lower() for i in issues)


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_component_test_default_timeout(self):
        t = ComponentTest(
            component=HardwareComponent.CPU,
            name="test",
            command="echo hi",
            expected_pattern="hi",
        )
        assert t.timeout == 10

    def test_component_result_fields(self):
        test = make_test()
        r = ComponentResult(test=test, passed=True, output="ok", duration=1.23)
        assert r.test is test
        assert r.passed is True
        assert r.output == "ok"
        assert r.duration == 1.23

    def test_device_info_fields(self):
        info = make_device_info()
        assert info.hostname == "Squeezebox Touch"
        assert isinstance(info.board_revision, BoardRevision)
        assert isinstance(info.uptime_seconds, float)
