"""Tests for tools.firmware_validator module.

Tests cover:
- FirmwareInfo and PartitionLayout dataclasses
- Default partition layout
- Firmware version parsing (standard and edge cases)
- Validation suite with mocked SSH/subprocess
- Report formatting
- A/B failover check
"""

from unittest.mock import patch, MagicMock

import pytest

from tools.firmware_validator import (
    FirmwareInfo,
    PartitionLayout,
    DEFAULT_PARTITION_LAYOUT,
    parse_firmware_version,
    validate_ssh_access,
    validate_lms_connectivity,
    validate_audio_output,
    check_ab_failover,
    run_validation_suite,
    format_validation_report,
)


# ---------------------------------------------------------------------------
# Dataclass tests
# ---------------------------------------------------------------------------

class TestFirmwareInfo:

    def test_basic_creation(self):
        info = FirmwareInfo(
            version="9.0.1_r17084",
            board_revision="fab4",
            partition_active="A",
            ssh_enabled=True,
            services=["squeezeplay", "shairport-sync"],
        )
        assert info.version == "9.0.1_r17084"
        assert info.board_revision == "fab4"
        assert info.partition_active == "A"
        assert info.ssh_enabled is True
        assert info.services == ["squeezeplay", "shairport-sync"]

    def test_default_services(self):
        info = FirmwareInfo(
            version="9.0.1",
            board_revision="fab4",
            partition_active="B",
            ssh_enabled=False,
        )
        assert info.services == []

    def test_partition_b(self):
        info = FirmwareInfo(
            version="9.0.1",
            board_revision="fab4",
            partition_active="B",
            ssh_enabled=True,
        )
        assert info.partition_active == "B"


class TestPartitionLayout:

    def test_basic_creation(self):
        part = PartitionLayout(
            name="/dev/mtdblock0",
            mount_point="u-boot",
            filesystem="raw",
            size_mb=0.2,
            usage_mb=0.2,
            writable=False,
        )
        assert part.name == "/dev/mtdblock0"
        assert part.mount_point == "u-boot"
        assert part.filesystem == "raw"
        assert part.size_mb == 0.2
        assert part.usage_mb == 0.2
        assert part.writable is False

    def test_writable_partition(self):
        part = PartitionLayout(
            name="/dev/ubi0_0",
            mount_point="overlay",
            filesystem="ubifs",
            size_mb=20.0,
            usage_mb=5.0,
            writable=True,
        )
        assert part.writable is True


# ---------------------------------------------------------------------------
# Default partition layout
# ---------------------------------------------------------------------------

class TestDefaultPartitionLayout:

    def test_has_four_partitions(self):
        assert len(DEFAULT_PARTITION_LAYOUT) == 4

    def test_uboot_partition(self):
        uboot = DEFAULT_PARTITION_LAYOUT[0]
        assert uboot.name == "/dev/mtdblock0"
        assert uboot.mount_point == "u-boot"
        assert uboot.size_mb == 0.2
        assert uboot.writable is False

    def test_cramfs_a_partition(self):
        cramfs_a = DEFAULT_PARTITION_LAYOUT[1]
        assert cramfs_a.name == "/dev/mtdblock2"
        assert "A" in cramfs_a.mount_point
        assert cramfs_a.size_mb == 22.0
        assert cramfs_a.writable is False

    def test_cramfs_b_partition(self):
        cramfs_b = DEFAULT_PARTITION_LAYOUT[2]
        assert cramfs_b.name == "/dev/mtdblock3"
        assert "B" in cramfs_b.mount_point
        assert cramfs_b.size_mb == 22.0
        assert cramfs_b.writable is False

    def test_overlay_partition(self):
        overlay = DEFAULT_PARTITION_LAYOUT[3]
        assert overlay.name == "/dev/ubi0_0"
        assert overlay.mount_point == "overlay"
        assert overlay.size_mb == 20.0
        assert overlay.writable is True

    def test_readonly_partitions(self):
        readonly = [p for p in DEFAULT_PARTITION_LAYOUT if not p.writable]
        assert len(readonly) == 3

    def test_writable_partitions(self):
        writable = [p for p in DEFAULT_PARTITION_LAYOUT if p.writable]
        assert len(writable) == 1


# ---------------------------------------------------------------------------
# Firmware version parsing
# ---------------------------------------------------------------------------

