"""Tests for tools.flash_simulator module.

Tests cover:
- NANDConfig dataclass
- BlockStatus enum
- NANDBlock dataclass
- SimulatedNAND write / read / erase operations
- Bad block injection and handling
- Wear statistics calculation
- Wear simulation projection
- Daily write simulation
- Lifetime estimation
- Wear report formatting
"""

import pytest

from tools.flash_simulator import (
    NANDConfig,
    BlockStatus,
    NANDBlock,
    SimulatedNAND,
    simulate_daily_writes,
    estimate_device_lifetime,
)


# ---------------------------------------------------------------------------
# NANDConfig
# ---------------------------------------------------------------------------

class TestNANDConfig:
    def test_defaults(self):
        c = NANDConfig()
        assert c.total_size_mb == 128
        assert c.erase_block_size_kb == 128
        assert c.page_size_bytes == 2048
        assert c.max_erase_cycles == 100_000

    def test_custom(self):
        c = NANDConfig(total_size_mb=256, max_erase_cycles=50_000)
        assert c.total_size_mb == 256
        assert c.max_erase_cycles == 50_000


# ---------------------------------------------------------------------------
# BlockStatus enum
# ---------------------------------------------------------------------------

class TestBlockStatus:
    def test_good(self):
        assert BlockStatus.GOOD.value == "good"

    def test_worn(self):
        assert BlockStatus.WORN.value == "worn"

    def test_bad(self):
        assert BlockStatus.BAD.value == "bad"

    def test_reserved(self):
        assert BlockStatus.RESERVED.value == "reserved"

    def test_count(self):
        assert len(BlockStatus) == 4


# ---------------------------------------------------------------------------
# NANDBlock
# ---------------------------------------------------------------------------

class TestNANDBlock:
    def test_defaults(self):
        b = NANDBlock(index=0)
        assert b.index == 0
        assert b.erase_count == 0
        assert b.status == BlockStatus.GOOD
        assert b.last_written is None

    def test_custom(self):
        b = NANDBlock(index=5, erase_count=100, status=BlockStatus.WORN)
        assert b.index == 5
        assert b.erase_count == 100
        assert b.status == BlockStatus.WORN


# ---------------------------------------------------------------------------
# SimulatedNAND — initialization
# ---------------------------------------------------------------------------

class TestSimulatedNANDInit:
    def test_default_block_count(self):
        nand = SimulatedNAND()
        # 128 MB / 128 KB = 1024 blocks
        assert nand.total_blocks == 1024

    def test_custom_config(self):
        cfg = NANDConfig(total_size_mb=64, erase_block_size_kb=64)
        nand = SimulatedNAND(cfg)
        assert nand.total_blocks == 1024  # 64*1024/64 = 1024

    def test_all_blocks_good(self):
        nand = SimulatedNAND()
        for b in nand.blocks:
            assert b.status == BlockStatus.GOOD


# ---------------------------------------------------------------------------
# write / read / erase
# ---------------------------------------------------------------------------

class TestWriteReadErase:
    def test_write_increments_erase(self):
        nand = SimulatedNAND()
        nand.write_block(0, b"\xaa" * 1024)
        assert nand.blocks[0].erase_count == 1

    def test_write_sets_last_written(self):
        nand = SimulatedNAND()
        nand.write_block(0, b"\xaa")
        assert nand.blocks[0].last_written is not None

    def test_read_returns_written_data(self):
        nand = SimulatedNAND()
        data = b"hello nand"
        nand.write_block(0, data)
        assert nand.read_block(0) == data

    def test_read_unwritten_returns_ff(self):
        nand = SimulatedNAND()
        data = nand.read_block(0)
        assert all(b == 0xFF for b in data)

    def test_erase_increments_count(self):
        nand = SimulatedNAND()
        nand.erase_block(0)
        assert nand.blocks[0].erase_count == 1

    def test_erase_clears_data(self):
        nand = SimulatedNAND()
        nand.write_block(0, b"data")
        nand.erase_block(0)
        data = nand.read_block(0)
        assert all(b == 0xFF for b in data)

    def test_out_of_range_raises(self):
        nand = SimulatedNAND()
        with pytest.raises(IndexError):
            nand.write_block(9999, b"x")

    def test_negative_index_raises(self):
        nand = SimulatedNAND()
        with pytest.raises(IndexError):
            nand.read_block(-1)


