"""Tests for tools.resource_profiler module.

Tests cover:
- ProcessSnapshot, SystemSnapshot, ResourceBudget dataclasses
- Parsing /proc/[pid]/status content
- Parsing /proc/meminfo content
- DEFAULT_BUDGETS configuration
- Budget checking (within and exceeding limits)
- Budget violation detection across snapshots
- Resource profile formatting (single, multiple, empty snapshots)
- CSV export (structure, content, edge cases)
- Live snapshot collection via mocked SSH
"""

import csv
import io
import os
from unittest.mock import patch, MagicMock

import pytest

from tools.resource_profiler import (
    ProcessSnapshot,
    SystemSnapshot,
    ResourceBudget,
    DEFAULT_BUDGETS,
    parse_proc_status,
    parse_meminfo,
    collect_snapshot,
    check_budgets,
    format_profile,
    export_profile_csv,
)


# ---------------------------------------------------------------------------
# Sample data
# ---------------------------------------------------------------------------

SAMPLE_PROC_STATUS = """\
Name:\tsqueezeplay
Umask:\t0022
State:\tS (sleeping)
Tgid:\t1234
Ngid:\t0
Pid:\t1234
PPid:\t1
VmPeak:\t  52000 kB
VmSize:\t  51200 kB
VmRSS:\t  35840 kB
Threads:\t4
"""

SAMPLE_MEMINFO = """\
MemTotal:       131072 kB
MemFree:         40960 kB
MemAvailable:    65536 kB
Buffers:          8192 kB
Cached:          16384 kB
SwapCached:          0 kB
Active:          51200 kB
Inactive:        20480 kB
SwapTotal:           0 kB
SwapFree:            0 kB
"""


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

