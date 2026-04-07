"""Tests for tools.binary_blob_manager module.

Tests cover:
- BlobType enum values
- BinaryBlob dataclass construction and defaults
- KNOWN_BLOBS inventory completeness
- verify_blob with mocked SSH
- check_blob_health with mocked SSH
- format_blob_inventory formatting
- generate_blob_extraction_script content
- validate_blob_compatibility for different kernel versions
"""

from unittest.mock import patch, MagicMock
import subprocess

import pytest

from tools.binary_blob_manager import (
    BlobType,
    BinaryBlob,
    KNOWN_BLOBS,
    verify_blob,
    check_blob_health,
    format_blob_inventory,
    generate_blob_extraction_script,
    validate_blob_compatibility,
    _ssh_command,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_blob(**overrides) -> BinaryBlob:
    defaults = dict(
        name="test_blob",
        blob_type=BlobType.WIFI_DRIVER,
        file_path="/lib/firmware/test.bin",
        expected_size_kb=100,
        sha256_hash="abc123",
        description="Test blob",
        license_status="proprietary",
        required=True,
        alternatives=[],
    )
    defaults.update(overrides)
    return BinaryBlob(**defaults)


# ---------------------------------------------------------------------------
# BlobType enum
# ---------------------------------------------------------------------------

class TestBlobType:
    def test_wifi_driver(self):
        assert BlobType.WIFI_DRIVER.value == "wifi_driver"

    def test_touchscreen_driver(self):
        assert BlobType.TOUCHSCREEN_DRIVER.value == "touchscreen_driver"

    def test_dsp_firmware(self):
        assert BlobType.DSP_FIRMWARE.value == "dsp_firmware"

    def test_count(self):
        assert len(BlobType) == 3


# ---------------------------------------------------------------------------
# BinaryBlob dataclass
# ---------------------------------------------------------------------------

class TestBinaryBlob:
    def test_basic_construction(self):
        blob = make_blob()
        assert blob.name == "test_blob"
        assert blob.blob_type == BlobType.WIFI_DRIVER

    def test_default_license_status(self):
        blob = BinaryBlob(
            name="b", blob_type=BlobType.DSP_FIRMWARE, file_path="/f",
            expected_size_kb=10, sha256_hash="h", description="d",
        )
        assert blob.license_status == "proprietary"

    def test_default_required(self):
        blob = BinaryBlob(
            name="b", blob_type=BlobType.DSP_FIRMWARE, file_path="/f",
            expected_size_kb=10, sha256_hash="h", description="d",
        )
        assert blob.required is True

    def test_default_alternatives_empty(self):
        blob = BinaryBlob(
            name="b", blob_type=BlobType.DSP_FIRMWARE, file_path="/f",
            expected_size_kb=10, sha256_hash="h", description="d",
        )
        assert blob.alternatives == []

    def test_custom_alternatives(self):
        blob = make_blob(alternatives=["alt1", "alt2"])
        assert len(blob.alternatives) == 2


# ---------------------------------------------------------------------------
# KNOWN_BLOBS inventory
# ---------------------------------------------------------------------------

class TestKnownBlobs:
    def test_minimum_count(self):
        assert len(KNOWN_BLOBS) >= 3

    def test_wifi_firmware_present(self):
        names = {b.name for b in KNOWN_BLOBS}
        assert any("WiFi" in n or "wifi" in n.lower() for n in names)

    def test_touchscreen_present(self):
        names = {b.name for b in KNOWN_BLOBS}
        assert any("touchscreen" in n.lower() or "fab4" in n.lower() for n in names)

    def test_all_proprietary(self):
        for blob in KNOWN_BLOBS:
            assert blob.license_status == "proprietary"

    def test_all_required(self):
        for blob in KNOWN_BLOBS:
            assert blob.required is True

    def test_wifi_helper_present(self):
        paths = {b.file_path for b in KNOWN_BLOBS}
        assert any("helper_sd" in p for p in paths)


# ---------------------------------------------------------------------------
# _ssh_command
# ---------------------------------------------------------------------------

class TestSSHCommand:
    @patch("tools.binary_blob_manager.subprocess.run")
    def test_calls_ssh(self, mock_run):
        mock_run.return_value = MagicMock(stdout="output\n")
        result = _ssh_command("192.168.1.1", "uname -a")
        mock_run.assert_called_once()
        args = mock_run.call_args[0][0]
        assert "ssh" in args
        assert "root@192.168.1.1" in args

    @patch("tools.binary_blob_manager.subprocess.run")
    def test_returns_stripped_output(self, mock_run):
        mock_run.return_value = MagicMock(stdout="  hello  \n")
        result = _ssh_command("host", "cmd")
        assert result == "hello"


# ---------------------------------------------------------------------------
# verify_blob
# ---------------------------------------------------------------------------

class TestVerifyBlob:
    @patch("tools.binary_blob_manager._ssh_command")
    def test_blob_exists_and_size_matches(self, mock_ssh):
        blob = make_blob(expected_size_kb=100, sha256_hash="deadbeef")
        # stat returns bytes (100KB = 102400)
        mock_ssh.side_effect = [
            "102400",      # stat -c %s
            "deadbeef /lib/firmware/test.bin",  # sha256sum
            "libertas_sdio",  # lsmod
        ]
        result = verify_blob(blob, "host")
        assert result["exists"] is True
        assert result["size_matches"] is True
        assert result["hash_matches"] is True
        assert result["loaded"] is True

    @patch("tools.binary_blob_manager._ssh_command")
    def test_blob_not_found(self, mock_ssh):
        blob = make_blob()
        mock_ssh.side_effect = subprocess.TimeoutExpired("ssh", 10)
        result = verify_blob(blob, "host")
        assert result["exists"] is False

    @patch("tools.binary_blob_manager._ssh_command")
    def test_size_mismatch(self, mock_ssh):
        blob = make_blob(expected_size_kb=100)
        mock_ssh.side_effect = [
            "1024",  # 1KB, way off from 100KB
            "abc /path",
            "libertas",
        ]
        result = verify_blob(blob, "host")
        assert result["exists"] is True
        assert result["size_matches"] is False

    @patch("tools.binary_blob_manager._ssh_command")
    def test_hash_mismatch(self, mock_ssh):
        blob = make_blob(sha256_hash="expected_hash")
        mock_ssh.side_effect = [
            "102400",
            "wrong_hash /path",
            "libertas",
        ]
        result = verify_blob(blob, "host")
        assert result["hash_matches"] is False

    @patch("tools.binary_blob_manager._ssh_command")
    def test_touchscreen_loaded_check(self, mock_ssh):
        blob = make_blob(
            blob_type=BlobType.TOUCHSCREEN_DRIVER,
            file_path="/usr/lib/lua/5.1/fab4_bsp.so",
        )
        mock_ssh.side_effect = [
            "153600",  # stat
            "abc123 /usr/lib/lua/5.1/fab4_bsp.so",  # sha256sum
            "/usr/lib/lua/5.1/fab4_bsp.so",  # ls
        ]
        result = verify_blob(blob, "host")
        assert result["loaded"] is True

    @patch("tools.binary_blob_manager._ssh_command")
    def test_hash_command_timeout(self, mock_ssh):
        blob = make_blob()
        mock_ssh.side_effect = [
            "102400",  # stat ok
            subprocess.TimeoutExpired("ssh", 10),  # sha256sum timeout
            "libertas",
        ]
        result = verify_blob(blob, "host")
        assert result["exists"] is True
        assert result["hash_matches"] is False


# ---------------------------------------------------------------------------
# check_blob_health
# ---------------------------------------------------------------------------

class TestCheckBlobHealth:
    @patch("tools.binary_blob_manager._ssh_command")
    def test_wifi_healthy(self, mock_ssh):
        blob = make_blob(blob_type=BlobType.WIFI_DRIVER)
        mock_ssh.side_effect = [
            "libertas_sdio 12345 0",  # lsmod
            "libertas: firmware loaded ok",  # dmesg
        ]
        result = check_blob_health(blob, "host")
        assert result["status"] == "ok"
        assert result["driver_loaded"] is True
        assert result["errors"] == []

    @patch("tools.binary_blob_manager._ssh_command")
    def test_wifi_degraded(self, mock_ssh):
        blob = make_blob(blob_type=BlobType.WIFI_DRIVER)
        mock_ssh.side_effect = [
            "libertas_sdio 12345 0",
            "libertas: firmware load error",
        ]
        result = check_blob_health(blob, "host")
        assert result["status"] == "degraded"
        assert len(result["errors"]) > 0

    @patch("tools.binary_blob_manager._ssh_command")
    def test_wifi_not_loaded(self, mock_ssh):
        blob = make_blob(blob_type=BlobType.WIFI_DRIVER)
        mock_ssh.side_effect = [
            "some_other_module 12345 0",
            "no relevant messages",
        ]
        result = check_blob_health(blob, "host")
        assert result["status"] == "not_loaded"

    @patch("tools.binary_blob_manager._ssh_command")
    def test_touchscreen_ok(self, mock_ssh):
        blob = make_blob(
            blob_type=BlobType.TOUCHSCREEN_DRIVER,
            file_path="/usr/lib/lua/5.1/fab4_bsp.so",
        )
        mock_ssh.return_value = "/usr/lib/lua/5.1/fab4_bsp.so"
        result = check_blob_health(blob, "host")
        assert result["status"] == "ok"

    @patch("tools.binary_blob_manager._ssh_command")
    def test_touchscreen_not_loaded(self, mock_ssh):
        blob = make_blob(
            blob_type=BlobType.TOUCHSCREEN_DRIVER,
            file_path="/usr/lib/lua/5.1/fab4_bsp.so",
        )
        mock_ssh.return_value = ""
        result = check_blob_health(blob, "host")
        assert result["status"] == "not_loaded"

    @patch("tools.binary_blob_manager._ssh_command")
    def test_ssh_error(self, mock_ssh):
        blob = make_blob()
        mock_ssh.side_effect = subprocess.TimeoutExpired("ssh", 10)
        result = check_blob_health(blob, "host")
        assert result["status"] == "error"
        assert len(result["errors"]) > 0

    @patch("tools.binary_blob_manager._ssh_command")
    def test_dsp_firmware_unknown(self, mock_ssh):
        blob = make_blob(blob_type=BlobType.DSP_FIRMWARE)
        result = check_blob_health(blob, "host")
        assert result["status"] == "unknown"


# ---------------------------------------------------------------------------
# format_blob_inventory
# ---------------------------------------------------------------------------

class TestFormatBlobInventory:
    def test_contains_header(self):
        table = format_blob_inventory()
        assert "Name" in table
        assert "Type" in table

    def test_contains_known_blobs(self):
        table = format_blob_inventory()
        for blob in KNOWN_BLOBS:
            assert blob.name in table

    def test_empty_list(self):
        table = format_blob_inventory([])
        assert "No blobs" in table

    def test_custom_list(self):
        blob = make_blob(name="custom_blob")
        table = format_blob_inventory([blob])
        assert "custom_blob" in table

    def test_returns_string(self):
        assert isinstance(format_blob_inventory(), str)


# ---------------------------------------------------------------------------
# generate_blob_extraction_script
# ---------------------------------------------------------------------------

class TestGenerateBlobExtractionScript:
    def test_contains_scp(self):
        blob = make_blob()
        script = generate_blob_extraction_script(blob)
        assert "scp" in script

    def test_contains_file_path(self):
        blob = make_blob(file_path="/lib/firmware/mrvl/sd8686.bin")
        script = generate_blob_extraction_script(blob)
        assert "/lib/firmware/mrvl/sd8686.bin" in script

    def test_contains_blob_name(self):
        blob = make_blob(name="My Blob")
        script = generate_blob_extraction_script(blob)
        assert "My Blob" in script

    def test_contains_license_warning(self):
        blob = make_blob(license_status="proprietary")
        script = generate_blob_extraction_script(blob)
        assert "proprietary" in script

    def test_contains_shebang(self):
        blob = make_blob()
        script = generate_blob_extraction_script(blob)
        assert script.startswith("#!/bin/bash")

    def test_contains_expected_size(self):
        blob = make_blob(expected_size_kb=200)
        script = generate_blob_extraction_script(blob)
        assert "200" in script


# ---------------------------------------------------------------------------
# validate_blob_compatibility
# ---------------------------------------------------------------------------

class TestValidateBlobCompatibility:
    def test_wifi_compatible_2_6_26(self):
        blob = make_blob(blob_type=BlobType.WIFI_DRIVER)
        compat, notes = validate_blob_compatibility(blob, "2.6.26")
        assert compat is True
        assert "libertas" in notes.lower()

    def test_wifi_incompatible_old_kernel(self):
        blob = make_blob(blob_type=BlobType.WIFI_DRIVER)
        compat, notes = validate_blob_compatibility(blob, "2.4.20")
        assert compat is False

    def test_touchscreen_compatible(self):
        blob = make_blob(blob_type=BlobType.TOUCHSCREEN_DRIVER)
        compat, notes = validate_blob_compatibility(blob, "2.6.26")
        assert compat is True
        assert "userspace" in notes.lower()

    def test_dsp_firmware(self):
        blob = make_blob(blob_type=BlobType.DSP_FIRMWARE)
        compat, notes = validate_blob_compatibility(blob, "2.6.26")
        assert compat is True
        assert "board revision" in notes.lower()

    def test_invalid_kernel_version(self):
        blob = make_blob()
        compat, notes = validate_blob_compatibility(blob, "invalid")
        assert compat is False
        assert "Cannot parse" in notes

    def test_returns_tuple(self):
        blob = make_blob()
        result = validate_blob_compatibility(blob, "2.6.26")
        assert isinstance(result, tuple)
        assert len(result) == 2
