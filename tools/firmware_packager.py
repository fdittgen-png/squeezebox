"""Firmware image packaging and flashing tools for Squeezebox Touch.

The fab4 .bin format is a ZIP archive containing:
- zImage           (kernel)
- root.cramfs      (root filesystem)
- jive.version     (version metadata)
- board.version    (board compatibility)
- upgrade.md5      (checksums)

Usage:
    python -m tools.firmware_packager pack   --manifest manifest.json -o output.bin
    python -m tools.firmware_packager extract --bin firmware.bin -o output_dir/
    python -m tools.firmware_packager verify  --bin firmware.bin
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class FirmwareVersion:
    """Firmware version with major.minor.patch_rRevision format."""
    major: int
    minor: int
    patch: int
    revision: int

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}_r{self.revision}"


@dataclass
class FirmwareManifest:
    """Manifest describing all components of a firmware image."""
    version: FirmwareVersion
    board_type: str
    kernel_path: str
    rootfs_path: str
    extra_files: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Metadata generators
# ---------------------------------------------------------------------------

def generate_version_file(version: FirmwareVersion) -> str:
    """Generate content for jive.version metadata file."""
    return (
        f"{version.major}.{version.minor}.{version.patch}\n"
        f"r{version.revision}\n"
    )


def generate_board_file(board_type: str) -> str:
    """Generate content for board.version metadata file."""
    return f"{board_type}\n"


# ---------------------------------------------------------------------------
# Checksum utilities
# ---------------------------------------------------------------------------

def compute_checksums(file_paths: List[str]) -> Dict[str, str]:
    """Compute MD5 checksums for a list of files.

    Returns a dict mapping filename (basename) to hex digest.
    Raises FileNotFoundError if any path does not exist.
    """
    checksums: Dict[str, str] = {}
    for fpath in file_paths:
        path = Path(fpath)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {fpath}")
        md5 = hashlib.md5()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                md5.update(chunk)
        checksums[path.name] = md5.hexdigest()
    return checksums


def generate_checksum_file(checksums: Dict[str, str]) -> str:
    """Generate content for upgrade.md5 in 'hash  filename' format."""
    lines = []
    for filename in sorted(checksums):
        lines.append(f"{checksums[filename]}  {filename}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_manifest(manifest: FirmwareManifest) -> None:
    """Validate that a manifest references existing required files.

    Raises ValueError if required files are missing or board_type is empty.
    """
    errors: List[str] = []

    if not manifest.board_type:
        errors.append("board_type must not be empty")

    if not manifest.kernel_path:
        errors.append("kernel_path must not be empty")
    elif not Path(manifest.kernel_path).exists():
        errors.append(f"Kernel file not found: {manifest.kernel_path}")

    if not manifest.rootfs_path:
        errors.append("rootfs_path must not be empty")
    elif not Path(manifest.rootfs_path).exists():
        errors.append(f"Root filesystem not found: {manifest.rootfs_path}")

    for name, fpath in manifest.extra_files.items():
        if not Path(fpath).exists():
            errors.append(f"Extra file '{name}' not found: {fpath}")

    if errors:
        raise ValueError("; ".join(errors))


# ---------------------------------------------------------------------------
# Pack / Extract / Verify
# ---------------------------------------------------------------------------

REQUIRED_ENTRIES = {"zImage", "root.cramfs", "jive.version",
                    "board.version", "upgrade.md5"}


def package_firmware(manifest: FirmwareManifest, output_path: str) -> str:
    """Package a firmware image as a .bin (ZIP) archive.

    Validates the manifest, then creates the ZIP containing:
    - zImage          from manifest.kernel_path
    - root.cramfs     from manifest.rootfs_path
    - jive.version    generated from manifest.version
    - board.version   generated from manifest.board_type
    - upgrade.md5     checksums of all above files
    - any extra_files

    Returns the absolute path to the created .bin file.
    """
    validate_manifest(manifest)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    # Build file contents in memory so we can checksum them
    file_contents: Dict[str, bytes] = {}

    with open(manifest.kernel_path, "rb") as f:
        file_contents["zImage"] = f.read()
    with open(manifest.rootfs_path, "rb") as f:
        file_contents["root.cramfs"] = f.read()

    file_contents["jive.version"] = generate_version_file(
        manifest.version
    ).encode("utf-8")
    file_contents["board.version"] = generate_board_file(
        manifest.board_type
    ).encode("utf-8")

    for arcname, fpath in manifest.extra_files.items():
        with open(fpath, "rb") as f:
            file_contents[arcname] = f.read()

    # Compute checksums over all files except upgrade.md5 itself
    checksums: Dict[str, str] = {}
    for name, data in sorted(file_contents.items()):
        checksums[name] = hashlib.md5(data).hexdigest()

    file_contents["upgrade.md5"] = generate_checksum_file(
        checksums
    ).encode("utf-8")

    # Write ZIP
    with zipfile.ZipFile(str(out), "w", zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(file_contents):
            zf.writestr(name, file_contents[name])

    return str(out.resolve())


def extract_firmware(bin_path: str, output_dir: str) -> Dict[str, str]:
    """Extract a .bin firmware archive and validate its structure.

    Returns a dict mapping archive entry names to extracted file paths.
    Raises ValueError if the archive is missing required entries.
    """
    bpath = Path(bin_path)
    if not bpath.exists():
        raise FileNotFoundError(f"Firmware file not found: {bin_path}")

    try:
        with zipfile.ZipFile(str(bpath), "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile:
        raise ValueError(f"Not a valid ZIP archive: {bin_path}")

    missing = REQUIRED_ENTRIES - names
    if missing:
        raise ValueError(
            f"Archive missing required entries: {', '.join(sorted(missing))}"
        )

    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)

    extracted: Dict[str, str] = {}
    with zipfile.ZipFile(str(bpath), "r") as zf:
        for entry in zf.namelist():
            zf.extract(entry, str(outdir))
            extracted[entry] = str(outdir / entry)

    return extracted


def verify_firmware(bin_path: str) -> bool:
    """Verify that a .bin firmware archive has valid checksums.

    Returns True if all checksums match.
    Raises ValueError if the archive is corrupt or checksums don't match.
    """
    bpath = Path(bin_path)
    if not bpath.exists():
        raise FileNotFoundError(f"Firmware file not found: {bin_path}")

    try:
        zf = zipfile.ZipFile(str(bpath), "r")
    except zipfile.BadZipFile:
        raise ValueError(f"Not a valid ZIP archive: {bin_path}")

    try:
        names = set(zf.namelist())
        if "upgrade.md5" not in names:
            raise ValueError("Archive missing upgrade.md5")

        # Parse the checksum file
        md5_content = zf.read("upgrade.md5").decode("utf-8")
        expected: Dict[str, str] = {}
        for line in md5_content.strip().splitlines():
            parts = line.strip().split("  ", 1)
            if len(parts) == 2:
                expected[parts[1]] = parts[0]

        # Verify each file listed in upgrade.md5
        for filename, expected_hash in expected.items():
            if filename not in names:
                raise ValueError(
                    f"File listed in upgrade.md5 not found in archive: {filename}"
                )
            actual_hash = hashlib.md5(zf.read(filename)).hexdigest()
            if actual_hash != expected_hash:
                raise ValueError(
                    f"Checksum mismatch for {filename}: "
                    f"expected {expected_hash}, got {actual_hash}"
                )
    finally:
        zf.close()

    return True


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Squeezebox Touch firmware packager"
    )
    sub = parser.add_subparsers(dest="command")

    # pack
    pack_p = sub.add_parser("pack", help="Package firmware into .bin")
    pack_p.add_argument("--manifest", required=True,
                        help="Path to JSON manifest file")
    pack_p.add_argument("-o", "--output", required=True,
                        help="Output .bin file path")

    # extract
    ext_p = sub.add_parser("extract", help="Extract a .bin archive")
    ext_p.add_argument("--bin", required=True, dest="bin_path",
                       help="Path to .bin file")
    ext_p.add_argument("-o", "--output", required=True,
                       help="Output directory")

    # verify
    ver_p = sub.add_parser("verify", help="Verify .bin checksums")
    ver_p.add_argument("--bin", required=True, dest="bin_path",
                       help="Path to .bin file")

    return parser.parse_args(argv)


def _load_manifest(path: str) -> FirmwareManifest:
    """Load a FirmwareManifest from a JSON file."""
    with open(path, "r") as f:
        data = json.load(f)
    version = FirmwareVersion(**data["version"])
    return FirmwareManifest(
        version=version,
        board_type=data["board_type"],
        kernel_path=data["kernel_path"],
        rootfs_path=data["rootfs_path"],
        extra_files=data.get("extra_files", {}),
    )


def main(argv: Optional[List[str]] = None) -> int:
    args = _parse_args(argv)

    if args.command is None:
        print("Usage: python -m tools.firmware_packager {pack|extract|verify}",
              file=sys.stderr)
        return 1

    if args.command == "pack":
        manifest = _load_manifest(args.manifest)
        result = package_firmware(manifest, args.output)
        print(f"Firmware packaged: {result}")
        return 0

    elif args.command == "extract":
        extracted = extract_firmware(args.bin_path, args.output)
        print(f"Extracted {len(extracted)} files to {args.output}")
        for name, path in sorted(extracted.items()):
            print(f"  {name} -> {path}")
        return 0

    elif args.command == "verify":
        try:
            verify_firmware(args.bin_path)
            print("Firmware verification: PASSED")
            return 0
        except ValueError as exc:
            print(f"Firmware verification: FAILED - {exc}", file=sys.stderr)
            return 1

    return 1


if __name__ == "__main__":
    sys.exit(main())
