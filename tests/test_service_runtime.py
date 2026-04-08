"""Tests for tools.service_runtime module.

Tests cover:
- ProcessInfo dataclass
- ServiceProcess lifecycle (start, stop, restart, is_running)
- SIGTERM → SIGKILL escalation
- PID file creation and cleanup
- ServiceOrchestrator start_all / stop_all ordering
- restart_service with dependent restart
- get_status / format_status
- MemoryWatchdog over-budget detection
- LogCollector attach / rotate / tail
"""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from tools.service_manager import ServiceConfig, ServiceState
from tools.service_runtime import (
    ProcessInfo,
    ServiceProcess,
    ServiceOrchestrator,
    MemoryWatchdog,
    LogCollector,
    _MemoryViolation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_config(
    name="test-svc",
    binary_path=None,
    depends_on=None,
    memory_limit_mb=10,
    enabled=True,
    auto_restart=True,
):
    if binary_path is None:
        binary_path = f"{sys.executable} -c \"import time; time.sleep(60)\""
    return ServiceConfig(
        name=name,
        binary_path=binary_path,
        init_script=f"/etc/init.d/{name}",
        depends_on=depends_on or [],
        memory_limit_mb=memory_limit_mb,
        enabled=enabled,
        auto_restart=auto_restart,
    )


def make_process(tmp_path, name="test-svc", binary_path=None, **kwargs):
    cfg = make_config(name=name, binary_path=binary_path, **kwargs)
    return ServiceProcess(cfg, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))


# ---------------------------------------------------------------------------
# ProcessInfo tests
# ---------------------------------------------------------------------------

class TestProcessInfo:
    def test_creation(self):
        info = ProcessInfo(
            pid=123, name="foo", status=ServiceState.RUNNING,
            rss_mb=5.0, cpu_percent=1.2, uptime_seconds=100.0, restart_count=0,
        )
        assert info.pid == 123
        assert info.name == "foo"
        assert info.status == ServiceState.RUNNING
        assert info.rss_mb == 5.0
        assert info.restart_count == 0

    def test_stopped_state(self):
        info = ProcessInfo(
            pid=0, name="bar", status=ServiceState.STOPPED,
            rss_mb=0.0, cpu_percent=0.0, uptime_seconds=0.0, restart_count=3,
        )
        assert info.status == ServiceState.STOPPED
        assert info.restart_count == 3

    def test_fields_immutable(self):
        info = ProcessInfo(1, "x", ServiceState.RUNNING, 1.0, 0.0, 0.0, 0)
        # dataclass fields are mutable by default; just verify access
        info.pid = 999
        assert info.pid == 999


# ---------------------------------------------------------------------------
# ServiceProcess tests
# ---------------------------------------------------------------------------

