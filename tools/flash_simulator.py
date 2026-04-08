"""Flash NAND wear simulation for Squeezebox Touch.

Simulates NAND flash wear at the block level, enabling lifetime estimation,
bad-block injection, and wear-pattern analysis without real hardware.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class NANDConfig:
    """Physical characteristics of the NAND flash chip."""
    total_size_mb: int = 128
    erase_block_size_kb: int = 128
    page_size_bytes: int = 2048
    max_erase_cycles: int = 100_000


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class BlockStatus(Enum):
    """Health status of a single NAND erase block."""
    GOOD = "good"
    WORN = "worn"
    BAD = "bad"
    RESERVED = "reserved"


# ---------------------------------------------------------------------------
# Block model
# ---------------------------------------------------------------------------

@dataclass
class NANDBlock:
    """State of a single erase block."""
    index: int
    erase_count: int = 0
    status: BlockStatus = BlockStatus.GOOD
    last_written: Optional[datetime] = None


# ---------------------------------------------------------------------------
# SimulatedNAND
# ---------------------------------------------------------------------------

class SimulatedNAND:
    """Simulated NAND flash device with block-level wear tracking.

    Args:
        config: Physical parameters of the NAND chip.
    """

    def __init__(self, config: Optional[NANDConfig] = None) -> None:
        if config is None:
            config = NANDConfig()
        self.config = config
        self._total_blocks = (config.total_size_mb * 1024) // config.erase_block_size_kb
        self.blocks: List[NANDBlock] = [
            NANDBlock(index=i) for i in range(self._total_blocks)
        ]
        # Simple data store keyed by block index
        self._data: Dict[int, bytes] = {}

    # -- properties -------------------------------------------------------

    @property
    def total_blocks(self) -> int:
        return self._total_blocks

    # -- write / read / erase --------------------------------------------

    def write_block(self, index: int, data: bytes) -> None:
        """Write data to a block, incrementing its erase count.

        Raises:
            IndexError: If *index* is out of range.
            IOError: If the block is marked BAD.
        """
        self._validate_index(index)
        block = self.blocks[index]
        if block.status == BlockStatus.BAD:
            raise IOError(f"Cannot write to bad block {index}")
        block.erase_count += 1
        block.last_written = datetime.now()
        self._data[index] = data
        self._update_block_status(block)

    def read_block(self, index: int) -> bytes:
        """Read data from a block.

        Raises:
            IndexError: If *index* is out of range.
            IOError: If the block is marked BAD.
        """
        self._validate_index(index)
        block = self.blocks[index]
        if block.status == BlockStatus.BAD:
            raise IOError(f"Cannot read from bad block {index}")
        return self._data.get(index, b"\xff" * self.config.erase_block_size_kb * 1024)

    def erase_block(self, index: int) -> None:
        """Erase a block, incrementing its erase count.

        Raises:
            IndexError: If *index* is out of range.
            IOError: If the block is marked BAD.
        """
        self._validate_index(index)
        block = self.blocks[index]
        if block.status == BlockStatus.BAD:
            raise IOError(f"Cannot erase bad block {index}")
        block.erase_count += 1
        self._data.pop(index, None)
        self._update_block_status(block)

    # -- statistics -------------------------------------------------------

    def get_wear_stats(self) -> Dict:
        """Return wear statistics across all blocks.

        Returns:
            Dictionary with min_erase, max_erase, avg_erase, bad_block_count,
            worn_block_count, and total_blocks.
        """
        good_blocks = [b for b in self.blocks if b.status != BlockStatus.BAD]
        erase_counts = [b.erase_count for b in good_blocks] if good_blocks else [0]
        bad_count = sum(1 for b in self.blocks if b.status == BlockStatus.BAD)
        worn_count = sum(1 for b in self.blocks if b.status == BlockStatus.WORN)

        return {
            "min_erase": min(erase_counts),
            "max_erase": max(erase_counts),
            "avg_erase": sum(erase_counts) / len(erase_counts) if erase_counts else 0,
            "bad_block_count": bad_count,
            "worn_block_count": worn_count,
            "total_blocks": self._total_blocks,
        }

    def get_block_status(self, index: int) -> BlockStatus:
        """Return the status of a specific block."""
        self._validate_index(index)
        return self.blocks[index].status

    # -- simulation -------------------------------------------------------

    def simulate_wear(self, write_pattern: Dict[int, int], duration_days: int) -> Dict:
        """Project wear over time given a daily write pattern.

        Args:
            write_pattern: Mapping of block index to daily erase cycles.
            duration_days: Number of days to simulate.

        Returns:
            Dictionary with projected stats and list of blocks that would
            reach BAD status.
        """
        projected_failures: List[int] = []
        for idx, daily_erases in write_pattern.items():
            self._validate_index(idx)
            block = self.blocks[idx]
            projected_total = block.erase_count + daily_erases * duration_days
            if projected_total >= self.config.max_erase_cycles:
                projected_failures.append(idx)

        return {
            "duration_days": duration_days,
            "blocks_monitored": len(write_pattern),
            "projected_failures": projected_failures,
            "failure_count": len(projected_failures),
        }

    def inject_bad_block(self, index: int) -> None:
        """Mark a block as BAD for testing purposes."""
        self._validate_index(index)
        self.blocks[index].status = BlockStatus.BAD

    # -- reporting --------------------------------------------------------

    def format_wear_report(self) -> str:
        """Generate a human-readable wear report."""
        stats = self.get_wear_stats()
        lines: List[str] = []
        lines.append("=" * 55)
        lines.append("NAND FLASH WEAR REPORT")
        lines.append("=" * 55)
        lines.append(f"Total blocks:       {stats['total_blocks']}")
        lines.append(f"Bad blocks:         {stats['bad_block_count']}")
        lines.append(f"Worn blocks:        {stats['worn_block_count']}")
        lines.append(f"Min erase count:    {stats['min_erase']}")
        lines.append(f"Max erase count:    {stats['max_erase']}")
        lines.append(f"Avg erase count:    {stats['avg_erase']:.1f}")
        lines.append(f"Max erase cycles:   {self.config.max_erase_cycles}")
        if stats["max_erase"] > 0:
            remaining_pct = (
                (self.config.max_erase_cycles - stats["max_erase"])
                / self.config.max_erase_cycles
                * 100
            )
            lines.append(f"Remaining life:     {remaining_pct:.1f}%")
        else:
            lines.append("Remaining life:     100.0%")
        lines.append("=" * 55)
        return "\n".join(lines)

    # -- internal ---------------------------------------------------------

    def _validate_index(self, index: int) -> None:
        if index < 0 or index >= self._total_blocks:
            raise IndexError(
                f"Block index {index} out of range [0, {self._total_blocks})"
            )

    def _update_block_status(self, block: NANDBlock) -> None:
        """Update block status based on erase count thresholds."""
        if block.erase_count >= self.config.max_erase_cycles:
            block.status = BlockStatus.BAD
        elif block.erase_count >= int(self.config.max_erase_cycles * 0.8):
            block.status = BlockStatus.WORN


# ---------------------------------------------------------------------------
# Daily write simulation
# ---------------------------------------------------------------------------

def simulate_daily_writes(
    nand: SimulatedNAND,
    services_config: Optional[Dict[str, int]] = None,
) -> Dict:
    """Simulate one day of typical Squeezebox Touch usage.

    Default service write patterns (KB/day):
        - logs: ~100 KB
        - settings: ~1 KB
        - lms_cache: ~500 KB

    Args:
        nand: Simulated NAND device.
        services_config: Override mapping of service name to daily KB written.

    Returns:
        Dictionary with total_kb_written and blocks_affected.
    """
    if services_config is None:
        services_config = {
            "logs": 100,
            "settings": 1,
            "lms_cache": 500,
        }

    total_kb = sum(services_config.values())
    block_size_kb = nand.config.erase_block_size_kb
    blocks_needed = max(1, (total_kb + block_size_kb - 1) // block_size_kb)

    # Spread writes across sequential blocks starting from a midpoint
    start_block = nand.total_blocks // 2
    blocks_affected: List[int] = []
    for i in range(blocks_needed):
        idx = (start_block + i) % nand.total_blocks
        block = nand.blocks[idx]
        if block.status == BlockStatus.BAD:
            continue
        data = b"\xaa" * (block_size_kb * 1024)
        nand.write_block(idx, data)
        blocks_affected.append(idx)

    return {
        "total_kb_written": total_kb,
        "blocks_affected": blocks_affected,
        "blocks_affected_count": len(blocks_affected),
    }


# ---------------------------------------------------------------------------
# Lifetime estimation
# ---------------------------------------------------------------------------

def estimate_device_lifetime(
    nand: SimulatedNAND,
    daily_writes_mb: float,
) -> Dict:
    """Estimate device lifetime in years based on daily write volume.

    Args:
        nand: Simulated NAND device (uses config for capacity and limits).
        daily_writes_mb: Estimated daily writes in megabytes.

    Returns:
        Dictionary with estimated_years and confidence level.
    """
    if daily_writes_mb <= 0:
        return {
            "estimated_years": float("inf"),
            "confidence": "high",
            "daily_writes_mb": 0.0,
        }

    total_capacity_mb = nand.config.total_size_mb
    max_cycles = nand.config.max_erase_cycles

    # Total writable MB over device lifetime
    total_writable_mb = total_capacity_mb * max_cycles
    days = total_writable_mb / daily_writes_mb
    years = days / 365.25

    # Confidence based on how aggressive the writes are
    if years > 20:
        confidence = "high"
    elif years > 5:
        confidence = "medium"
    else:
        confidence = "low"

    return {
        "estimated_years": round(years, 1),
        "confidence": confidence,
        "daily_writes_mb": round(daily_writes_mb, 2),
    }
