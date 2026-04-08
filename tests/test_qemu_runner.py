"""Tests for the QEMU ARM binary validator."""

from __future__ import annotations

import subprocess
from unittest.mock import MagicMock, patch

import pytest

from tools.qemu_runner import (
    QEMUConfig,
    QEMUResult,
    check_qemu_available,
    create_test_program,
    format_validation_report,
    inspect_binary,
    run_in_qemu,
    run_version_check,
    validate_arm_binary,
)


# ===================================================================
# QEMUConfig defaults
# ===================================================================

class TestQEMUConfig:
    """Tests for QEMUConfig dataclass defaults."""

    def test_default_qemu_binary(self):
        cfg = QEMUConfig()
        assert cfg.qemu_binary == "qemu-arm"

    def test_default_sysroot_empty(self):
        cfg = QEMUConfig()
        assert cfg.sysroot_path == ""

    def test_default_cpu(self):
        cfg = QEMUConfig()
        assert cfg.cpu == "arm1136"

    def test_default_memory(self):
        cfg = QEMUConfig()
        assert cfg.memory_mb == 128

    def test_custom_config(self):
        cfg = QEMUConfig(
            qemu_binary="qemu-arm-static",
            sysroot_path="/opt/sysroot",
            cpu="cortex-a7",
            memory_mb=256,
        )
        assert cfg.qemu_binary == "qemu-arm-static"
        assert cfg.sysroot_path == "/opt/sysroot"
        assert cfg.cpu == "cortex-a7"
        assert cfg.memory_mb == 256


# ===================================================================
# QEMUResult
# ===================================================================

class TestQEMUResult:
    """Tests for QEMUResult dataclass."""

    def test_result_fields(self):
        r = QEMUResult(
            command="qemu-arm test",
            exit_code=0,
            stdout="hello",
            stderr="",
            duration_seconds=0.5,
        )
        assert r.command == "qemu-arm test"
        assert r.exit_code == 0
        assert r.duration_seconds == 0.5

    def test_result_default_binary_info(self):
        r = QEMUResult(
            command="cmd", exit_code=0, stdout="", stderr="",
            duration_seconds=0.0,
        )
        assert r.binary_info == {}


# ===================================================================
# check_qemu_available
# ===================================================================

class TestCheckQemuAvailable:
    """Tests for check_qemu_available()."""

    @patch("tools.qemu_runner.shutil.which")
    def test_qemu_arm_available(self, mock_which):
        mock_which.side_effect = lambda x: "/usr/bin/qemu-arm" if x == "qemu-arm" else None
        assert check_qemu_available() is True

    @patch("tools.qemu_runner.shutil.which")
    def test_qemu_arm_static_available(self, mock_which):
        mock_which.side_effect = lambda x: "/usr/bin/qemu-arm-static" if x == "qemu-arm-static" else None
        assert check_qemu_available() is True

    @patch("tools.qemu_runner.shutil.which")
    def test_qemu_not_available(self, mock_which):
        mock_which.return_value = None
        assert check_qemu_available() is False


# ===================================================================
# inspect_binary
# ===================================================================

class TestInspectBinary:
    """Tests for inspect_binary() with mocked file command."""

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_arm_eabi5_binary(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=51200)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(
            stdout="test: ELF 32-bit LSB executable, ARM, EABI5 version 1 (SYSV), "
                   "dynamically linked, not stripped",
        )
        info = inspect_binary("/tmp/test")
        assert info["arch"] == "ARM"
        assert info["abi"] == "EABI5"
        assert info["endian"] == "little"
        assert info["is_stripped"] is False

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_x86_64_binary(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=102400)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(
            stdout="test: ELF 64-bit LSB executable, x86-64, version 1 (SYSV), stripped",
        )
        info = inspect_binary("/tmp/test")
        assert info["arch"] == "x86_64"
        assert info["is_stripped"] is True

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_arm_with_vfp(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=20480)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(
            stdout="test: ELF 32-bit LSB executable, ARM, EABI5, VFP, not stripped",
        )
        info = inspect_binary("/tmp/test")
        assert info["has_vfp"] is True

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_msb_endian(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=10240)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(
            stdout="test: ELF 32-bit MSB executable, ARM, EABI5",
        )
        info = inspect_binary("/tmp/test")
        assert info["endian"] == "big"

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_file_command_timeout(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=1024)
        mock_path_cls.return_value = mock_path

        mock_run.side_effect = subprocess.TimeoutExpired(cmd="file", timeout=10)
        info = inspect_binary("/tmp/test")
        assert info["arch"] == "unknown"

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_size_kb_calculated(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=10240)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(stdout="test: ELF 32-bit LSB executable, ARM")
        info = inspect_binary("/tmp/test")
        assert info["size_kb"] == pytest.approx(10.0)

    @patch("tools.qemu_runner.subprocess.run")
    @patch("tools.qemu_runner.Path")
    def test_i386_binary(self, mock_path_cls, mock_run):
        mock_path = MagicMock()
        mock_path.exists.return_value = True
        mock_path.stat.return_value = MagicMock(st_size=2048)
        mock_path_cls.return_value = mock_path

        mock_run.return_value = MagicMock(
            stdout="test: ELF 32-bit LSB executable, Intel 80386, stripped",
        )
        info = inspect_binary("/tmp/test")
        assert info["arch"] == "x86"
        assert info["is_stripped"] is True


