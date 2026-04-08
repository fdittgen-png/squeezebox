"""Community firmware extraction and analysis tools for Squeezebox Touch.

Provides utilities to extract .bin firmware archives, analyze root filesystems,
identify proprietary binary blobs, parse partition layouts, and compare
firmware versions.

Related: Issue #69 - Community firmware extraction/analysis
"""

from __future__ import annotations

import hashlib
import os
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

COMMUNITY_FIRMWARE_URL = (
    "https://sourceforge.net/projects/lmsclients/files/squeezeos/"
)

# Well-known proprietary blobs in Squeezebox Touch firmware
_PROPRIETARY_PATTERNS = {
    "sd8686.bin": "Marvell 88W8686 WiFi firmware",
    "helper_sd.bin": "Marvell 88W8686 WiFi helper firmware",
    "fab4_bsp.so": "Synaptics touchscreen BSP driver",
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FirmwareContents:
    """Describes the contents of an extracted firmware .bin archive."""
    version: str
    kernel_path: str
    rootfs_path: str
    version_file: str
    board_file: str
    checksum_file: str
    extra_files: List[str] = field(default_factory=list)


@dataclass
class PartitionLayout:
    """A single partition entry from /etc/fstab or similar."""
    device: str
    mount_point: str
    fs_type: str
    options: str
    dump: int = 0
    fsck_pass: int = 0


# ---------------------------------------------------------------------------
# Firmware extraction
# ---------------------------------------------------------------------------

def extract_firmware_bin(bin_path: str, output_dir: str) -> FirmwareContents:
    """Extract a Squeezebox Touch .bin firmware archive.

    The .bin format is a ZIP containing zImage, root.cramfs,
    jive.version, board.version, upgrade.md5, and optional extras.

    Args:
        bin_path: Path to the .bin firmware file.
        output_dir: Directory to extract into.

    Returns:
        FirmwareContents describing the extracted files.

    Raises:
        FileNotFoundError: If bin_path does not exist.
        ValueError: If the archive is invalid or missing required files.
    """
    bpath = Path(bin_path)
    if not bpath.exists():
        raise FileNotFoundError(f"Firmware file not found: {bin_path}")

    try:
        zf = zipfile.ZipFile(str(bpath), "r")
    except zipfile.BadZipFile:
        raise ValueError(f"Not a valid ZIP archive: {bin_path}")

    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)

    try:
        names = set(zf.namelist())
        required = {"zImage", "root.cramfs", "jive.version",
                     "board.version", "upgrade.md5"}
        missing = required - names
        if missing:
            raise ValueError(
                f"Archive missing required entries: {', '.join(sorted(missing))}"
            )

        zf.extractall(str(outdir))
    finally:
        zf.close()

    # Parse version
    version_path = outdir / "jive.version"
    version = (
        version_path.read_text().strip().splitlines()[0]
        if version_path.exists()
        else "unknown"
    )

    # Identify extra files
    extras = sorted(names - required)

    return FirmwareContents(
        version=version,
        kernel_path=str(outdir / "zImage"),
        rootfs_path=str(outdir / "root.cramfs"),
        version_file=str(outdir / "jive.version"),
        board_file=str(outdir / "board.version"),
        checksum_file=str(outdir / "upgrade.md5"),
        extra_files=[str(outdir / e) for e in extras],
    )


# ---------------------------------------------------------------------------
# Root filesystem analysis
# ---------------------------------------------------------------------------

