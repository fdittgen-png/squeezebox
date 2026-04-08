"""Tests for tools.partition_simulator module.

Tests cover:
- PartitionType enum values
- SimulatedPartition dataclass
- PartitionTable dataclass
- SQUEEZEBOX_LAYOUT defaults
- create_partition_files
- write_partition / read_partition / verify_partition cycle
- A/B slot switching
- Bootcount increment and rollback trigger
- Full update cycle (write -> switch -> verify)
- Rollback on bad image
- SimulatedFlashDevice context manager
- format_partition_table output
"""

import hashlib

import pytest

from tools.partition_simulator import (
    PartitionType,
    SimulatedPartition,
    PartitionTable,
    SQUEEZEBOX_LAYOUT,
    create_partition_files,
    write_partition,
    read_partition,
    verify_partition,
    switch_active_slot,
    increment_bootcount,
    check_rollback_needed,
    perform_rollback,
    simulate_update_cycle,
    format_partition_table,
    SimulatedFlashDevice,
)


# ---------------------------------------------------------------------------
# PartitionType enum
# ---------------------------------------------------------------------------

class TestPartitionType:
    def test_bootloader(self):
        assert PartitionType.BOOTLOADER.value == "bootloader"

    def test_kernel_a(self):
        assert PartitionType.KERNEL_A.value == "kernel_a"

    def test_kernel_b(self):
        assert PartitionType.KERNEL_B.value == "kernel_b"

    def test_rootfs_a(self):
        assert PartitionType.ROOTFS_A.value == "rootfs_a"

    def test_rootfs_b(self):
        assert PartitionType.ROOTFS_B.value == "rootfs_b"

    def test_overlay(self):
        assert PartitionType.OVERLAY.value == "overlay"

    def test_config(self):
        assert PartitionType.CONFIG.value == "config"

    def test_count(self):
        assert len(PartitionType) == 7


# ---------------------------------------------------------------------------
# SimulatedPartition dataclass
# ---------------------------------------------------------------------------

class TestSimulatedPartition:
    def test_basic_construction(self):
        p = SimulatedPartition(
            name="Test",
            partition_type=PartitionType.KERNEL_A,
            file_path="test.bin",
            size_mb=10.0,
            writable=False,
        )
        assert p.name == "Test"
        assert p.partition_type == PartitionType.KERNEL_A
        assert p.file_path == "test.bin"
        assert p.size_mb == 10.0
        assert p.writable is False

    def test_writable_partition(self):
        p = SimulatedPartition(
            name="Overlay",
            partition_type=PartitionType.OVERLAY,
            file_path="overlay.bin",
            size_mb=20.0,
            writable=True,
        )
        assert p.writable is True


# ---------------------------------------------------------------------------
# PartitionTable dataclass
# ---------------------------------------------------------------------------

class TestPartitionTable:
    def test_default_slot(self):
        t = PartitionTable(partitions=[])
        assert t.active_slot == "A"

    def test_default_bootcount(self):
        t = PartitionTable(partitions=[])
        assert t.bootcount == 0

    def test_custom_slot(self):
        t = PartitionTable(partitions=[], active_slot="B")
        assert t.active_slot == "B"

    def test_custom_bootcount(self):
        t = PartitionTable(partitions=[], bootcount=5)
        assert t.bootcount == 5


# ---------------------------------------------------------------------------
# SQUEEZEBOX_LAYOUT
# ---------------------------------------------------------------------------

