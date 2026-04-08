"""Tests for tools.deployer module.

Tests cover:
- SSHConfig dataclass defaults
- DeployTarget creation
- run_ssh_command (success, failure, timeout)
- read_remote_file (exists, not found, error)
- diff_config (identical, different)
- backup_config (creates .bak copy)
- deploy_config full flow (backup -> write -> chmod -> restart)
- deploy_config dry_run (shows diff, no writes)
- rollback_config (restores .bak)
- deploy_all (multiple targets)
- format_deploy_report output
- Error handling (connection refused, permission denied)
"""

import os
import shlex
import subprocess
from unittest.mock import MagicMock, patch, call

import pytest

from tools.deployer import (
    SSHConfig,
    DeployResult,
    DeployTarget,
    DEPLOY_TARGETS,
    run_ssh_command,
    read_remote_file,
    diff_config,
    backup_config,
    deploy_config,
    rollback_config,
    deploy_all,
    format_deploy_report,
    _build_ssh_args,
    _build_deploy_targets,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def ssh_config():
    return SSHConfig(host="192.168.1.100")


@pytest.fixture
def ssh_config_with_key():
    return SSHConfig(
        host="10.0.0.1",
        port=2222,
        user="admin",
        key_path="/home/user/.ssh/id_rsa",
        timeout=5,
    )


@pytest.fixture
def sample_target():
    return DeployTarget(
        name="test_config",
        local_content="# new config\nkey=value\n",
        remote_path="/etc/test.conf",
        service_to_restart="test_service",
        file_mode="0644",
    )


@pytest.fixture
def sample_target_no_service():
    return DeployTarget(
        name="simple",
        local_content="data\n",
        remote_path="/etc/simple.conf",
    )


# ---------------------------------------------------------------------------
# SSHConfig tests
# ---------------------------------------------------------------------------

class TestSSHConfig:
    def test_defaults(self):
        cfg = SSHConfig(host="myhost")
        assert cfg.host == "myhost"
        assert cfg.port == 22
        assert cfg.user == "root"
        assert cfg.key_path is None
        assert cfg.password is None
        assert cfg.timeout == 10

    def test_custom_values(self):
        cfg = SSHConfig(
            host="192.168.1.1",
            port=2222,
            user="admin",
            key_path="/path/to/key",
            password="secret",
            timeout=30,
        )
        assert cfg.port == 2222
        assert cfg.user == "admin"
        assert cfg.key_path == "/path/to/key"
        assert cfg.password == "secret"
        assert cfg.timeout == 30

    def test_build_ssh_args_basic(self):
        cfg = SSHConfig(host="box")
        args = _build_ssh_args(cfg)
        assert args[0] == "ssh"
        assert "-p" in args
        assert "22" in args
        assert "root@box" in args
        assert "-i" not in args

    def test_build_ssh_args_with_key(self, ssh_config_with_key):
        args = _build_ssh_args(ssh_config_with_key)
        assert "-i" in args
        idx = args.index("-i")
        assert args[idx + 1] == "/home/user/.ssh/id_rsa"
        assert "admin@10.0.0.1" in args
        assert "2222" in args


# ---------------------------------------------------------------------------
# DeployTarget tests
# ---------------------------------------------------------------------------

class TestDeployTarget:
    def test_creation(self, sample_target):
        assert sample_target.name == "test_config"
        assert sample_target.remote_path == "/etc/test.conf"
        assert sample_target.service_to_restart == "test_service"
        assert sample_target.file_mode == "0644"

    def test_defaults(self):
        t = DeployTarget(name="x", local_content="c", remote_path="/p")
        assert t.service_to_restart is None
        assert t.file_mode == "0644"

    def test_deploy_targets_dict(self):
        assert "alsa" in DEPLOY_TARGETS
        assert "logrotate" in DEPLOY_TARGETS
        assert "tmpfs" in DEPLOY_TARGETS

    def test_alsa_target_path(self):
        assert DEPLOY_TARGETS["alsa"].remote_path == "/etc/asound.conf"
        assert DEPLOY_TARGETS["alsa"].service_to_restart == "alsactl"

    def test_logrotate_target_path(self):
        assert DEPLOY_TARGETS["logrotate"].remote_path == "/etc/logrotate.conf"

    def test_tmpfs_target_path(self):
        assert DEPLOY_TARGETS["tmpfs"].remote_path == "/etc/fstab.d/tmpfs.conf"

    def test_deploy_targets_have_content(self):
        for name, target in DEPLOY_TARGETS.items():
            assert len(target.local_content) > 0, f"{name} has empty content"


# ---------------------------------------------------------------------------
# DeployResult tests
# ---------------------------------------------------------------------------

class TestDeployResult:
    def test_defaults(self):
        r = DeployResult(remote_path="/etc/foo", success=True)
        assert r.backup_path is None
        assert r.diff == ""
        assert r.error is None

    def test_failure_result(self):
        r = DeployResult(
            remote_path="/etc/foo",
            success=False,
            error="permission denied",
        )
        assert not r.success
        assert r.error == "permission denied"


# ---------------------------------------------------------------------------
# run_ssh_command tests
# ---------------------------------------------------------------------------

class TestRunSSHCommand:
    @patch("tools.deployer.subprocess.run")
    def test_success(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="output\n", stderr="", returncode=0
        )
        stdout, stderr, rc = run_ssh_command(ssh_config, "echo hello")
        assert rc == 0
        assert stdout == "output\n"
        assert stderr == ""
        mock_run.assert_called_once()

    @patch("tools.deployer.subprocess.run")
    def test_failure(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="", stderr="error msg", returncode=1
        )
        stdout, stderr, rc = run_ssh_command(ssh_config, "bad_cmd")
        assert rc == 1
        assert stderr == "error msg"

    @patch("tools.deployer.subprocess.run")
    def test_timeout(self, mock_run, ssh_config):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        stdout, stderr, rc = run_ssh_command(ssh_config, "sleep 999")
        assert rc == -1
        assert "timed out" in stderr

    @patch("tools.deployer.subprocess.run")
    def test_os_error(self, mock_run, ssh_config):
        mock_run.side_effect = OSError("No such file")
        stdout, stderr, rc = run_ssh_command(ssh_config, "anything")
        assert rc == -1
        assert "No such file" in stderr

    @patch("tools.deployer.subprocess.run")
    def test_connection_refused(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="",
            stderr="ssh: connect to host 192.168.1.100 port 22: Connection refused",
            returncode=255,
        )
        stdout, stderr, rc = run_ssh_command(ssh_config, "ls")
        assert rc == 255
        assert "Connection refused" in stderr

    @patch("tools.deployer.subprocess.run")
    def test_permission_denied(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="",
            stderr="Permission denied (publickey,password)",
            returncode=255,
        )
        _, stderr, rc = run_ssh_command(ssh_config, "ls")
        assert rc == 255
        assert "Permission denied" in stderr

    @patch("tools.deployer.subprocess.run")
    def test_ssh_args_passed(self, mock_run, ssh_config_with_key):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        run_ssh_command(ssh_config_with_key, "uname")
        args = mock_run.call_args[0][0]
        assert args[0] == "ssh"
        assert "-i" in args
        assert "/home/user/.ssh/id_rsa" in args
        assert "admin@10.0.0.1" in args


# ---------------------------------------------------------------------------
# read_remote_file tests
# ---------------------------------------------------------------------------

class TestReadRemoteFile:
    @patch("tools.deployer.subprocess.run")
    def test_file_exists(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="file content\n", stderr="", returncode=0
        )
        content = read_remote_file(ssh_config, "/etc/test.conf")
        assert content == "file content\n"

    @patch("tools.deployer.subprocess.run")
    def test_file_not_found(self, mock_run, ssh_config):
        mock_run.return_value = MagicMock(
            stdout="", stderr="No such file", returncode=1
        )
        content = read_remote_file(ssh_config, "/nonexistent")
        assert content is None

    @patch("tools.deployer.subprocess.run")
    def test_error(self, mock_run, ssh_config):
        mock_run.side_effect = OSError("connection failed")
        content = read_remote_file(ssh_config, "/etc/something")
        assert content is None


# ---------------------------------------------------------------------------
# diff_config tests
# ---------------------------------------------------------------------------

class TestDiffConfig:
    @patch("tools.deployer.run_ssh_command")
    def test_same_content(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.return_value = (sample_target.local_content, "", 0)
        result = diff_config(ssh_config, sample_target)
        assert result == ""

    @patch("tools.deployer.run_ssh_command")
    def test_different_content(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.return_value = ("# old config\nold=value\n", "", 0)
        result = diff_config(ssh_config, sample_target)
        assert "---" in result
        assert "+++" in result
        assert "-# old config" in result
        assert "+# new config" in result

    @patch("tools.deployer.run_ssh_command")
    def test_file_not_exist(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.return_value = ("", "No such file", 1)
        result = diff_config(ssh_config, sample_target)
        # remote is empty string, local has content → diff produced
        assert "+" in result

    @patch("tools.deployer.run_ssh_command")
    def test_both_empty(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "No such file", 1)
        target = DeployTarget(name="empty", local_content="", remote_path="/x")
        result = diff_config(ssh_config, target)
        assert result == ""


# ---------------------------------------------------------------------------
# backup_config tests
# ---------------------------------------------------------------------------

class TestBackupConfig:
    @patch("tools.deployer.run_ssh_command")
    def test_creates_bak(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        bak = backup_config(ssh_config, "/etc/test.conf")
        assert bak == "/etc/test.conf.bak"
        mock_cmd.assert_called_once()
        cmd_str = mock_cmd.call_args[0][1]
        # Paths should be quoted with shlex.quote()
        assert shlex.quote("/etc/test.conf") in cmd_str
        assert shlex.quote("/etc/test.conf.bak") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_backup_nested_path(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        bak = backup_config(ssh_config, "/etc/fstab.d/tmpfs.conf")
        assert bak == "/etc/fstab.d/tmpfs.conf.bak"


# ---------------------------------------------------------------------------
# rollback_config tests
# ---------------------------------------------------------------------------

class TestRollbackConfig:
    @patch("tools.deployer.run_ssh_command")
    def test_rollback_success(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        assert rollback_config(ssh_config, "/etc/test.conf") is True
        cmd_str = mock_cmd.call_args[0][1]
        # Paths should be quoted with shlex.quote()
        assert shlex.quote("/etc/test.conf.bak") in cmd_str
        assert shlex.quote("/etc/test.conf") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_rollback_failure(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "No such file", 1)
        assert rollback_config(ssh_config, "/etc/test.conf") is False


# ---------------------------------------------------------------------------
# deploy_config tests
# ---------------------------------------------------------------------------

class TestDeployConfig:
    @patch("tools.deployer.run_ssh_command")
    def test_full_flow_with_service(self, mock_cmd, ssh_config, sample_target):
        """backup -> write -> chmod -> service restart."""
        mock_cmd.side_effect = [
            # diff: read remote file
            ("# old\n", "", 0),
            # backup: cp
            ("", "", 0),
            # write file
            ("", "", 0),
            # chmod
            ("", "", 0),
            # service restart
            ("", "", 0),
        ]
        result = deploy_config(ssh_config, sample_target)
        assert result.success is True
        assert result.backup_path == "/etc/test.conf.bak"
        assert result.diff != ""
        assert result.error is None
        assert mock_cmd.call_count == 5

    @patch("tools.deployer.run_ssh_command")
    def test_full_flow_no_service(self, mock_cmd, ssh_config, sample_target_no_service):
        """No service restart step."""
        mock_cmd.side_effect = [
            ("old\n", "", 0),  # read remote
            ("", "", 0),       # backup
            ("", "", 0),       # write
            ("", "", 0),       # chmod
        ]
        result = deploy_config(ssh_config, sample_target_no_service)
        assert result.success is True
        assert mock_cmd.call_count == 4

    @patch("tools.deployer.run_ssh_command")
    def test_dry_run(self, mock_cmd, ssh_config, sample_target):
        """Dry run should compute diff but not write anything."""
        mock_cmd.return_value = ("# old\n", "", 0)
        result = deploy_config(ssh_config, sample_target, dry_run=True)
        assert result.success is True
        assert result.diff != ""
        assert result.backup_path is None
        # Only one SSH call (read remote for diff)
        assert mock_cmd.call_count == 1

    @patch("tools.deployer.run_ssh_command")
    def test_dry_run_no_changes(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.return_value = (sample_target.local_content, "", 0)
        result = deploy_config(ssh_config, sample_target, dry_run=True)
        assert result.success is True
        assert result.diff == ""

    @patch("tools.deployer.run_ssh_command")
    def test_write_failure(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.side_effect = [
            ("old\n", "", 0),              # read remote
            ("", "", 0),                   # backup
            ("", "disk full", 1),          # write fails
        ]
        result = deploy_config(ssh_config, sample_target)
        assert result.success is False
        assert "Failed to write" in result.error

    @patch("tools.deployer.run_ssh_command")
    def test_chmod_failure(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.side_effect = [
            ("old\n", "", 0),   # read remote
            ("", "", 0),        # backup
            ("", "", 0),        # write ok
            ("", "eperm", 1),   # chmod fails
        ]
        result = deploy_config(ssh_config, sample_target)
        assert result.success is False
        assert "permissions" in result.error

    @patch("tools.deployer.run_ssh_command")
    def test_service_restart_failure(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.side_effect = [
            ("old\n", "", 0),   # read remote
            ("", "", 0),        # backup
            ("", "", 0),        # write
            ("", "", 0),        # chmod
            ("", "failed", 1),  # restart fails
        ]
        result = deploy_config(ssh_config, sample_target)
        assert result.success is False
        assert "restart failed" in result.error

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_identical_content(self, mock_cmd, ssh_config, sample_target):
        """Even when content is the same, deploy proceeds (idempotent)."""
        mock_cmd.side_effect = [
            (sample_target.local_content, "", 0),  # read remote
            ("", "", 0),   # backup
            ("", "", 0),   # write
            ("", "", 0),   # chmod
            ("", "", 0),   # restart
        ]
        result = deploy_config(ssh_config, sample_target)
        assert result.success is True
        assert result.diff == ""


# ---------------------------------------------------------------------------
# deploy_all tests
# ---------------------------------------------------------------------------

class TestDeployAll:
    @patch("tools.deployer.run_ssh_command")
    def test_deploy_all_default_targets(self, mock_cmd, ssh_config):
        # Every SSH call succeeds
        mock_cmd.return_value = ("", "", 0)
        results = deploy_all(ssh_config)
        assert len(results) == len(DEPLOY_TARGETS)
        assert all(r.success for r in results)

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_all_custom_targets(self, mock_cmd, ssh_config, sample_target):
        mock_cmd.return_value = ("", "", 0)
        targets = {"custom": sample_target}
        results = deploy_all(ssh_config, targets=targets)
        assert len(results) == 1
        assert results[0].remote_path == "/etc/test.conf"

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_all_dry_run(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        results = deploy_all(ssh_config, dry_run=True)
        assert len(results) == len(DEPLOY_TARGETS)
        # Dry run: no backup paths
        for r in results:
            assert r.backup_path is None

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_all_partial_failure(self, mock_cmd, ssh_config):
        """First target succeeds, second fails on write, third succeeds."""
        targets = {
            "a": DeployTarget(name="a", local_content="a", remote_path="/a"),
            "b": DeployTarget(name="b", local_content="b", remote_path="/b"),
            "c": DeployTarget(name="c", local_content="c", remote_path="/c"),
        }
        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            # Target "b": the 3rd SSH call for target b (write) fails
            # Each no-service target: read + backup + write + chmod = 4 calls
            # Target a: calls 1-4, target b: calls 5-7 (7=write fails)
            if call_count == 7:
                return ("", "disk full", 1)
            return ("", "", 0)

        mock_cmd.side_effect = side_effect
        results = deploy_all(ssh_config, targets=targets)
        assert len(results) == 3
        assert results[0].success is True
        assert results[1].success is False
        assert results[2].success is True


# ---------------------------------------------------------------------------
# format_deploy_report tests
# ---------------------------------------------------------------------------

class TestFormatDeployReport:
    def test_all_success(self):
        results = [
            DeployResult(remote_path="/etc/a.conf", success=True, diff=""),
            DeployResult(remote_path="/etc/b.conf", success=True, diff=""),
        ]
        report = format_deploy_report(results)
        assert "Deploy Report" in report
        assert "[OK]" in report
        assert "Succeeded: 2" in report
        assert "Failed: 0" in report

    def test_with_failure(self):
        results = [
            DeployResult(remote_path="/etc/a.conf", success=True, diff=""),
            DeployResult(
                remote_path="/etc/b.conf",
                success=False,
                error="write failed",
            ),
        ]
        report = format_deploy_report(results)
        assert "[FAILED]" in report
        assert "write failed" in report
        assert "Succeeded: 1" in report
        assert "Failed: 1" in report

    def test_with_diff(self):
        results = [
            DeployResult(
                remote_path="/etc/a.conf",
                success=True,
                diff="--- a\n+++ b\n-old\n+new\n",
                backup_path="/etc/a.conf.bak",
            ),
        ]
        report = format_deploy_report(results)
        assert "Diff:" in report
        assert "-old" in report
        assert "+new" in report
        assert "Backup:" in report

    def test_no_changes(self):
        results = [
            DeployResult(remote_path="/etc/a.conf", success=True, diff=""),
        ]
        report = format_deploy_report(results)
        assert "(no changes)" in report

    def test_empty_results(self):
        report = format_deploy_report([])
        assert "Total: 0" in report
        assert "Succeeded: 0" in report


# ---------------------------------------------------------------------------
# Integration-style tests (still mocked SSH)
# ---------------------------------------------------------------------------

class TestBuildDeployTargets:
    def test_targets_have_generated_content(self):
        targets = _build_deploy_targets()
        # ALSA target should contain ALSA config markers
        assert "ALSA" in targets["alsa"].local_content or "alsa" in targets["alsa"].local_content.lower()
        # Logrotate target should reference /var/log
        assert "/var/log" in targets["logrotate"].local_content
        # Tmpfs target should mention tmpfs
        assert "tmpfs" in targets["tmpfs"].local_content

    def test_alsa_service_restart(self):
        targets = _build_deploy_targets()
        assert targets["alsa"].service_to_restart == "alsactl"

    def test_logrotate_no_service(self):
        targets = _build_deploy_targets()
        assert targets["logrotate"].service_to_restart is None


# ---------------------------------------------------------------------------
# SSHConfig env-var password fallback
# ---------------------------------------------------------------------------

class TestSSHConfigPasswordEnv:
    def test_password_from_env(self):
        with patch.dict(os.environ, {"SQUEEZEBOX_SSH_PASSWORD": "fromenv"}):
            cfg = SSHConfig(host="myhost")
            assert cfg.password == "fromenv"

    def test_explicit_password_overrides_env(self):
        with patch.dict(os.environ, {"SQUEEZEBOX_SSH_PASSWORD": "fromenv"}):
            cfg = SSHConfig(host="myhost", password="explicit")
            assert cfg.password == "explicit"

    def test_no_env_password_stays_none(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = SSHConfig(host="myhost")
            assert cfg.password is None


# ---------------------------------------------------------------------------
# Shell-injection prevention tests
# ---------------------------------------------------------------------------

class TestShellQuoting:
    @patch("tools.deployer.run_ssh_command")
    def test_read_remote_file_quotes_path(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("content", "", 0)
        read_remote_file(ssh_config, "/etc/my file.conf")
        cmd_str = mock_cmd.call_args[0][1]
        assert shlex.quote("/etc/my file.conf") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_backup_quotes_paths(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        backup_config(ssh_config, "/etc/my file.conf")
        cmd_str = mock_cmd.call_args[0][1]
        assert shlex.quote("/etc/my file.conf") in cmd_str
        assert shlex.quote("/etc/my file.conf.bak") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_rollback_quotes_paths(self, mock_cmd, ssh_config):
        mock_cmd.return_value = ("", "", 0)
        rollback_config(ssh_config, "/etc/my file.conf")
        cmd_str = mock_cmd.call_args[0][1]
        assert shlex.quote("/etc/my file.conf.bak") in cmd_str
        assert shlex.quote("/etc/my file.conf") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_quotes_write_cmd(self, mock_cmd, ssh_config):
        """The printf write command should quote the remote path."""
        mock_cmd.return_value = ("", "", 0)
        target = DeployTarget(
            name="t", local_content="data",
            remote_path="/etc/my file.conf",
            file_mode="0644",
        )
        deploy_config(ssh_config, target)
        # Find the printf call (3rd SSH call: read, backup, write)
        write_call = mock_cmd.call_args_list[2]
        cmd_str = write_call[0][1]
        assert shlex.quote("/etc/my file.conf") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_quotes_chmod(self, mock_cmd, ssh_config):
        """chmod command should quote the remote path."""
        mock_cmd.return_value = ("", "", 0)
        target = DeployTarget(
            name="t", local_content="data",
            remote_path="/etc/my file.conf",
            file_mode="0644",
        )
        deploy_config(ssh_config, target)
        # chmod is the 4th SSH call
        chmod_call = mock_cmd.call_args_list[3]
        cmd_str = chmod_call[0][1]
        assert shlex.quote("/etc/my file.conf") in cmd_str

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_invalid_service_name_rejected(self, mock_cmd, ssh_config):
        """Service names with shell metacharacters should be rejected."""
        mock_cmd.return_value = ("", "", 0)
        target = DeployTarget(
            name="t", local_content="data",
            remote_path="/etc/test.conf",
            service_to_restart="bad; rm -rf /",
            file_mode="0644",
        )
        result = deploy_config(ssh_config, target)
        assert result.success is False
        assert "Invalid service name" in result.error

    @patch("tools.deployer.run_ssh_command")
    def test_deploy_valid_service_name_accepted(self, mock_cmd, ssh_config):
        """Valid service names (alphanumeric, hyphens, underscores) work."""
        mock_cmd.return_value = ("", "", 0)
        target = DeployTarget(
            name="t", local_content="data",
            remote_path="/etc/test.conf",
            service_to_restart="my-service_v2",
            file_mode="0644",
        )
        result = deploy_config(ssh_config, target)
        assert result.success is True
