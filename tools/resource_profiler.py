"""Resource usage profiler for Squeezebox Touch (ARM1136, 128MB RAM).

Collects process and system memory/CPU snapshots via SSH, checks against
defined memory budgets, and produces reports for monitoring firmware
resource consumption.

Addresses GitHub issue #36: Testing: Resource usage profiling.
"""

from __future__ import annotations

import csv
import re
import subprocess
import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class ProcessSnapshot:
    """Snapshot of a single process's resource usage."""
    pid: int
    name: str
    cpu_percent: float
    rss_mb: float
    vms_mb: float
    timestamp: float


@dataclass
class SystemSnapshot:
    """Snapshot of overall system resource usage."""
    timestamp: float
    cpu_percent: float
    mem_total_mb: float
    mem_used_mb: float
    mem_free_mb: float
    processes: list[ProcessSnapshot] = field(default_factory=list)


@dataclass
class ResourceBudget:
    """Memory budget for a service, with a check method."""
    name: str
    max_rss_mb: float

    def check(self, snapshot: ProcessSnapshot) -> bool:
        """Return True if the process is within budget, False if it exceeds."""
        return snapshot.rss_mb <= self.max_rss_mb


DEFAULT_BUDGETS: dict[str, ResourceBudget] = {
    "kernel+system": ResourceBudget(name="kernel+system", max_rss_mb=20.0),
    "squeezeplay": ResourceBudget(name="squeezeplay", max_rss_mb=40.0),
    "shairport-sync": ResourceBudget(name="shairport-sync", max_rss_mb=15.0),
    "bluos-facade": ResourceBudget(name="bluos-facade", max_rss_mb=10.0),
    "other": ResourceBudget(name="other", max_rss_mb=15.0),
}


def parse_proc_status(text: str) -> ProcessSnapshot:
    """Parse /proc/[pid]/status content into a ProcessSnapshot.

    Expected fields: Name, Pid, VmRSS, VmSize. CPU percent is not
    available from /proc/status so defaults to 0.0.

    Args:
        text: Content of /proc/[pid]/status file.

    Returns:
        ProcessSnapshot with parsed values.
    """
    name = ""
    pid = 0
    rss_kb = 0.0
    vms_kb = 0.0

    for line in text.splitlines():
        parts = line.split(":", 1)
        if len(parts) != 2:
            continue
        key = parts[0].strip()
        val = parts[1].strip()

        if key == "Name":
            name = val
        elif key == "Pid":
            pid = int(val)
        elif key == "VmRSS":
            match = re.match(r"(\d+)", val)
            if match:
                rss_kb = float(match.group(1))
        elif key == "VmSize":
            match = re.match(r"(\d+)", val)
            if match:
                vms_kb = float(match.group(1))

    return ProcessSnapshot(
        pid=pid,
        name=name,
        cpu_percent=0.0,
        rss_mb=rss_kb / 1024.0,
        vms_mb=vms_kb / 1024.0,
        timestamp=time.time(),
    )


def parse_meminfo(text: str) -> SystemSnapshot:
    """Parse /proc/meminfo content into a SystemSnapshot.

    Args:
        text: Content of /proc/meminfo file.

    Returns:
        SystemSnapshot with memory totals (CPU percent defaults to 0.0).
    """
    values: dict[str, float] = {}
    for line in text.splitlines():
        parts = line.split(":", 1)
        if len(parts) != 2:
            continue
        key = parts[0].strip()
        val = parts[1].strip()
        match = re.match(r"(\d+)", val)
        if match:
            values[key] = float(match.group(1))

    mem_total_kb = values.get("MemTotal", 0.0)
    mem_free_kb = values.get("MemFree", 0.0)
    buffers_kb = values.get("Buffers", 0.0)
    cached_kb = values.get("Cached", 0.0)

    mem_total_mb = mem_total_kb / 1024.0
    mem_free_mb = (mem_free_kb + buffers_kb + cached_kb) / 1024.0
    mem_used_mb = mem_total_mb - mem_free_mb

    return SystemSnapshot(
        timestamp=time.time(),
        cpu_percent=0.0,
        mem_total_mb=mem_total_mb,
        mem_used_mb=mem_used_mb,
        mem_free_mb=mem_free_mb,
    )


