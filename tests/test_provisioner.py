"""Tests for tools.deploy.provisioner module.

Tests cover:
- ProvisionConfig dataclass defaults and custom values
- ProvisionStep dataclass defaults
- SSH helper functions (_build_ssh_args, _run_ssh_command)
- DeviceProvisioner full provisioning flow
- Each individual provisioning step (mocked SSH)
- Dry run mode (no commands executed)
- Connectivity failure handling (early abort)
- Skipped steps (disabled features)
- Swap setup with SD card absent
- Script generation (generate_provision_script)
- Report formatting (format_provision_report)
"""

import subprocess
from unittest.mock import MagicMock, patch, call

import pytest

from tools.deploy.provisioner import (
    ProvisionConfig,
    ProvisionStep,
    DeviceProvisioner,
    _build_ssh_args,
    _run_ssh_command,
    format_provision_report,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def default_config():
    return ProvisionConfig(host="192.168.1.100")


@pytest.fixture
def full_config():
    return ProvisionConfig(
        host="10.0.0.5",
        port=2222,
        user="admin",
        password="secret",
        enable_tmpfs=True,
        enable_logrotate=True,
        enable_swap=True,
        swap_size_mb=64,
        hostname="mybox",
        timezone="Europe/Berlin",
        ntp_server="time.example.com",
    )


@pytest.fixture
def no_extras_config():
    """Config with all optional features disabled."""
    return ProvisionConfig(
        host="192.168.1.100",
        enable_tmpfs=False,
        enable_logrotate=False,
        enable_swap=False,
    )


@pytest.fixture
def provisioner(default_config):
    return DeviceProvisioner(default_config)


@pytest.fixture
def full_provisioner(full_config):
    return DeviceProvisioner(full_config)


def _mock_ssh_ok(stdout="ok\n", stderr="", rc=0):
    """Create a mock subprocess result for a successful SSH command."""
    mock = MagicMock()
    mock.stdout = stdout
    mock.stderr = stderr
    mock.returncode = rc
    return mock


# ---------------------------------------------------------------------------
# ProvisionConfig tests
# ---------------------------------------------------------------------------

class TestProvisionConfig:
    def test_defaults(self):
        cfg = ProvisionConfig(host="192.168.1.1")
        assert cfg.host == "192.168.1.1"
        assert cfg.port == 22
        assert cfg.user == "root"
        assert cfg.password == ""
        assert cfg.enable_tmpfs is True
        assert cfg.enable_logrotate is True
        assert cfg.enable_swap is False
        assert cfg.swap_size_mb == 32
        assert cfg.hostname == "squeezebox"
        assert cfg.timezone == "UTC"
        assert cfg.ntp_server == "pool.ntp.org"

    def test_custom_values(self, full_config):
        assert full_config.host == "10.0.0.5"
        assert full_config.port == 2222
        assert full_config.user == "admin"
        assert full_config.enable_swap is True
        assert full_config.swap_size_mb == 64
        assert full_config.hostname == "mybox"
        assert full_config.timezone == "Europe/Berlin"
        assert full_config.ntp_server == "time.example.com"


# ---------------------------------------------------------------------------
# ProvisionStep tests
# ---------------------------------------------------------------------------

class TestProvisionStep:
    def test_defaults(self):
        step = ProvisionStep(name="test", description="A test step")
        assert step.name == "test"
        assert step.description == "A test step"
        assert step.success is False
        assert step.output == ""
        assert step.skipped is False

    def test_custom_values(self):
        step = ProvisionStep(
            name="x", description="y", success=True, output="done", skipped=True
        )
        assert step.success is True
        assert step.output == "done"
        assert step.skipped is True


# ---------------------------------------------------------------------------
# SSH helper tests
# ---------------------------------------------------------------------------

class TestBuildSSHArgs:
    def test_default_args(self, default_config):
        args = _build_ssh_args(default_config)
        assert args[0] == "ssh"
        assert "-o" in args
        assert "StrictHostKeyChecking=no" in args
        assert "root@192.168.1.100" in args
        assert "-p" in args
        idx = args.index("-p")
        assert args[idx + 1] == "22"

    def test_custom_port_user(self, full_config):
        args = _build_ssh_args(full_config)
        assert "admin@10.0.0.5" in args
        idx = args.index("-p")
        assert args[idx + 1] == "2222"


class TestRunSSHCommand:
    @patch("tools.deploy.provisioner.subprocess.run")
    def test_success(self, mock_run, default_config):
        mock_run.return_value = _mock_ssh_ok("hello\n")
        stdout, stderr, rc = _run_ssh_command(default_config, "echo hello")
        assert stdout == "hello\n"
        assert rc == 0

    @patch("tools.deploy.provisioner.subprocess.run")
    def test_failure(self, mock_run, default_config):
        mock_run.return_value = _mock_ssh_ok("", "error", 1)
        stdout, stderr, rc = _run_ssh_command(default_config, "false")
        assert rc == 1
        assert stderr == "error"

    @patch("tools.deploy.provisioner.subprocess.run")
    def test_timeout(self, mock_run, default_config):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=30)
        stdout, stderr, rc = _run_ssh_command(default_config, "sleep 999")
        assert rc == -1
        assert "timed out" in stderr

    @patch("tools.deploy.provisioner.subprocess.run")
    def test_os_error(self, mock_run, default_config):
        mock_run.side_effect = OSError("No such file")
        stdout, stderr, rc = _run_ssh_command(default_config, "echo x")
        assert rc == -1
        assert "No such file" in stderr


