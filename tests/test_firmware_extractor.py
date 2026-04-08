"""Tests for tools.firmware_extractor module.

Tests cover:
- extract_firmware_bin (mock .bin ZIP with expected structure)
- analyze_rootfs (mock rootfs directory tree)
- find_binary_blobs (mock .so and .bin files)
- extract_partition_layout (fstab parsing and defaults)
- compare_firmware_versions (old vs new mock dirs)
- format_firmware_analysis
- generate_blob_hashes (SHA256 verification)
"""

import hashlib
import os
import zipfile

import pytest

from tools.firmware_extractor import (
    COMMUNITY_FIRMWARE_URL,
    FirmwareContents,
    PartitionLayout,
    analyze_rootfs,
    compare_firmware_versions,
    extract_firmware_bin,
    extract_partition_layout,
    find_binary_blobs,
    format_firmware_analysis,
    generate_blob_hashes,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def mock_firmware_bin(tmp_path):
    """Create a mock .bin firmware ZIP archive."""
    bin_path = tmp_path / "firmware.bin"
    with zipfile.ZipFile(str(bin_path), "w") as zf:
        zf.writestr("zImage", b"\x00" * 64 + b"KERNEL")
        zf.writestr("root.cramfs", b"\x00" * 32 + b"ROOTFS")
        zf.writestr("jive.version", "7.8.0\nr1234\n")
        zf.writestr("board.version", "fab4\n")
        zf.writestr("upgrade.md5", "abc123  zImage\ndef456  root.cramfs\n")
    return str(bin_path)


@pytest.fixture
def mock_rootfs(tmp_path):
    """Create a mock rootfs directory tree."""
    root = tmp_path / "rootfs"
    root.mkdir()

    # etc directory
    etc = root / "etc"
    etc.mkdir()
    (etc / "hostname.conf").write_text("squeezebox\n")
    (etc / "network.cfg").write_text("dhcp=yes\n")

    # etc/init.d
    initd = etc / "init.d"
    initd.mkdir()
    (initd / "networking").write_bytes(b"#!/bin/sh\n# networking init\n")
    (initd / "squeezeplay").write_bytes(b"#!/bin/sh\n# squeezeplay init\n")

    # lib/firmware/mrvl
    mrvl = root / "lib" / "firmware" / "mrvl"
    mrvl.mkdir(parents=True)
    (mrvl / "sd8686.bin").write_bytes(b"\xfe" * 20000)
    (mrvl / "helper_sd.bin").write_bytes(b"\xab" * 15000)

    # usr/lib
    usrlib = root / "usr" / "lib" / "lua" / "5.1"
    usrlib.mkdir(parents=True)
    (usrlib / "fab4_bsp.so").write_bytes(b"\xcd" * 25000)

    # A regular shared library (not proprietary)
    libdir = root / "usr" / "lib"
    (libdir / "libpthread.so").write_bytes(b"\x00" * 5000)

    # usr/bin
    usrbin = root / "usr" / "bin"
    usrbin.mkdir(parents=True)
    (usrbin / "squeezeplay").write_bytes(b"binary")

    return str(root)


@pytest.fixture
def sample_contents():
    return FirmwareContents(
        version="7.8.0",
        kernel_path="/tmp/zImage",
        rootfs_path="/tmp/root.cramfs",
        version_file="/tmp/jive.version",
        board_file="/tmp/board.version",
        checksum_file="/tmp/upgrade.md5",
        extra_files=[],
    )


# ---------------------------------------------------------------------------
# COMMUNITY_FIRMWARE_URL
# ---------------------------------------------------------------------------

class TestConstants:

    def test_url_is_sourceforge(self):
        assert "sourceforge.net" in COMMUNITY_FIRMWARE_URL
        assert "squeezeos" in COMMUNITY_FIRMWARE_URL


# ---------------------------------------------------------------------------
# FirmwareContents dataclass
# ---------------------------------------------------------------------------

class TestFirmwareContents:

    def test_creation(self, sample_contents):
        assert sample_contents.version == "7.8.0"
        assert sample_contents.extra_files == []

    def test_with_extras(self):
        fc = FirmwareContents(
            version="1.0",
            kernel_path="/k",
            rootfs_path="/r",
            version_file="/v",
            board_file="/b",
            checksum_file="/c",
            extra_files=["/extra1", "/extra2"],
        )
        assert len(fc.extra_files) == 2


# ---------------------------------------------------------------------------
# PartitionLayout dataclass
# ---------------------------------------------------------------------------

class TestPartitionLayout:

    def test_creation(self):
        p = PartitionLayout("/dev/mtd0", "/", "cramfs", "ro", 0, 0)
        assert p.device == "/dev/mtd0"
        assert p.mount_point == "/"
        assert p.fs_type == "cramfs"

    def test_defaults(self):
        p = PartitionLayout("/dev/sda1", "/mnt", "ext4", "rw")
        assert p.dump == 0
        assert p.fsck_pass == 0


# ---------------------------------------------------------------------------
# extract_firmware_bin
# ---------------------------------------------------------------------------

class TestExtractFirmwareBin:

    def test_extracts_all_files(self, mock_firmware_bin, tmp_path):
        outdir = tmp_path / "extracted"
        result = extract_firmware_bin(mock_firmware_bin, str(outdir))
        assert os.path.exists(result.kernel_path)
        assert os.path.exists(result.rootfs_path)
        assert os.path.exists(result.version_file)
        assert os.path.exists(result.board_file)
        assert os.path.exists(result.checksum_file)

    def test_parses_version(self, mock_firmware_bin, tmp_path):
        outdir = tmp_path / "extracted"
        result = extract_firmware_bin(mock_firmware_bin, str(outdir))
        assert result.version == "7.8.0"

    def test_no_extra_files(self, mock_firmware_bin, tmp_path):
        outdir = tmp_path / "extracted"
        result = extract_firmware_bin(mock_firmware_bin, str(outdir))
        assert result.extra_files == []

    def test_with_extra_files(self, tmp_path):
        bin_path = tmp_path / "firmware_extras.bin"
        with zipfile.ZipFile(str(bin_path), "w") as zf:
            zf.writestr("zImage", b"kernel")
            zf.writestr("root.cramfs", b"rootfs")
            zf.writestr("jive.version", "1.0\nr1\n")
            zf.writestr("board.version", "fab4\n")
            zf.writestr("upgrade.md5", "checksums\n")
            zf.writestr("bonus.txt", "extra content")
        outdir = tmp_path / "extracted"
        result = extract_firmware_bin(str(bin_path), str(outdir))
        assert len(result.extra_files) == 1

    def test_nonexistent_file_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            extract_firmware_bin("/nonexistent.bin", str(tmp_path))

    def test_invalid_zip_raises(self, tmp_path):
        bad = tmp_path / "bad.bin"
        bad.write_bytes(b"not a zip")
        with pytest.raises(ValueError, match="Not a valid ZIP"):
            extract_firmware_bin(str(bad), str(tmp_path / "out"))

    def test_missing_required_entries_raises(self, tmp_path):
        incomplete = tmp_path / "incomplete.bin"
        with zipfile.ZipFile(str(incomplete), "w") as zf:
            zf.writestr("zImage", b"kernel")
        with pytest.raises(ValueError, match="missing required"):
            extract_firmware_bin(str(incomplete), str(tmp_path / "out"))


# ---------------------------------------------------------------------------
# analyze_rootfs
# ---------------------------------------------------------------------------

class TestAnalyzeRootfs:

    def test_total_size(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        assert result["total_size_mb"] > 0

    def test_file_count(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        assert result["file_count"] >= 8  # at least the files we created

    def test_binary_blobs_found(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        blob_names = [os.path.basename(p) for p, _, _ in result["binary_blobs"]]
        assert "sd8686.bin" in blob_names
        assert "helper_sd.bin" in blob_names
        assert "fab4_bsp.so" in blob_names

    def test_init_scripts_found(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        assert "networking" in result["init_scripts"]
        assert "squeezeplay" in result["init_scripts"]

    def test_config_files_found(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        config_basenames = [os.path.basename(p) for p in result["config_files"]]
        assert "hostname.conf" in config_basenames
        assert "network.cfg" in config_basenames

    def test_libraries_found(self, mock_rootfs):
        result = analyze_rootfs(mock_rootfs)
        lib_names = [os.path.basename(p) for p, _ in result["libraries"]]
        assert "fab4_bsp.so" in lib_names

    def test_nonexistent_raises(self):
        with pytest.raises(FileNotFoundError):
            analyze_rootfs("/nonexistent/rootfs")

    def test_empty_rootfs(self, tmp_path):
        empty = tmp_path / "empty_rootfs"
        empty.mkdir()
        result = analyze_rootfs(str(empty))
        assert result["file_count"] == 0
        assert result["total_size_mb"] == 0.0


# ---------------------------------------------------------------------------
# find_binary_blobs
# ---------------------------------------------------------------------------

class TestFindBinaryBlobs:

    def test_finds_known_blobs(self, mock_rootfs):
        blobs = find_binary_blobs(mock_rootfs)
        names = [os.path.basename(b["path"]) for b in blobs]
        assert "sd8686.bin" in names
        assert "helper_sd.bin" in names
        assert "fab4_bsp.so" in names

    def test_blob_has_sha256(self, mock_rootfs):
        blobs = find_binary_blobs(mock_rootfs)
        for blob in blobs:
            assert len(blob["sha256"]) == 64  # SHA256 hex digest length

    def test_blob_has_description(self, mock_rootfs):
        blobs = find_binary_blobs(mock_rootfs)
        sd_blob = [b for b in blobs if "sd8686" in b["path"]][0]
        assert "WiFi" in sd_blob["description"]

    def test_blob_has_size(self, mock_rootfs):
        blobs = find_binary_blobs(mock_rootfs)
        for blob in blobs:
            assert blob["size_bytes"] > 0

    def test_ignores_small_files(self, tmp_path):
        root = tmp_path / "rootfs"
        root.mkdir()
        (root / "tiny.bin").write_bytes(b"\x00" * 100)  # < 10 KB
        blobs = find_binary_blobs(str(root))
        assert len(blobs) == 0

    def test_finds_large_unknown_blob(self, tmp_path):
        root = tmp_path / "rootfs"
        root.mkdir()
        (root / "mystery.so").write_bytes(b"\xff" * 20000)
        blobs = find_binary_blobs(str(root))
        assert len(blobs) == 1
        assert "Possible proprietary" in blobs[0]["description"]

    def test_nonexistent_raises(self):
        with pytest.raises(FileNotFoundError):
            find_binary_blobs("/nonexistent/rootfs")


# ---------------------------------------------------------------------------
# extract_partition_layout
# ---------------------------------------------------------------------------

class TestExtractPartitionLayout:

    def test_default_layout(self, tmp_path):
        root = tmp_path / "rootfs"
        root.mkdir()
        partitions = extract_partition_layout(str(root))
        assert len(partitions) >= 3
        devices = [p.device for p in partitions]
        assert "/dev/mtdblock2" in devices

    def test_from_fstab(self, tmp_path):
        root = tmp_path / "rootfs"
        etc = root / "etc"
        etc.mkdir(parents=True)
        (etc / "fstab").write_text(
            "# comment\n"
            "/dev/mtd0 / cramfs ro 0 0\n"
            "tmpfs /tmp tmpfs defaults 0 0\n"
        )
        partitions = extract_partition_layout(str(root))
        assert len(partitions) == 2
        assert partitions[0].device == "/dev/mtd0"
        assert partitions[0].fs_type == "cramfs"

    def test_fstab_with_comments(self, tmp_path):
        root = tmp_path / "rootfs"
        etc = root / "etc"
        etc.mkdir(parents=True)
        (etc / "fstab").write_text(
            "# This is a comment\n"
            "\n"
            "/dev/sda1 /boot ext4 defaults 0 1\n"
        )
        partitions = extract_partition_layout(str(root))
        assert len(partitions) == 1

    def test_fstab_empty(self, tmp_path):
        root = tmp_path / "rootfs"
        etc = root / "etc"
        etc.mkdir(parents=True)
        (etc / "fstab").write_text("")
        partitions = extract_partition_layout(str(root))
        assert len(partitions) == 0


# ---------------------------------------------------------------------------
# compare_firmware_versions
# ---------------------------------------------------------------------------

class TestCompareFirmwareVersions:

    def test_added_files(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        (old / "existing.txt").write_text("data")
        new = tmp_path / "new"
        new.mkdir()
        (new / "existing.txt").write_text("data")
        (new / "added.txt").write_text("new file")
        result = compare_firmware_versions(str(old), str(new))
        assert "added.txt" in result["added"]

    def test_removed_files(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        (old / "removed.txt").write_text("gone")
        (old / "kept.txt").write_text("data")
        new = tmp_path / "new"
        new.mkdir()
        (new / "kept.txt").write_text("data")
        result = compare_firmware_versions(str(old), str(new))
        assert "removed.txt" in result["removed"]

    def test_changed_files(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        (old / "file.txt").write_text("version 1")
        new = tmp_path / "new"
        new.mkdir()
        (new / "file.txt").write_text("version 2")
        result = compare_firmware_versions(str(old), str(new))
        assert "file.txt" in result["changed"]

    def test_no_changes(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        (old / "file.txt").write_text("same")
        new = tmp_path / "new"
        new.mkdir()
        (new / "file.txt").write_text("same")
        result = compare_firmware_versions(str(old), str(new))
        assert result["added"] == []
        assert result["removed"] == []
        assert result["changed"] == []
        assert result["size_diff"] == 0

    def test_size_diff(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        (old / "file.txt").write_bytes(b"x" * 100)
        new = tmp_path / "new"
        new.mkdir()
        (new / "file.txt").write_bytes(b"x" * 200)
        result = compare_firmware_versions(str(old), str(new))
        assert result["size_diff"] == 100

    def test_empty_directories(self, tmp_path):
        old = tmp_path / "old"
        old.mkdir()
        new = tmp_path / "new"
        new.mkdir()
        result = compare_firmware_versions(str(old), str(new))
        assert result["added"] == []
        assert result["removed"] == []
        assert result["size_diff"] == 0


# ---------------------------------------------------------------------------
# format_firmware_analysis
# ---------------------------------------------------------------------------

class TestFormatFirmwareAnalysis:

    def test_contains_version(self, sample_contents):
        analysis = {
            "total_size_mb": 18.5,
            "file_count": 1500,
            "binary_blobs": [],
            "init_scripts": [],
            "config_files": [],
            "libraries": [],
        }
        report = format_firmware_analysis(sample_contents, analysis)
        assert "7.8.0" in report

    def test_contains_header(self, sample_contents):
        analysis = {
            "total_size_mb": 0,
            "file_count": 0,
            "binary_blobs": [],
            "init_scripts": [],
            "config_files": [],
            "libraries": [],
        }
        report = format_firmware_analysis(sample_contents, analysis)
        assert "FIRMWARE ANALYSIS REPORT" in report

    def test_contains_blobs(self, sample_contents):
        analysis = {
            "total_size_mb": 1.0,
            "file_count": 10,
            "binary_blobs": [
                ("lib/firmware/sd8686.bin", 150000, "a" * 64),
            ],
            "init_scripts": [],
            "config_files": [],
            "libraries": [],
        }
        report = format_firmware_analysis(sample_contents, analysis)
        assert "sd8686.bin" in report

    def test_contains_init_scripts(self, sample_contents):
        analysis = {
            "total_size_mb": 1.0,
            "file_count": 5,
            "binary_blobs": [],
            "init_scripts": ["networking", "squeezeplay"],
            "config_files": [],
            "libraries": [],
        }
        report = format_firmware_analysis(sample_contents, analysis)
        assert "networking" in report
        assert "squeezeplay" in report


# ---------------------------------------------------------------------------
# generate_blob_hashes
# ---------------------------------------------------------------------------

class TestGenerateBlobHashes:

    def test_computes_sha256(self, mock_rootfs):
        hashes = generate_blob_hashes(mock_rootfs)
        assert "sd8686.bin" in hashes
        assert len(hashes["sd8686.bin"]) == 64

    def test_correct_hash(self, tmp_path):
        root = tmp_path / "rootfs"
        root.mkdir()
        data = b"\xfe" * 20000
        (root / "sd8686.bin").write_bytes(data)
        expected = hashlib.sha256(data).hexdigest()
        hashes = generate_blob_hashes(str(root))
        assert hashes["sd8686.bin"] == expected

    def test_multiple_blobs(self, mock_rootfs):
        hashes = generate_blob_hashes(mock_rootfs)
        assert "sd8686.bin" in hashes
        assert "helper_sd.bin" in hashes
        assert "fab4_bsp.so" in hashes

    def test_empty_rootfs(self, tmp_path):
        root = tmp_path / "empty"
        root.mkdir()
        hashes = generate_blob_hashes(str(root))
        assert hashes == {}