class TestParseFirmwareVersion:

    def test_standard_format(self):
        assert parse_firmware_version("9.0.1_r17084") == (9, 0, 1, 17084)

    def test_space_separated(self):
        assert parse_firmware_version("9.0.1 r17084") == (9, 0, 1, 17084)

    def test_dash_separated(self):
        assert parse_firmware_version("9.0.1-r17084") == (9, 0, 1, 17084)

    def test_no_revision(self):
        assert parse_firmware_version("9.0.1") == (9, 0, 1, 0)

    def test_revision_without_r_prefix(self):
        assert parse_firmware_version("9.0.1_17084") == (9, 0, 1, 17084)

    def test_whitespace_handling(self):
        assert parse_firmware_version("  9.0.1_r17084  ") == (9, 0, 1, 17084)

    def test_different_version_numbers(self):
        assert parse_firmware_version("7.8.0_r12345") == (7, 8, 0, 12345)

    def test_zero_version(self):
        assert parse_firmware_version("0.0.0") == (0, 0, 0, 0)

    def test_invalid_format_raises(self):
        with pytest.raises(ValueError, match="Cannot parse"):
            parse_firmware_version("invalid")

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="Cannot parse"):
            parse_firmware_version("")

    def test_partial_version_raises(self):
        with pytest.raises(ValueError, match="Cannot parse"):
            parse_firmware_version("9.0")

    def test_letters_in_version_raises(self):
        with pytest.raises(ValueError, match="Cannot parse"):
            parse_firmware_version("9.a.1")


# ---------------------------------------------------------------------------
# SSH validation (mocked)
# ---------------------------------------------------------------------------

class TestValidateSshAccess:

    @patch("tools.firmware_validator.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        assert validate_ssh_access("192.168.1.100") is True

    @patch("tools.firmware_validator.subprocess.run")
    def test_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        assert validate_ssh_access("192.168.1.100") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        assert validate_ssh_access("192.168.1.100") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_file_not_found(self, mock_run):
        mock_run.side_effect = FileNotFoundError("ssh not found")
        assert validate_ssh_access("192.168.1.100") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_os_error(self, mock_run):
        mock_run.side_effect = OSError("connection refused")
        assert validate_ssh_access("192.168.1.100") is False


# ---------------------------------------------------------------------------
# LMS connectivity (mocked)
# ---------------------------------------------------------------------------

class TestValidateLmsConnectivity:

    @patch("tools.firmware_validator.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        assert validate_lms_connectivity("192.168.1.100", "192.168.1.1") is True

    @patch("tools.firmware_validator.subprocess.run")
    def test_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        assert validate_lms_connectivity("192.168.1.100", "192.168.1.1") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_custom_port(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        result = validate_lms_connectivity("192.168.1.100", "192.168.1.1", 9091)
        assert result is True

    @patch("tools.firmware_validator.subprocess.run")
    def test_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=15)
        assert validate_lms_connectivity("192.168.1.100", "lms") is False


# ---------------------------------------------------------------------------
# Audio output validation (mocked)
# ---------------------------------------------------------------------------

class TestValidateAudioOutput:

    @patch("tools.firmware_validator.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=0, stdout=" 0 [imxssi]: IMX-SSI - IMX-SSI\n"
        )
        assert validate_audio_output("192.168.1.100") is True

    @patch("tools.firmware_validator.subprocess.run")
    def test_no_cards(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0, stdout="")
        assert validate_audio_output("192.168.1.100") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1, stdout="")
        assert validate_audio_output("192.168.1.100") is False

    @patch("tools.firmware_validator.subprocess.run")
    def test_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        assert validate_audio_output("192.168.1.100") is False


# ---------------------------------------------------------------------------
# A/B failover check (mocked)
# ---------------------------------------------------------------------------

class TestCheckAbFailover:

    @patch("tools.firmware_validator.subprocess.run")
    def test_active_a(self, mock_run):
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="root=/dev/mtdblock2 console=ttyS0"),
            MagicMock(returncode=0, stdout="0000000 4528 1900"),
        ]
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "A"
        assert result["backup_status"] == "ok"

    @patch("tools.firmware_validator.subprocess.run")
    def test_active_b(self, mock_run):
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="root=/dev/mtdblock3 console=ttyS0"),
            MagicMock(returncode=0, stdout="0000000 4528 1900"),
        ]
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "B"
        assert result["backup_status"] == "ok"

    @patch("tools.firmware_validator.subprocess.run")
    def test_unknown_partition(self, mock_run):
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="root=/dev/mmcblk0 console=ttyS0"),
        ]
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "unknown"

    @patch("tools.firmware_validator.subprocess.run")
    def test_ssh_fails(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "unknown"
        assert result["backup_status"] == "unknown"

    @patch("tools.firmware_validator.subprocess.run")
    def test_ssh_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "unknown"
        assert result["details"] == "SSH connection failed"

    @patch("tools.firmware_validator.subprocess.run")
    def test_backup_degraded(self, mock_run):
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="root=/dev/mtdblock2 console=ttyS0"),
            MagicMock(returncode=1, stdout=""),
        ]
        result = check_ab_failover("192.168.1.100")
        assert result["active_partition"] == "A"
        assert result["backup_status"] == "degraded"


