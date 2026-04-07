"""Tests for tools.flash_manager module.

Tests cover:
- WriteTarget enum values
- WriteAuditEntry dataclass construction
- TmpfsMount dataclass construction
- DEFAULT_WRITE_AUDIT inventory
- DEFAULT_TMPFS_MOUNTS inventory
- audit_write_operations risk classification
- generate_tmpfs_fstab content
- generate_logrotate_config content
- estimate_flash_lifetime calculations
- generate_wear_monitor_script content
- format_wear_report formatting
"""

import pytest

from tools.flash_manager import (
    WriteTarget,
    WriteAuditEntry,
    TmpfsMount,
    DEFAULT_WRITE_AUDIT,
    DEFAULT_TMPFS_MOUNTS,
    audit_write_operations,
    generate_tmpfs_fstab,
    generate_logrotate_config,
    estimate_flash_lifetime,
    generate_wear_monitor_script,
    format_wear_report,
)


# ---------------------------------------------------------------------------
# WriteTarget enum
# ---------------------------------------------------------------------------

class TestWriteTarget:
    def test_tmpfs(self):
        assert WriteTarget.TMPFS.value == "tmpfs"

    def test_flash_ubifs(self):
        assert WriteTarget.FLASH_UBIFS.value == "flash_ubifs"

    def test_flash_cramfs(self):
        assert WriteTarget.FLASH_CRAMFS.value == "flash_cramfs"

    def test_count(self):
        assert len(WriteTarget) == 3


# ---------------------------------------------------------------------------
# WriteAuditEntry dataclass
# ---------------------------------------------------------------------------

class TestWriteAuditEntry:
    def test_basic_construction(self):
        entry = WriteAuditEntry(
            path="/var/log",
            frequency="per-minute",
            size_estimate_kb=50,
            current_target=WriteTarget.FLASH_UBIFS,
            recommended_target=WriteTarget.TMPFS,
        )
        assert entry.path == "/var/log"
        assert entry.frequency == "per-minute"

    def test_default_notes(self):
        entry = WriteAuditEntry(
            path="/tmp",
            frequency="per-second",
            size_estimate_kb=100,
            current_target=WriteTarget.TMPFS,
            recommended_target=WriteTarget.TMPFS,
        )
        assert entry.notes == ""

    def test_custom_notes(self):
        entry = WriteAuditEntry(
            path="/data",
            frequency="per-boot",
            size_estimate_kb=10,
            current_target=WriteTarget.FLASH_UBIFS,
            recommended_target=WriteTarget.FLASH_UBIFS,
            notes="OK as-is.",
        )
        assert entry.notes == "OK as-is."


# ---------------------------------------------------------------------------
# TmpfsMount dataclass
# ---------------------------------------------------------------------------

class TestTmpfsMount:
    def test_basic_construction(self):
        m = TmpfsMount(mount_point="/tmp", size_mb=10, purpose="Temp files")
        assert m.mount_point == "/tmp"
        assert m.size_mb == 10

    def test_purpose_field(self):
        m = TmpfsMount(mount_point="/var/log", size_mb=2, purpose="Logs")
        assert m.purpose == "Logs"


# ---------------------------------------------------------------------------
# DEFAULT_WRITE_AUDIT
# ---------------------------------------------------------------------------

class TestDefaultWriteAudit:
    def test_minimum_entries(self):
        assert len(DEFAULT_WRITE_AUDIT) >= 4

    def test_var_log_present(self):
        paths = {e.path for e in DEFAULT_WRITE_AUDIT}
        assert "/var/log" in paths

    def test_tmp_present(self):
        paths = {e.path for e in DEFAULT_WRITE_AUDIT}
        assert "/tmp" in paths

    def test_settings_present(self):
        # At least one per-boot settings entry
        per_boot = [e for e in DEFAULT_WRITE_AUDIT if e.frequency == "per-boot"]
        assert len(per_boot) >= 1

    def test_lms_cache_present(self):
        paths = {e.path for e in DEFAULT_WRITE_AUDIT}
        assert any("cache" in p for p in paths)

    def test_all_have_valid_targets(self):
        for entry in DEFAULT_WRITE_AUDIT:
            assert isinstance(entry.current_target, WriteTarget)
            assert isinstance(entry.recommended_target, WriteTarget)


# ---------------------------------------------------------------------------
# DEFAULT_TMPFS_MOUNTS
# ---------------------------------------------------------------------------