def analyze_rootfs(rootfs_dir: str) -> Dict:
    """Analyze an extracted root filesystem directory.

    Args:
        rootfs_dir: Path to the extracted rootfs directory.

    Returns:
        Dict with keys:
            total_size_mb (float): Total size in megabytes.
            file_count (int): Total number of files.
            binary_blobs (list): List of (path, size, sha256) tuples.
            init_scripts (list): Names of scripts in /etc/init.d/.
            config_files (list): Paths to config files under /etc/.
            libraries (list): List of .so files with (path, size) tuples.

    Raises:
        FileNotFoundError: If rootfs_dir does not exist.
    """
    rdir = Path(rootfs_dir)
    if not rdir.exists():
        raise FileNotFoundError(f"Root filesystem not found: {rootfs_dir}")

    total_size = 0
    file_count = 0
    binary_blobs: List[Tuple[str, int, str]] = []
    init_scripts: List[str] = []
    config_files: List[str] = []
    libraries: List[Tuple[str, int]] = []

    for root, _dirs, files in os.walk(str(rdir)):
        for fname in files:
            fpath = os.path.join(root, fname)
            relpath = os.path.relpath(fpath, str(rdir))

            try:
                size = os.path.getsize(fpath)
            except OSError:
                size = 0

            total_size += size
            file_count += 1

            # Binary blobs
            if fname in _PROPRIETARY_PATTERNS or (
                fname.endswith((".bin", ".so")) and size > 10240
            ):
                sha = _compute_sha256(fpath)
                binary_blobs.append((relpath, size, sha))

            # Init scripts
            normalized = relpath.replace("\\", "/")
            if normalized.startswith("etc/init.d/"):
                init_scripts.append(fname)

            # Config files
            if normalized.startswith("etc/") and fname.endswith((".conf", ".cfg", ".ini")):
                config_files.append(relpath)

            # Libraries
            if fname.endswith(".so") or ".so." in fname:
                libraries.append((relpath, size))

    return {
        "total_size_mb": total_size / (1024 * 1024),
        "file_count": file_count,
        "binary_blobs": binary_blobs,
        "init_scripts": sorted(init_scripts),
        "config_files": sorted(config_files),
        "libraries": sorted(libraries, key=lambda x: x[1], reverse=True),
    }


# ---------------------------------------------------------------------------
# Binary blob detection
# ---------------------------------------------------------------------------

def find_binary_blobs(rootfs_dir: str) -> List[Dict]:
    """Find proprietary binary blobs in an extracted root filesystem.

    Scans for known blobs (sd8686.bin, helper_sd.bin, fab4_bsp.so) and
    any other .bin/.so files that appear proprietary (>10 KB).

    Args:
        rootfs_dir: Path to the extracted rootfs directory.

    Returns:
        List of dicts with keys: path, size_bytes, sha256, description.

    Raises:
        FileNotFoundError: If rootfs_dir does not exist.
    """
    rdir = Path(rootfs_dir)
    if not rdir.exists():
        raise FileNotFoundError(f"Root filesystem not found: {rootfs_dir}")

    blobs: List[Dict] = []

    for root, _dirs, files in os.walk(str(rdir)):
        for fname in files:
            fpath = os.path.join(root, fname)
            relpath = os.path.relpath(fpath, str(rdir))

            try:
                size = os.path.getsize(fpath)
            except OSError:
                continue

            is_known = fname in _PROPRIETARY_PATTERNS
            is_suspect = (
                fname.endswith((".bin", ".so"))
                and size > 10240
                and not is_known
            )

            if is_known or is_suspect:
                sha = _compute_sha256(fpath)
                description = _PROPRIETARY_PATTERNS.get(
                    fname, f"Possible proprietary blob: {fname}"
                )
                blobs.append({
                    "path": relpath,
                    "size_bytes": size,
                    "sha256": sha,
                    "description": description,
                })

    return blobs


# ---------------------------------------------------------------------------
# Partition layout
# ---------------------------------------------------------------------------

def extract_partition_layout(rootfs_dir: str) -> List[PartitionLayout]:
    """Extract partition layout from /etc/fstab in an extracted rootfs.

    Falls back to a default Squeezebox Touch layout if fstab is not found.

    Args:
        rootfs_dir: Path to the extracted rootfs directory.

    Returns:
        List of PartitionLayout entries.
    """
    rdir = Path(rootfs_dir)
    fstab_path = rdir / "etc" / "fstab"

    if fstab_path.exists():
        return _parse_fstab(fstab_path.read_text())

    # Default Squeezebox Touch partition layout
    return [
        PartitionLayout("/dev/mtdblock2", "/", "cramfs", "ro", 0, 0),
        PartitionLayout("/dev/mtdblock5", "/mnt/ubifs", "ubifs", "rw", 0, 0),
        PartitionLayout("tmpfs", "/tmp", "tmpfs", "defaults", 0, 0),
        PartitionLayout("proc", "/proc", "proc", "defaults", 0, 0),
        PartitionLayout("sysfs", "/sys", "sysfs", "defaults", 0, 0),
    ]


def _parse_fstab(content: str) -> List[PartitionLayout]:
    """Parse fstab content into PartitionLayout entries."""
    partitions: List[PartitionLayout] = []
    for line in content.strip().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) >= 4:
            dump = int(parts[4]) if len(parts) > 4 else 0
            fsck = int(parts[5]) if len(parts) > 5 else 0
            partitions.append(PartitionLayout(
                device=parts[0],
                mount_point=parts[1],
                fs_type=parts[2],
                options=parts[3],
                dump=dump,
                fsck_pass=fsck,
            ))
    return partitions