class TestDataclasses:

    def test_process_snapshot_fields(self):
        ps = ProcessSnapshot(
            pid=100, name="test", cpu_percent=5.0,
            rss_mb=10.0, vms_mb=20.0, timestamp=1000.0,
        )
        assert ps.pid == 100
        assert ps.name == "test"
        assert ps.cpu_percent == 5.0
        assert ps.rss_mb == 10.0
        assert ps.vms_mb == 20.0
        assert ps.timestamp == 1000.0

    def test_system_snapshot_defaults(self):
        ss = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
        )
        assert ss.processes == []

    def test_system_snapshot_with_processes(self):
        proc = ProcessSnapshot(
            pid=1, name="init", cpu_percent=0.0,
            rss_mb=1.0, vms_mb=2.0, timestamp=1000.0,
        )
        ss = SystemSnapshot(
            timestamp=1000.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        assert len(ss.processes) == 1

    def test_resource_budget_check_within(self):
        budget = ResourceBudget(name="test", max_rss_mb=20.0)
        proc = ProcessSnapshot(
            pid=1, name="test", cpu_percent=0.0,
            rss_mb=15.0, vms_mb=30.0, timestamp=0.0,
        )
        assert budget.check(proc) is True

    def test_resource_budget_check_at_limit(self):
        budget = ResourceBudget(name="test", max_rss_mb=20.0)
        proc = ProcessSnapshot(
            pid=1, name="test", cpu_percent=0.0,
            rss_mb=20.0, vms_mb=30.0, timestamp=0.0,
        )
        assert budget.check(proc) is True

    def test_resource_budget_check_exceeds(self):
        budget = ResourceBudget(name="test", max_rss_mb=20.0)
        proc = ProcessSnapshot(
            pid=1, name="test", cpu_percent=0.0,
            rss_mb=25.0, vms_mb=30.0, timestamp=0.0,
        )
        assert budget.check(proc) is False


# ---------------------------------------------------------------------------
# DEFAULT_BUDGETS
# ---------------------------------------------------------------------------

class TestDefaultBudgets:

    def test_has_expected_services(self):
        assert "kernel+system" in DEFAULT_BUDGETS
        assert "squeezeplay" in DEFAULT_BUDGETS
        assert "shairport-sync" in DEFAULT_BUDGETS
        assert "bluos-facade" in DEFAULT_BUDGETS
        assert "other" in DEFAULT_BUDGETS

    def test_budget_values(self):
        assert DEFAULT_BUDGETS["kernel+system"].max_rss_mb == 20.0
        assert DEFAULT_BUDGETS["squeezeplay"].max_rss_mb == 40.0
        assert DEFAULT_BUDGETS["shairport-sync"].max_rss_mb == 15.0
        assert DEFAULT_BUDGETS["bluos-facade"].max_rss_mb == 10.0
        assert DEFAULT_BUDGETS["other"].max_rss_mb == 15.0

    def test_all_are_resource_budgets(self):
        for budget in DEFAULT_BUDGETS.values():
            assert isinstance(budget, ResourceBudget)


# ---------------------------------------------------------------------------
# parse_proc_status
# ---------------------------------------------------------------------------

class TestParseProcStatus:

    def test_parses_name(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.name == "squeezeplay"

    def test_parses_pid(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.pid == 1234

    def test_parses_rss(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.rss_mb == pytest.approx(35840 / 1024.0)

    def test_parses_vms(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.vms_mb == pytest.approx(51200 / 1024.0)

    def test_cpu_defaults_zero(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.cpu_percent == 0.0

    def test_has_timestamp(self):
        ps = parse_proc_status(SAMPLE_PROC_STATUS)
        assert ps.timestamp > 0

    def test_empty_input(self):
        ps = parse_proc_status("")
        assert ps.name == ""
        assert ps.pid == 0
        assert ps.rss_mb == 0.0
        assert ps.vms_mb == 0.0

    def test_partial_input(self):
        text = "Name:\tshairport-sync\nPid:\t5678\n"
        ps = parse_proc_status(text)
        assert ps.name == "shairport-sync"
        assert ps.pid == 5678
        assert ps.rss_mb == 0.0

    def test_malformed_lines_skipped(self):
        text = "Name:\ttest\nBadLine\nPid:\t42\n"
        ps = parse_proc_status(text)
        assert ps.name == "test"
        assert ps.pid == 42


# ---------------------------------------------------------------------------
# parse_meminfo
# ---------------------------------------------------------------------------

class TestParseMeminfo:

    def test_parses_total(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        assert ss.mem_total_mb == pytest.approx(131072 / 1024.0)

    def test_parses_free(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        # Free = MemFree + Buffers + Cached
        expected_free = (40960 + 8192 + 16384) / 1024.0
        assert ss.mem_free_mb == pytest.approx(expected_free)

    def test_parses_used(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        expected_free = (40960 + 8192 + 16384) / 1024.0
        expected_used = 131072 / 1024.0 - expected_free
        assert ss.mem_used_mb == pytest.approx(expected_used)

    def test_cpu_defaults_zero(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        assert ss.cpu_percent == 0.0

    def test_has_timestamp(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        assert ss.timestamp > 0

    def test_processes_empty(self):
        ss = parse_meminfo(SAMPLE_MEMINFO)
        assert ss.processes == []

    def test_empty_input(self):
        ss = parse_meminfo("")
        assert ss.mem_total_mb == 0.0
        assert ss.mem_free_mb == 0.0
        assert ss.mem_used_mb == 0.0

    def test_partial_meminfo(self):
        text = "MemTotal:       65536 kB\nMemFree:        32768 kB\n"
        ss = parse_meminfo(text)
        assert ss.mem_total_mb == pytest.approx(64.0)
        # Free = MemFree + 0 (Buffers) + 0 (Cached)
        assert ss.mem_free_mb == pytest.approx(32.0)


# ---------------------------------------------------------------------------
# collect_snapshot (mocked SSH)
# ---------------------------------------------------------------------------

class TestCollectSnapshot:

    def test_successful_collection(self):
        with patch("tools.resource_profiler.subprocess.run") as mock_run:
            # First call: /proc/meminfo
            # Second call: ps output
            mock_run.side_effect = [
                MagicMock(
                    stdout=SAMPLE_MEMINFO, stderr="", returncode=0,
                ),
                MagicMock(
                    stdout="  1234 squeezeplay  5.0 35840 51200\n  5678 shairport  2.0 10240 20480\n",
                    stderr="", returncode=0,
                ),
            ]
            snap = collect_snapshot("root@device")

        assert snap.mem_total_mb == pytest.approx(128.0)
        assert len(snap.processes) == 2
        assert snap.processes[0].name == "squeezeplay"
        assert snap.processes[0].rss_mb == pytest.approx(35.0)

    def test_meminfo_failure_raises(self):
        with patch("tools.resource_profiler.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="", stderr="Connection refused", returncode=255,
            )
            with pytest.raises(RuntimeError, match="Failed to read"):
                collect_snapshot("root@device")

    def test_ps_failure_still_returns_snapshot(self):
        with patch("tools.resource_profiler.subprocess.run") as mock_run:
            mock_run.side_effect = [
                MagicMock(
                    stdout=SAMPLE_MEMINFO, stderr="", returncode=0,
                ),
                MagicMock(
                    stdout="", stderr="ps failed", returncode=1,
                ),
            ]
            snap = collect_snapshot("root@device")

        assert snap.mem_total_mb > 0
        assert snap.processes == []

    def test_malformed_ps_lines_skipped(self):
        with patch("tools.resource_profiler.subprocess.run") as mock_run:
            mock_run.side_effect = [
                MagicMock(
                    stdout=SAMPLE_MEMINFO, stderr="", returncode=0,
                ),
                MagicMock(
                    stdout="bad line\n1234 test 1.0 1024 2048\nnot a process\n",
                    stderr="", returncode=0,
                ),
            ]
            snap = collect_snapshot("root@device")

        assert len(snap.processes) == 1
        assert snap.processes[0].name == "test"


# ---------------------------------------------------------------------------
# check_budgets
# ---------------------------------------------------------------------------

class TestCheckBudgets:

    def test_no_violations(self):
        proc = ProcessSnapshot(
            pid=1, name="squeezeplay", cpu_percent=0.0,
            rss_mb=30.0, vms_mb=50.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        violations = check_budgets(snap)
        assert violations == []

    def test_violation_detected(self):
        proc = ProcessSnapshot(
            pid=1, name="squeezeplay", cpu_percent=0.0,
            rss_mb=50.0, vms_mb=60.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=100.0, mem_free_mb=28.0,
            processes=[proc],
        )
        violations = check_budgets(snap)
        assert len(violations) == 1
        assert "squeezeplay" in violations[0]
        assert "50.0MB" in violations[0]
        assert "40.0MB" in violations[0]

    def test_unknown_process_uses_other_budget(self):
        proc = ProcessSnapshot(
            pid=1, name="unknown_service", cpu_percent=0.0,
            rss_mb=20.0, vms_mb=30.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        violations = check_budgets(snap)
        assert len(violations) == 1
        assert "other" in violations[0]

    def test_custom_budgets(self):
        custom = {"myapp": ResourceBudget(name="myapp", max_rss_mb=5.0)}
        proc = ProcessSnapshot(
            pid=1, name="myapp", cpu_percent=0.0,
            rss_mb=10.0, vms_mb=20.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        violations = check_budgets(snap, custom)
        assert len(violations) == 1

    def test_no_processes(self):
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
        )
        violations = check_budgets(snap)
        assert violations == []

    def test_multiple_violations(self):
        procs = [
            ProcessSnapshot(
                pid=1, name="squeezeplay", cpu_percent=0.0,
                rss_mb=50.0, vms_mb=60.0, timestamp=0.0,
            ),
            ProcessSnapshot(
                pid=2, name="shairport-sync", cpu_percent=0.0,
                rss_mb=20.0, vms_mb=30.0, timestamp=0.0,
            ),
        ]
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=100.0, mem_free_mb=28.0,
            processes=procs,
        )
        violations = check_budgets(snap)
        assert len(violations) == 2

    def test_at_budget_no_violation(self):
        proc = ProcessSnapshot(
            pid=1, name="squeezeplay", cpu_percent=0.0,
            rss_mb=40.0, vms_mb=50.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        violations = check_budgets(snap)
        assert violations == []

    def test_custom_budgets_no_other_fallback(self):
        """If custom budgets don't include 'other', unknown procs are skipped."""
        custom = {"known": ResourceBudget(name="known", max_rss_mb=10.0)}
        proc = ProcessSnapshot(
            pid=1, name="unknown", cpu_percent=0.0,
            rss_mb=50.0, vms_mb=60.0, timestamp=0.0,
        )
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        violations = check_budgets(snap, custom)
        assert violations == []


# ---------------------------------------------------------------------------
# format_profile
# ---------------------------------------------------------------------------

class TestFormatProfile:

    def test_header(self):
        output = format_profile([])
        assert "RESOURCE USAGE PROFILE" in output

    def test_empty_snapshots(self):
        output = format_profile([])
        assert "No snapshots collected" in output
        assert "Snapshots: 0" in output

    def test_single_snapshot(self):
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
        )
        output = format_profile([snap])
        assert "Snapshots: 1" in output
        assert "128.0MB" in output
        assert "80.0MB" in output

    def test_multiple_snapshots_averages(self):
        s1 = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=60.0, mem_free_mb=68.0,
        )
        s2 = SystemSnapshot(
            timestamp=1001.0, cpu_percent=20.0,
            mem_total_mb=128.0, mem_used_mb=100.0, mem_free_mb=28.0,
        )
        output = format_profile([s1, s2])
        assert "Snapshots: 2" in output
        assert "80.0MB" in output  # avg used
        assert "100.0MB" in output  # max used

    def test_shows_processes(self):
        proc = ProcessSnapshot(
            pid=1234, name="squeezeplay", cpu_percent=5.0,
            rss_mb=35.0, vms_mb=50.0, timestamp=1000.0,
        )
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        output = format_profile([snap])
        assert "squeezeplay" in output
        assert "1234" in output
        assert "35.0" in output

    def test_process_count(self):
        procs = [
            ProcessSnapshot(
                pid=i, name=f"proc{i}", cpu_percent=0.0,
                rss_mb=1.0, vms_mb=2.0, timestamp=0.0,
            )
            for i in range(5)
        ]
        snap = SystemSnapshot(
            timestamp=0.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=procs,
        )
        output = format_profile([snap])
        assert "Total processes in latest snapshot: 5" in output


# ---------------------------------------------------------------------------
# export_profile_csv
# ---------------------------------------------------------------------------

class TestExportProfileCsv:

    def test_creates_file(self, tmp_path):
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
        )
        path = str(tmp_path / "profile.csv")
        export_profile_csv([snap], path)
        assert os.path.exists(path)

    def test_header_row(self, tmp_path):
        path = str(tmp_path / "profile.csv")
        export_profile_csv([], path)
        with open(path) as f:
            reader = csv.reader(f)
            header = next(reader)
        assert "timestamp" in header
        assert "pid" in header
        assert "rss_mb" in header
        assert "process_name" in header

    def test_process_rows(self, tmp_path):
        proc = ProcessSnapshot(
            pid=1234, name="test", cpu_percent=5.0,
            rss_mb=10.0, vms_mb=20.0, timestamp=1000.0,
        )
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        path = str(tmp_path / "profile.csv")
        export_profile_csv([snap], path)
        with open(path) as f:
            reader = csv.reader(f)
            next(reader)  # skip header
            row = next(reader)
        assert "1234" in row
        assert "test" in row

    def test_no_process_snapshot(self, tmp_path):
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=10.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
        )
        path = str(tmp_path / "profile.csv")
        export_profile_csv([snap], path)
        with open(path) as f:
            reader = csv.reader(f)
            next(reader)  # header
            row = next(reader)
        # System-level row with empty process fields
        assert row[5] == ""  # pid
        assert row[6] == ""  # process_name

    def test_empty_snapshots(self, tmp_path):
        path = str(tmp_path / "profile.csv")
        export_profile_csv([], path)
        with open(path) as f:
            lines = f.readlines()
        assert len(lines) == 1  # header only

    def test_multiple_processes(self, tmp_path):
        procs = [
            ProcessSnapshot(
                pid=i, name=f"p{i}", cpu_percent=0.0,
                rss_mb=float(i), vms_mb=float(i * 2),
                timestamp=1000.0,
            )
            for i in range(1, 4)
        ]
        snap = SystemSnapshot(
            timestamp=1000.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=procs,
        )
        path = str(tmp_path / "profile.csv")
        export_profile_csv([snap], path)
        with open(path) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 4  # header + 3 process rows

    def test_multiple_snapshots(self, tmp_path):
        proc = ProcessSnapshot(
            pid=1, name="test", cpu_percent=0.0,
            rss_mb=1.0, vms_mb=2.0, timestamp=1000.0,
        )
        s1 = SystemSnapshot(
            timestamp=1000.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=80.0, mem_free_mb=48.0,
            processes=[proc],
        )
        s2 = SystemSnapshot(
            timestamp=1001.0, cpu_percent=0.0,
            mem_total_mb=128.0, mem_used_mb=85.0, mem_free_mb=43.0,
            processes=[proc],
        )
        path = str(tmp_path / "profile.csv")
        export_profile_csv([s1, s2], path)
        with open(path) as f:
            reader = csv.reader(f)
            rows = list(reader)
        assert len(rows) == 3  # header + 2 rows
