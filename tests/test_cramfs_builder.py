"""Tests for tools.cramfs_builder module.

Tests cover:
- CramFSImage and RootFSEntry dataclass creation
- build_rootfs_tree creates correct directory structures
- measure_directory_size accurately measures files
- check_space_budget fits/exceeds/edge cases
- generate_package_rootfs creates correct entries
- format_image_report produces human-readable output
- check_cramfs_tools_available (mocked shutil.which)
- create_cramfs_image with mocked subprocess
- verify_cramfs_image with mock files
- extract_cramfs_image with mocked subprocess
"""

import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

from tools.cramfs_builder import (
    CramFSImage,
    RootFSEntry,
    build_rootfs_tree,
    check_cramfs_tools_available,
    check_space_budget,
    create_cramfs_image,
    extract_cramfs_image,
    format_image_report,
    generate_package_rootfs,
    measure_directory_size,
    verify_cramfs_image,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def sample_image():
    return CramFSImage(
        path="/tmp/test.cramfs",
        size_bytes=1024 * 1024 * 5,  # 5 MB
        file_count=42,
        created_at=datetime(2024, 6, 15, 12, 0, 0),
    )


@pytest.fixture
def sample_entries():
    return [
        RootFSEntry(path="usr/bin", content=None, mode=0o755, is_dir=True),
        RootFSEntry(path="etc", content=None, mode=0o755, is_dir=True),
        RootFSEntry(
            path="usr/bin/hello",
            content=b"#!/bin/sh\necho hello\n",
            mode=0o755,
            is_dir=False,
        ),
        RootFSEntry(
            path="etc/hello.conf",
            content=b"key=value\n",
            mode=0o644,
            is_dir=False,
        ),
    ]


# ---------------------------------------------------------------------------
# CramFSImage dataclass
# ---------------------------------------------------------------------------

class TestCramFSImage:

    def test_creation(self, sample_image):
        assert sample_image.path == "/tmp/test.cramfs"
        assert sample_image.size_bytes == 5 * 1024 * 1024
        assert sample_image.file_count == 42
        assert sample_image.created_at == datetime(2024, 6, 15, 12, 0, 0)

    def test_zero_size(self):
        img = CramFSImage(path="/x", size_bytes=0, file_count=0,
                          created_at=datetime.now())
        assert img.size_bytes == 0
        assert img.file_count == 0

    def test_large_size(self):
        img = CramFSImage(path="/x", size_bytes=100 * 1024 * 1024,
                          file_count=10000, created_at=datetime.now())
        assert img.size_bytes == 100 * 1024 * 1024


# ---------------------------------------------------------------------------
# RootFSEntry dataclass
# ---------------------------------------------------------------------------

class TestRootFSEntry:

    def test_directory_entry(self):
        entry = RootFSEntry(path="usr/bin", content=None, mode=0o755, is_dir=True)
        assert entry.is_dir is True
        assert entry.content is None
        assert entry.mode == 0o755

    def test_file_entry(self):
        entry = RootFSEntry(path="usr/bin/x", content=b"data", mode=0o755, is_dir=False)
        assert entry.is_dir is False
        assert entry.content == b"data"

    def test_file_with_none_content(self):
        entry = RootFSEntry(path="empty", content=None, mode=0o644, is_dir=False)
        assert entry.content is None
        assert entry.is_dir is False


# ---------------------------------------------------------------------------
# build_rootfs_tree
# ---------------------------------------------------------------------------

class TestBuildRootfsTree:

    def test_creates_directories(self, tmp_path, sample_entries):
        build_rootfs_tree(sample_entries, str(tmp_path / "root"))
        assert (tmp_path / "root" / "usr" / "bin").is_dir()
        assert (tmp_path / "root" / "etc").is_dir()

    def test_creates_files(self, tmp_path, sample_entries):
        build_rootfs_tree(sample_entries, str(tmp_path / "root"))
        hello = tmp_path / "root" / "usr" / "bin" / "hello"
        assert hello.exists()
        assert hello.read_bytes() == b"#!/bin/sh\necho hello\n"

    def test_creates_config_file(self, tmp_path, sample_entries):
        build_rootfs_tree(sample_entries, str(tmp_path / "root"))
        conf = tmp_path / "root" / "etc" / "hello.conf"
        assert conf.read_bytes() == b"key=value\n"

    def test_empty_entries(self, tmp_path):
        result = build_rootfs_tree([], str(tmp_path / "empty"))
        assert os.path.isdir(result)

    def test_empty_output_dir_raises(self):
        with pytest.raises(ValueError, match="output_dir must not be empty"):
            build_rootfs_tree([], "")

    def test_nested_directories(self, tmp_path):
        entries = [
            RootFSEntry("a/b/c/d", None, 0o755, True),
            RootFSEntry("a/b/c/d/file.txt", b"nested", 0o644, False),
        ]
        build_rootfs_tree(entries, str(tmp_path / "root"))
        assert (tmp_path / "root" / "a" / "b" / "c" / "d" / "file.txt").read_bytes() == b"nested"

    def test_file_none_content_creates_empty(self, tmp_path):
        entries = [
            RootFSEntry("empty_file", None, 0o644, False),
        ]
        build_rootfs_tree(entries, str(tmp_path / "root"))
        f = tmp_path / "root" / "empty_file"
        assert f.exists()
        assert f.read_bytes() == b""

    def test_returns_absolute_path(self, tmp_path):
        result = build_rootfs_tree([], str(tmp_path / "root"))
        assert os.path.isabs(result)


# ---------------------------------------------------------------------------
# measure_directory_size
# ---------------------------------------------------------------------------

class TestMeasureDirectorySize:

    def test_single_file(self, tmp_path):
        (tmp_path / "file.txt").write_bytes(b"x" * 100)
        result = measure_directory_size(str(tmp_path))
        assert result["total_bytes"] == 100
        assert result["file_count"] == 1

    def test_multiple_files(self, tmp_path):
        (tmp_path / "a.txt").write_bytes(b"a" * 50)
        (tmp_path / "b.txt").write_bytes(b"b" * 150)
        result = measure_directory_size(str(tmp_path))
        assert result["total_bytes"] == 200
        assert result["file_count"] == 2

    def test_nested_files(self, tmp_path):
        sub = tmp_path / "sub"
        sub.mkdir()
        (sub / "file.bin").write_bytes(b"\x00" * 1024)
        result = measure_directory_size(str(tmp_path))
        assert result["total_bytes"] == 1024
        assert result["file_count"] == 1

    def test_empty_directory(self, tmp_path):
        result = measure_directory_size(str(tmp_path))
        assert result["total_bytes"] == 0
        assert result["file_count"] == 0
        assert result["largest_files"] == []

    def test_largest_files_ordering(self, tmp_path):
        (tmp_path / "small.txt").write_bytes(b"x" * 10)
        (tmp_path / "medium.txt").write_bytes(b"x" * 100)
        (tmp_path / "large.txt").write_bytes(b"x" * 1000)
        result = measure_directory_size(str(tmp_path))
        sizes = [s for _, s in result["largest_files"]]
        assert sizes == sorted(sizes, reverse=True)

    def test_largest_files_capped_at_10(self, tmp_path):
        for i in range(15):
            (tmp_path / f"file_{i}.txt").write_bytes(b"x" * (i + 1))
        result = measure_directory_size(str(tmp_path))
        assert len(result["largest_files"]) == 10

    def test_nonexistent_dir_raises(self):
        with pytest.raises(FileNotFoundError):
            measure_directory_size("/nonexistent/path/xyz")


# ---------------------------------------------------------------------------
# check_space_budget
# ---------------------------------------------------------------------------

class TestCheckSpaceBudget:

    def test_fits(self):
        result = check_space_budget(1024 * 1024, 10.0)  # 1 MB in 10 MB budget
        assert result["fits"] is True
        assert abs(result["used_mb"] - 1.0) < 0.01
        assert abs(result["available_mb"] - 9.0) < 0.01

    def test_exceeds(self):
        result = check_space_budget(20 * 1024 * 1024, 10.0)  # 20 MB in 10 MB
        assert result["fits"] is False
        assert result["available_mb"] < 0

    def test_exact_fit(self):
        result = check_space_budget(10 * 1024 * 1024, 10.0)
        assert result["fits"] is True
        assert abs(result["available_mb"]) < 0.01

    def test_zero_size(self):
        result = check_space_budget(0, 10.0)
        assert result["fits"] is True
        assert result["used_mb"] == 0.0
        assert result["available_mb"] == 10.0

    def test_zero_budget(self):
        result = check_space_budget(100, 0.0)
        assert result["fits"] is False
        assert result["usage_percent"] == 0.0

    def test_usage_percent(self):
        result = check_space_budget(5 * 1024 * 1024, 10.0)
        assert abs(result["usage_percent"] - 50.0) < 0.1


# ---------------------------------------------------------------------------
# generate_package_rootfs
# ---------------------------------------------------------------------------

class TestGeneratePackageRootfs:

    def test_single_package(self):
        entries = generate_package_rootfs(["shairport-sync"])
        paths = [e.path for e in entries]
        assert "usr/bin/shairport-sync" in paths
        assert "etc/init.d/shairport-sync" in paths
        assert "etc/shairport-sync.conf" in paths

    def test_multiple_packages(self):
        entries = generate_package_rootfs(["pkg1", "pkg2"])
        paths = [e.path for e in entries]
        assert "usr/bin/pkg1" in paths
        assert "usr/bin/pkg2" in paths
        assert "etc/init.d/pkg1" in paths
        assert "etc/init.d/pkg2" in paths

    def test_empty_packages(self):
        entries = generate_package_rootfs([])
        # Only directory entries
        assert all(e.is_dir for e in entries)

    def test_directory_entries_created(self):
        entries = generate_package_rootfs(["test"])
        dir_entries = [e for e in entries if e.is_dir]
        dir_paths = [e.path for e in dir_entries]
        assert "usr/bin" in dir_paths
        assert "etc/init.d" in dir_paths
        assert "etc" in dir_paths

    def test_binary_stub_content(self):
        entries = generate_package_rootfs(["mypkg"])
        binary = [e for e in entries if e.path == "usr/bin/mypkg"][0]
        assert b"mypkg" in binary.content
        assert binary.mode == 0o755

    def test_init_script_content(self):
        entries = generate_package_rootfs(["mypkg"])
        init = [e for e in entries if e.path == "etc/init.d/mypkg"][0]
        assert b"mypkg" in init.content
        assert init.mode == 0o755

    def test_config_file_content(self):
        entries = generate_package_rootfs(["mypkg"])
        conf = [e for e in entries if e.path == "etc/mypkg.conf"][0]
        assert b"mypkg" in conf.content
        assert conf.mode == 0o644

    def test_builds_correctly(self, tmp_path):
        entries = generate_package_rootfs(["testpkg"])
        build_rootfs_tree(entries, str(tmp_path / "root"))
        assert (tmp_path / "root" / "usr" / "bin" / "testpkg").exists()
        assert (tmp_path / "root" / "etc" / "init.d" / "testpkg").exists()
        assert (tmp_path / "root" / "etc" / "testpkg.conf").exists()


# ---------------------------------------------------------------------------
# format_image_report
# ---------------------------------------------------------------------------

class TestFormatImageReport:

    def test_contains_image_path(self, sample_image):
        report = format_image_report(sample_image, 10.0)
        assert "/tmp/test.cramfs" in report

    def test_contains_size(self, sample_image):
        report = format_image_report(sample_image, 10.0)
        assert "5,242,880" in report or "5.00" in report

    def test_fits_status(self, sample_image):
        report = format_image_report(sample_image, 10.0)
        assert "FITS" in report

    def test_exceeds_status(self, sample_image):
        report = format_image_report(sample_image, 2.0)
        assert "EXCEEDS BUDGET" in report

    def test_contains_header(self, sample_image):
        report = format_image_report(sample_image, 10.0)
        assert "CRAMFS IMAGE REPORT" in report

    def test_contains_file_count(self, sample_image):
        report = format_image_report(sample_image, 10.0)
        assert "42" in report


# ---------------------------------------------------------------------------
# check_cramfs_tools_available
# ---------------------------------------------------------------------------

class TestCheckCramfsToolsAvailable:

    @patch("tools.cramfs_builder.shutil.which")
    def test_both_available(self, mock_which):
        mock_which.side_effect = lambda x: f"/usr/bin/{x}"
        assert check_cramfs_tools_available() is True

    @patch("tools.cramfs_builder.shutil.which")
    def test_mkcramfs_missing(self, mock_which):
        def side_effect(name):
            return None if name == "mkcramfs" else f"/usr/bin/{name}"
        mock_which.side_effect = side_effect
        assert check_cramfs_tools_available() is False

    @patch("tools.cramfs_builder.shutil.which")
    def test_cramfsck_missing(self, mock_which):
        def side_effect(name):
            return None if name == "cramfsck" else f"/usr/bin/{name}"
        mock_which.side_effect = side_effect
        assert check_cramfs_tools_available() is False

    @patch("tools.cramfs_builder.shutil.which")
    def test_both_missing(self, mock_which):
        mock_which.return_value = None
        assert check_cramfs_tools_available() is False


# ---------------------------------------------------------------------------
# create_cramfs_image (mocked subprocess)
# ---------------------------------------------------------------------------

class TestCreateCramfsImage:

    @patch("tools.cramfs_builder.subprocess.run")
    def test_success(self, mock_run, tmp_path):
        source = tmp_path / "source"
        source.mkdir()
        (source / "file.txt").write_bytes(b"hello")
        output = tmp_path / "output.cramfs"
        output.write_bytes(b"\x00" * 4096)  # fake image

        mock_run.return_value = MagicMock(returncode=0, stderr="")

        result = create_cramfs_image(str(source), str(output))
        assert result.file_count == 1
        assert result.size_bytes == 4096
        assert "output.cramfs" in result.path

    @patch("tools.cramfs_builder.subprocess.run")
    def test_calls_mkcramfs(self, mock_run, tmp_path):
        source = tmp_path / "source"
        source.mkdir()
        output = tmp_path / "out.cramfs"
        output.write_bytes(b"\x00" * 100)

        mock_run.return_value = MagicMock(returncode=0, stderr="")
        create_cramfs_image(str(source), str(output))

        args = mock_run.call_args[0][0]
        assert args[0] == "mkcramfs"
        assert str(source) in args[1]
        assert str(output) in args[2]

    @patch("tools.cramfs_builder.subprocess.run")
    def test_failure_raises(self, mock_run, tmp_path):
        source = tmp_path / "source"
        source.mkdir()

        mock_run.return_value = MagicMock(returncode=1, stderr="error msg")

        with pytest.raises(RuntimeError, match="mkcramfs failed"):
            create_cramfs_image(str(source), str(tmp_path / "out.cramfs"))

    def test_nonexistent_source_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            create_cramfs_image("/nonexistent/src", str(tmp_path / "out.cramfs"))


# ---------------------------------------------------------------------------
# verify_cramfs_image
# ---------------------------------------------------------------------------

class TestVerifyCramfsImage:

    def test_valid_magic(self, tmp_path):
        img = tmp_path / "test.cramfs"
        # CramFS magic: 0x28cd3d45 little-endian = \x45\x3d\xcd\x28
        img.write_bytes(b"\x45\x3d\xcd\x28" + b"\x00" * 4092)
        result = verify_cramfs_image(str(img))
        assert result["valid"] is True
        assert result["size_bytes"] == 4096

    def test_invalid_magic(self, tmp_path):
        img = tmp_path / "test.cramfs"
        img.write_bytes(b"\x00\x00\x00\x00" + b"\x00" * 4092)
        result = verify_cramfs_image(str(img))
        assert result["valid"] is False

    def test_nonexistent_file(self):
        result = verify_cramfs_image("/nonexistent/file.cramfs")
        assert result["valid"] is False
        assert result["size_bytes"] == 0

    def test_estimated_files(self, tmp_path):
        img = tmp_path / "test.cramfs"
        img.write_bytes(b"\x45\x3d\xcd\x28" + b"\x00" * (8192 - 4))
        result = verify_cramfs_image(str(img))
        assert result["estimated_files"] == 2  # 8192 / 4096


# ---------------------------------------------------------------------------
# extract_cramfs_image (mocked subprocess)
# ---------------------------------------------------------------------------

class TestExtractCramfsImage:

    @patch("tools.cramfs_builder.subprocess.run")
    def test_success(self, mock_run, tmp_path):
        img = tmp_path / "test.cramfs"
        img.write_bytes(b"\x00" * 100)
        outdir = tmp_path / "extracted"

        mock_run.return_value = MagicMock(returncode=0, stderr="")

        result = extract_cramfs_image(str(img), str(outdir))
        assert os.path.isabs(result)

    @patch("tools.cramfs_builder.subprocess.run")
    def test_calls_cramfsck(self, mock_run, tmp_path):
        img = tmp_path / "test.cramfs"
        img.write_bytes(b"\x00" * 100)
        outdir = tmp_path / "extracted"

        mock_run.return_value = MagicMock(returncode=0, stderr="")
        extract_cramfs_image(str(img), str(outdir))

        args = mock_run.call_args[0][0]
        assert args[0] == "cramfsck"
        assert "-x" in args

    @patch("tools.cramfs_builder.subprocess.run")
    def test_failure_raises(self, mock_run, tmp_path):
        img = tmp_path / "test.cramfs"
        img.write_bytes(b"\x00" * 100)

        mock_run.return_value = MagicMock(returncode=1, stderr="extract error")

        with pytest.raises(RuntimeError, match="cramfsck failed"):
            extract_cramfs_image(str(img), str(tmp_path / "out"))

    def test_nonexistent_image_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            extract_cramfs_image("/nonexistent.cramfs", str(tmp_path / "out"))