class TestDefaultTmpfsMounts:
    def test_var_log_mount(self):
        mps = {m.mount_point for m in DEFAULT_TMPFS_MOUNTS}
        assert "/var/log" in mps

    def test_tmp_mount(self):
        mps = {m.mount_point for m in DEFAULT_TMPFS_MOUNTS}
        assert "/tmp" in mps

    def test_var_run_mount(self):
        mps = {m.mount_point for m in DEFAULT_TMPFS_MOUNTS}
        assert "/var/run" in mps

    def test_var_log_size(self):
        vl = next(m for m in DEFAULT_TMPFS_MOUNTS if m.mount_point == "/var/log")
        assert vl.size_mb == 2

    def test_tmp_size(self):
        tmp = next(m for m in DEFAULT_TMPFS_MOUNTS if m.mount_point == "/tmp")
        assert tmp.size_mb == 10

    def test_var_run_size(self):
        vr = next(m for m in DEFAULT_TMPFS_MOUNTS if m.mount_point == "/var/run")
        assert vr.size_mb == 1


# ---------------------------------------------------------------------------
# audit_write_operations
# ---------------------------------------------------------------------------

class TestAuditWriteOperations:
    def test_returns_dict_with_keys(self):
        result = audit_write_operations()
        assert "high_risk" in result
        assert "medium_risk" in result
        assert "ok" in result

    def test_high_risk_contains_frequent_flash_writes(self):
        result = audit_write_operations()
        for entry in result["high_risk"]:
            assert entry.frequency in ("per-second", "per-minute")
            assert entry.current_target != entry.recommended_target

    def test_ok_entries_match_recommendation(self):
        result = audit_write_operations()
        for entry in result["ok"]:
            assert entry.current_target == entry.recommended_target

    def test_all_entries_classified(self):
        result = audit_write_operations()
        total = sum(len(v) for v in result.values())
        assert total == len(DEFAULT_WRITE_AUDIT)

    def test_custom_entries(self):
        entries = [
            WriteAuditEntry(
                path="/safe",
                frequency="per-boot",
                size_estimate_kb=1,
                current_target=WriteTarget.FLASH_UBIFS,
                recommended_target=WriteTarget.FLASH_UBIFS,
            ),
        ]
        result = audit_write_operations(entries)
        assert len(result["ok"]) == 1
        assert len(result["high_risk"]) == 0

    def test_per_second_is_high_risk(self):
        entries = [
            WriteAuditEntry(
                path="/fast",
                frequency="per-second",
                size_estimate_kb=10,
                current_target=WriteTarget.FLASH_UBIFS,
                recommended_target=WriteTarget.TMPFS,
            ),
        ]
        result = audit_write_operations(entries)
        assert len(result["high_risk"]) == 1

    def test_per_boot_mismatch_is_medium_risk(self):
        entries = [
            WriteAuditEntry(
                path="/boot",
                frequency="per-boot",
                size_estimate_kb=10,
                current_target=WriteTarget.FLASH_UBIFS,
                recommended_target=WriteTarget.TMPFS,
            ),
        ]
        result = audit_write_operations(entries)
        assert len(result["medium_risk"]) == 1

    def test_none_defaults(self):
        result = audit_write_operations(None)
        total = sum(len(v) for v in result.values())
        assert total == len(DEFAULT_WRITE_AUDIT)


# ---------------------------------------------------------------------------
# generate_tmpfs_fstab
# ---------------------------------------------------------------------------

class TestGenerateTmpfsFstab:
    def test_contains_tmpfs(self):
        fstab = generate_tmpfs_fstab()
        assert "tmpfs" in fstab

    def test_contains_mount_points(self):
        fstab = generate_tmpfs_fstab()
        assert "/var/log" in fstab
        assert "/tmp" in fstab
        assert "/var/run" in fstab

    def test_contains_sizes(self):
        fstab = generate_tmpfs_fstab()
        assert "size=2m" in fstab
        assert "size=10m" in fstab

    def test_contains_noatime(self):
        fstab = generate_tmpfs_fstab()
        assert "noatime" in fstab

    def test_custom_mounts(self):
        mounts = [TmpfsMount("/my/path", 5, "test")]
        fstab = generate_tmpfs_fstab(mounts)
        assert "/my/path" in fstab
        assert "size=5m" in fstab

    def test_returns_string(self):
        assert isinstance(generate_tmpfs_fstab(), str)


# ---------------------------------------------------------------------------
# generate_logrotate_config
# ---------------------------------------------------------------------------

class TestGenerateLogrotateConfig:
    def test_contains_messages(self):
        config = generate_logrotate_config()
        assert "/var/log/messages" in config

    def test_contains_syslog(self):
        config = generate_logrotate_config()
        assert "/var/log/syslog" in config

    def test_contains_daemon_log(self):
        config = generate_logrotate_config()
        assert "/var/log/daemon.log" in config

    def test_default_size(self):
        config = generate_logrotate_config()
        assert "size 100k" in config

    def test_default_rotate(self):
        config = generate_logrotate_config()
        assert "rotate 3" in config

    def test_custom_size(self):
        config = generate_logrotate_config(max_size_kb=50)
        assert "size 50k" in config

    def test_custom_rotate(self):
        config = generate_logrotate_config(max_files=5)
        assert "rotate 5" in config

    def test_contains_compress(self):
        config = generate_logrotate_config()
        assert "compress" in config

    def test_contains_copytruncate(self):
        config = generate_logrotate_config()
        assert "copytruncate" in config


