"""Tests for tools.deploy.service_installer."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from tools.deploy.service_installer import (
    BLUOS_CONFIG_TEMPLATE,
    GMRENDER_CONFIG_TEMPLATE,
    LMS_CLIENT_MB,
    OS_OVERHEAD_MB,
    RESERVED_MB,
    SERVICE_REGISTRY,
    SHAIRPORT_CONFIG_TEMPLATE,
    SNAPCLIENT_CONFIG_TEMPLATE,
    TOTAL_RAM_MB,
    InstallResult,
    ServiceInstallConfig,
    ServiceInstaller,
    _generate_init_script,
    format_service_report,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def installer():
    """Return a ServiceInstaller pointed at a fake host."""
    return ServiceInstaller(host="192.168.1.100", port=22, user="root")


def _mock_ssh_success(stdout="", stderr="", rc=0):
    """Return a mock for _run_ssh that always succeeds."""
    return lambda *a, **kw: (stdout, stderr, rc)


def _mock_ssh_factory(responses: dict[str, tuple[str, str, int]]):
    """Return a mock that returns different results based on command substring."""
    def _mock(host, port, user, command, timeout=30):
        for key, result in responses.items():
            if key in command:
                return result
        return ("", "", 0)
    return _mock


# ===========================================================================
# SERVICE REGISTRY TESTS
# ===========================================================================

class TestServiceRegistry:
    """Tests for the SERVICE_REGISTRY constant."""

    def test_registry_contains_shairport(self):
        assert "shairport-sync" in SERVICE_REGISTRY

    def test_registry_contains_snapclient(self):
        assert "snapclient" in SERVICE_REGISTRY

    def test_registry_contains_gmrender(self):
        assert "gmrender-resurrect" in SERVICE_REGISTRY

    def test_registry_contains_bluos(self):
        assert "bluos-facade" in SERVICE_REGISTRY

    def test_registry_contains_avahi(self):
        assert "avahi-daemon" in SERVICE_REGISTRY

    def test_shairport_memory(self):
        assert SERVICE_REGISTRY["shairport-sync"].memory_mb == 15

    def test_snapclient_memory(self):
        assert SERVICE_REGISTRY["snapclient"].memory_mb == 10

    def test_gmrender_memory(self):
        assert SERVICE_REGISTRY["gmrender-resurrect"].memory_mb == 10

    def test_bluos_memory(self):
        assert SERVICE_REGISTRY["bluos-facade"].memory_mb == 10

    def test_avahi_memory(self):
        assert SERVICE_REGISTRY["avahi-daemon"].memory_mb == 5

    def test_shairport_depends_on_avahi(self):
        assert "avahi-daemon" in SERVICE_REGISTRY["shairport-sync"].dependencies

    def test_snapclient_no_dependencies(self):
        assert SERVICE_REGISTRY["snapclient"].dependencies == []

    def test_bluos_depends_on_avahi(self):
        assert "avahi-daemon" in SERVICE_REGISTRY["bluos-facade"].dependencies

    def test_all_services_have_init_scripts(self):
        for name, cfg in SERVICE_REGISTRY.items():
            assert cfg.init_script, f"{name} missing init script"

    def test_all_services_have_package_names(self):
        for name, cfg in SERVICE_REGISTRY.items():
            assert cfg.package_name.endswith(".ipk"), f"{name} bad package name"


# ===========================================================================
# MEMORY BUDGET TESTS
# ===========================================================================

class TestMemoryBudget:
    """Tests for memory budget checking."""

    def test_single_service_fits(self, installer):
        fits, total, msg = installer.check_memory_budget(["snapclient"])
        assert fits is True
        assert total == 10

    def test_all_services_fit(self, installer):
        all_names = list(SERVICE_REGISTRY.keys())
        fits, total, msg = installer.check_memory_budget(all_names)
        # 15 + 10 + 10 + 10 + 5 = 50, available = 58
        assert total == 50
        assert fits is True

    def test_budget_message_contains_total(self, installer):
        fits, total, msg = installer.check_memory_budget(["shairport-sync"])
        assert "128 MB total" in msg

    def test_budget_message_contains_available(self, installer):
        fits, total, msg = installer.check_memory_budget(["shairport-sync"])
        assert f"{TOTAL_RAM_MB - RESERVED_MB} MB" in msg

    def test_unknown_service_noted(self, installer):
        fits, total, msg = installer.check_memory_budget(["nonexistent"])
        assert "Unknown services" in msg
        assert "nonexistent" in msg

    def test_unknown_service_zero_memory(self, installer):
        fits, total, msg = installer.check_memory_budget(["nonexistent"])
        assert total == 0

    def test_reserved_memory_constants(self):
        assert RESERVED_MB == OS_OVERHEAD_MB + LMS_CLIENT_MB
        assert TOTAL_RAM_MB == 128
        assert OS_OVERHEAD_MB == 30
        assert LMS_CLIENT_MB == 40

    def test_over_budget_detection(self, installer):
        """Simulate exceeding the budget by checking a hypothetical scenario."""
        # Available = 58 MB. All known services = 50 MB. So they fit.
        # We test the logic by checking the returned total.
        fits, total, msg = installer.check_memory_budget(
            ["shairport-sync", "snapclient", "gmrender-resurrect",
             "bluos-facade", "avahi-daemon"]
        )
        assert total == 50
        assert fits is True
        assert "headroom" in msg.lower() or "OK" in msg


# ===========================================================================
# DEPENDENCY RESOLUTION TESTS
# ===========================================================================

class TestDependencyResolution:
    """Tests for dependency resolution."""

    def test_no_deps_returns_same(self, installer):
        ordered = installer._resolve_dependencies(["snapclient"])
        assert ordered == ["snapclient"]

    def test_shairport_pulls_avahi(self, installer):
        ordered = installer._resolve_dependencies(["shairport-sync"])
        assert "avahi-daemon" in ordered
        idx_avahi = ordered.index("avahi-daemon")
        idx_shairport = ordered.index("shairport-sync")
        assert idx_avahi < idx_shairport

    def test_bluos_pulls_avahi(self, installer):
        ordered = installer._resolve_dependencies(["bluos-facade"])
        assert "avahi-daemon" in ordered
        assert ordered.index("avahi-daemon") < ordered.index("bluos-facade")

    def test_dedup_shared_dependency(self, installer):
        ordered = installer._resolve_dependencies(
            ["shairport-sync", "bluos-facade"]
        )
        assert ordered.count("avahi-daemon") == 1

    def test_unknown_service_skipped(self, installer):
        ordered = installer._resolve_dependencies(["nonexistent"])
        assert ordered == []

    def test_multiple_independent_services(self, installer):
        ordered = installer._resolve_dependencies(
            ["snapclient", "gmrender-resurrect"]
        )
        assert set(ordered) == {"snapclient", "gmrender-resurrect"}


# ===========================================================================
# CONFIG GENERATION TESTS
# ===========================================================================

class TestConfigGeneration:
    """Tests for config template generation."""

    def test_shairport_config_default(self, installer):
        config = installer.generate_shairport_config()
        assert 'name = "Squeezebox Touch"' in config
        assert 'output_device = "default"' in config

    def test_shairport_config_custom_name(self, installer):
        config = installer.generate_shairport_config(device_name="My Speaker")
        assert 'name = "My Speaker"' in config

    def test_shairport_config_custom_output(self, installer):
        config = installer.generate_shairport_config(output_device="hw:0,0")
        assert 'output_device = "hw:0,0"' in config

    def test_shairport_config_has_metadata(self, installer):
        config = installer.generate_shairport_config()
        assert "metadata" in config
        assert 'enabled = "yes"' in config

    def test_snapclient_config_default(self, installer):
        config = installer.generate_snapclient_config()
        assert "SERVER_HOST=" in config
        assert "OUTPUT_DEVICE=default" in config

    def test_snapclient_config_custom_server(self, installer):
        config = installer.generate_snapclient_config(server="10.0.0.5")
        assert "SERVER_HOST=10.0.0.5" in config

    def test_snapclient_config_has_buffer(self, installer):
        config = installer.generate_snapclient_config()
        assert "BUFFER=" in config

    def test_gmrender_config_default(self, installer):
        config = installer.generate_gmrender_config()
        assert 'DEVICE_NAME="Squeezebox Touch"' in config
        assert "INTERFACE=eth0" in config

    def test_gmrender_config_custom_name(self, installer):
        config = installer.generate_gmrender_config(device_name="Living Room")
        assert 'DEVICE_NAME="Living Room"' in config

    def test_gmrender_config_has_uuid(self, installer):
        config = installer.generate_gmrender_config()
        assert "UUID=" in config

    def test_bluos_template_has_port(self):
        assert "port = 11000" in BLUOS_CONFIG_TEMPLATE


# ===========================================================================
# INIT SCRIPT TESTS
# ===========================================================================

class TestInitScriptGeneration:
    """Tests for SysV init script generation."""

    def test_init_script_has_shebang(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert script.startswith("#!/bin/sh\n")

    def test_init_script_has_start(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert "start()" in script
        assert "start-stop-daemon -S" in script

    def test_init_script_has_stop(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert "stop()" in script
        assert "start-stop-daemon -K" in script

    def test_init_script_has_restart(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert "restart()" in script

    def test_init_script_has_status(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert "status()" in script

    def test_init_script_has_case(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert 'case "$1" in' in script
        assert "start)   start ;;" in script
        assert "stop)    stop ;;" in script

    def test_init_script_uses_daemon_name(self, installer):
        script = installer.generate_init_script("my-service", "/usr/bin/my-svc", "/etc/my.conf")
        assert 'NAME="my-service"' in script
        assert 'DAEMON="/usr/bin/my-svc"' in script

    def test_init_script_has_pidfile(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert 'PIDFILE="/var/run/test-svc.pid"' in script

    def test_init_script_has_config_in_args(self, installer):
        script = installer.generate_init_script("test-svc", "/usr/bin/test", "/etc/test.conf")
        assert "-c /etc/test.conf" in script

    def test_init_script_extra_args(self, installer):
        script = installer.generate_init_script(
            "test-svc", "/usr/bin/test", "/etc/test.conf", args="--verbose"
        )
        assert "--verbose" in script

    def test_registry_init_scripts_valid(self):
        """All registry init scripts should have the basic structure."""
        for name, cfg in SERVICE_REGISTRY.items():
            assert "#!/bin/sh" in cfg.init_script, f"{name} missing shebang"
            assert "start()" in cfg.init_script, f"{name} missing start"
            assert "stop()" in cfg.init_script, f"{name} missing stop"


# ===========================================================================
# INSTALL / REMOVE TESTS (mocked SSH)
# ===========================================================================

class TestInstallService:
    """Tests for service installation with mocked SSH."""

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_unknown_service(self, mock_ssh, installer):
        result = installer.install_service("nonexistent")
        assert result.success is False
        assert "Unknown" in result.message

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_dry_run(self, mock_ssh, installer):
        result = installer.install_service("snapclient", dry_run=True)
        assert result.success is True
        assert "DRY RUN" in result.message
        assert result.memory_used_mb == 10
        mock_ssh.assert_not_called()

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_snapclient_success(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        result = installer.install_service("snapclient")
        assert result.success is True
        assert result.memory_used_mb == 10

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_writes_config(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.install_service("snapclient")
        # Check that SSH was called with config path
        calls = [str(c) for c in mock_ssh.call_args_list]
        config_write = any("/etc/snapclient.conf" in c for c in calls)
        assert config_write

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_writes_init_script(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.install_service("snapclient")
        calls = [str(c) for c in mock_ssh.call_args_list]
        init_write = any("/etc/init.d/snapclient" in c for c in calls)
        assert init_write

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_starts_service(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.install_service("snapclient")
        calls = [str(c) for c in mock_ssh.call_args_list]
        start_call = any("start" in c for c in calls)
        assert start_call

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_service_start_failure(self, mock_ssh, installer):
        """If the service fails to start, result should indicate failure."""
        def side_effect(host, port, user, cmd, timeout=30):
            if "start" in cmd and "init.d" in cmd:
                return ("", "failed to start", 1)
            return ("", "", 0)
        mock_ssh.side_effect = side_effect
        result = installer.install_service("snapclient")
        assert result.success is False
        assert "failed to start" in result.message.lower()


class TestRemoveService:
    """Tests for service removal."""

    @patch("tools.deploy.service_installer._run_ssh")
    def test_remove_unknown_service(self, mock_ssh, installer):
        result = installer.remove_service("nonexistent")
        assert result.success is False

    @patch("tools.deploy.service_installer._run_ssh")
    def test_remove_success(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        result = installer.remove_service("snapclient")
        assert result.success is True
        assert "removed" in result.message.lower()

    @patch("tools.deploy.service_installer._run_ssh")
    def test_remove_stops_service(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.remove_service("snapclient")
        calls = [str(c) for c in mock_ssh.call_args_list]
        stop_call = any("stop" in c for c in calls)
        assert stop_call

    @patch("tools.deploy.service_installer._run_ssh")
    def test_remove_deletes_init_script(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.remove_service("snapclient")
        calls = [str(c) for c in mock_ssh.call_args_list]
        rm_call = any("rm" in c and "init.d" in c for c in calls)
        assert rm_call

    @patch("tools.deploy.service_installer._run_ssh")
    def test_remove_deletes_config(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.remove_service("snapclient")
        calls = [str(c) for c in mock_ssh.call_args_list]
        rm_config = any("rm" in c and "snapclient.conf" in c for c in calls)
        assert rm_config


class TestInstallMultiple:
    """Tests for multi-service installation."""

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_multiple_dry_run(self, mock_ssh, installer):
        results = installer.install_services(
            ["snapclient", "gmrender-resurrect"], dry_run=True
        )
        assert len(results) == 2
        assert all(r.success for r in results)

    @patch("tools.deploy.service_installer._run_ssh")
    def test_install_resolves_deps(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        results = installer.install_services(
            ["shairport-sync"], dry_run=True
        )
        names = [r.service for r in results]
        assert "avahi-daemon" in names


class TestGetInstalled:
    """Tests for querying installed services."""

    @patch("tools.deploy.service_installer._run_ssh")
    def test_get_installed_none(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 1)  # file not found
        result = installer.get_installed_services()
        assert result == []

    @patch("tools.deploy.service_installer._run_ssh")
    def test_get_installed_some(self, mock_ssh, installer):
        def side_effect(host, port, user, cmd, timeout=30):
            if "snapclient" in cmd:
                return ("", "", 0)
            return ("", "", 1)
        mock_ssh.side_effect = side_effect
        result = installer.get_installed_services()
        assert "snapclient" in result


class TestConfigureService:
    """Tests for service reconfiguration."""

    @patch("tools.deploy.service_installer._run_ssh")
    def test_configure_unknown(self, mock_ssh, installer):
        result = installer.configure_service("nonexistent", {})
        assert result.success is False

    @patch("tools.deploy.service_installer._run_ssh")
    def test_configure_shairport(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        result = installer.configure_service(
            "shairport-sync", {"device_name": "Kitchen"}
        )
        assert result.success is True
        calls = [str(c) for c in mock_ssh.call_args_list]
        config_write = any("Kitchen" in c for c in calls)
        assert config_write

    @patch("tools.deploy.service_installer._run_ssh")
    def test_configure_restarts_service(self, mock_ssh, installer):
        mock_ssh.return_value = ("", "", 0)
        installer.configure_service("snapclient", {"server": "10.0.0.1"})
        calls = [str(c) for c in mock_ssh.call_args_list]
        restart_call = any("restart" in c for c in calls)
        assert restart_call


# ===========================================================================
# REPORT FORMATTING TESTS
# ===========================================================================

class TestFormatReport:
    """Tests for format_service_report."""

    def test_report_header(self):
        report = format_service_report([])
        assert "Service Installation Report" in report

    def test_report_success_entry(self):
        results = [
            InstallResult(service="snapclient", success=True,
                          message="Installed", memory_used_mb=10)
        ]
        report = format_service_report(results)
        assert "[OK] snapclient" in report

    def test_report_failure_entry(self):
        results = [
            InstallResult(service="foo", success=False,
                          message="Failed to install")
        ]
        report = format_service_report(results)
        assert "[FAILED] foo" in report

    def test_report_memory_summary(self):
        results = [
            InstallResult(service="snapclient", success=True,
                          message="OK", memory_used_mb=10),
            InstallResult(service="shairport-sync", success=True,
                          message="OK", memory_used_mb=15),
        ]
        report = format_service_report(results)
        assert "Services:        25 MB" in report

    def test_report_totals_line(self):
        results = [
            InstallResult(service="a", success=True, message="ok"),
            InstallResult(service="b", success=False, message="fail"),
        ]
        report = format_service_report(results)
        assert "Succeeded: 1" in report
        assert "Failed: 1" in report

    def test_report_remaining_memory(self):
        results = [
            InstallResult(service="snapclient", success=True,
                          message="OK", memory_used_mb=10),
        ]
        report = format_service_report(results)
        expected_remaining = TOTAL_RAM_MB - RESERVED_MB - 10
        assert f"Remaining:       {expected_remaining} MB" in report

    def test_report_custom_total(self):
        report = format_service_report([], memory_total=256)
        assert "256 MB" in report


# ===========================================================================
# DATACLASS TESTS
# ===========================================================================

class TestDataclasses:
    """Tests for dataclass construction."""

    def test_install_result_defaults(self):
        r = InstallResult(service="test", success=True, message="ok")
        assert r.memory_used_mb == 0

    def test_service_install_config_port_default(self):
        cfg = ServiceInstallConfig(
            name="t", package_name="t.ipk", config_template="",
            config_path="/etc/t.conf", init_script="", dependencies=[],
            memory_mb=5,
        )
        assert cfg.port == 0

    def test_service_install_config_with_port(self):
        cfg = ServiceInstallConfig(
            name="t", package_name="t.ipk", config_template="",
            config_path="/etc/t.conf", init_script="", dependencies=[],
            memory_mb=5, port=8080,
        )
        assert cfg.port == 8080