class TestSqueezeboxLayout:
    def test_has_redboot(self):
        names = {p.name for p in SQUEEZEBOX_LAYOUT}
        assert "RedBoot" in names

    def test_has_kernel_a(self):
        types = {p.partition_type for p in SQUEEZEBOX_LAYOUT}
        assert PartitionType.KERNEL_A in types

    def test_has_kernel_b(self):
        types = {p.partition_type for p in SQUEEZEBOX_LAYOUT}
        assert PartitionType.KERNEL_B in types

    def test_has_overlay(self):
        types = {p.partition_type for p in SQUEEZEBOX_LAYOUT}
        assert PartitionType.OVERLAY in types

    def test_has_config(self):
        types = {p.partition_type for p in SQUEEZEBOX_LAYOUT}
        assert PartitionType.CONFIG in types

    def test_redboot_readonly(self):
        rb = next(p for p in SQUEEZEBOX_LAYOUT if p.name == "RedBoot")
        assert rb.writable is False

    def test_overlay_writable(self):
        ov = next(
            p for p in SQUEEZEBOX_LAYOUT if p.partition_type == PartitionType.OVERLAY
        )
        assert ov.writable is True

    def test_redboot_size(self):
        rb = next(p for p in SQUEEZEBOX_LAYOUT if p.name == "RedBoot")
        assert rb.size_mb == 0.25

    def test_kernel_a_size(self):
        ka = next(
            p for p in SQUEEZEBOX_LAYOUT if p.partition_type == PartitionType.KERNEL_A
        )
        assert ka.size_mb == 22.0


# ---------------------------------------------------------------------------
# create_partition_files
# ---------------------------------------------------------------------------

class TestCreatePartitionFiles:
    def test_creates_files(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("A", PartitionType.KERNEL_A, "a.bin", 1.0, False),
                SimulatedPartition("B", PartitionType.KERNEL_B, "b.bin", 1.0, False),
            ]
        )
        create_partition_files(table, tmp_path)
        assert (tmp_path / "a.bin").exists()
        assert (tmp_path / "b.bin").exists()

    def test_correct_size(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("A", PartitionType.KERNEL_A, "a.bin", 0.5, False),
            ]
        )
        create_partition_files(table, tmp_path)
        assert (tmp_path / "a.bin").stat().st_size == int(0.5 * 1024 * 1024)

    def test_files_are_zeroed(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("A", PartitionType.KERNEL_A, "a.bin", 0.001, False),
            ]
        )
        create_partition_files(table, tmp_path)
        data = (tmp_path / "a.bin").read_bytes()
        assert all(b == 0 for b in data)

    def test_creates_base_dir(self, tmp_path):
        subdir = tmp_path / "nested" / "dir"
        table = PartitionTable(
            partitions=[
                SimulatedPartition("A", PartitionType.KERNEL_A, "a.bin", 0.001, False),
            ]
        )
        create_partition_files(table, subdir)
        assert subdir.exists()
        assert (subdir / "a.bin").exists()


# ---------------------------------------------------------------------------
# write / read / verify cycle
# ---------------------------------------------------------------------------

class TestWriteReadVerify:
    def _make_table_and_files(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 1.0, False),
                SimulatedPartition("KB", PartitionType.KERNEL_B, "kb.bin", 1.0, False),
            ]
        )
        create_partition_files(table, tmp_path)
        return table

    def test_write_and_read(self, tmp_path):
        table = self._make_table_and_files(tmp_path)
        img = tmp_path / "image.bin"
        img.write_bytes(b"\xde\xad" * 100)
        write_partition(table, "A", img, tmp_path)
        out = tmp_path / "output.bin"
        read_partition(table, "A", out, tmp_path)
        data = out.read_bytes()
        assert data[:200] == b"\xde\xad" * 100

    def test_write_preserves_data(self, tmp_path):
        table = self._make_table_and_files(tmp_path)
        img = tmp_path / "image.bin"
        content = b"firmware_data_here"
        img.write_bytes(content)
        write_partition(table, "B", img, tmp_path)
        part_data = (tmp_path / "kb.bin").read_bytes()
        assert part_data[: len(content)] == content

    def test_write_zero_pads(self, tmp_path):
        table = self._make_table_and_files(tmp_path)
        img = tmp_path / "image.bin"
        img.write_bytes(b"\x01" * 10)
        write_partition(table, "A", img, tmp_path)
        data = (tmp_path / "ka.bin").read_bytes()
        assert len(data) == int(1.0 * 1024 * 1024)
        assert data[10:20] == b"\x00" * 10

    def test_write_too_large_raises(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition(
                    "KA", PartitionType.KERNEL_A, "ka.bin", 0.001, False
                ),
            ]
        )
        create_partition_files(table, tmp_path)
        img = tmp_path / "big.bin"
        img.write_bytes(b"\xff" * (2 * 1024 * 1024))
        with pytest.raises(ValueError, match="exceeds"):
            write_partition(table, "A", img, tmp_path)

    def test_verify_correct_checksum(self, tmp_path):
        table = self._make_table_and_files(tmp_path)
        img = tmp_path / "image.bin"
        img.write_bytes(b"\xab" * 512)
        write_partition(table, "A", img, tmp_path)
        expected = hashlib.sha256((tmp_path / "ka.bin").read_bytes()).hexdigest()
        assert verify_partition(table, "A", expected, tmp_path)

    def test_verify_wrong_checksum(self, tmp_path):
        table = self._make_table_and_files(tmp_path)
        assert not verify_partition(table, "A", "0" * 64, tmp_path)


