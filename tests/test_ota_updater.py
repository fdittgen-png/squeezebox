"""Tests for tools.ota_updater module.

Tests cover:
- UpdateChannel enum values
- ReleaseInfo, CurrentFirmware, UpdateCheckResult dataclasses
- Version comparison (equal, less, greater, multi-segment, prefixes)
- GitHub release parsing (stable, beta, nightly, missing assets, checksums)
- Update checking (available, not available, downgrade blocked, errors)
- Download and verification
- Update script generation (A/B partition logic)
- Notification formatting
- LMS update configuration
"""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from tools.ota_updater import (
    UpdateChannel,
    ReleaseInfo,
    CurrentFirmware,
    UpdateCheckResult,
    compare_versions,
    parse_github_release,
    check_for_updates,
    download_update,
    verify_download,
    generate_update_script,
    format_update_notification,
    generate_lms_update_config,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def stable_release():
    return ReleaseInfo(
        version="1.2.3",
        channel=UpdateChannel.STABLE,
        url="https://github.com/fdittgen-png/squeezebox/releases/download/v1.2.3/firmware.bin",
        checksum_sha256="abc123def456" * 5 + "abcd",
        size_bytes=16 * 1024 * 1024,
        release_date="2025-01-15T10:00:00Z",
        release_notes="Bug fixes and improvements",
    )


@pytest.fixture
def current_firmware():
    return CurrentFirmware(version="1.0.0", partition_active="A", board_revision="fab4")


@pytest.fixture
def github_release_json():
    return {
        "tag_name": "v1.2.3",
        "prerelease": False,
        "body": "Release notes\nSHA256: " + "a" * 64,
        "published_at": "2025-01-15T10:00:00Z",
        "assets": [
            {
                "name": "firmware.bin",
                "browser_download_url": "https://example.com/firmware.bin",
                "size": 16777216,
            }
        ],
    }


@pytest.fixture
def beta_release_json():
    return {
        "tag_name": "v1.3.0-beta",
        "prerelease": True,
        "body": "Beta release",
        "published_at": "2025-02-01T10:00:00Z",
        "assets": [
            {
                "name": "firmware-beta.bin",
                "browser_download_url": "https://example.com/firmware-beta.bin",
                "size": 17000000,
            }
        ],
    }


@pytest.fixture
def nightly_release_json():
    return {
        "tag_name": "v1.4.0-nightly.20250301",
        "prerelease": True,
        "body": "Nightly build",
        "published_at": "2025-03-01T00:00:00Z",
        "assets": [
            {
                "name": "firmware-nightly.bin",
                "browser_download_url": "https://example.com/firmware-nightly.bin",
                "size": 18000000,
            }
        ],
    }


# ---------------------------------------------------------------------------
# UpdateChannel
# ---------------------------------------------------------------------------

class TestUpdateChannel:

    def test_stable_value(self):
        assert UpdateChannel.STABLE.value == "stable"

    def test_beta_value(self):
        assert UpdateChannel.BETA.value == "beta"

    def test_nightly_value(self):
        assert UpdateChannel.NIGHTLY.value == "nightly"


# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------

class TestCompareVersions:

    def test_equal(self):
        assert compare_versions("1.0.0", "1.0.0") == 0

    def test_less_patch(self):
        assert compare_versions("1.0.0", "1.0.1") == -1

    def test_greater_patch(self):
        assert compare_versions("1.0.2", "1.0.1") == 1

    def test_less_minor(self):
        assert compare_versions("1.0.0", "1.1.0") == -1

    def test_greater_minor(self):
        assert compare_versions("1.2.0", "1.1.0") == 1

    def test_less_major(self):
        assert compare_versions("1.0.0", "2.0.0") == -1

    def test_greater_major(self):
        assert compare_versions("3.0.0", "2.0.0") == 1

    def test_with_v_prefix(self):
        assert compare_versions("v1.0.0", "v1.0.0") == 0

    def test_mixed_prefix(self):
        assert compare_versions("v1.0.0", "1.0.0") == 0

    def test_with_suffix(self):
        assert compare_versions("1.2.3-beta", "1.2.3") == 0

    def test_different_lengths(self):
        assert compare_versions("1.0", "1.0.0") == 0

    def test_different_lengths_unequal(self):
        assert compare_versions("1.0", "1.0.1") == -1

    def test_large_numbers(self):
        assert compare_versions("10.20.30", "10.20.30") == 0

    def test_large_vs_small(self):
        assert compare_versions("10.0.0", "9.99.99") == 1


# ---------------------------------------------------------------------------
# GitHub release parsing
# ---------------------------------------------------------------------------

class TestParseGithubRelease:

    def test_stable_release(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert info.version == "1.2.3"
        assert info.channel == UpdateChannel.STABLE

    def test_beta_release(self, beta_release_json):
        info = parse_github_release(beta_release_json)
        assert info.channel == UpdateChannel.BETA

    def test_nightly_release(self, nightly_release_json):
        info = parse_github_release(nightly_release_json)
        assert info.channel == UpdateChannel.NIGHTLY

    def test_extracts_url(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert info.url == "https://example.com/firmware.bin"

    def test_extracts_size(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert info.size_bytes == 16777216

    def test_extracts_checksum(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert info.checksum_sha256 == "a" * 64

    def test_extracts_date(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert info.release_date == "2025-01-15T10:00:00Z"

    def test_no_assets(self):
        data = {"tag_name": "v1.0.0", "prerelease": False, "assets": [], "body": ""}
        info = parse_github_release(data)
        assert info.url == ""
        assert info.size_bytes == 0

    def test_no_checksum_in_body(self):
        data = {
            "tag_name": "v1.0.0",
            "prerelease": False,
            "body": "No checksum here",
            "assets": [],
        }
        info = parse_github_release(data)
        assert info.checksum_sha256 == ""

    def test_missing_body(self):
        data = {"tag_name": "v1.0.0", "prerelease": False, "body": None, "assets": []}
        info = parse_github_release(data)
        assert info.checksum_sha256 == ""

    def test_rc_is_beta_channel(self):
        data = {
            "tag_name": "v1.0.0-rc1",
            "prerelease": False,
            "body": "",
            "assets": [],
        }
        info = parse_github_release(data)
        assert info.channel == UpdateChannel.BETA

    def test_strips_v_prefix_from_version(self, github_release_json):
        info = parse_github_release(github_release_json)
        assert not info.version.startswith("v")

    def test_multiple_assets_picks_bin(self):
        data = {
            "tag_name": "v1.0.0",
            "prerelease": False,
            "body": "",
            "assets": [
                {"name": "checksums.txt", "browser_download_url": "https://example.com/checksums.txt", "size": 100},
                {"name": "firmware.bin", "browser_download_url": "https://example.com/firmware.bin", "size": 5000},
            ],
        }
        info = parse_github_release(data)
        assert info.url.endswith(".bin")
        assert info.size_bytes == 5000


# ---------------------------------------------------------------------------
# Update checking
# ---------------------------------------------------------------------------

class TestCheckForUpdates:

    def _mock_releases(self, releases_json):
        """Create a mock subprocess result with releases JSON."""
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = json.dumps(releases_json)
        return mock_result

    @patch("tools.ota_updater.subprocess.run")
    def test_update_available(self, mock_run, current_firmware, github_release_json):
        mock_run.return_value = self._mock_releases([github_release_json])
        result = check_for_updates(current_firmware, "user/repo")
        assert result.available is True
        assert result.can_update is True

    @patch("tools.ota_updater.subprocess.run")
    def test_already_up_to_date(self, mock_run, github_release_json):
        current = CurrentFirmware(version="1.2.3")
        mock_run.return_value = self._mock_releases([github_release_json])
        result = check_for_updates(current, "user/repo")
        assert result.available is False
        assert "up to date" in result.reason.lower()

    @patch("tools.ota_updater.subprocess.run")
    def test_downgrade_blocked(self, mock_run, github_release_json):
        current = CurrentFirmware(version="2.0.0")
        mock_run.return_value = self._mock_releases([github_release_json])
        result = check_for_updates(current, "user/repo")
        assert result.available is False
        assert "downgrade" in result.reason.lower()

    @patch("tools.ota_updater.subprocess.run")
    def test_command_failure(self, mock_run, current_firmware):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stderr = "auth required"
        mock_run.return_value = mock_result
        result = check_for_updates(current_firmware, "user/repo")
        assert result.available is False
        assert "failed" in result.reason.lower()

    @patch("tools.ota_updater.subprocess.run")
    def test_timeout_error(self, mock_run, current_firmware):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="gh", timeout=30)
        result = check_for_updates(current_firmware, "user/repo")
        assert result.available is False
        assert "error" in result.reason.lower()

    @patch("tools.ota_updater.subprocess.run")
    def test_gh_not_found(self, mock_run, current_firmware):
        mock_run.side_effect = FileNotFoundError("gh not found")
        result = check_for_updates(current_firmware, "user/repo")
        assert result.available is False

    @patch("tools.ota_updater.subprocess.run")
    def test_no_releases(self, mock_run, current_firmware):
        mock_run.return_value = self._mock_releases([])
        result = check_for_updates(current_firmware, "user/repo")
        assert result.available is False
        assert "no releases" in result.reason.lower()

    @patch("tools.ota_updater.subprocess.run")
    def test_stable_channel_filters_beta(self, mock_run, current_firmware, beta_release_json):
        mock_run.return_value = self._mock_releases([beta_release_json])
        result = check_for_updates(current_firmware, "user/repo", UpdateChannel.STABLE)
        assert result.available is False

    @patch("tools.ota_updater.subprocess.run")
    def test_beta_channel_includes_stable(self, mock_run, current_firmware, github_release_json):
        mock_run.return_value = self._mock_releases([github_release_json])
        result = check_for_updates(current_firmware, "user/repo", UpdateChannel.BETA)
        assert result.available is True

    @patch("tools.ota_updater.subprocess.run")
    def test_beta_channel_filters_nightly(self, mock_run, current_firmware, nightly_release_json):
        mock_run.return_value = self._mock_releases([nightly_release_json])
        result = check_for_updates(current_firmware, "user/repo", UpdateChannel.BETA)
        assert result.available is False

    @patch("tools.ota_updater.subprocess.run")
    def test_nightly_channel_includes_all(self, mock_run, current_firmware, nightly_release_json):
        mock_run.return_value = self._mock_releases([nightly_release_json])
        result = check_for_updates(current_firmware, "user/repo", UpdateChannel.NIGHTLY)
        assert result.available is True

    @patch("tools.ota_updater.subprocess.run")
    def test_picks_latest_version(self, mock_run, current_firmware):
        releases = [
            {"tag_name": "v1.1.0", "prerelease": False, "body": "", "assets": [
                {"name": "fw.bin", "browser_download_url": "https://x/1.bin", "size": 100}
            ], "published_at": "2025-01-01"},
            {"tag_name": "v1.5.0", "prerelease": False, "body": "", "assets": [
                {"name": "fw.bin", "browser_download_url": "https://x/5.bin", "size": 100}
            ], "published_at": "2025-02-01"},
            {"tag_name": "v1.3.0", "prerelease": False, "body": "", "assets": [
                {"name": "fw.bin", "browser_download_url": "https://x/3.bin", "size": 100}
            ], "published_at": "2025-01-15"},
        ]
        mock_run.return_value = self._mock_releases(releases)
        result = check_for_updates(current_firmware, "user/repo")
        assert result.latest_version == "1.5.0"

    @patch("tools.ota_updater.subprocess.run")
    def test_result_contains_release_info(self, mock_run, current_firmware, github_release_json):
        mock_run.return_value = self._mock_releases([github_release_json])
        result = check_for_updates(current_firmware, "user/repo")
        assert result.release_info is not None
        assert result.release_info.version == "1.2.3"


# ---------------------------------------------------------------------------
# Download and verification
# ---------------------------------------------------------------------------

class TestDownloadUpdate:

    @patch("tools.ota_updater.subprocess.run")
    def test_download_success(self, mock_run, stable_release, tmp_path):
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        result = download_update(stable_release, tmp_path)
        assert str(result).endswith(".bin")

    @patch("tools.ota_updater.subprocess.run")
    def test_download_failure_raises(self, mock_run, stable_release, tmp_path):
        mock_run.return_value = MagicMock(returncode=1, stderr="404 Not Found")
        with pytest.raises(RuntimeError, match="Download failed"):
            download_update(stable_release, tmp_path)

    @patch("tools.ota_updater.subprocess.run")
    def test_download_creates_directory(self, mock_run, stable_release, tmp_path):
        target = tmp_path / "subdir" / "firmware"
        mock_run.return_value = MagicMock(returncode=0, stderr="")
        download_update(stable_release, target)
        assert target.exists()


class TestVerifyDownload:

    def test_valid_checksum(self, tmp_path):
        data = b"test firmware data"
        fw_file = tmp_path / "firmware.bin"
        fw_file.write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        assert verify_download(fw_file, expected) is True

    def test_invalid_checksum(self, tmp_path):
        fw_file = tmp_path / "firmware.bin"
        fw_file.write_bytes(b"test data")
        assert verify_download(fw_file, "0" * 64) is False

    def test_case_insensitive_checksum(self, tmp_path):
        data = b"firmware"
        fw_file = tmp_path / "firmware.bin"
        fw_file.write_bytes(data)
        expected = hashlib.sha256(data).hexdigest().upper()
        assert verify_download(fw_file, expected) is True

    def test_empty_file(self, tmp_path):
        fw_file = tmp_path / "empty.bin"
        fw_file.write_bytes(b"")
        expected = hashlib.sha256(b"").hexdigest()
        assert verify_download(fw_file, expected) is True


# ---------------------------------------------------------------------------
# Update script generation
# ---------------------------------------------------------------------------

class TestGenerateUpdateScript:

    def test_returns_string(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert isinstance(script, str)

    def test_contains_shebang(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert script.startswith("#!/bin/sh")

    def test_contains_set_e(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert "set -e" in script

    def test_writes_to_inactive_partition(self, stable_release, current_firmware):
        # Active is A, so should write to B (mtd2)
        script = generate_update_script(stable_release, current_firmware)
        assert "mtd2" in script
        assert "partition B" in script

    def test_partition_b_active_writes_to_a(self, stable_release):
        current = CurrentFirmware(version="1.0.0", partition_active="B")
        script = generate_update_script(stable_release, current)
        assert "mtd1" in script
        assert "partition A" in script

    def test_contains_checksum_verification(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert "sha256sum" in script
        assert stable_release.checksum_sha256 in script

    def test_contains_flash_commands(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert "flash_eraseall" in script
        assert "nandwrite" in script

    def test_switches_boot_partition(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert "fw_setenv" in script
        assert "boot_partition" in script

    def test_contains_version_info(self, stable_release, current_firmware):
        script = generate_update_script(stable_release, current_firmware)
        assert current_firmware.version in script
        assert stable_release.version in script


# ---------------------------------------------------------------------------
# Notification formatting
# ---------------------------------------------------------------------------

class TestFormatUpdateNotification:

    def test_update_available(self, stable_release, current_firmware):
        result = UpdateCheckResult(
            available=True,
            current_version="1.0.0",
            latest_version="1.2.3",
            release_info=stable_release,
            can_update=True,
        )
        msg = format_update_notification(result)
        assert "update available" in msg.lower()
        assert "1.0.0" in msg
        assert "1.2.3" in msg

    def test_no_update_with_reason(self):
        result = UpdateCheckResult(
            available=False,
            current_version="1.2.3",
            latest_version="1.2.3",
            reason="Already up to date",
        )
        msg = format_update_notification(result)
        assert "no update" in msg.lower()
        assert "Already up to date" in msg

    def test_no_update_without_reason(self):
        result = UpdateCheckResult(
            available=False,
            current_version="1.2.3",
            latest_version="1.2.3",
        )
        msg = format_update_notification(result)
        assert "1.2.3" in msg

    def test_shows_download_size(self, stable_release):
        result = UpdateCheckResult(
            available=True,
            current_version="1.0.0",
            latest_version="1.2.3",
            release_info=stable_release,
            can_update=True,
        )
        msg = format_update_notification(result)
        assert "MB" in msg

    def test_shows_release_notes(self, stable_release):
        result = UpdateCheckResult(
            available=True,
            current_version="1.0.0",
            latest_version="1.2.3",
            release_info=stable_release,
            can_update=True,
        )
        msg = format_update_notification(result)
        assert "Notes:" in msg

    def test_zero_size_no_size_line(self):
        release = ReleaseInfo(
            version="1.2.3",
            channel=UpdateChannel.STABLE,
            url="https://example.com/fw.bin",
            checksum_sha256="a" * 64,
            size_bytes=0,
            release_date="2025-01-01",
            release_notes="",
        )
        result = UpdateCheckResult(
            available=True,
            current_version="1.0.0",
            latest_version="1.2.3",
            release_info=release,
            can_update=True,
        )
        msg = format_update_notification(result)
        assert "MB" not in msg


# ---------------------------------------------------------------------------
# LMS update configuration
# ---------------------------------------------------------------------------

class TestGenerateLmsUpdateConfig:

    def test_returns_dict(self):
        config = generate_lms_update_config("user/repo")
        assert isinstance(config, dict)

    def test_contains_update_url(self):
        config = generate_lms_update_config("user/repo")
        assert "update_url" in config
        assert "user/repo" in config["update_url"]

    def test_contains_firmware_path(self):
        config = generate_lms_update_config("user/repo")
        assert config["firmware_path"] == "Cache/Updates/custom.fab4.bin"

    def test_contains_board_type(self):
        config = generate_lms_update_config("user/repo")
        assert config["board_type"] == "fab4"

    def test_contains_check_interval(self):
        config = generate_lms_update_config("user/repo")
        assert "update_check_interval" in config
        assert int(config["update_check_interval"]) > 0

    def test_contains_api_base(self):
        config = generate_lms_update_config("user/repo")
        assert "api.github.com" in config["api_base"]

    def test_different_repos(self):
        c1 = generate_lms_update_config("a/b")
        c2 = generate_lms_update_config("c/d")
        assert c1["update_url"] != c2["update_url"]
