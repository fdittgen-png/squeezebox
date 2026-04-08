"""Runtime process orchestrator for Squeezebox Touch custom firmware.

Manages real service processes: start/stop/restart, health checks,
memory watchdog, and log collection. Builds on service_manager.py
for configuration and dependency resolution.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from tools.services.service_manager import (
    DEFAULT_SERVICES,
    ServiceConfig,
    ServiceState,
    resolve_start_order,
    resolve_stop_order,
)


@dataclass
class ProcessInfo:
    """Runtime information about a managed process."""

    pid: int
    name: str
    status: ServiceState
    rss_mb: float
    cpu_percent: float
    uptime_seconds: float
    restart_count: int


class ServiceProcess:
    """Manages a single service process lifecycle."""

    def __init__(
        self,
        config: ServiceConfig,
        pid_dir: str = "/var/run",
        log_dir: str = "/var/log",
    ) -> None:
        self.config = config
        self.pid_dir = pid_dir
        self.log_dir = log_dir
        self._process: Optional[subprocess.Popen] = None
        self._restart_count = 0
        self._start_time: Optional[float] = None

    # -- properties ----------------------------------------------------------

    @property
    def pid_file(self) -> str:
        return os.path.join(self.pid_dir, f"{self.config.name}.pid")

    @property
    def pid(self) -> Optional[int]:
        """Return the PID from the PID file, or None."""
        try:
            with open(self.pid_file) as f:
                return int(f.read().strip())
        except (FileNotFoundError, ValueError):
            return None

    @property
    def uptime(self) -> float:
        """Seconds since the process was last started."""
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    @property
    def restart_count(self) -> int:
        return self._restart_count

    # -- lifecycle -----------------------------------------------------------

    def start(self) -> None:
        """Start the service process."""
        if self.is_running():
            return

        log_path = os.path.join(self.log_dir, f"{self.config.name}.log")
        os.makedirs(self.pid_dir, exist_ok=True)
        os.makedirs(self.log_dir, exist_ok=True)

        log_fh = open(log_path, "a")
        self._process = subprocess.Popen(
            self.config.binary_path.split(),
            stdout=log_fh,
            stderr=log_fh,
        )
        # Write PID file
        with open(self.pid_file, "w") as f:
            f.write(str(self._process.pid))

        self._start_time = time.time()

    def stop(self, timeout: int = 5) -> None:
        """Stop the service process. SIGTERM first, SIGKILL if timeout."""
        pid = self.pid
        if pid is None:
            self._cleanup()
            return

        proc = self._process

        # Try SIGTERM
        try:
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
            else:
                # Process started externally or already gone — use os signals
                os.kill(pid, signal.SIGTERM)
                deadline = time.time() + timeout
                while time.time() < deadline:
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        break
                    time.sleep(0.1)
                else:
                    # Still alive — escalate
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
        except (OSError, ProcessLookupError):
            pass

        self._cleanup()

    def restart(self) -> None:
        """Restart the service process."""
        self.stop()
        self._restart_count += 1
        self.start()

    def is_running(self) -> bool:
        """Check whether the process is alive."""
        # Prefer the Popen handle if available
        if self._process is not None:
            return self._process.poll() is None

        pid = self.pid
        if pid is None:
            return False

        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def get_info(self) -> ProcessInfo:
        """Return runtime information about the process."""
        pid = self.pid or 0
        running = self.is_running()
        rss_mb = self._read_rss(pid) if running else 0.0
        cpu_percent = 0.0  # would need sampling interval; stub

        return ProcessInfo(
            pid=pid,
            name=self.config.name,
            status=ServiceState.RUNNING if running else ServiceState.STOPPED,
            rss_mb=rss_mb,
            cpu_percent=cpu_percent,
            uptime_seconds=self.uptime if running else 0.0,
            restart_count=self._restart_count,
        )

    def check_health(self) -> bool:
        """Basic health check: alive + within memory budget."""
        if not self.is_running():
            return False
        pid = self.pid
        if pid is None:
            return False
        rss = self._read_rss(pid)
        if rss > self.config.memory_limit_mb:
            return False
        return True

    # -- internals -----------------------------------------------------------

    def _cleanup(self) -> None:
        try:
            os.remove(self.pid_file)
        except FileNotFoundError:
            pass
        self._process = None
        self._start_time = None

    @staticmethod
    def _read_rss(pid: int) -> float:
        """Read RSS from /proc/[pid]/status (Linux). Returns MB."""
        try:
            with open(f"/proc/{pid}/status") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        # e.g. "VmRSS:     1234 kB"
                        parts = line.split()
                        return int(parts[1]) / 1024.0
        except (FileNotFoundError, IndexError, ValueError):
            pass
        return 0.0


class ServiceOrchestrator:
    """Orchestrate multiple service processes with dependency awareness."""

    def __init__(
        self,
        services: Optional[dict[str, ServiceConfig]] = None,
        pid_dir: str = "/var/run",
        log_dir: str = "/var/log",
    ) -> None:
        self._services = services or dict(DEFAULT_SERVICES)
        self._pid_dir = pid_dir
        self._log_dir = log_dir
        self._processes: dict[str, ServiceProcess] = {}
        for name, cfg in self._services.items():
            self._processes[name] = ServiceProcess(cfg, pid_dir, log_dir)
        self._start_order: list[str] = []

    @property
    def processes(self) -> dict[str, ServiceProcess]:
        return self._processes

    # -- bulk operations -----------------------------------------------------

    def start_all(self) -> list[str]:
        """Start all enabled services in dependency order. Returns names started."""
        configs = [c for c in self._services.values() if c.enabled]
        ordered = resolve_start_order(configs)
        started: list[str] = []
        self._start_order = []
        for cfg in ordered:
            proc = self._processes[cfg.name]
            proc.start()
            started.append(cfg.name)
            self._start_order.append(cfg.name)
        return started

    def stop_all(self) -> list[str]:
        """Stop all services in reverse dependency order. Returns names stopped."""
        configs = [c for c in self._services.values() if c.enabled]
        ordered = resolve_stop_order(configs)
        stopped: list[str] = []
        for cfg in ordered:
            proc = self._processes[cfg.name]
            proc.stop()
            stopped.append(cfg.name)
        return stopped

    def restart_service(self, name: str) -> list[str]:
        """Restart a single service and any services that depend on it.

        Returns list of service names restarted (including dependents).
        """
        if name not in self._processes:
            raise KeyError(f"Unknown service: {name}")

        # Find dependents (services whose depends_on includes name)
        dependents = self._find_dependents(name)

        # Stop dependents first (reverse order), then the target
        to_restart = dependents + [name]
        for svc_name in to_restart:
            self._processes[svc_name].stop()

        # Start target, then dependents
        restarted = [name] + dependents
        for svc_name in restarted:
            proc = self._processes[svc_name]
            proc._restart_count += 1
            proc.start()

        return restarted

    def get_status(self) -> dict[str, ProcessInfo]:
        """Return ProcessInfo for every managed service."""
        return {name: proc.get_info() for name, proc in self._processes.items()}

    def check_health_all(self) -> dict[str, bool]:
        """Return health status for every managed service."""
        return {name: proc.check_health() for name, proc in self._processes.items()}

    def format_status(self) -> str:
        """Format a human-readable status table."""
        status = self.get_status()
        header = (
            f"{'Service':<20} {'PID':<8} {'State':<10} "
            f"{'RSS(MB)':<10} {'Uptime(s)':<12} {'Restarts':<10}"
        )
        sep = "-" * len(header)
        lines = [header, sep]
        for name, info in status.items():
            lines.append(
                f"{info.name:<20} {info.pid:<8} {info.status.value:<10} "
                f"{info.rss_mb:<10.1f} {info.uptime_seconds:<12.0f} "
                f"{info.restart_count:<10}"
            )
        return "\n".join(lines)

    # -- internals -----------------------------------------------------------

    def _find_dependents(self, name: str) -> list[str]:
        """Return list of services that directly or transitively depend on *name*."""
        dependents: list[str] = []
        visited: set[str] = set()

        def _visit(target: str) -> None:
            for svc_name, cfg in self._services.items():
                if svc_name in visited:
                    continue
                if target in cfg.depends_on:
                    visited.add(svc_name)
                    dependents.append(svc_name)
                    _visit(svc_name)

        _visit(name)
        return dependents


@dataclass
class _MemoryViolation:
    service: str
    rss_mb: float
    limit_mb: int
    timestamp: float


class MemoryWatchdog:
    """Background thread that monitors service memory and restarts over-budget processes."""

    def __init__(
        self,
        orchestrator: ServiceOrchestrator,
        check_interval: float = 10,
    ) -> None:
        self._orchestrator = orchestrator
        self._check_interval = check_interval
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._violations: list[_MemoryViolation] = []
        self._lock = threading.Lock()

    @property
    def violations(self) -> list[_MemoryViolation]:
        with self._lock:
            return list(self._violations)

    def start(self) -> None:
        """Start the watchdog monitoring thread."""
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the watchdog monitoring thread."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=self._check_interval + 2)
            self._thread = None

    def _run(self) -> None:
        while not self._stop_event.is_set():
            self._check()
            self._stop_event.wait(self._check_interval)

    def _check(self) -> None:
        """Check each service's RSS and restart if over budget."""
        for name, proc in self._orchestrator.processes.items():
            if not proc.is_running():
                continue
            info = proc.get_info()
            limit = proc.config.memory_limit_mb
            if info.rss_mb > limit:
                violation = _MemoryViolation(
                    service=name,
                    rss_mb=info.rss_mb,
                    limit_mb=limit,
                    timestamp=time.time(),
                )
                with self._lock:
                    self._violations.append(violation)
                proc.restart()


