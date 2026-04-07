"""Tests for tools.firmware_packager module.

Tests cover:
- FirmwareVersion formatting
- Version file generation
- Board file generation
- Checksum computation and file generation
- Manifest validation (missing kernel, rootfs, board_type, extras)
- Full pack -> extract -> verify round-trip
- Corrupt archive detection
- Invalid checksum detection
- CLI entry point
- Edge cases
"""

import hashlib
import json
import zipfile

import pytest

from tools.firmware_packager import (
    FirmwareVersion,
    FirmwareManifest,
    generate_version_file,
    generate_board_file,
    compute_checksums,
    generate_checksum_file,
    validate_manifest,
    package_firmware,
    extract_firmware,
    verify_firmware,
    main,
    _load_manifest,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def version():
    return FirmwareVersion(major=9, minor=0, patch=1, revision=1234)


@pytest.fixture
def sample_files(tmp_path):
    """Create sample kernel and rootfs files for testing."""
    kernel = tmp_path / "zImage"
    kernel.write_bytes(b"\x00" * 64 + b"KERNEL_DATA")
    rootfs = tmp_path / "root.cramfs"
    rootfs.write_bytes(b"\x00" * 32 + b"ROOTFS_DATA")
    return {"kernel": str(kernel), "rootfs": str(rootfs)}


@pytest.fixture
def manifest(version, sample_files):
    return FirmwareManifest(
        version=version,
        board_type="fab4",
        kernel_path=sample_files["kernel"],
        rootfs_path=sample_files["rootfs"],
    )


@pytest.fixture
def manifest_with_extras(manifest, tmp_path):
    extra = tmp_path / "extra.conf"
    extra.write_text("config=value\n")
    manifest.extra_files = {"extra.conf": str(extra)}
    return manifest


# ---------------------------------------------------------------------------
# FirmwareVersion
# ---------------------------------------------------------------------------

class TestFirmwareVersion:

    def test_str_format(self, version):
        assert str(version) == "9.0.1_r1234"

    def test_str_format_zeros(self):
        v = FirmwareVersion(major=0, minor=0, patch=0, revision=0)
        assert str(v) == "0.0.0_r0"

    def test_str_format_large(self):
        v = FirmwareVersion(major=10, minor=20, patch=30, revision=99999)
        assert str(v) == "10.20.30_r99999"

    def test_fields(self, version):
        assert version.major == 9
        assert version.minor == 0
        assert version.patch == 1
        assert version.revision == 1234


# ---------------------------------------------------------------------------
# generate_version_file
# ---------------------------------------------------------------------------

class TestGenerateVersionFile:

    def test_content(self, version):
        content = generate_version_file(version)
        assert "9.0.1" in content
        assert "r1234" in content

    def test_two_lines(self, version):
        content = generate_version_file(version)
        lines = content.strip().splitlines()
        assert len(lines) == 2
        assert lines[0] == "9.0.1"
        assert lines[1] == "r1234"

    def test_ends_with_newline(self, version):
        content = generate_version_file(version)
        assert content.endswith("\n")


# ---------------------------------------------------------------------------
# generate_board_file
# ---------------------------------------------------------------------------

class TestGenerateBoardFile:

    def test_content(self):
        content = generate_board_file("fab4")
        assert content.strip() == "fab4"

    def test_ends_with_newline(self):
        content = generate_board_file("fab4")
        assert content.endswith("\n")

    def test_custom_board(self):
        content = generate_board_file("custom_board_v2")
        assert "custom_board_v2" in content


# ---------------------------------------------------------------------------
# compute_checksums
# ---------------------------------------------------------------------------

class TestComputeChecksums:

    def test_single_file(self, tmp_path):
        f = tmp_path / "test.bin"
        data = b"hello world"
        f.write_bytes(data)
        checksums = compute_checksums([str(f)])
        expected = hashlib.md5(data).hexdigest()
        assert checksums["test.bin"] == expected

    def test_multiple_files(self, tmp_path):
        f1 = tmp_path / "a.bin"
        f2 = tmp_path / "b.bin"
        f1.write_bytes(b"aaa")
        f2.write_bytes(b"bbb")
        checksums = compute_checksums([str(f1), str(f2)])
        assert len(checksums) == 2
        assert "a.bin" in checksums
        assert "b.bin" in checksums

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            compute_checksums([str(tmp_path / "nonexistent.bin")])

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.bin"
        f.write_bytes(b"")
        checksums = compute_checksums([str(f)])
        expected = hashlib.md5(b"").hexdigest()
        assert checksums["empty.bin"] == expected

    def test_empty_list(self):
        checksums = compute_checksums([])
        assert checksums == {}


# ---------------------------------------------------------------------------
# generate_checksum_file
# ---------------------------------------------------------------------------

class TestGenerateChecksumFile:

    def test_format(self):
        checksums = {"zImage": "abc123", "root.cramfs": "def456"}
        content = generate_checksum_file(checksums)
        lines = content.strip().splitlines()
        assert len(lines) == 2
        # Sorted by filename
        assert lines[0] == "def456  root.cramfs"
        assert lines[1] == "abc123  zImage"

    def test_ends_with_newline(self):
        content = generate_checksum_file({"f": "hash"})
        assert content.endswith("\n")

    def test_empty(self):
        content = generate_checksum_file({})
        assert content == "\n"


# ---------------------------------------------------------------------------
# validate_manifest
# ---------------------------------------------------------------------------

class TestValidateManifest:

    def test_valid(self, manifest):
        # Should not raise
        validate_manifest(manifest)

    def test_missing_kernel(self, version, tmp_path):
        rootfs = tmp_path / "root.cramfs"
        rootfs.write_bytes(b"data")
        m = FirmwareManifest(
            version=version,
            board_type="fab4",
            kernel_path=str(tmp_path / "nonexistent"),
            rootfs_path=str(rootfs),
        )
        with pytest.raises(ValueError, match="Kernel file not found"):
            validate_manifest(m)

    def test_missing_rootfs(self, version, tmp_path):
        kernel = tmp_path / "zImage"
        kernel.write_bytes(b"data")
        m = FirmwareManifest(
            version=version,
            board_type="fab4",
            kernel_path=str(kernel),
            rootfs_path=str(tmp_path / "nonexistent"),
        )
        with pytest.raises(ValueError, match="Root filesystem not found"):
            validate_manifest(m)

    def test_empty_board_type(self, version, sample_files):
        m = FirmwareManifest(
            version=version,
            board_type="",
            kernel_path=sample_files["kernel"],
            rootfs_path=sample_files["rootfs"],
        )
        with pytest.raises(ValueError, match="board_type must not be empty"):
            validate_manifest(m)

    def test_empty_kernel_path(self, version, sample_files):
        m = FirmwareManifest(
            version=version,
            board_type="fab4",
            kernel_path="",
            rootfs_path=sample_files["rootfs"],
        )
        with pytest.raises(ValueError, match="kernel_path must not be empty"):
            validate_manifest(m)

    def test_empty_rootfs_path(self, version, sample_files):
        m = FirmwareManifest(
            version=version,
            board_type="fab4",
            kernel_path=sample_files["kernel"],
            rootfs_path="",
        )
        with pytest.raises(ValueError, match="rootfs_path must not be empty"):
            validate_manifest(m)

    def test_missing_extra_file(self, manifest):
        manifest.extra_files = {"missing.conf": "/no/such/file"}
        with pytest.raises(ValueError, match="Extra file"):
            validate_manifest(manifest)

    def test_multiple_errors(self, version):
        m = FirmwareManifest(
            version=version,
            board_type="",
            kernel_path="",
            rootfs_path="",
        )
        with pytest.raises(ValueError) as exc_info:
            validate_manifest(m)
        msg = str(exc_info.value)
        assert "board_type" in msg
        assert "kernel_path" in msg
        assert "rootfs_path" in msg


# ---------------------------------------------------------------------------
# package_firmware
# ---------------------------------------------------------------------------

class TestPackageFirmware:

    def test_creates_file(self, manifest, tmp_path):
        out = str(tmp_path / "output" / "firmware.bin")
        result = package_firmware(manifest, out)
        assert result.endswith("firmware.bin")
        from pathlib import Path
        assert Path(result).exists()

    def test_is_valid_zip(self, manifest, tmp_path):
        out = str(tmp_path / "firmware.bin")
        package_firmware(manifest, out)
        assert zipfile.is_zipfile(out)

    def test_contains_required_entries(self, manifest, tmp_path):
        out = str(tmp_path / "firmware.bin")
        package_firmware(manifest, out)
        with zipfile.ZipFile(out) as zf:
            names = set(zf.namelist())
        assert "zImage" in names
        assert "root.cramfs" in names
        assert "jive.version" in names
        assert "board.version" in names
        assert "upgrade.md5" in names

    def test_contains_extra_files(self, manifest_with_extras, tmp_path):
        out = str(tmp_path / "firmware.bin")
        package_firmware(manifest_with_extras, out)
        with zipfile.ZipFile(out) as zf:
            names = set(zf.namelist())
        assert "extra.conf" in names

    def test_version_content(self, manifest, tmp_path):
        out = str(tmp_path / "firmware.bin")
        package_firmware(manifest, out)
        with zipfile.ZipFile(out) as zf:
            content = zf.read("jive.version").decode("utf-8")
        assert "9.0.1" in content
        assert "r1234" in content

    def test_board_content(self, manifest, tmp_path):
        out = str(tmp_path / "firmware.bin")
        package_firmware(manifest, out)
        with zipfile.ZipFile(out) as zf:
            content = zf.read("board.version").decode("utf-8")
        assert "fab4" in content

    def test_invalid_manifest_raises(self, version, tmp_path):
        m = FirmwareManifest(
            version=version, board_type="fab4",
            kernel_path="/nonexistent", rootfs_path="/nonexistent",
        )
        with pytest.raises(ValueError):
            package_firmware(m, str(tmp_path / "out.bin"))


# ---------------------------------------------------------------------------
# extract_firmware
# ---------------------------------------------------------------------------

class TestExtractFirmware:

    def test_extracts_all_files(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)
        out_dir = str(tmp_path / "extracted")
        result = extract_firmware(bin_path, out_dir)
        assert "zImage" in result
        assert "root.cramfs" in result
        assert "jive.version" in result
        assert "board.version" in result
        assert "upgrade.md5" in result

    def test_extracted_files_exist(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)
        out_dir = str(tmp_path / "extracted")
        result = extract_firmware(bin_path, out_dir)
        from pathlib import Path
        for path in result.values():
            assert Path(path).exists()

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            extract_firmware(str(tmp_path / "nope.bin"), str(tmp_path / "out"))

    def test_invalid_zip(self, tmp_path):
        bad = tmp_path / "bad.bin"
        bad.write_bytes(b"this is not a zip file")
        with pytest.raises(ValueError, match="Not a valid ZIP"):
            extract_firmware(str(bad), str(tmp_path / "out"))

    def test_missing_required_entries(self, tmp_path):
        # Create ZIP with only one file
        incomplete = tmp_path / "incomplete.bin"
        with zipfile.ZipFile(str(incomplete), "w") as zf:
            zf.writestr("zImage", b"kernel")
        with pytest.raises(ValueError, match="missing required entries"):
            extract_firmware(str(incomplete), str(tmp_path / "out"))


# ---------------------------------------------------------------------------
# verify_firmware
# ---------------------------------------------------------------------------

class TestVerifyFirmware:

    def test_valid_firmware(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)
        assert verify_firmware(bin_path) is True

    def test_file_not_found(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            verify_firmware(str(tmp_path / "nope.bin"))

    def test_invalid_zip(self, tmp_path):
        bad = tmp_path / "bad.bin"
        bad.write_bytes(b"not a zip")
        with pytest.raises(ValueError, match="Not a valid ZIP"):
            verify_firmware(str(bad))

    def test_missing_md5(self, tmp_path):
        archive = tmp_path / "no_md5.bin"
        with zipfile.ZipFile(str(archive), "w") as zf:
            zf.writestr("zImage", b"kernel")
        with pytest.raises(ValueError, match="missing upgrade.md5"):
            verify_firmware(str(archive))

    def test_checksum_mismatch(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)

        # Tamper with the archive: modify zImage content
        tampered = tmp_path / "tampered.bin"
        with zipfile.ZipFile(bin_path, "r") as zf_in:
            with zipfile.ZipFile(str(tampered), "w") as zf_out:
                for item in zf_in.namelist():
                    data = zf_in.read(item)
                    if item == "zImage":
                        data = b"TAMPERED_KERNEL_DATA"
                    zf_out.writestr(item, data)

        with pytest.raises(ValueError, match="Checksum mismatch"):
            verify_firmware(str(tampered))

    def test_file_in_md5_not_in_archive(self, tmp_path):
        archive = tmp_path / "phantom.bin"
        md5_content = "abc123  phantom_file.bin\n"
        with zipfile.ZipFile(str(archive), "w") as zf:
            zf.writestr("upgrade.md5", md5_content)
        with pytest.raises(ValueError, match="not found in archive"):
            verify_firmware(str(archive))


# ---------------------------------------------------------------------------
# Round-trip: pack -> extract -> verify
# ---------------------------------------------------------------------------

class TestRoundTrip:

    def test_full_round_trip(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)

        # Verify
        assert verify_firmware(bin_path) is True

        # Extract
        out_dir = str(tmp_path / "extracted")
        extracted = extract_firmware(bin_path, out_dir)

        # Check kernel content matches original
        from pathlib import Path
        original_kernel = Path(manifest.kernel_path).read_bytes()
        extracted_kernel = Path(extracted["zImage"]).read_bytes()
        assert original_kernel == extracted_kernel

        # Check rootfs content matches original
        original_rootfs = Path(manifest.rootfs_path).read_bytes()
        extracted_rootfs = Path(extracted["root.cramfs"]).read_bytes()
        assert original_rootfs == extracted_rootfs

    def test_round_trip_with_extras(self, manifest_with_extras, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest_with_extras, bin_path)
        assert verify_firmware(bin_path) is True

        out_dir = str(tmp_path / "extracted")
        extracted = extract_firmware(bin_path, out_dir)
        assert "extra.conf" in extracted

        from pathlib import Path
        content = Path(extracted["extra.conf"]).read_text()
        assert "config=value" in content


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

class TestCLI:

    def test_no_command(self):
        assert main([]) == 1

    def test_pack_command(self, manifest, tmp_path):
        # Write manifest JSON
        manifest_json = tmp_path / "manifest.json"
        manifest_json.write_text(json.dumps({
            "version": {
                "major": manifest.version.major,
                "minor": manifest.version.minor,
                "patch": manifest.version.patch,
                "revision": manifest.version.revision,
            },
            "board_type": manifest.board_type,
            "kernel_path": manifest.kernel_path,
            "rootfs_path": manifest.rootfs_path,
        }))
        out = str(tmp_path / "cli_output.bin")
        result = main(["pack", "--manifest", str(manifest_json), "-o", out])
        assert result == 0
        from pathlib import Path
        assert Path(out).exists()

    def test_extract_command(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)
        out_dir = str(tmp_path / "cli_extract")
        result = main(["extract", "--bin", bin_path, "-o", out_dir])
        assert result == 0

    def test_verify_command_pass(self, manifest, tmp_path):
        bin_path = str(tmp_path / "firmware.bin")
        package_firmware(manifest, bin_path)
        result = main(["verify", "--bin", bin_path])
        assert result == 0

    def test_verify_command_fail(self, tmp_path):
        bad = tmp_path / "bad.bin"
        bad.write_bytes(b"not a zip")
        result = main(["verify", "--bin", str(bad)])
        assert result == 1


# ---------------------------------------------------------------------------
# _load_manifest
# ---------------------------------------------------------------------------

class TestLoadManifest:

    def test_loads_valid(self, tmp_path):
        data = {
            "version": {"major": 1, "minor": 2, "patch": 3, "revision": 100},
            "board_type": "fab4",
            "kernel_path": "/some/path",
            "rootfs_path": "/some/other",
            "extra_files": {"a.txt": "/path/a"},
        }
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps(data))
        m = _load_manifest(str(f))
        assert str(m.version) == "1.2.3_r100"
        assert m.board_type == "fab4"
        assert m.extra_files == {"a.txt": "/path/a"}

    def test_loads_without_extras(self, tmp_path):
        data = {
            "version": {"major": 1, "minor": 0, "patch": 0, "revision": 1},
            "board_type": "fab4",
            "kernel_path": "/k",
            "rootfs_path": "/r",
        }
        f = tmp_path / "manifest.json"
        f.write_text(json.dumps(data))
        m = _load_manifest(str(f))
        assert m.extra_files == {}