# ---------------------------------------------------------------------------
# Validation suite (mocked)
# ---------------------------------------------------------------------------

class TestRunValidationSuite:

    @patch("tools.firmware_validator.check_ab_failover")
    @patch("tools.firmware_validator.validate_audio_output")
    @patch("tools.firmware_validator.validate_lms_connectivity")
    @patch("tools.firmware_validator.validate_ssh_access")
    def test_all_pass(self, mock_ssh, mock_lms, mock_audio, mock_failover):
        mock_ssh.return_value = True
        mock_lms.return_value = True
        mock_audio.return_value = True
        mock_failover.return_value = {
            "active_partition": "A",
            "backup_status": "ok",
            "details": "Active slot: A, Backup: ok",
        }
        results = run_validation_suite("192.168.1.100", "192.168.1.1")
        assert len(results) == 4
        assert all(passed for _, passed, _ in results)

    @patch("tools.firmware_validator.validate_ssh_access")
    def test_ssh_fails_skips_rest(self, mock_ssh):
        mock_ssh.return_value = False
        results = run_validation_suite("192.168.1.100")
        assert len(results) == 4
        assert results[0][1] is False  # SSH failed
        for _, passed, details in results[1:]:
            assert passed is False
            assert "Skipped" in details

    @patch("tools.firmware_validator.check_ab_failover")
    @patch("tools.firmware_validator.validate_audio_output")
    @patch("tools.firmware_validator.validate_lms_connectivity")
    @patch("tools.firmware_validator.validate_ssh_access")
    def test_mixed_results(self, mock_ssh, mock_lms, mock_audio, mock_failover):
        mock_ssh.return_value = True
        mock_lms.return_value = False
        mock_audio.return_value = True
        mock_failover.return_value = {
            "active_partition": "A",
            "backup_status": "ok",
            "details": "Active slot: A",
        }
        results = run_validation_suite("192.168.1.100", "lms-host")
        # SSH pass, LMS fail, audio pass, failover pass
        assert results[0][1] is True
        assert results[1][1] is False
        assert results[2][1] is True
        assert results[3][1] is True

    @patch("tools.firmware_validator.check_ab_failover")
    @patch("tools.firmware_validator.validate_audio_output")
    @patch("tools.firmware_validator.validate_lms_connectivity")
    @patch("tools.firmware_validator.validate_ssh_access")
    def test_failover_unknown(self, mock_ssh, mock_lms, mock_audio, mock_failover):
        mock_ssh.return_value = True
        mock_lms.return_value = True
        mock_audio.return_value = True
        mock_failover.return_value = {
            "active_partition": "unknown",
            "backup_status": "unknown",
            "details": "Could not determine",
        }
        results = run_validation_suite("192.168.1.100")
        # Failover should fail when partition is unknown
        assert results[3][1] is False


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

class TestFormatValidationReport:

    def test_all_pass(self):
        results = [
            ("SSH Access", True, "SSH OK"),
            ("LMS", True, "LMS OK"),
            ("Audio", True, "Audio OK"),
        ]
        report = format_validation_report(results)
        assert "FIRMWARE VALIDATION REPORT" in report
        assert "PASS" in report
        assert "3/3 tests passed" in report

    def test_some_fail(self):
        results = [
            ("SSH Access", True, "SSH OK"),
            ("LMS", False, "LMS unreachable"),
        ]
        report = format_validation_report(results)
        assert "PASS" in report
        assert "FAIL" in report
        assert "1/2 tests passed" in report

    def test_all_fail(self):
        results = [
            ("SSH Access", False, "Failed"),
            ("LMS", False, "Failed"),
        ]
        report = format_validation_report(results)
        assert "0/2 tests passed" in report

    def test_empty_results(self):
        report = format_validation_report([])
        assert "FIRMWARE VALIDATION REPORT" in report
        assert "0/0 tests passed" in report

    def test_contains_details(self):
        results = [("Test", True, "Some detailed info")]
        report = format_validation_report(results)
        assert "Some detailed info" in report

    def test_contains_separators(self):
        results = [("Test", True, "OK")]
        report = format_validation_report(results)
        assert "=" * 60 in report
        assert "-" * 60 in report