# ---------------------------------------------------------------------------
# Firmware comparison
# ---------------------------------------------------------------------------

def compare_firmware_versions(old_dir: str, new_dir: str) -> Dict:
    """Compare two extracted firmware directories.

    Args:
        old_dir: Path to the older firmware extraction.
        new_dir: Path to the newer firmware extraction.

    Returns:
        Dict with keys:
            added (list): Files present in new but not old.
            removed (list): Files present in old but not new.
            changed (list): Files present in both but with different content.
            size_diff (int): Total size difference in bytes (new - old).
    """
    old_files = _index_directory(old_dir)
    new_files = _index_directory(new_dir)

    old_keys = set(old_files.keys())
    new_keys = set(new_files.keys())

    added = sorted(new_keys - old_keys)
    removed = sorted(old_keys - new_keys)

    changed: List[str] = []
    for relpath in sorted(old_keys & new_keys):
        old_hash = old_files[relpath]["sha256"]
        new_hash = new_files[relpath]["sha256"]
        if old_hash != new_hash:
            changed.append(relpath)

    old_total = sum(f["size"] for f in old_files.values())
    new_total = sum(f["size"] for f in new_files.values())

    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "size_diff": new_total - old_total,
    }


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_firmware_analysis(
    contents: FirmwareContents,
    analysis: Dict,
) -> str:
    """Format a human-readable firmware analysis report.

    Args:
        contents: FirmwareContents from extraction.
        analysis: Analysis dict from analyze_rootfs.

    Returns:
        Formatted report string.
    """
    lines = [
        "=" * 65,
        "FIRMWARE ANALYSIS REPORT",
        "=" * 65,
        "",
        f"Version:         {contents.version}",
        f"Kernel:          {contents.kernel_path}",
        f"Root FS:         {contents.rootfs_path}",
        f"Extra files:     {len(contents.extra_files)}",
        "",
        "--- Root Filesystem ---",
        f"Total Size:      {analysis['total_size_mb']:.2f} MB",
        f"File Count:      {analysis['file_count']}",
        "",
    ]

    # Binary blobs
    blobs = analysis.get("binary_blobs", [])
    lines.append(f"Binary Blobs ({len(blobs)}):")
    for path, size, sha in blobs:
        lines.append(f"  {path:<40s} {size:>8,} bytes  sha256={sha[:16]}...")
    lines.append("")

    # Init scripts
    scripts = analysis.get("init_scripts", [])
    lines.append(f"Init Scripts ({len(scripts)}):")
    for name in scripts:
        lines.append(f"  {name}")
    lines.append("")

    # Config files
    configs = analysis.get("config_files", [])
    lines.append(f"Config Files ({len(configs)}):")
    for path in configs:
        lines.append(f"  {path}")
    lines.append("")

    # Libraries
    libs = analysis.get("libraries", [])
    lines.append(f"Libraries ({len(libs)}):")
    for path, size in libs[:20]:  # Show top 20
        lines.append(f"  {path:<50s} {size:>8,} bytes")

    lines.extend(["", "=" * 65])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Blob hashing
# ---------------------------------------------------------------------------

def generate_blob_hashes(rootfs_dir: str) -> Dict[str, str]:
    """Generate SHA256 hashes for all binary blobs found in a rootfs.

    Useful for updating KNOWN_BLOBS in binary_blob_manager.py.

    Args:
        rootfs_dir: Path to the extracted rootfs directory.

    Returns:
        Dict mapping blob filename to SHA256 hex digest.
    """
    blobs = find_binary_blobs(rootfs_dir)
    hashes: Dict[str, str] = {}
    for blob in blobs:
        name = Path(blob["path"]).name
        hashes[name] = blob["sha256"]
    return hashes


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _compute_sha256(file_path: str) -> str:
    """Compute SHA256 hex digest for a file."""
    sha = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha.update(chunk)
    return sha.hexdigest()


def _index_directory(dir_path: str) -> Dict[str, Dict]:
    """Index all files in a directory, returning relative path -> {size, sha256}."""
    index: Dict[str, Dict] = {}
    dpath = Path(dir_path)

    for root, _dirs, files in os.walk(str(dpath)):
        for fname in files:
            fpath = os.path.join(root, fname)
            relpath = os.path.relpath(fpath, str(dpath))
            try:
                size = os.path.getsize(fpath)
                sha = _compute_sha256(fpath)
            except OSError:
                continue
            index[relpath] = {"size": size, "sha256": sha}

    return index