# ---------------------------------------------------------------------------
# Slot switching
# ---------------------------------------------------------------------------

class TestSlotSwitching:
    def test_switch_a_to_b(self):
        table = PartitionTable(partitions=[], active_slot="A", bootcount=2)
        switch_active_slot(table)
        assert table.active_slot == "B"
        assert table.bootcount == 0

    def test_switch_b_to_a(self):
        table = PartitionTable(partitions=[], active_slot="B")
        switch_active_slot(table)
        assert table.active_slot == "A"

    def test_double_switch_returns(self):
        table = PartitionTable(partitions=[], active_slot="A")
        switch_active_slot(table)
        switch_active_slot(table)
        assert table.active_slot == "A"


# ---------------------------------------------------------------------------
# Bootcount and rollback
# ---------------------------------------------------------------------------

class TestBootcountRollback:
    def test_increment(self):
        table = PartitionTable(partitions=[])
        increment_bootcount(table)
        assert table.bootcount == 1

    def test_multiple_increments(self):
        table = PartitionTable(partitions=[])
        for _ in range(5):
            increment_bootcount(table)
        assert table.bootcount == 5

    def test_rollback_not_needed(self):
        table = PartitionTable(partitions=[], bootcount=2)
        assert not check_rollback_needed(table, max_boots=3)

    def test_rollback_needed(self):
        table = PartitionTable(partitions=[], bootcount=4)
        assert check_rollback_needed(table, max_boots=3)

    def test_rollback_at_boundary(self):
        table = PartitionTable(partitions=[], bootcount=3)
        assert not check_rollback_needed(table, max_boots=3)

    def test_perform_rollback(self):
        table = PartitionTable(partitions=[], active_slot="B", bootcount=5)
        perform_rollback(table)
        assert table.active_slot == "A"
        assert table.bootcount == 0


# ---------------------------------------------------------------------------
# Full update cycle
# ---------------------------------------------------------------------------

class TestUpdateCycle:
    def _make_env(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 1.0, False),
                SimulatedPartition("KB", PartitionType.KERNEL_B, "kb.bin", 1.0, False),
            ]
        )
        create_partition_files(table, tmp_path)
        img = tmp_path / "firmware.bin"
        img.write_bytes(b"\xfe\xed" * 256)
        return table, img

    def test_successful_update(self, tmp_path):
        table, img = self._make_env(tmp_path)
        result = simulate_update_cycle(table, img, tmp_path)
        assert result["success"] is True

    def test_slot_switches_on_success(self, tmp_path):
        table, img = self._make_env(tmp_path)
        assert table.active_slot == "A"
        simulate_update_cycle(table, img, tmp_path)
        assert table.active_slot == "B"

    def test_bootcount_reset_on_success(self, tmp_path):
        table, img = self._make_env(tmp_path)
        simulate_update_cycle(table, img, tmp_path)
        assert table.bootcount == 0

    def test_has_all_steps(self, tmp_path):
        table, img = self._make_env(tmp_path)
        result = simulate_update_cycle(table, img, tmp_path)
        step_names = [s["step"] for s in result["steps"]]
        assert "verify_image_checksum" in step_names
        assert "write_inactive_partition" in step_names
        assert "verify_written_data" in step_names
        assert "switch_active_slot" in step_names
        assert "boot_check" in step_names

    def test_rollback_on_empty_image(self, tmp_path):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 1.0, False),
                SimulatedPartition("KB", PartitionType.KERNEL_B, "kb.bin", 1.0, False),
            ]
        )
        create_partition_files(table, tmp_path)
        img = tmp_path / "bad.bin"
        img.write_bytes(b"\x00" * 2048)  # all zeros => boot_check fails
        result = simulate_update_cycle(table, img, tmp_path)
        assert result["success"] is False
        # Rolled back to original slot A
        assert table.active_slot == "A"

    def test_writes_to_inactive(self, tmp_path):
        table, img = self._make_env(tmp_path)
        table.active_slot = "A"
        simulate_update_cycle(table, img, tmp_path)
        # The image was written to KB (inactive was B)
        kb_data = (tmp_path / "kb.bin").read_bytes()
        assert kb_data[:4] == b"\xfe\xed\xfe\xed"