# ---------------------------------------------------------------------------
# Bad block injection
# ---------------------------------------------------------------------------

class TestBadBlockInjection:
    def test_inject_bad_block(self):
        nand = SimulatedNAND()
        nand.inject_bad_block(10)
        assert nand.blocks[10].status == BlockStatus.BAD

    def test_write_to_bad_block_raises(self):
        nand = SimulatedNAND()
        nand.inject_bad_block(5)
        with pytest.raises(IOError, match="bad block"):
            nand.write_block(5, b"data")

    def test_read_from_bad_block_raises(self):
        nand = SimulatedNAND()
        nand.inject_bad_block(5)
        with pytest.raises(IOError, match="bad block"):
            nand.read_block(5)

    def test_erase_bad_block_raises(self):
        nand = SimulatedNAND()
        nand.inject_bad_block(5)
        with pytest.raises(IOError, match="bad block"):
            nand.erase_block(5)

    def test_get_block_status(self):
        nand = SimulatedNAND()
        assert nand.get_block_status(0) == BlockStatus.GOOD
        nand.inject_bad_block(0)
        assert nand.get_block_status(0) == BlockStatus.BAD


# ---------------------------------------------------------------------------
# Wear status transitions
# ---------------------------------------------------------------------------

class TestWearTransitions:
    def test_becomes_worn(self):
        cfg = NANDConfig(max_erase_cycles=100)
        nand = SimulatedNAND(cfg)
        for _ in range(80):
            nand.write_block(0, b"x")
        assert nand.blocks[0].status == BlockStatus.WORN

    def test_becomes_bad_at_max(self):
        cfg = NANDConfig(max_erase_cycles=10)
        nand = SimulatedNAND(cfg)
        for _ in range(10):
            nand.write_block(0, b"x")
        assert nand.blocks[0].status == BlockStatus.BAD


# ---------------------------------------------------------------------------
# Wear statistics
# ---------------------------------------------------------------------------

class TestWearStats:
    def test_initial_stats(self):
        nand = SimulatedNAND()
        stats = nand.get_wear_stats()
        assert stats["min_erase"] == 0
        assert stats["max_erase"] == 0
        assert stats["avg_erase"] == 0
        assert stats["bad_block_count"] == 0

    def test_after_writes(self):
        nand = SimulatedNAND()
        nand.write_block(0, b"a")
        nand.write_block(0, b"b")
        nand.write_block(1, b"c")
        stats = nand.get_wear_stats()
        assert stats["max_erase"] == 2
        assert stats["min_erase"] == 0

    def test_bad_block_counted(self):
        nand = SimulatedNAND()
        nand.inject_bad_block(0)
        nand.inject_bad_block(1)
        stats = nand.get_wear_stats()
        assert stats["bad_block_count"] == 2

    def test_worn_block_counted(self):
        cfg = NANDConfig(max_erase_cycles=100)
        nand = SimulatedNAND(cfg)
        for _ in range(80):
            nand.write_block(0, b"x")
        stats = nand.get_wear_stats()
        assert stats["worn_block_count"] == 1


# ---------------------------------------------------------------------------
# simulate_wear
# ---------------------------------------------------------------------------

