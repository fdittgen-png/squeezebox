"""CramFS image creation and loopback testing tools for Squeezebox Touch.

Provides utilities to build root filesystem trees, create CramFS images via
mkcramfs, verify and extract them, and check space budgets.

Related: Issue #68 - CramFS image creation on loopback
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class CramFSImage:
    """Metadata for a created CramFS image."""
    path: str
    size_bytes: int
    file_count: int
    created_at: datetime


@dataclass
class RootFSEntry:
    """A single entry (file or directory) in a root filesystem tree."""
    path: str            # relative path, e.g. "usr/bin/shairport-sync"
    content: Optional[bytes]  # None for directories
    mode: int            # e.g. 0o755
    is_dir: bool


# ---------------------------------------------------------------------------
# Filesystem tree construction
# ---------------------------------------------------------------------------

def build_rootfs_tree(entries: List[RootFSEntry], output_dir: str) -> str:
    """Create a directory tree from a list of RootFSEntry objects.

    Args:
        entries: List of filesystem entries to create.
        output_dir: Base directory where the tree is rooted.

    Returns:
        Absolute path to the output directory.

    Raises:
        ValueError: If output_dir is empty.
        OSError: If directory/file creation fails.
    """
    if not output_dir:
        raise ValueError("output_dir must not be empty")

    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)

    for entry in entries:
        target = base / entry.path
        if entry.is_dir:
            target.mkdir(parents=True, exist_ok=True)
            # os.chmod may not fully work on Windows but we record intent
            try:
                os.chmod(str(target), entry.mode)
            except OSError:
                pass
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            data = entry.content if entry.content is not None else b""
            target.write_bytes(data)
            try:
                os.chmod(str(target), entry.mode)
            except OSError:
                pass

    return str(base.resolve())


# ---------------------------------------------------------------------------
# CramFS image operations
# ---------------------------------------------------------------------------

def create_cramfs_image(source_dir: str, output_path: str) -> CramFSImage:
    """Create a CramFS image from a source directory tree.

    Calls ``mkcramfs`` via subprocess.

    Args:
        source_dir: Directory containing the root filesystem tree.
        output_path: Path for the output .cramfs image file.

    Returns:
        CramFSImage with metadata about the created image.

    Raises:
        FileNotFoundError: If source_dir does not exist.
        RuntimeError: If mkcramfs fails.
    """
    src = Path(source_dir)
    if not src.exists():
        raise FileNotFoundError(f"Source directory not found: {source_dir}")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        ["mkcramfs", str(src), str(out)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"mkcramfs failed (rc={result.returncode}): {result.stderr.strip()}"
        )

    # Count files in source tree
    file_count = 0
    for _root, _dirs, files in os.walk(str(src)):
        file_count += len(files)

    stat = out.stat()
    return CramFSImage(
        path=str(out.resolve()),
        size_bytes=stat.st_size,
        file_count=file_count,
        created_at=datetime.now(),
    )


def verify_cramfs_image(image_path: str) -> Dict:
    """Verify a CramFS image file.

    Performs basic checks: file existence, magic number (0x28cd3d45),
    and file size.

    Args:
        image_path: Path to the .cramfs image.

    Returns:
        Dict with keys: valid (bool), size_bytes (int), estimated_files (int).
    """
    result: Dict = {
        "valid": False,
        "size_bytes": 0,
        "estimated_files": 0,
    }

    path = Path(image_path)
    if not path.exists():
        return result

    stat = path.stat()
    result["size_bytes"] = stat.st_size

    # CramFS magic: 0x28cd3d45 at offset 0 (little-endian)
    try:
        with open(path, "rb") as f:
            magic = f.read(4)
        if magic == b"\x45\x3d\xcd\x28":
            result["valid"] = True
    except OSError:
        return result

    # Rough estimate: average embedded Linux file ~4 KB
    if result["size_bytes"] > 0:
        result["estimated_files"] = max(1, result["size_bytes"] // 4096)

    return result


def extract_cramfs_image(image_path: str, output_dir: str) -> str:
    """Extract a CramFS image to a directory.

    Uses ``cramfsck -x`` to extract without requiring root/mount.

    Args:
        image_path: Path to the .cramfs image.
        output_dir: Directory to extract into.

    Returns:
        Absolute path to the extraction directory.

    Raises:
        FileNotFoundError: If image_path does not exist.
        RuntimeError: If cramfsck fails.
    """
    img = Path(image_path)
    if not img.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        ["cramfsck", "-x", str(out), str(img)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"cramfsck failed (rc={result.returncode}): {result.stderr.strip()}"
        )

    return str(out.resolve())


# ---------------------------------------------------------------------------
# Measurement and budgeting
# ---------------------------------------------------------------------------

def measure_directory_size(dir_path: str) -> Dict:
    """Measure the total size and file inventory of a directory.

    Args:
        dir_path: Path to the directory to measure.

    Returns:
        Dict with keys:
            total_bytes (int): Sum of all file sizes.
            file_count (int): Number of files.
            largest_files (list): Up to 10 largest files as (path, size) tuples.

    Raises:
        FileNotFoundError: If dir_path does not exist.
    """
    dpath = Path(dir_path)
    if not dpath.exists():
        raise FileNotFoundError(f"Directory not found: {dir_path}")

    total_bytes = 0
    file_count = 0
    file_sizes: List[Tuple[str, int]] = []

    for root, _dirs, files in os.walk(str(dpath)):
        for fname in files:
            fpath = os.path.join(root, fname)
            try:
                size = os.path.getsize(fpath)
            except OSError:
                size = 0
            total_bytes += size
            file_count += 1
            file_sizes.append((fpath, size))

    # Sort descending and take top 10
    file_sizes.sort(key=lambda x: x[1], reverse=True)
    largest = file_sizes[:10]

    return {
        "total_bytes": total_bytes,
        "file_count": file_count,
        "largest_files": largest,
    }


def check_space_budget(measured_size: int, budget_mb: float) -> Dict:
    """Check whether a measured size fits within a storage budget.

    Args:
        measured_size: Size in bytes.
        budget_mb: Budget in megabytes.

    Returns:
        Dict with keys: fits (bool), used_mb (float), available_mb (float),
        usage_percent (float).
    """
    used_mb = measured_size / (1024 * 1024)
    available_mb = budget_mb - used_mb
    usage_percent = (used_mb / budget_mb * 100.0) if budget_mb > 0 else 0.0

    return {
        "fits": available_mb >= 0,
        "used_mb": used_mb,
        "available_mb": available_mb,
        "usage_percent": usage_percent,
    }


# ---------------------------------------------------------------------------
# Package rootfs generation
# ---------------------------------------------------------------------------

def generate_package_rootfs(packages: List[str]) -> List[RootFSEntry]:
    """Generate RootFSEntry list for a set of package names.

    For each package, creates:
        - /usr/bin/<name>       (executable stub)
        - /etc/init.d/<name>    (init script stub)
        - /etc/<name>.conf      (config file stub)

    Args:
        packages: List of package name strings.

    Returns:
        List of RootFSEntry objects.
    """
    entries: List[RootFSEntry] = []

    # Ensure parent directories exist
    dirs = ["usr/bin", "etc/init.d", "etc"]
    for d in dirs:
        entries.append(RootFSEntry(path=d, content=None, mode=0o755, is_dir=True))

    for pkg in packages:
        # Binary stub
        entries.append(RootFSEntry(
            path=f"usr/bin/{pkg}",
            content=f"#!/bin/sh\n# {pkg} binary stub\n".encode("utf-8"),
            mode=0o755,
            is_dir=False,
        ))
        # Init script stub
        entries.append(RootFSEntry(
            path=f"etc/init.d/{pkg}",
            content=f"#!/bin/sh\n# {pkg} init script\n".encode("utf-8"),
            mode=0o755,
            is_dir=False,
        ))
        # Config file stub
        entries.append(RootFSEntry(
            path=f"etc/{pkg}.conf",
            content=f"# {pkg} configuration\n".encode("utf-8"),
            mode=0o644,
            is_dir=False,
        ))

    return entries


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_image_report(image: CramFSImage, budget_mb: float) -> str:
    """Format a human-readable report for a CramFS image.

    Args:
        image: CramFSImage metadata.
        budget_mb: Space budget in megabytes.

    Returns:
        Formatted report string.
    """
    budget = check_space_budget(image.size_bytes, budget_mb)
    status = "FITS" if budget["fits"] else "EXCEEDS BUDGET"

    lines = [
        "=" * 60,
        "CRAMFS IMAGE REPORT",
        "=" * 60,
        "",
        f"Image Path:    {image.path}",
        f"Image Size:    {image.size_bytes:,} bytes ({budget['used_mb']:.2f} MB)",
        f"File Count:    {image.file_count}",
        f"Created:       {image.created_at:%Y-%m-%d %H:%M:%S}",
        "",
        f"Space Budget:  {budget_mb:.1f} MB",
        f"Used:          {budget['used_mb']:.2f} MB ({budget['usage_percent']:.1f}%)",
        f"Available:     {budget['available_mb']:.2f} MB",
        f"Status:        {status}",
        "",
        "=" * 60,
    ]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool availability check
# ---------------------------------------------------------------------------

def check_cramfs_tools_available() -> bool:
    """Check whether mkcramfs and cramfsck are available on PATH.

    Returns:
        True if both tools are found, False otherwise.
    """
    mkcramfs = shutil.which("mkcramfs")
    cramfsck = shutil.which("cramfsck")
    return mkcramfs is not None and cramfsck is not None