def collect_snapshot(ssh_host: str) -> SystemSnapshot:
    """Capture a live SystemSnapshot from the target device via SSH.

    Reads /proc/meminfo for system memory and iterates /proc/[pid]/status
    for per-process data.

    Args:
        ssh_host: SSH host string (e.g., 'root@192.168.1.100').

    Returns:
        SystemSnapshot with system and process data.

    Raises:
        RuntimeError: If SSH command fails.
    """
    # Collect meminfo
    mem_result = subprocess.run(
        ["ssh", "-o", "StrictHostKeyChecking=no",
         "-o", "ConnectTimeout=10",
         ssh_host, "cat /proc/meminfo"],
        capture_output=True, text=True, timeout=15,
    )
    if mem_result.returncode != 0:
        raise RuntimeError(
            f"Failed to read /proc/meminfo: {mem_result.stderr.strip()}"
        )

    snapshot = parse_meminfo(mem_result.stdout)

    # Collect per-process info using ps
    ps_result = subprocess.run(
        ["ssh", "-o", "StrictHostKeyChecking=no",
         "-o", "ConnectTimeout=10",
         ssh_host,
         "ps -eo pid,comm,%cpu,rss,vsz --no-headers"],
        capture_output=True, text=True, timeout=15,
    )
    if ps_result.returncode == 0:
        for line in ps_result.stdout.strip().splitlines():
            parts = line.split()
            if len(parts) >= 5:
                try:
                    proc = ProcessSnapshot(
                        pid=int(parts[0]),
                        name=parts[1],
                        cpu_percent=float(parts[2]),
                        rss_mb=float(parts[3]) / 1024.0,
                        vms_mb=float(parts[4]) / 1024.0,
                        timestamp=snapshot.timestamp,
                    )
                    snapshot.processes.append(proc)
                except (ValueError, IndexError):
                    continue

    return snapshot


def check_budgets(
    snapshot: SystemSnapshot,
    budgets: Optional[dict[str, ResourceBudget]] = None,
) -> list[str]:
    """Check process memory usage against budgets.

    Args:
        snapshot: System snapshot with process data.
        budgets: Budget definitions. Defaults to DEFAULT_BUDGETS.

    Returns:
        List of violation description strings (empty if all within budget).
    """
    if budgets is None:
        budgets = DEFAULT_BUDGETS

    violations: list[str] = []
    for proc in snapshot.processes:
        budget = budgets.get(proc.name)
        if budget is None:
            budget = budgets.get("other")
        if budget is not None and not budget.check(proc):
            violations.append(
                f"{proc.name} (pid {proc.pid}): "
                f"{proc.rss_mb:.1f}MB RSS exceeds budget "
                f"{budget.max_rss_mb:.1f}MB ({budget.name})"
            )
    return violations


def format_profile(snapshots: list[SystemSnapshot]) -> str:
    """Format a series of snapshots as a human-readable resource report.

    Args:
        snapshots: List of system snapshots over time.

    Returns:
        Multi-line string with resource usage summary.
    """
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("RESOURCE USAGE PROFILE")
    lines.append("=" * 60)

    if not snapshots:
        lines.append("\nNo snapshots collected.")
        lines.append(f"\nSnapshots: 0")
        return "\n".join(lines)

    lines.append(f"\nSnapshots: {len(snapshots)}")

    # System memory summary
    avg_used = sum(s.mem_used_mb for s in snapshots) / len(snapshots)
    max_used = max(s.mem_used_mb for s in snapshots)
    mem_total = snapshots[0].mem_total_mb

    lines.append(f"Memory total: {mem_total:.1f}MB")
    lines.append(f"Memory used (avg): {avg_used:.1f}MB")
    lines.append(f"Memory used (max): {max_used:.1f}MB")

    # Per-process summary from latest snapshot
    latest = snapshots[-1]
    if latest.processes:
        lines.append(f"\n--- Process Details (latest snapshot) ---")
        sorted_procs = sorted(
            latest.processes, key=lambda p: p.rss_mb, reverse=True
        )
        for proc in sorted_procs[:10]:
            lines.append(
                f"  {proc.name:20s} PID {proc.pid:5d}  "
                f"RSS {proc.rss_mb:6.1f}MB  "
                f"VMS {proc.vms_mb:6.1f}MB  "
                f"CPU {proc.cpu_percent:5.1f}%"
            )

    lines.append(f"\nTotal processes in latest snapshot: "
                 f"{len(latest.processes)}")
    return "\n".join(lines)


def export_profile_csv(snapshots: list[SystemSnapshot], path: str) -> None:
    """Export snapshot data as CSV for graphing.

    Each row represents a process at a point in time.

    Args:
        snapshots: List of system snapshots.
        path: File path for the CSV output.
    """
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp", "system_cpu_percent",
            "mem_total_mb", "mem_used_mb", "mem_free_mb",
            "pid", "process_name", "process_cpu_percent",
            "rss_mb", "vms_mb",
        ])
        for snap in snapshots:
            if snap.processes:
                for proc in snap.processes:
                    writer.writerow([
                        snap.timestamp, snap.cpu_percent,
                        snap.mem_total_mb, snap.mem_used_mb, snap.mem_free_mb,
                        proc.pid, proc.name, proc.cpu_percent,
                        proc.rss_mb, proc.vms_mb,
                    ])
            else:
                writer.writerow([
                    snap.timestamp, snap.cpu_percent,
                    snap.mem_total_mb, snap.mem_used_mb, snap.mem_free_mb,
                    "", "", "", "", "",
                ])