# ===================================================================
# validate_arm_binary
# ===================================================================

class TestValidateArmBinary:
    """Tests for validate_arm_binary()."""

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.Path")
    def test_valid_arm_binary(self, mock_path_cls, mock_inspect):
        mock_path_cls.return_value.exists.return_value = True
        mock_inspect.return_value = {
            "arch": "ARM", "abi": "EABI5", "endian": "little",
            "has_vfp": True, "is_stripped": False, "size_kb": 50.0,
        }
        issues = validate_arm_binary("/tmp/good")
        assert issues == []

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.Path")
    def test_wrong_arch(self, mock_path_cls, mock_inspect):
        mock_path_cls.return_value.exists.return_value = True
        mock_inspect.return_value = {
            "arch": "x86_64", "abi": "GNU/Linux", "endian": "little",
            "has_vfp": False, "is_stripped": False, "size_kb": 100.0,
        }
        issues = validate_arm_binary("/tmp/bad")
        assert any("Wrong architecture" in i for i in issues)

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.Path")
    def test_wrong_abi(self, mock_path_cls, mock_inspect):
        mock_path_cls.return_value.exists.return_value = True
        mock_inspect.return_value = {
            "arch": "ARM", "abi": "GNU/Linux", "endian": "little",
            "has_vfp": False, "is_stripped": False, "size_kb": 50.0,
        }
        issues = validate_arm_binary("/tmp/bad_abi")
        assert any("Unexpected ABI" in i for i in issues)

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.Path")
    def test_wrong_endian(self, mock_path_cls, mock_inspect):
        mock_path_cls.return_value.exists.return_value = True
        mock_inspect.return_value = {
            "arch": "ARM", "abi": "EABI5", "endian": "big",
            "has_vfp": True, "is_stripped": False, "size_kb": 50.0,
        }
        issues = validate_arm_binary("/tmp/big_endian")
        assert any("Wrong endianness" in i for i in issues)

    def test_binary_not_found(self):
        issues = validate_arm_binary("/nonexistent/path/binary")
        assert any("not found" in i for i in issues)

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.Path")
    def test_eabi4_accepted(self, mock_path_cls, mock_inspect):
        mock_path_cls.return_value.exists.return_value = True
        mock_inspect.return_value = {
            "arch": "ARM", "abi": "EABI4", "endian": "little",
            "has_vfp": False, "is_stripped": False, "size_kb": 50.0,
        }
        issues = validate_arm_binary("/tmp/eabi4")
        assert issues == []


# ===================================================================
# run_in_qemu
# ===================================================================