class TestSimulateWear:
    def test_no_failures_low_writes(self):
        nand = SimulatedNAND()
        result = nand.simulate_wear({0: 1, 1: 1}, duration_days=100)
        assert result["failure_count"] == 0

    def test_projected_failure(self):
        cfg = NANDConfig(max_erase_cycles=100)
        nand = SimulatedNAND(cfg)
        result = nand.simulate_wear({0: 10}, duration_days=11)
        # 10 * 11 = 110 >= 100
        assert 0 in result["projected_failures"]

    def test_returns_duration(self):
        nand = SimulatedNAND()
        result = nand.simulate_wear({}, duration_days=365)
        assert result["duration_days"] == 365


# ---------------------------------------------------------------------------
# Daily write simulation
# ---------------------------------------------------------------------------

class TestDailyWrites:
    def test_default_services(self):
        nand = SimulatedNAND()
        result = simulate_daily_writes(nand)
        assert result["total_kb_written"] == 601  # 100 + 1 + 500

    def test_custom_services(self):
        nand = SimulatedNAND()
        result = simulate_daily_writes(nand, {"custom": 256})
        assert result["total_kb_written"] == 256

    def test_blocks_affected(self):
        nand = SimulatedNAND()
        result = simulate_daily_writes(nand)
        assert result["blocks_affected_count"] >= 1

    def test_skips_bad_blocks(self):
        nand = SimulatedNAND()
        mid = nand.total_blocks // 2
        nand.inject_bad_block(mid)
        result = simulate_daily_writes(nand)
        assert mid not in result["blocks_affected"]


# ---------------------------------------------------------------------------
# Lifetime estimation
# ---------------------------------------------------------------------------

class TestLifetimeEstimation:
    def test_zero_writes_infinite(self):
        nand = SimulatedNAND()
        result = estimate_device_lifetime(nand, 0.0)
        assert result["estimated_years"] == float("inf")

    def test_positive_writes(self):
        nand = SimulatedNAND()
        result = estimate_device_lifetime(nand, 1.0)
        assert result["estimated_years"] > 0
        assert result["estimated_years"] < float("inf")

    def test_heavy_writes_shorter(self):
        nand = SimulatedNAND()
        light = estimate_device_lifetime(nand, 0.1)
        heavy = estimate_device_lifetime(nand, 10.0)
        assert light["estimated_years"] > heavy["estimated_years"]

    def test_confidence_high_for_low_writes(self):
        nand = SimulatedNAND()
        result = estimate_device_lifetime(nand, 0.001)
        assert result["confidence"] == "high"

    def test_confidence_low_for_heavy_writes(self):
        cfg = NANDConfig(total_size_mb=1, max_erase_cycles=100)
        nand = SimulatedNAND(cfg)
        result = estimate_device_lifetime(nand, 100.0)
        assert result["confidence"] == "low"

    def test_returns_daily_writes(self):
        nand = SimulatedNAND()
        result = estimate_device_lifetime(nand, 2.5)
        assert result["daily_writes_mb"] == 2.5


# ---------------------------------------------------------------------------
# Wear report formatting
# ---------------------------------------------------------------------------

class TestWearReport:
    def test_contains_header(self):
        nand = SimulatedNAND()
        report = nand.format_wear_report()
        assert "NAND FLASH WEAR REPORT" in report

    def test_contains_total_blocks(self):
        nand = SimulatedNAND()
        report = nand.format_wear_report()
        assert "Total blocks:" in report

    def test_contains_bad_blocks(self):
        nand = SimulatedNAND()
        report = nand.format_wear_report()
        assert "Bad blocks:" in report

    def test_contains_remaining_life(self):
        nand = SimulatedNAND()
        report = nand.format_wear_report()
        assert "Remaining life:" in report

    def test_after_writes_shows_stats(self):
        nand = SimulatedNAND()
        nand.write_block(0, b"x")
        report = nand.format_wear_report()
        assert "Max erase count:" in report
        # Should show 1 somewhere
        assert "1" in report

    def test_returns_string(self):
        nand = SimulatedNAND()
        assert isinstance(nand.format_wear_report(), str)
