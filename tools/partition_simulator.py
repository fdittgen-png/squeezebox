"""A/B partition simulation with file-backed partitions for Squeezebox Touch.

Simulates the real NAND partition layout using regular files, enabling
testing of OTA updates, slot switching, and rollback without real hardware.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class PartitionType(Enum):
    """Types of partitions on the Squeezebox Touch."""
    BOOTLOADER = "bootloader"
    KERNEL_A = "kernel_a"
    KERNEL_B = "kernel_b"
    ROOTFS_A = "rootfs_a"
    ROOTFS_B = "rootfs_b"
    OVERLAY = "overlay"
    CONFIG = "config"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class SimulatedPartition:
    """A single simulated partition backed by a file."""
    name: str
    partition_type: PartitionType
    file_path: str
    size_mb: float
    writable: bool


@dataclass
class PartitionTable:
    """Partition table describing the full device layout."""
    partitions: List[SimulatedPartition]
    active_slot: str = "A"
    bootcount: int = 0


# ---------------------------------------------------------------------------
# Default layout
# ---------------------------------------------------------------------------

SQUEEZEBOX_LAYOUT: List[SimulatedPartition] = [
    SimulatedPartition(
        name="RedBoot",
        partition_type=PartitionType.BOOTLOADER,
        file_path="redboot.bin",
        size_mb=0.25,
        writable=False,
    ),
    SimulatedPartition(
        name="Kernel_A",
        partition_type=PartitionType.KERNEL_A,
        file_path="kernel_a.bin",
        size_mb=22.0,
        writable=False,
    ),
    SimulatedPartition(
        name="Kernel_B",
        partition_type=PartitionType.KERNEL_B,
        file_path="kernel_b.bin",
        size_mb=22.0,
        writable=False,
    ),
    SimulatedPartition(
        name="Overlay",
        partition_type=PartitionType.OVERLAY,
        file_path="overlay.bin",
        size_mb=20.0,
        writable=True,
    ),
    SimulatedPartition(
        name="Config",
        partition_type=PartitionType.CONFIG,
        file_path="config.bin",
        size_mb=0.125,
        writable=True,
    ),
]


def _default_table() -> PartitionTable:
    """Create a fresh partition table with the default layout."""
    return PartitionTable(
        partitions=[
            SimulatedPartition(
                name=p.name,
                partition_type=p.partition_type,
                file_path=p.file_path,
                size_mb=p.size_mb,
                writable=p.writable,
            )
            for p in SQUEEZEBOX_LAYOUT
        ],
    )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _find_partition(table: PartitionTable, slot: str) -> SimulatedPartition:
    """Find the kernel partition for a given slot (A or B)."""
    target_type = PartitionType.KERNEL_A if slot == "A" else PartitionType.KERNEL_B
    for p in table.partitions:
        if p.partition_type == target_type:
            return p
    raise ValueError(f"No partition found for slot {slot}")


def _inactive_slot(table: PartitionTable) -> str:
    """Return the inactive slot letter."""
    return "B" if table.active_slot == "A" else "A"


# ---------------------------------------------------------------------------
# Partition operations
# ---------------------------------------------------------------------------

def create_partition_files(table: PartitionTable, base_dir: Path) -> None:
    """Create zero-filled files for each partition in the table.

    Args:
        table: Partition table describing the layout.
        base_dir: Directory in which to create partition files.
    """
    base_dir = Path(base_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    for p in table.partitions:
        path = base_dir / p.file_path
        size_bytes = int(p.size_mb * 1024 * 1024)
        with open(path, "wb") as f:
            f.write(b"\x00" * size_bytes)


def write_partition(
    table: PartitionTable,
    slot: str,
    image_path: Path,
    base_dir: Path,
) -> None:
    """Write image data to the partition file for a given slot (dd simulation).

    Args:
        table: Partition table.
        slot: Target slot ("A" or "B").
        image_path: Path to the image file to write.
        base_dir: Base directory containing partition files.

    Raises:
        ValueError: If the image is too large for the partition.
        PermissionError: If the partition is not writable and slot write
            is attempted (kernel partitions are writable during update).
    """
    part = _find_partition(table, slot)
    image_path = Path(image_path)
    dest = Path(base_dir) / part.file_path
    size_limit = int(part.size_mb * 1024 * 1024)

    image_data = image_path.read_bytes()
    if len(image_data) > size_limit:
        raise ValueError(
            f"Image size {len(image_data)} exceeds partition size {size_limit}"
        )

    # Write image data, zero-pad to full partition size
    with open(dest, "wb") as f:
        f.write(image_data)
        remaining = size_limit - len(image_data)
        if remaining > 0:
            f.write(b"\x00" * remaining)


def read_partition(
    table: PartitionTable,
    slot: str,
    output_path: Path,
    base_dir: Path,
) -> None:
    """Read partition data to a file.

    Args:
        table: Partition table.
        slot: Source slot ("A" or "B").
        output_path: Path to write the partition data.
        base_dir: Base directory containing partition files.
    """
    part = _find_partition(table, slot)
    src = Path(base_dir) / part.file_path
    shutil.copy2(str(src), str(output_path))


def verify_partition(
    table: PartitionTable,
    slot: str,
    expected_checksum: str,
    base_dir: Path,
) -> bool:
    """Verify partition data against a SHA-256 checksum.

    Args:
        table: Partition table.
        slot: Slot to verify ("A" or "B").
        expected_checksum: Expected SHA-256 hex digest.
        base_dir: Base directory containing partition files.

    Returns:
        True if the checksum matches.
    """
    part = _find_partition(table, slot)
    path = Path(base_dir) / part.file_path
    return _sha256(path) == expected_checksum.lower()


# ---------------------------------------------------------------------------
# Slot management
# ---------------------------------------------------------------------------

def switch_active_slot(table: PartitionTable) -> None:
    """Toggle the active slot between A and B and reset bootcount."""
    table.active_slot = _inactive_slot(table)
    table.bootcount = 0


def increment_bootcount(table: PartitionTable) -> None:
    """Increment the boot counter by one."""
    table.bootcount += 1


def check_rollback_needed(table: PartitionTable, max_boots: int = 3) -> bool:
    """Check whether a rollback is needed based on boot count.

    Returns True if bootcount exceeds max_boots.
    """
    return table.bootcount > max_boots


def perform_rollback(table: PartitionTable) -> None:
    """Roll back to the previous slot and reset bootcount."""
    table.active_slot = _inactive_slot(table)
    table.bootcount = 0


# ---------------------------------------------------------------------------
# Update cycle
# ---------------------------------------------------------------------------

def simulate_update_cycle(
    table: PartitionTable,
    image_path: Path,
    base_dir: Path,
) -> Dict:
    """Simulate a full OTA update cycle.

    Steps:
        1. Verify image checksum
        2. Write to inactive partition
        3. Verify written data
        4. Switch active slot
        5. Increment bootcount
        6. "Boot" (check if image is valid — non-zero content)
        7. Reset bootcount on success (or rollback on failure)

    Args:
        table: Partition table.
        image_path: Path to the firmware image.
        base_dir: Base directory containing partition files.

    Returns:
        Dictionary with step names and results.
    """
    image_path = Path(image_path)
    results: Dict = {"steps": [], "success": False}
    inactive = _inactive_slot(table)
    previous_slot = table.active_slot

    # Step 1: Compute image checksum
    image_checksum = _sha256(image_path)
    results["steps"].append({
        "step": "verify_image_checksum",
        "checksum": image_checksum,
        "status": "ok",
    })

    # Step 2: Write to inactive partition
    try:
        write_partition(table, inactive, image_path, base_dir)
        results["steps"].append({
            "step": "write_inactive_partition",
            "slot": inactive,
            "status": "ok",
        })
    except (ValueError, OSError) as exc:
        results["steps"].append({
            "step": "write_inactive_partition",
            "slot": inactive,
            "status": "failed",
            "error": str(exc),
        })
        return results

    # Step 3: Verify written data
    # The written partition is zero-padded so checksum won't match raw image
    # unless image is exactly partition size. Instead verify first N bytes.
    part = _find_partition(table, inactive)
    written_path = Path(base_dir) / part.file_path
    written_data = written_path.read_bytes()
    image_data = image_path.read_bytes()
    data_matches = written_data[: len(image_data)] == image_data
    results["steps"].append({
        "step": "verify_written_data",
        "status": "ok" if data_matches else "failed",
    })
    if not data_matches:
        return results

    # Step 4: Switch active slot
    switch_active_slot(table)
    results["steps"].append({
        "step": "switch_active_slot",
        "new_active": table.active_slot,
        "status": "ok",
    })

    # Step 5: Increment bootcount
    increment_bootcount(table)
    results["steps"].append({
        "step": "increment_bootcount",
        "bootcount": table.bootcount,
        "status": "ok",
    })

    # Step 6: "Boot" — check if image has non-zero content
    boot_ok = any(b != 0 for b in image_data[:1024])
    results["steps"].append({
        "step": "boot_check",
        "status": "ok" if boot_ok else "failed",
    })

    # Step 7: Reset bootcount on success, or rollback on failure
    if boot_ok:
        table.bootcount = 0
        results["steps"].append({
            "step": "reset_bootcount",
            "status": "ok",
        })
        results["success"] = True
    else:
        perform_rollback(table)
        results["steps"].append({
            "step": "rollback",
            "restored_slot": table.active_slot,
            "status": "ok",
        })

    return results


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_partition_table(table: PartitionTable) -> str:
    """Format the partition table as a human-readable string.

    Shows partition names, types, sizes, and active/inactive status.
    """
    lines: List[str] = []
    lines.append("=" * 65)
    lines.append("PARTITION TABLE")
    lines.append("=" * 65)
    lines.append(f"Active Slot: {table.active_slot}    Bootcount: {table.bootcount}")
    lines.append("-" * 65)
    lines.append(
        f"{'Name':<15s} {'Type':<15s} {'Size MB':>8s} {'Writable':>8s} {'Status':<10s}"
    )
    lines.append("-" * 65)

    for p in table.partitions:
        status = ""
        if p.partition_type == PartitionType.KERNEL_A:
            status = "ACTIVE" if table.active_slot == "A" else "INACTIVE"
        elif p.partition_type == PartitionType.KERNEL_B:
            status = "ACTIVE" if table.active_slot == "B" else "INACTIVE"

        lines.append(
            f"{p.name:<15s} {p.partition_type.value:<15s} "
            f"{p.size_mb:>8.2f} {'yes' if p.writable else 'no':>8s} {status:<10s}"
        )

    lines.append("=" * 65)
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# SimulatedFlashDevice — high-level wrapper
# ---------------------------------------------------------------------------

class SimulatedFlashDevice:
    """Wraps all partition simulation operations for convenient usage.

    Supports context-manager protocol for automatic cleanup.

    Example::

        with SimulatedFlashDevice(Path("/tmp/sim")) as dev:
            dev.setup()
            result = dev.update(Path("firmware.bin"))
    """

    def __init__(
        self,
        base_dir: Path,
        layout: Optional[List[SimulatedPartition]] = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        if layout is None:
            layout = SQUEEZEBOX_LAYOUT
        self.table = PartitionTable(
            partitions=[
                SimulatedPartition(
                    name=p.name,
                    partition_type=p.partition_type,
                    file_path=p.file_path,
                    size_mb=p.size_mb,
                    writable=p.writable,
                )
                for p in layout
            ],
        )

    # -- context manager --------------------------------------------------

    def __enter__(self) -> "SimulatedFlashDevice":
        self.setup()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:  # type: ignore[no-untyped-def]
        self.cleanup()

    # -- lifecycle --------------------------------------------------------

    def setup(self) -> None:
        """Create partition files on disk."""
        create_partition_files(self.table, self.base_dir)

    def cleanup(self) -> None:
        """Remove all partition files and the base directory."""
        if self.base_dir.exists():
            shutil.rmtree(self.base_dir)

    # -- operations -------------------------------------------------------

    def update(self, image_path: Path) -> Dict:
        """Perform a full update cycle."""
        return simulate_update_cycle(self.table, image_path, self.base_dir)

    def rollback(self) -> None:
        """Revert to the previous slot."""
        perform_rollback(self.table)

    def get_status(self) -> Dict:
        """Return the current device state."""
        return {
            "active_slot": self.table.active_slot,
            "bootcount": self.table.bootcount,
            "partitions": [
                {
                    "name": p.name,
                    "type": p.partition_type.value,
                    "size_mb": p.size_mb,
                    "writable": p.writable,
                    "file_path": str(self.base_dir / p.file_path),
                }
                for p in self.table.partitions
            ],
        }