# ---------------------------------------------------------------------------
# DeviceProvisioner step tests (mocked SSH)
# ---------------------------------------------------------------------------

class TestCheckConnectivity:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_success(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("ok\n", "", 0)
        provisioner._dry_run = False
        step = provisioner._check_connectivity()
        assert step.success is True
        assert "successful" in step.output

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_failure(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "Connection refused", 1)
        provisioner._dry_run = False
        step = provisioner._check_connectivity()
        assert step.success is False
        assert "failed" in step.output

    def test_dry_run(self, provisioner):
        provisioner._dry_run = True
        step = provisioner._check_connectivity()
        assert step.success is True
        assert "dry-run" in step.output


class TestBackupConfig:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_success(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._backup_current_config()
        assert step.success is True
        mock_ssh.assert_called_once()
        cmd = mock_ssh.call_args[0][1]
        assert "mkdir -p" in cmd
        assert "provision-backup" in cmd

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_failure(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "Permission denied", 1)
        provisioner._dry_run = False
        step = provisioner._backup_current_config()
        assert step.success is False
        assert "failed" in step.output.lower() or "Permission denied" in step.output


class TestSetupTmpfs:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_enabled(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._setup_tmpfs()
        assert step.success is True
        assert step.skipped is False
        cmd = mock_ssh.call_args[0][1]
        assert "/var/log" in cmd
        assert "tmpfs" in cmd

    def test_disabled(self, no_extras_config):
        prov = DeviceProvisioner(no_extras_config)
        prov._dry_run = False
        step = prov._setup_tmpfs()
        assert step.skipped is True
        assert step.success is True

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_failure(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "read-only fs", 1)
        provisioner._dry_run = False
        step = provisioner._setup_tmpfs()
        assert step.success is False


class TestSetupLogrotate:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_enabled(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._setup_logrotate()
        assert step.success is True
        cmd = mock_ssh.call_args[0][1]
        assert "logrotate.conf" in cmd

    def test_disabled(self, no_extras_config):
        prov = DeviceProvisioner(no_extras_config)
        prov._dry_run = False
        step = prov._setup_logrotate()
        assert step.skipped is True
        assert step.success is True


class TestSetupHostname:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_default_hostname(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._setup_hostname()
        assert step.success is True
        cmd = mock_ssh.call_args[0][1]
        assert "squeezebox" in cmd
        assert "/etc/hostname" in cmd

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_custom_hostname(self, mock_ssh, full_provisioner):
        mock_ssh.return_value = ("", "", 0)
        full_provisioner._dry_run = False
        step = full_provisioner._setup_hostname()
        assert step.success is True
        assert "mybox" in step.description


class TestSetupTimezone:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_default_tz(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._setup_timezone()
        assert step.success is True
        cmd = mock_ssh.call_args[0][1]
        assert "UTC" in cmd
        assert "pool.ntp.org" in cmd

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_custom_tz(self, mock_ssh, full_provisioner):
        mock_ssh.return_value = ("", "", 0)
        full_provisioner._dry_run = False
        step = full_provisioner._setup_timezone()
        assert step.success is True
        cmd = mock_ssh.call_args[0][1]
        assert "Europe/Berlin" in cmd
        assert "time.example.com" in cmd


class TestSetupSwap:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_enabled(self, mock_ssh, full_provisioner):
        mock_ssh.return_value = ("", "", 0)
        full_provisioner._dry_run = False
        step = full_provisioner._setup_swap()
        assert step.success is True
        assert step.skipped is False
        cmd = mock_ssh.call_args[0][1]
        assert "swapfile" in cmd
        assert "count=64" in cmd

    def test_disabled(self, provisioner):
        provisioner._dry_run = False
        step = provisioner._setup_swap()
        assert step.skipped is True
        assert step.success is True

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_sd_not_mounted(self, mock_ssh, full_provisioner):
        mock_ssh.return_value = ("", "SD card not mounted", 1)
        full_provisioner._dry_run = False
        step = full_provisioner._setup_swap()
        assert step.success is False
        assert "failed" in step.output.lower()


class TestOptimizeNand:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_success(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "", 0)
        provisioner._dry_run = False
        step = provisioner._optimize_nand()
        assert step.success is True
        cmd = mock_ssh.call_args[0][1]
        assert "noatime" in cmd
        assert "dmesg" in cmd

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_failure(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "permission denied", 1)
        provisioner._dry_run = False
        step = provisioner._optimize_nand()
        assert step.success is False


class TestVerifyProvisioning:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_success(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("tmpfs on /var/log\nsqueezebox\nUTC\n", "", 0)
        provisioner._dry_run = False
        step = provisioner._verify_provisioning()
        assert step.success is True

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_failure(self, mock_ssh, provisioner):
        mock_ssh.return_value = ("", "hostname mismatch", 1)
        provisioner._dry_run = False
        step = provisioner._verify_provisioning()
        assert step.success is False


# ---------------------------------------------------------------------------
# Full provisioning flow tests
# ---------------------------------------------------------------------------

class TestProvisionFlow:
    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_full_provision_success(self, mock_ssh, default_config):
        mock_ssh.return_value = ("ok\n", "", 0)
        prov = DeviceProvisioner(default_config)
        steps = prov.provision()
        # 9 steps: connectivity, backup, tmpfs, logrotate, hostname,
        #          timezone, swap(skipped), nand, verify
        assert len(steps) == 9
        assert all(s.success for s in steps)
        # swap should be skipped by default
        swap_step = [s for s in steps if s.name == "setup_swap"][0]
        assert swap_step.skipped is True

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_full_provision_with_swap(self, mock_ssh, full_config):
        mock_ssh.return_value = ("ok\n", "", 0)
        prov = DeviceProvisioner(full_config)
        steps = prov.provision()
        assert len(steps) == 9
        swap_step = [s for s in steps if s.name == "setup_swap"][0]
        assert swap_step.skipped is False
        assert swap_step.success is True

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_connectivity_failure_aborts(self, mock_ssh, default_config):
        mock_ssh.return_value = ("", "Connection refused", 1)
        prov = DeviceProvisioner(default_config)
        steps = prov.provision()
        # Only connectivity step, then abort
        assert len(steps) == 1
        assert steps[0].name == "check_connectivity"
        assert steps[0].success is False

    def test_dry_run_no_ssh_calls(self, default_config):
        """Dry run should not call subprocess at all."""
        prov = DeviceProvisioner(default_config)
        with patch("tools.deploy.provisioner._run_ssh_command") as mock_ssh:
            steps = prov.provision(dry_run=True)
        # _run_ssh_command should never be called in dry run
        mock_ssh.assert_not_called()
        assert len(steps) == 9
        assert all(s.success for s in steps)

    def test_dry_run_outputs_contain_dry_run(self, default_config):
        prov = DeviceProvisioner(default_config)
        steps = prov.provision(dry_run=True)
        # Non-skipped steps should have dry-run marker in output
        for s in steps:
            if not s.skipped:
                assert "dry-run" in s.output.lower()

    @patch("tools.deploy.provisioner._run_ssh_command")
    def test_all_extras_disabled(self, mock_ssh, no_extras_config):
        mock_ssh.return_value = ("ok\n", "", 0)
        prov = DeviceProvisioner(no_extras_config)
        steps = prov.provision()
        assert len(steps) == 9
        skipped_names = {s.name for s in steps if s.skipped}
        assert "setup_tmpfs" in skipped_names
        assert "setup_logrotate" in skipped_names
        assert "setup_swap" in skipped_names


# ---------------------------------------------------------------------------
# Script generation tests
# ---------------------------------------------------------------------------

class TestGenerateProvisionScript:
    def test_script_is_shell(self, provisioner):
        script = provisioner.generate_provision_script()
        assert script.startswith("#!/bin/sh")

    def test_script_contains_backup(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "provision-backup" in script
        assert "fstab.bak" in script

    def test_script_contains_tmpfs(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "/var/log" in script
        assert "tmpfs" in script
        assert "size=2m" in script

    def test_script_contains_logrotate(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "logrotate" in script
        assert "copytruncate" in script

    def test_script_contains_hostname(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "squeezebox" in script
        assert "/etc/hostname" in script

    def test_script_contains_timezone(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "UTC" in script
        assert "pool.ntp.org" in script

    def test_script_no_swap_by_default(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "swapfile" not in script

    def test_script_with_swap(self, full_provisioner):
        script = full_provisioner.generate_provision_script()
        assert "swapfile" in script
        assert "count=64" in script

    def test_script_custom_hostname(self, full_provisioner):
        script = full_provisioner.generate_provision_script()
        assert "mybox" in script

    def test_script_custom_timezone(self, full_provisioner):
        script = full_provisioner.generate_provision_script()
        assert "Europe/Berlin" in script
        assert "time.example.com" in script

    def test_script_nand_optimisation(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "noatime" in script
        assert "dmesg" in script

    def test_script_verification(self, provisioner):
        script = provisioner.generate_provision_script()
        assert "Verification" in script

    def test_script_no_tmpfs_when_disabled(self):
        cfg = ProvisionConfig(host="1.2.3.4", enable_tmpfs=False)
        prov = DeviceProvisioner(cfg)
        script = prov.generate_provision_script()
        assert "size=2m" not in script

    def test_script_no_logrotate_when_disabled(self):
        cfg = ProvisionConfig(host="1.2.3.4", enable_logrotate=False)
        prov = DeviceProvisioner(cfg)
        script = prov.generate_provision_script()
        assert "copytruncate" not in script


# ---------------------------------------------------------------------------
# Report formatting tests
# ---------------------------------------------------------------------------

class TestFormatProvisionReport:
    def test_empty_steps(self):
        report = format_provision_report([])
        assert "Provision Report" in report
        assert "Total: 0" in report

    def test_success_step(self):
        steps = [
            ProvisionStep(name="test", description="desc", success=True, output="ok")
        ]
        report = format_provision_report(steps)
        assert "[OK]" in report
        assert "test" in report
        assert "Succeeded: 1" in report

    def test_failed_step(self):
        steps = [
            ProvisionStep(name="fail", description="bad", success=False, output="err")
        ]
        report = format_provision_report(steps)
        assert "[FAIL]" in report
        assert "Failed: 1" in report

    def test_skipped_step(self):
        steps = [
            ProvisionStep(
                name="skip", description="optional", success=True,
                output="skipped", skipped=True
            )
        ]
        report = format_provision_report(steps)
        assert "[SKIP]" in report
        assert "Skipped: 1" in report

    def test_mixed_steps(self):
        steps = [
            ProvisionStep(name="a", description="d1", success=True, output="ok"),
            ProvisionStep(name="b", description="d2", success=False, output="err"),
            ProvisionStep(
                name="c", description="d3", success=True,
                output="skip", skipped=True
            ),
        ]
        report = format_provision_report(steps)
        assert "Total: 3" in report
        assert "Succeeded: 2" in report
        assert "Failed: 1" in report
        assert "Skipped: 1" in report

    def test_report_contains_output(self):
        steps = [
            ProvisionStep(
                name="t", description="d", success=True,
                output="line1\nline2"
            )
        ]
        report = format_provision_report(steps)
        assert "line1" in report
        assert "line2" in report