class TestServiceProcess:
    def test_pid_file_path(self, tmp_path):
        proc = make_process(tmp_path, name="alpha")
        assert proc.pid_file.endswith("alpha.pid")

    def test_initial_state(self, tmp_path):
        proc = make_process(tmp_path)
        assert proc.pid is None
        assert proc.is_running() is False
        assert proc.uptime == 0.0
        assert proc.restart_count == 0

    def test_start_creates_pid_file(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            assert os.path.exists(proc.pid_file)
            pid = proc.pid
            assert pid is not None
            assert pid > 0
        finally:
            proc.stop()

    def test_start_sets_process(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            assert proc._process is not None
            assert proc.is_running() is True
        finally:
            proc.stop()

    def test_start_idempotent(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            pid1 = proc.pid
            proc.start()  # should be no-op
            assert proc.pid == pid1
        finally:
            proc.stop()

    def test_stop_removes_pid_file(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        proc.stop()
        assert not os.path.exists(proc.pid_file)
        assert proc.is_running() is False

    def test_stop_when_not_running(self, tmp_path):
        proc = make_process(tmp_path)
        # Should not raise
        proc.stop()

    def test_restart_increments_count(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            assert proc.restart_count == 0
            proc.restart()
            assert proc.restart_count == 1
            assert proc.is_running() is True
        finally:
            proc.stop()

    def test_uptime_increases(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            time.sleep(0.1)
            assert proc.uptime > 0
        finally:
            proc.stop()

    def test_uptime_zero_after_stop(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        proc.stop()
        assert proc.uptime == 0.0

    def test_get_info_running(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            info = proc.get_info()
            assert info.name == "test-svc"
            assert info.status == ServiceState.RUNNING
            assert info.pid > 0
        finally:
            proc.stop()

    def test_get_info_stopped(self, tmp_path):
        proc = make_process(tmp_path)
        info = proc.get_info()
        assert info.status == ServiceState.STOPPED
        assert info.pid == 0

    def test_check_health_stopped(self, tmp_path):
        proc = make_process(tmp_path)
        assert proc.check_health() is False

    def test_check_health_running(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            # Mock _read_rss to return value within budget
            with patch.object(ServiceProcess, "_read_rss", return_value=5.0):
                assert proc.check_health() is True
        finally:
            proc.stop()

    def test_check_health_over_budget(self, tmp_path):
        proc = make_process(tmp_path, memory_limit_mb=5)
        proc.start()
        try:
            with patch.object(ServiceProcess, "_read_rss", return_value=10.0):
                assert proc.check_health() is False
        finally:
            proc.stop()

    def test_cleanup_on_stop(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        proc.stop()
        assert proc._process is None
        assert proc._start_time is None


class TestServiceProcessSigkill:
    """Test SIGTERM → SIGKILL escalation."""

    def test_sigkill_escalation_with_mock(self, tmp_path):
        """Simulate a process that ignores SIGTERM by mocking."""
        proc = make_process(tmp_path)
        proc.start()

        # Replace the real process with a mock that times out on wait
        mock_popen = MagicMock()
        mock_popen.poll.return_value = None
        mock_popen.pid = proc.pid
        # First wait (after terminate) times out, second wait (after kill) succeeds
        mock_popen.wait.side_effect = [
            subprocess.TimeoutExpired(cmd="test", timeout=1),
            0,
        ]
        proc._process = mock_popen

        proc.stop(timeout=1)

        mock_popen.terminate.assert_called_once()
        mock_popen.kill.assert_called_once()

    def test_sigterm_sufficient(self, tmp_path):
        """Process that terminates gracefully on SIGTERM."""
        proc = make_process(tmp_path)
        proc.start()

        mock_popen = MagicMock()
        mock_popen.poll.return_value = None
        mock_popen.pid = proc.pid
        mock_popen.wait.return_value = 0
        # Kill the real process to clean up
        real_proc = proc._process
        proc._process = mock_popen

        proc.stop(timeout=5)
        mock_popen.terminate.assert_called_once()
        mock_popen.kill.assert_not_called()

        # Clean up real process
        if real_proc and real_proc.poll() is None:
            real_proc.kill()
            real_proc.wait()


class TestServiceProcessPidFile:
    def test_pid_file_content(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        try:
            with open(proc.pid_file) as f:
                content = f.read().strip()
            assert content == str(proc._process.pid)
        finally:
            proc.stop()

    def test_pid_file_removed_on_stop(self, tmp_path):
        proc = make_process(tmp_path)
        proc.start()
        assert os.path.exists(proc.pid_file)
        proc.stop()
        assert not os.path.exists(proc.pid_file)

    def test_pid_file_stale(self, tmp_path):
        """A stale PID file (no matching process) should report not running."""
        proc = make_process(tmp_path)
        os.makedirs(proc.pid_dir, exist_ok=True)
        with open(proc.pid_file, "w") as f:
            f.write("999999999")  # unlikely to be a real PID
        assert proc.is_running() is False

    def test_pid_file_invalid_content(self, tmp_path):
        proc = make_process(tmp_path)
        os.makedirs(proc.pid_dir, exist_ok=True)
        with open(proc.pid_file, "w") as f:
            f.write("not-a-number")
        assert proc.pid is None
        assert proc.is_running() is False


# ---------------------------------------------------------------------------
# ServiceOrchestrator tests
# ---------------------------------------------------------------------------

class TestServiceOrchestrator:
    @pytest.fixture
    def services(self):
        return {
            "base": make_config("base", binary_path=f"{sys.executable} -c \"import time; time.sleep(60)\""),
            "mid": make_config("mid", depends_on=["base"],
                               binary_path=f"{sys.executable} -c \"import time; time.sleep(60)\""),
            "top": make_config("top", depends_on=["mid"],
                               binary_path=f"{sys.executable} -c \"import time; time.sleep(60)\""),
        }

    def test_start_all_dependency_order(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))

        # Mock start to just record order
        order = []
        for name, proc in orch.processes.items():
            orig_start = proc.start
            proc.start = lambda n=name: order.append(n)

        orch.start_all()
        assert order.index("base") < order.index("mid")
        assert order.index("mid") < order.index("top")

    def test_stop_all_reverse_order(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))

        order = []
        for name, proc in orch.processes.items():
            proc.stop = lambda n=name: order.append(n)

        orch.stop_all()
        assert order.index("top") < order.index("mid")
        assert order.index("mid") < order.index("base")

    def test_start_all_returns_names(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        for proc in orch.processes.values():
            proc.start = lambda: None
        result = orch.start_all()
        assert set(result) == {"base", "mid", "top"}

    def test_stop_all_returns_names(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        for proc in orch.processes.values():
            proc.stop = lambda: None
        result = orch.stop_all()
        assert set(result) == {"base", "mid", "top"}

    def test_restart_service_unknown(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        with pytest.raises(KeyError, match="Unknown service"):
            orch.restart_service("nonexistent")

    def test_restart_service_restarts_dependents(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))

        stopped = []
        started = []
        for name, proc in orch.processes.items():
            proc.stop = lambda n=name: stopped.append(n)
            proc.start = lambda n=name: started.append(n)

        result = orch.restart_service("base")
        # base and its dependents (mid, top) should be restarted
        assert "base" in result
        assert "mid" in result
        assert "top" in result

    def test_restart_service_leaf(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        for name, proc in orch.processes.items():
            proc.stop = lambda: None
            proc.start = lambda: None
        result = orch.restart_service("top")
        # top has no dependents
        assert result == ["top"]

    def test_get_status_all_services(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        status = orch.get_status()
        assert set(status.keys()) == {"base", "mid", "top"}
        for info in status.values():
            assert isinstance(info, ProcessInfo)
            assert info.status == ServiceState.STOPPED

    def test_check_health_all(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        health = orch.check_health_all()
        assert set(health.keys()) == {"base", "mid", "top"}
        # All stopped → not healthy
        for v in health.values():
            assert v is False

    def test_format_status_header(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        output = orch.format_status()
        assert "Service" in output
        assert "PID" in output
        assert "State" in output
        assert "RSS(MB)" in output
        assert "Uptime(s)" in output
        assert "Restarts" in output

    def test_format_status_contains_services(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        output = orch.format_status()
        assert "base" in output
        assert "mid" in output
        assert "top" in output

    def test_format_status_shows_state(self, tmp_path, services):
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        output = orch.format_status()
        assert "stopped" in output

    def test_disabled_service_excluded_from_start(self, tmp_path):
        services = {
            "enabled": make_config("enabled"),
            "disabled": make_config("disabled", enabled=False),
        }
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        started = []
        for name, proc in orch.processes.items():
            proc.start = lambda n=name: started.append(n)
        orch.start_all()
        assert "enabled" in started
        assert "disabled" not in started

    def test_default_services_used(self, tmp_path):
        """When no services dict given, DEFAULT_SERVICES is used."""
        orch = ServiceOrchestrator(pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        assert "squeezeplay" in orch.processes
        assert "dropbear" in orch.processes


# ---------------------------------------------------------------------------
# MemoryWatchdog tests
# ---------------------------------------------------------------------------

class TestMemoryWatchdog:
    def test_violations_initially_empty(self, tmp_path):
        services = {"svc": make_config("svc")}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        wd = MemoryWatchdog(orch)
        assert wd.violations == []

    def test_detects_over_budget(self, tmp_path):
        cfg = make_config("hog", memory_limit_mb=5)
        services = {"hog": cfg}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        proc = orch.processes["hog"]

        # Mock is_running and get_info
        proc.is_running = lambda: True
        proc.get_info = lambda: ProcessInfo(
            pid=1, name="hog", status=ServiceState.RUNNING,
            rss_mb=20.0, cpu_percent=0.0, uptime_seconds=10.0, restart_count=0,
        )
        proc.restart = MagicMock()

        wd = MemoryWatchdog(orch)
        wd._check()

        assert len(wd.violations) == 1
        assert wd.violations[0].service == "hog"
        assert wd.violations[0].rss_mb == 20.0
        assert wd.violations[0].limit_mb == 5
        proc.restart.assert_called_once()

    def test_no_violation_within_budget(self, tmp_path):
        cfg = make_config("ok", memory_limit_mb=20)
        services = {"ok": cfg}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        proc = orch.processes["ok"]

        proc.is_running = lambda: True
        proc.get_info = lambda: ProcessInfo(
            pid=1, name="ok", status=ServiceState.RUNNING,
            rss_mb=5.0, cpu_percent=0.0, uptime_seconds=10.0, restart_count=0,
        )
        proc.restart = MagicMock()

        wd = MemoryWatchdog(orch)
        wd._check()

        assert len(wd.violations) == 0
        proc.restart.assert_not_called()

    def test_skips_stopped_services(self, tmp_path):
        cfg = make_config("down")
        services = {"down": cfg}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        proc = orch.processes["down"]
        proc.is_running = lambda: False
        proc.restart = MagicMock()

        wd = MemoryWatchdog(orch)
        wd._check()

        assert len(wd.violations) == 0
        proc.restart.assert_not_called()

    def test_start_stop_thread(self, tmp_path):
        services = {"svc": make_config("svc")}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        wd = MemoryWatchdog(orch, check_interval=0.1)
        wd.start()
        assert wd._thread is not None
        assert wd._thread.is_alive()
        wd.stop()
        assert wd._thread is None

    def test_multiple_violations_accumulated(self, tmp_path):
        cfg = make_config("leak", memory_limit_mb=5)
        services = {"leak": cfg}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        proc = orch.processes["leak"]

        proc.is_running = lambda: True
        proc.get_info = lambda: ProcessInfo(
            pid=1, name="leak", status=ServiceState.RUNNING,
            rss_mb=10.0, cpu_percent=0.0, uptime_seconds=10.0, restart_count=0,
        )
        proc.restart = MagicMock()

        wd = MemoryWatchdog(orch)
        wd._check()
        wd._check()
        assert len(wd.violations) == 2

    def test_violation_fields(self, tmp_path):
        cfg = make_config("v", memory_limit_mb=8)
        services = {"v": cfg}
        orch = ServiceOrchestrator(services, pid_dir=str(tmp_path / "run"), log_dir=str(tmp_path / "log"))
        proc = orch.processes["v"]
        proc.is_running = lambda: True
        proc.get_info = lambda: ProcessInfo(
            pid=42, name="v", status=ServiceState.RUNNING,
            rss_mb=15.0, cpu_percent=0.0, uptime_seconds=5.0, restart_count=0,
        )
        proc.restart = MagicMock()

        wd = MemoryWatchdog(orch)
        wd._check()

        v = wd.violations[0]
        assert v.service == "v"
        assert v.rss_mb == 15.0
        assert v.limit_mb == 8
        assert v.timestamp > 0


# ---------------------------------------------------------------------------
# LogCollector tests
# ---------------------------------------------------------------------------

class TestLogCollector:
    def test_attach_creates_file(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        proc = make_process(tmp_path, name="myapp")
        path = collector.attach(proc)
        assert os.path.exists(path)
        assert path.endswith("myapp.log")

    def test_tail_empty_file(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        proc = make_process(tmp_path, name="empty")
        collector.attach(proc)
        result = collector.tail("empty")
        assert result == ""

    def test_tail_returns_last_lines(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        log_path = os.path.join(log_dir, "app.log")
        os.makedirs(log_dir, exist_ok=True)
        with open(log_path, "w") as f:
            for i in range(50):
                f.write(f"line {i}\n")

        result = collector.tail("app", lines=5)
        lines = result.strip().split("\n")
        assert len(lines) == 5
        assert "line 45" in lines[0]
        assert "line 49" in lines[4]

    def test_tail_fewer_lines_than_requested(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        log_path = os.path.join(log_dir, "short.log")
        os.makedirs(log_dir, exist_ok=True)
        with open(log_path, "w") as f:
            f.write("only\ntwo\n")

        result = collector.tail("short", lines=20)
        assert result.strip().split("\n") == ["only", "two"]

    def test_tail_nonexistent_service(self, tmp_path):
        collector = LogCollector(str(tmp_path / "logs"))
        assert collector.tail("nonexistent") == ""

    def test_rotate_small_file_no_op(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        log_path = os.path.join(log_dir, "small.log")
        with open(log_path, "w") as f:
            f.write("small content\n")

        collector.rotate("small", max_size_kb=512)
        # File should still exist, no rotation
        assert os.path.exists(log_path)
        assert not os.path.exists(f"{log_path}.1")

    def test_rotate_large_file(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        log_path = os.path.join(log_dir, "big.log")
        # Write > 1KB
        with open(log_path, "w") as f:
            f.write("x" * 2048)

        collector.rotate("big", max_size_kb=1)
        # Original should be empty (new file)
        assert os.path.exists(log_path)
        assert os.path.getsize(log_path) == 0
        # Rotated file should exist
        assert os.path.exists(f"{log_path}.1")

    def test_rotate_multiple_rotations(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        log_path = os.path.join(log_dir, "multi.log")

        # First rotation
        with open(log_path, "w") as f:
            f.write("x" * 2048)
        collector.rotate("multi", max_size_kb=1, max_files=3)
        assert os.path.exists(f"{log_path}.1")

        # Second rotation
        with open(log_path, "w") as f:
            f.write("y" * 2048)
        collector.rotate("multi", max_size_kb=1, max_files=3)
        assert os.path.exists(f"{log_path}.1")
        assert os.path.exists(f"{log_path}.2")

    def test_rotate_nonexistent(self, tmp_path):
        collector = LogCollector(str(tmp_path / "logs"))
        # Should not raise
        collector.rotate("nonexistent")

    def test_log_dir_created(self, tmp_path):
        log_dir = str(tmp_path / "new" / "logs")
        collector = LogCollector(log_dir)
        assert os.path.isdir(log_dir)

    def test_attach_idempotent(self, tmp_path):
        log_dir = str(tmp_path / "logs")
        collector = LogCollector(log_dir)
        proc = make_process(tmp_path, name="idem")
        p1 = collector.attach(proc)
        p2 = collector.attach(proc)
        assert p1 == p2
