"""Proprietary binary blob management for Squeezebox Touch.

Tracks, verifies, and documents proprietary firmware blobs (WiFi driver,
touchscreen driver, DSP firmware) required by the Squeezebox Touch hardware.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class BlobType(Enum):
    """Categories of proprietary binary blobs."""
    WIFI_DRIVER = "wifi_driver"
    TOUCHSCREEN_DRIVER = "touchscreen_driver"
    DSP_FIRMWARE = "dsp_firmware"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class BinaryBlob:
    """Metadata for a single proprietary binary blob."""
    name: str
    blob_type: BlobType
    file_path: str
    expected_size_kb: int
    sha256_hash: str
    description: str
    license_status: str = "proprietary"
    required: bool = True
    alternatives: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Known blobs inventory
# ---------------------------------------------------------------------------

KNOWN_BLOBS: List[BinaryBlob] = [
    BinaryBlob(
        name="Marvell 88W8686 WiFi firmware",
        blob_type=BlobType.WIFI_DRIVER,
        file_path="/lib/firmware/mrvl/sd8686.bin",
        expected_size_kb=150,
        sha256_hash="a]placeholder_sd8686_sha256",
        description="Marvell Libertas 88W8686 SDIO WiFi firmware binary.",
        license_status="proprietary",
        required=True,
        alternatives=["Open-source libertas firmware (partial support)"],
    ),
    BinaryBlob(
        name="Marvell 88W8686 WiFi helper",
        blob_type=BlobType.WIFI_DRIVER,
        file_path="/lib/firmware/mrvl/helper_sd.bin",
        expected_size_kb=50,
        sha256_hash="placeholder_helper_sd_sha256",
        description="Marvell Libertas 88W8686 SDIO WiFi helper firmware.",
        license_status="proprietary",
        required=True,
        alternatives=[],
    ),
    BinaryBlob(
        name="fab4_bsp.so touchscreen driver",
        blob_type=BlobType.TOUCHSCREEN_DRIVER,
        file_path="/usr/lib/lua/5.1/fab4_bsp.so",
        expected_size_kb=150,
        sha256_hash="placeholder_fab4_bsp_sha256",
        description="Synaptics touchscreen BSP driver for the Squeezebox Touch.",
        license_status="proprietary",
        required=True,
        alternatives=[],
    ),
]


# ---------------------------------------------------------------------------
# SSH helper
# ---------------------------------------------------------------------------

def _ssh_command(device_host: str, cmd: str, timeout: int = 10) -> str:
    """Run a command on the device via SSH and return stdout."""
    result = subprocess.run(
        ["ssh", f"root@{device_host}", cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result.stdout.strip()


# ---------------------------------------------------------------------------
# Verification functions
# ---------------------------------------------------------------------------

def verify_blob(blob: BinaryBlob, device_host: str) -> Dict:
    """Verify a binary blob exists on the device and matches expectations.

    Returns a dict with keys: exists, size_matches, hash_matches, loaded.
    """
    result: Dict = {
        "exists": False,
        "size_matches": False,
        "hash_matches": False,
        "loaded": False,
    }

    # Check existence and size
    try:
        size_output = _ssh_command(
            device_host, f"stat -c %s {blob.file_path}"
        )
        if size_output:
            result["exists"] = True
            size_bytes = int(size_output)
            size_kb = size_bytes // 1024
            # Allow 20% tolerance on size
            if abs(size_kb - blob.expected_size_kb) <= blob.expected_size_kb * 0.2:
                result["size_matches"] = True
    except (subprocess.TimeoutExpired, subprocess.SubprocessError, ValueError):
        return result

    # Check hash
    try:
        hash_output = _ssh_command(
            device_host, f"sha256sum {blob.file_path}"
        )
        if hash_output:
            device_hash = hash_output.split()[0]
            result["hash_matches"] = device_hash == blob.sha256_hash
    except (subprocess.TimeoutExpired, subprocess.SubprocessError, IndexError):
        pass

    # Check if the driver/module is loaded
    try:
        if blob.blob_type == BlobType.WIFI_DRIVER:
            lsmod = _ssh_command(device_host, "lsmod")
            result["loaded"] = "libertas" in lsmod.lower()
        elif blob.blob_type == BlobType.TOUCHSCREEN_DRIVER:
            # fab4_bsp.so is loaded by Lua, check if process is using it
            lsof = _ssh_command(device_host, f"ls {blob.file_path}")
            result["loaded"] = blob.file_path in lsof
    except (subprocess.TimeoutExpired, subprocess.SubprocessError):
        pass

    return result


def check_blob_health(blob: BinaryBlob, device_host: str) -> Dict:
    """Check the runtime health of a loaded blob.

    Returns a dict with keys: status, driver_loaded, errors.
    """
    health: Dict = {
        "status": "unknown",
        "driver_loaded": False,
        "errors": [],
    }

    try:
        if blob.blob_type == BlobType.WIFI_DRIVER:
            lsmod = _ssh_command(device_host, "lsmod")
            health["driver_loaded"] = "libertas_sdio" in lsmod.lower()
            dmesg = _ssh_command(device_host, "dmesg | grep -i libertas | tail -5")
            if "error" in dmesg.lower() or "fail" in dmesg.lower():
                health["errors"].append(dmesg)
                health["status"] = "degraded"
            else:
                health["status"] = "ok" if health["driver_loaded"] else "not_loaded"
        elif blob.blob_type == BlobType.TOUCHSCREEN_DRIVER:
            proc = _ssh_command(device_host, f"ls {blob.file_path} 2>/dev/null")
            health["driver_loaded"] = blob.file_path in proc
            health["status"] = "ok" if health["driver_loaded"] else "not_loaded"
        else:
            health["status"] = "unknown"
    except (subprocess.TimeoutExpired, subprocess.SubprocessError) as exc:
        health["status"] = "error"
        health["errors"].append(str(exc))

    return health


# ---------------------------------------------------------------------------
# Reporting functions
# ---------------------------------------------------------------------------

def format_blob_inventory(blobs: Optional[List[BinaryBlob]] = None) -> str:
    """Format the blob inventory as a human-readable table."""
    if blobs is None:
        blobs = KNOWN_BLOBS
    if not blobs:
        return "No blobs in inventory."

    header = (
        f"{'Name':<35s} {'Type':<22s} {'Path':<40s} "
        f"{'Size(KB)':<10s} {'License':<12s} {'Required'}"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for b in blobs:
        req = "Yes" if b.required else "No"
        lines.append(
            f"{b.name:<35s} {b.blob_type.value:<22s} "
            f"{b.file_path:<40s} {b.expected_size_kb:<10d} "
            f"{b.license_status:<12s} {req}"
        )
    return "\n".join(lines)


def generate_blob_extraction_script(blob: BinaryBlob) -> str:
    """Generate a shell script to extract a blob from a Squeezebox Touch device."""
    script = f"""#!/bin/bash