class LogCollector:
    """Collect, rotate, and tail service logs."""

    def __init__(self, log_dir: str = "/var/log") -> None:
        self.log_dir = log_dir
        os.makedirs(log_dir, exist_ok=True)

    def attach(self, process: ServiceProcess) -> str:
        """Ensure the process's log file exists and return its path.

        Actual stdout/stderr redirection happens in ServiceProcess.start().
        This method registers the log path for later use.
        """
        log_path = os.path.join(self.log_dir, f"{process.config.name}.log")
        # Touch the file
        Path(log_path).touch()
        return log_path

    def rotate(
        self,
        service_name: str,
        max_size_kb: int = 512,
        max_files: int = 3,
    ) -> None:
        """Rotate the log file for *service_name* if it exceeds *max_size_kb*."""
        log_path = os.path.join(self.log_dir, f"{service_name}.log")
        if not os.path.exists(log_path):
            return

        size_kb = os.path.getsize(log_path) / 1024.0
        if size_kb <= max_size_kb:
            return

        # Shift existing rotated files
        for i in range(max_files - 1, 0, -1):
            src = f"{log_path}.{i}"
            dst = f"{log_path}.{i + 1}"
            if os.path.exists(src):
                if i + 1 > max_files:
                    os.remove(src)
                else:
                    os.rename(src, dst)

        # Rotate current → .1
        os.rename(log_path, f"{log_path}.1")
        # Create fresh log
        Path(log_path).touch()

    def tail(self, service_name: str, lines: int = 20) -> str:
        """Return the last *lines* lines from the service log."""
        log_path = os.path.join(self.log_dir, f"{service_name}.log")
        if not os.path.exists(log_path):
            return ""

        with open(log_path) as f:
            all_lines = f.readlines()

        return "".join(all_lines[-lines:])