class TestRunInQemu:
    """Tests for run_in_qemu() with mocked subprocess."""

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_successful_run(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.return_value = MagicMock(
            returncode=0, stdout="hello world\n", stderr="",
        )
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test")
        assert result.exit_code == 0
        assert "hello world" in result.stdout

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_failed_run(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="error\n",
        )
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test")
        assert result.exit_code == 1

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_timeout_handling(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="qemu-arm", timeout=10)
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test", timeout=10)
        assert result.exit_code == -1
        assert "TIMEOUT" in result.stderr

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_os_error_handling(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.side_effect = OSError("No such file")
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test")
        assert result.exit_code == -1
        assert "ERROR" in result.stderr

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_sysroot_passed(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        cfg = QEMUConfig(sysroot_path="/opt/sysroot")
        run_in_qemu(cfg, "/tmp/test")
        call_args = mock_run.call_args[0][0]
        assert "-L" in call_args
        assert "/opt/sysroot" in call_args

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_args_passed(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        cfg = QEMUConfig()
        run_in_qemu(cfg, "/tmp/test", args=["--help"])
        call_args = mock_run.call_args[0][0]
        assert "--help" in call_args

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_duration_recorded(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM"}
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test")
        assert result.duration_seconds >= 0

    @patch("tools.qemu_runner.inspect_binary")
    @patch("tools.qemu_runner.subprocess.run")
    def test_binary_info_attached(self, mock_run, mock_inspect):
        mock_inspect.return_value = {"arch": "ARM", "abi": "EABI5"}
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")
        cfg = QEMUConfig()
        result = run_in_qemu(cfg, "/tmp/test")
        assert result.binary_info["arch"] == "ARM"


# ===================================================================
# run_version_check
# ===================================================================

class TestRunVersionCheck:
    """Tests for run_version_check()."""

    @patch("tools.qemu_runner.run_in_qemu")
    def test_version_flag_success(self, mock_run):
        mock_run.return_value = QEMUResult(
            command="cmd", exit_code=0, stdout="v1.0\n", stderr="",
            duration_seconds=0.1,
        )
        cfg = QEMUConfig()
        result = run_version_check(cfg, "/tmp/test")
        assert result.exit_code == 0
        assert "v1.0" in result.stdout

    @patch("tools.qemu_runner.run_in_qemu")
    def test_falls_through_to_help(self, mock_run):
        results = [
            QEMUResult(command="cmd", exit_code=1, stdout="", stderr="err",
                       duration_seconds=0.1),
            QEMUResult(command="cmd", exit_code=1, stdout="", stderr="err",
                       duration_seconds=0.1),
            QEMUResult(command="cmd", exit_code=0, stdout="Usage: ...\n", stderr="",
                       duration_seconds=0.1),
        ]
        mock_run.side_effect = results
        cfg = QEMUConfig()
        result = run_version_check(cfg, "/tmp/test")
        assert result.exit_code == 0
        assert "Usage" in result.stdout

    @patch("tools.qemu_runner.run_in_qemu")
    def test_all_flags_fail(self, mock_run):
        mock_run.return_value = QEMUResult(
            command="cmd", exit_code=1, stdout="", stderr="err",
            duration_seconds=0.1,
        )
        cfg = QEMUConfig()
        result = run_version_check(cfg, "/tmp/test")
        assert result.exit_code == 1


# ===================================================================
# create_test_program
# ===================================================================

class TestCreateTestProgram:
    """Tests for create_test_program()."""

    def test_contains_include_stdio(self):
        src = create_test_program()
        assert "#include <stdio.h>" in src

    def test_contains_main(self):
        src = create_test_program()
        assert "int main()" in src

    def test_contains_arm_arch_check(self):
        src = create_test_program()
        assert "__ARM_ARCH_6__" in src

    def test_contains_vfp_check(self):
        src = create_test_program()
        assert "__VFP_FP__" in src

    def test_contains_sizeof_ptr(self):
        src = create_test_program()
        assert "sizeof(void*)" in src

    def test_prints_arch(self):
        src = create_test_program()
        assert 'printf("arch: ARM' in src


# ===================================================================
# format_validation_report
# ===================================================================

class TestFormatValidationReport:
    """Tests for format_validation_report()."""

    def test_contains_binary_path(self):
        result = QEMUResult(
            command="qemu-arm /tmp/test",
            exit_code=0, stdout="ok\n", stderr="",
            duration_seconds=0.123,
            binary_info={"arch": "ARM", "abi": "EABI5", "endian": "little",
                         "has_vfp": True, "is_stripped": False, "size_kb": 50.0},
        )
        report = format_validation_report("/tmp/test", result)
        assert "/tmp/test" in report

    def test_contains_pass_status(self):
        result = QEMUResult(
            command="cmd", exit_code=0, stdout="ok\n", stderr="",
            duration_seconds=0.1,
            binary_info={"arch": "ARM", "abi": "EABI5", "endian": "little",
                         "has_vfp": True, "is_stripped": False, "size_kb": 50.0},
        )
        report = format_validation_report("/tmp/test", result)
        assert "PASS" in report

    def test_contains_fail_status(self):
        result = QEMUResult(
            command="cmd", exit_code=1, stdout="", stderr="error\n",
            duration_seconds=0.1,
            binary_info={"arch": "x86_64", "abi": "GNU/Linux", "endian": "little",
                         "has_vfp": False, "is_stripped": True, "size_kb": 100.0},
        )
        report = format_validation_report("/tmp/test", result)
        assert "FAIL" in report

    def test_contains_stdout_section(self):
        result = QEMUResult(
            command="cmd", exit_code=0, stdout="hello world\n", stderr="",
            duration_seconds=0.1,
            binary_info={"arch": "ARM"},
        )
        report = format_validation_report("/tmp/test", result)
        assert "hello world" in report
        assert "stdout" in report

    def test_contains_stderr_section(self):
        result = QEMUResult(
            command="cmd", exit_code=1, stdout="", stderr="bad things\n",
            duration_seconds=0.1,
            binary_info={"arch": "ARM"},
        )
        report = format_validation_report("/tmp/test", result)
        assert "bad things" in report
        assert "stderr" in report

    def test_contains_duration(self):
        result = QEMUResult(
            command="cmd", exit_code=0, stdout="", stderr="",
            duration_seconds=1.234,
            binary_info={"arch": "ARM"},
        )
        report = format_validation_report("/tmp/test", result)
        assert "1.234" in report

    def test_report_header(self):
        result = QEMUResult(
            command="cmd", exit_code=0, stdout="", stderr="",
            duration_seconds=0.0,
            binary_info={"arch": "ARM"},
        )
        report = format_validation_report("/tmp/test", result)
        assert "QEMU ARM BINARY VALIDATION REPORT" in report