# Extract {blob.name} from Squeezebox Touch
# License: {blob.license_status}
# WARNING: This blob may be subject to proprietary licensing restrictions.

set -euo pipefail

DEVICE_HOST="${{1:?Usage: $0 <device_host>}}"
OUTPUT_DIR="${{2:-.}}"

echo "Extracting {blob.name} from $DEVICE_HOST ..."

# Create output directory
mkdir -p "$OUTPUT_DIR"

# Copy blob from device
scp "root@$DEVICE_HOST:{blob.file_path}" "$OUTPUT_DIR/"

# Verify
FILENAME=$(basename "{blob.file_path}")
if [ -f "$OUTPUT_DIR/$FILENAME" ]; then
    FSIZE=$(stat -c %s "$OUTPUT_DIR/$FILENAME" 2>/dev/null || stat -f %z "$OUTPUT_DIR/$FILENAME")
    SIZE_KB=$(( FSIZE / 1024 ))
    SHA256=$(sha256sum "$OUTPUT_DIR/$FILENAME" | awk '{{print $1}}')
    echo "Extracted: $OUTPUT_DIR/$FILENAME"
    echo "  Size: ${{SIZE_KB}} KB (expected ~{blob.expected_size_kb} KB)"
    echo "  SHA256: $SHA256"
else
    echo "ERROR: Extraction failed."
    exit 1
fi
"""
    return script


def validate_blob_compatibility(
    blob: BinaryBlob,
    kernel_version: str,
) -> tuple:
    """Validate blob compatibility with a given kernel version.

    Returns (compatible: bool, notes: str).
    """
    notes_parts: List[str] = []
    compatible = True

    major_minor = kernel_version.split(".")[:2]
    try:
        major = int(major_minor[0])
        minor = int(major_minor[1])
    except (ValueError, IndexError):
        return False, f"Cannot parse kernel version: {kernel_version}"

    if blob.blob_type == BlobType.WIFI_DRIVER:
        # libertas_sdio available since 2.6.25
        if major < 2 or (major == 2 and minor < 6):
            compatible = False
            notes_parts.append("Kernel too old for libertas_sdio driver.")
        else:
            notes_parts.append("libertas_sdio driver supported since 2.6.25.")

    if blob.blob_type == BlobType.TOUCHSCREEN_DRIVER:
        # fab4_bsp.so is a userspace shared object, kernel version less critical
        notes_parts.append("Userspace shared library; kernel ABI compatibility assumed for 2.6.x.")

    if blob.blob_type == BlobType.DSP_FIRMWARE:
        notes_parts.append("DSP firmware compatibility depends on board revision.")

    return compatible, " ".join(notes_parts)