# ---------------------------------------------------------------------------
# estimate_flash_lifetime
# ---------------------------------------------------------------------------

class TestEstimateFlashLifetime:
    def test_returns_dict(self):
        result = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        assert "estimated_years" in result
        assert "daily_writes_mb" in result

    def test_positive_lifetime(self):
        result = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        assert result["estimated_years"] > 0

    def test_positive_daily_writes(self):
        result = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        assert result["daily_writes_mb"] > 0

    def test_no_flash_writes_infinite(self):
        entries = [
            WriteAuditEntry(
                path="/tmp",
                frequency="per-second",
                size_estimate_kb=100,
                current_target=WriteTarget.TMPFS,
                recommended_target=WriteTarget.TMPFS,
            ),
        ]
        result = estimate_flash_lifetime(entries)
        assert result["estimated_years"] == float("inf")
        assert result["daily_writes_mb"] == 0.0

    def test_heavy_writes_shorter_lifetime(self):
        light = [
            WriteAuditEntry("/a", "per-boot", 1, WriteTarget.FLASH_UBIFS, WriteTarget.FLASH_UBIFS),
        ]
        heavy = [
            WriteAuditEntry("/b", "per-second", 100, WriteTarget.FLASH_UBIFS, WriteTarget.TMPFS),
        ]
        light_result = estimate_flash_lifetime(light)
        heavy_result = estimate_flash_lifetime(heavy)
        assert light_result["estimated_years"] > heavy_result["estimated_years"]

    def test_custom_nand_cycles(self):
        entries = [
            WriteAuditEntry("/a", "per-minute", 10, WriteTarget.FLASH_UBIFS, WriteTarget.TMPFS),
        ]
        result_low = estimate_flash_lifetime(entries, nand_write_cycles=1000)
        result_high = estimate_flash_lifetime(entries, nand_write_cycles=1000000)
        assert result_high["estimated_years"] > result_low["estimated_years"]


# ---------------------------------------------------------------------------
# generate_wear_monitor_script
# ---------------------------------------------------------------------------

class TestGenerateWearMonitorScript:
    def test_contains_shebang(self):
        script = generate_wear_monitor_script()
        assert script.startswith("#!/bin/sh")

    def test_contains_mtd_check(self):
        script = generate_wear_monitor_script()
        assert "/proc/mtd" in script

    def test_contains_ubi_check(self):
        script = generate_wear_monitor_script()
        assert "ubi" in script.lower()

    def test_contains_df(self):
        script = generate_wear_monitor_script()
        assert "df" in script

    def test_contains_mount(self):
        script = generate_wear_monitor_script()
        assert "mount" in script

    def test_returns_string(self):
        assert isinstance(generate_wear_monitor_script(), str)


# ---------------------------------------------------------------------------
# format_wear_report
# ---------------------------------------------------------------------------

class TestFormatWearReport:
    def test_contains_header(self):
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        report = format_wear_report(audit, lifetime)
        assert "FLASH STORAGE WEAR MANAGEMENT REPORT" in report

    def test_contains_lifetime(self):
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        report = format_wear_report(audit, lifetime)
        assert "years" in report.lower()

    def test_contains_risk_sections(self):
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        report = format_wear_report(audit, lifetime)
        assert "HIGH RISK" in report
        assert "OK" in report

    def test_contains_daily_writes(self):
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        report = format_wear_report(audit, lifetime)
        assert "Daily writes" in report

    def test_returns_string(self):
        audit = audit_write_operations()
        lifetime = estimate_flash_lifetime(DEFAULT_WRITE_AUDIT)
        report = format_wear_report(audit, lifetime)
        assert isinstance(report, str)

    def test_unlimited_lifetime(self):
        audit = {"high_risk": [], "medium_risk": [], "ok": []}
        lifetime = {"estimated_years": float("inf"), "daily_writes_mb": 0.0}
        report = format_wear_report(audit, lifetime)
        assert "unlimited" in report.lower()

    def test_empty_risks(self):
        audit = {"high_risk": [], "medium_risk": [], "ok": []}
        lifetime = {"estimated_years": 10.0, "daily_writes_mb": 1.0}
        report = format_wear_report(audit, lifetime)
        assert "(none)" in report