# ---------------------------------------------------------------------------
# SimulatedFlashDevice
# ---------------------------------------------------------------------------

class TestSimulatedFlashDevice:
    def test_context_manager_creates_files(self, tmp_path):
        base = tmp_path / "device"
        with SimulatedFlashDevice(base) as dev:
            for p in dev.table.partitions:
                assert (base / p.file_path).exists()

    def test_context_manager_cleans_up(self, tmp_path):
        base = tmp_path / "device"
        with SimulatedFlashDevice(base):
            pass
        assert not base.exists()

    def test_update_via_device(self, tmp_path):
        base = tmp_path / "device"
        img = tmp_path / "fw.bin"
        img.write_bytes(b"\xca\xfe" * 512)
        with SimulatedFlashDevice(base) as dev:
            result = dev.update(img)
            assert result["success"] is True

    def test_rollback_via_device(self, tmp_path):
        base = tmp_path / "device"
        with SimulatedFlashDevice(base) as dev:
            assert dev.table.active_slot == "A"
            dev.rollback()
            assert dev.table.active_slot == "B"

    def test_get_status(self, tmp_path):
        base = tmp_path / "device"
        with SimulatedFlashDevice(base) as dev:
            status = dev.get_status()
            assert "active_slot" in status
            assert "bootcount" in status
            assert "partitions" in status
            assert status["active_slot"] == "A"

    def test_custom_layout(self, tmp_path):
        base = tmp_path / "custom"
        layout = [
            SimulatedPartition("KA", PartitionType.KERNEL_A, "k_a.bin", 0.5, False),
            SimulatedPartition("KB", PartitionType.KERNEL_B, "k_b.bin", 0.5, False),
        ]
        with SimulatedFlashDevice(base, layout=layout) as dev:
            assert len(dev.table.partitions) == 2

    def test_setup_and_cleanup_manual(self, tmp_path):
        base = tmp_path / "manual"
        dev = SimulatedFlashDevice(base)
        dev.setup()
        assert base.exists()
        dev.cleanup()
        assert not base.exists()


# ---------------------------------------------------------------------------
# format_partition_table
# ---------------------------------------------------------------------------

class TestFormatPartitionTable:
    def test_contains_header(self):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 22.0, False),
            ]
        )
        text = format_partition_table(table)
        assert "PARTITION TABLE" in text

    def test_shows_active_slot(self):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 22.0, False),
            ],
            active_slot="B",
        )
        text = format_partition_table(table)
        assert "Active Slot: B" in text

    def test_shows_bootcount(self):
        table = PartitionTable(
            partitions=[],
            bootcount=3,
        )
        text = format_partition_table(table)
        assert "Bootcount: 3" in text

    def test_shows_partition_names(self):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("RedBoot", PartitionType.BOOTLOADER, "rb.bin", 0.25, False),
                SimulatedPartition("Kernel_A", PartitionType.KERNEL_A, "ka.bin", 22.0, False),
            ]
        )
        text = format_partition_table(table)
        assert "RedBoot" in text
        assert "Kernel_A" in text

    def test_shows_active_inactive(self):
        table = PartitionTable(
            partitions=[
                SimulatedPartition("KA", PartitionType.KERNEL_A, "ka.bin", 22.0, False),
                SimulatedPartition("KB", PartitionType.KERNEL_B, "kb.bin", 22.0, False),
            ],
            active_slot="A",
        )
        text = format_partition_table(table)
        assert "ACTIVE" in text
        assert "INACTIVE" in text

    def test_returns_string(self):
        table = PartitionTable(partitions=[])
        assert isinstance(format_partition_table(table), str)
