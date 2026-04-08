"""Tests for tools.device_connector — Real SSH device interface."""

from __future__ import annotations

import socket
import subprocess
from unittest.mock import MagicMock, patch, call

import pytest

from tools.device_connector import (
    ConnectionStatus,
    DeviceConfig,
    DeviceConnection,
    _enumerate_hosts,
    _parse_active_partition,
    _parse_df,
    _parse_meminfo_dict,
    _parse_mtd,
    discover_devices,
    wait_for_device,
)


# ---------------------------------------------------------------------------
# DeviceConfig defaults
# ---------------------------------------------------------------------------

class TestDeviceConfig:
    def test_defaults(self):
        cfg = DeviceConfig(host="192.168.1.100")
        assert cfg.host == "192.168.1.100"
        assert cfg.port == 22
        assert cfg.user == "root"
        # Default password is None (no hardcoded credential)
        assert cfg.password is None
        assert cfg.key_path is None
        assert cfg.timeout == 10

    def test_password_from_env(self):
        """Password falls back to SQUEEZEBOX_SSH_PASSWORD env var."""
        import os
        with patch.dict(os.environ, {"SQUEEZEBOX_SSH_PASSWORD": "envpass"}):
            cfg = DeviceConfig(host="192.168.1.100")
            assert cfg.password == "envpass"

    def test_password_explicit_overrides_env(self):
        """An explicitly provided password is not overwritten by the env var."""
        import os
        with patch.dict(os.environ, {"SQUEEZEBOX_SSH_PASSWORD": "envpass"}):
            cfg = DeviceConfig(host="192.168.1.100", password="explicit")
            assert cfg.password == "explicit"

    def test_custom_values(self):
        cfg = DeviceConfig(
            host="10.0.0.5", port=2222, user="admin",
            password="secret", key_path="/tmp/key", timeout=30,
        )
        assert cfg.port == 2222
        assert cfg.user == "admin"
        assert cfg.key_path == "/tmp/key"


# ---------------------------------------------------------------------------
# ConnectionStatus
# ---------------------------------------------------------------------------

class TestConnectionStatus:
    def test_successful(self):
        cs = ConnectionStatus(
            connected=True, latency_ms=45.2,
            firmware_version="2.6.26", uptime_seconds=3600,
        )
        assert cs.connected is True
        assert cs.error is None

    def test_failed(self):
        cs = ConnectionStatus(
            connected=False, latency_ms=0.0,
            firmware_version="", uptime_seconds=0,
            error="Connection refused",
        )
        assert cs.connected is False
        assert cs.error == "Connection refused"


# ---------------------------------------------------------------------------
# DeviceConnection — run_command
# ---------------------------------------------------------------------------

class TestRunCommand:
    def _make_conn(self):
        return DeviceConnection(DeviceConfig(host="192.168.1.100"))

    @patch("tools.device_connector.subprocess.run")
    def test_success(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="2.6.26\n", stderr="", returncode=0
        )
        conn = self._make_conn()
        stdout, stderr, rc = conn.run_command("uname -r")
        assert rc == 0
        assert "2.6.26" in stdout

    @patch("tools.device_connector.subprocess.run")
    def test_failure(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="", stderr="not found", returncode=127
        )
        conn = self._make_conn()
        _, stderr, rc = conn.run_command("nonexistent")
        assert rc == 127
        assert "not found" in stderr

    @patch("tools.device_connector.subprocess.run")
    def test_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        conn = self._make_conn()
        stdout, stderr, rc = conn.run_command("sleep 100")
        assert rc == -1
        assert "timed out" in stderr.lower()

    @patch("tools.device_connector.subprocess.run")
    def test_os_error(self, mock_run):
        mock_run.side_effect = OSError("No such file: ssh")
        conn = self._make_conn()
        _, stderr, rc = conn.run_command("ls")
        assert rc == -1
        assert "ssh" in stderr.lower()

    @patch("tools.device_connector.subprocess.run")
    def test_ssh_args_with_key(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        cfg = DeviceConfig(host="10.0.0.1", key_path="/tmp/id_rsa")
        conn = DeviceConnection(cfg)
        conn.run_command("ls")
        args = mock_run.call_args[0][0]
        assert "-i" in args
        assert "/tmp/id_rsa" in args

    @patch("tools.device_connector.subprocess.run")
    def test_ssh_args_custom_port(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="", returncode=0)
        cfg = DeviceConfig(host="10.0.0.1", port=2222)
        conn = DeviceConnection(cfg)
        conn.run_command("ls")
        args = mock_run.call_args[0][0]
        assert "-p" in args
        idx = args.index("-p")
        assert args[idx + 1] == "2222"


# ---------------------------------------------------------------------------
# DeviceConnection — upload / download
# ---------------------------------------------------------------------------

class TestFileTransfer:
    @patch("tools.device_connector.subprocess.run")
    def test_upload_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.upload_file("/tmp/local.conf", "/etc/remote.conf")
        assert result is True

    @patch("tools.device_connector.subprocess.run")
    def test_upload_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.upload_file("/tmp/local.conf", "/etc/remote.conf")
        assert result is False

    @patch("tools.device_connector.subprocess.run")
    def test_upload_timeout(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="scp", timeout=30)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.upload_file("/tmp/local.conf", "/etc/remote.conf")
        assert result is False

    @patch("tools.device_connector.subprocess.run")
    def test_upload_os_error(self, mock_run):
        mock_run.side_effect = OSError("scp not found")
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.upload_file("/tmp/local.conf", "/etc/remote.conf")
        assert result is False

    @patch("tools.device_connector.subprocess.run")
    def test_download_success(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.download_file("/etc/remote.conf", "/tmp/local.conf")
        assert result is True

    @patch("tools.device_connector.subprocess.run")
    def test_download_failure(self, mock_run):
        mock_run.return_value = MagicMock(returncode=1)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        result = conn.download_file("/etc/remote.conf", "/tmp/local.conf")
        assert result is False

    @patch("tools.device_connector.subprocess.run")
    def test_scp_args_with_key(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        cfg = DeviceConfig(host="10.0.0.1", key_path="/tmp/key")
        conn = DeviceConnection(cfg)
        conn.upload_file("/tmp/f", "/remote/f")
        args = mock_run.call_args[0][0]
        assert "-i" in args
        assert "/tmp/key" in args


# ---------------------------------------------------------------------------
# DeviceConnection — get_device_info parsing
# ---------------------------------------------------------------------------

class TestGetDeviceInfo:
    @patch.object(DeviceConnection, "run_command")
    def test_full_info(self, mock_cmd):
        mock_cmd.side_effect = [
            ("2.6.26\n", "", 0),             # uname -r
            ("Revision\t: 0003\n", "", 0),   # cpuinfo
            ("00:04:20:aa:bb:cc\n", "", 0),   # mac
            ("12345.67 9876.54\n", "", 0),    # uptime
            ("MemTotal: 131072 kB\n", "", 0), # meminfo
            ("Filesystem  Size Used Avail Use% Mount\n/dev/root 50M 30M 20M 60% /\n", "", 0),
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        info = conn.get_device_info()
        assert info["firmware_version"] == "2.6.26"
        assert info["board_revision"] == "0003"
        assert info["mac"] == "00:04:20:aa:bb:cc"
        assert info["uptime"] == 12345.67

    @patch.object(DeviceConnection, "run_command")
    def test_partial_failure(self, mock_cmd):
        mock_cmd.side_effect = [
            ("2.6.26\n", "", 0),   # uname -r
            ("", "error", 1),      # cpuinfo
            ("", "error", 1),      # sysfs mac
            ("", "error", 1),      # ifconfig fallback
            ("", "error", 1),      # uptime
            ("", "error", 1),      # meminfo
            ("", "error", 1),      # df
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        info = conn.get_device_info()
        assert info["firmware_version"] == "2.6.26"
        assert info["board_revision"] == "unknown"

    @patch.object(DeviceConnection, "run_command")
    def test_mac_from_ifconfig_fallback(self, mock_cmd):
        mock_cmd.side_effect = [
            ("2.6.26\n", "", 0),
            ("", "", 0),
            ("", "error", 1),                              # sysfs fails
            ("eth0  HWaddr 00:04:20:11:22:33\n", "", 0),   # ifconfig fallback
            ("100.0 50.0\n", "", 0),
            ("", "", 0),
            ("", "", 0),
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        info = conn.get_device_info()
        assert info["mac"] == "00:04:20:11:22:33"


# ---------------------------------------------------------------------------
# DeviceConnection — get_running_services
# ---------------------------------------------------------------------------

class TestGetRunningServices:
    @patch.object(DeviceConnection, "run_command")
    def test_parse_ps_comm(self, mock_cmd):
        mock_cmd.return_value = ("init\nsshd\ncrond\nsshd\n", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        svcs = conn.get_running_services()
        assert "init" in svcs
        assert "sshd" in svcs
        assert "crond" in svcs
        assert len(svcs) == 3  # deduped

    @patch.object(DeviceConnection, "run_command")
    def test_busybox_fallback(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "error", 1),  # ps -eo fails
            (
                "  PID USER     TIME  COMMAND\n"
                "    1 root     0:03 init\n"
                "  100 root     0:00 /usr/sbin/sshd\n",
                "", 0,
            ),
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        svcs = conn.get_running_services()
        assert "init" in svcs
        assert "sshd" in svcs

    @patch.object(DeviceConnection, "run_command")
    def test_both_fail(self, mock_cmd):
        mock_cmd.side_effect = [
            ("", "err", 1),
            ("", "err", 1),
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        svcs = conn.get_running_services()
        assert svcs == []


# ---------------------------------------------------------------------------
# DeviceConnection — get_memory_usage
# ---------------------------------------------------------------------------

class TestGetMemoryUsage:
    @patch.object(DeviceConnection, "run_command")
    def test_parse(self, mock_cmd):
        mock_cmd.return_value = (
            "MemTotal:       131072 kB\n"
            "MemFree:         50000 kB\n"
            "Buffers:          5000 kB\n"
            "Cached:          20000 kB\n",
            "", 0,
        )
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        mem = conn.get_memory_usage()
        assert mem["MemTotal"] == 131072
        assert mem["MemFree"] == 50000

    @patch.object(DeviceConnection, "run_command")
    def test_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "err", 1)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_memory_usage() == {}


# ---------------------------------------------------------------------------
# DeviceConnection — get_partition_info
# ---------------------------------------------------------------------------

class TestGetPartitionInfo:
    @patch.object(DeviceConnection, "run_command")
    def test_parse_mtd(self, mock_cmd):
        mock_cmd.return_value = (
            "dev:    size   erasesize  name\n"
            'mtd0: 00100000 00020000 "RedBoot"\n'
            'mtd1: 00400000 00020000 "Kernel"\n'
            'mtd2: 01c00000 00020000 "root"\n',
            "", 0,
        )
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        parts = conn.get_partition_info()
        assert len(parts) == 3
        assert parts[0]["dev"] == "mtd0"
        assert parts[0]["name"] == "RedBoot"
        assert parts[2]["name"] == "root"

    @patch.object(DeviceConnection, "run_command")
    def test_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "err", 1)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_partition_info() == []


# ---------------------------------------------------------------------------
# DeviceConnection — get_active_partition
# ---------------------------------------------------------------------------

class TestGetActivePartition:
    @patch.object(DeviceConnection, "run_command")
    def test_partition_a(self, mock_cmd):
        mock_cmd.return_value = (
            "console=ttyS0 root=/dev/mtdblock4 rootfstype=cramfs\n",
            "", 0,
        )
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "A"

    @patch.object(DeviceConnection, "run_command")
    def test_partition_b(self, mock_cmd):
        mock_cmd.return_value = (
            "console=ttyS0 root=/dev/mtdblock6 rootfstype=cramfs\n",
            "", 0,
        )
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "B"

    @patch.object(DeviceConnection, "run_command")
    def test_ubi_a(self, mock_cmd):
        mock_cmd.return_value = ("root=ubi0:rootfsA rw\n", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "A"

    @patch.object(DeviceConnection, "run_command")
    def test_ubi_b(self, mock_cmd):
        mock_cmd.return_value = ("root=ubi0:rootfsB rw\n", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "B"

    @patch.object(DeviceConnection, "run_command")
    def test_unknown(self, mock_cmd):
        mock_cmd.return_value = ("noresult\n", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "unknown"

    @patch.object(DeviceConnection, "run_command")
    def test_command_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "err", 1)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.get_active_partition() == "unknown"


# ---------------------------------------------------------------------------
# DeviceConnection — test_connection
# ---------------------------------------------------------------------------

class TestTestConnection:
    @patch.object(DeviceConnection, "run_command")
    def test_success(self, mock_cmd):
        mock_cmd.side_effect = [
            ("2.6.26\n", "", 0),
            ("12345.67 9876.54\n", "", 0),
        ]
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        status = conn.test_connection()
        assert status.connected is True
        assert status.firmware_version == "2.6.26"
        assert status.uptime_seconds == 12345

    @patch.object(DeviceConnection, "run_command")
    def test_failure(self, mock_cmd):
        mock_cmd.return_value = ("", "Connection refused", 255)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        status = conn.test_connection()
        assert status.connected is False
        assert status.error is not None

    @patch.object(DeviceConnection, "run_command")
    def test_exception(self, mock_cmd):
        mock_cmd.side_effect = RuntimeError("boom")
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        status = conn.test_connection()
        assert status.connected is False
        assert "boom" in status.error


# ---------------------------------------------------------------------------
# DeviceConnection — is_available
# ---------------------------------------------------------------------------

class TestIsAvailable:
    @patch("tools.device_connector.socket.socket")
    def test_available(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 0
        mock_socket_cls.return_value = mock_sock
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.is_available() is True

    @patch("tools.device_connector.socket.socket")
    def test_unavailable(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 111  # connection refused
        mock_socket_cls.return_value = mock_sock
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.is_available() is False

    @patch("tools.device_connector.socket.socket")
    def test_socket_error(self, mock_socket_cls):
        mock_socket_cls.side_effect = OSError("network error")
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.is_available() is False


# ---------------------------------------------------------------------------
# DeviceConnection — reboot
# ---------------------------------------------------------------------------

class TestReboot:
    @patch("tools.device_connector.wait_for_device", return_value=True)
    @patch("tools.device_connector.time.sleep")
    @patch.object(DeviceConnection, "run_command")
    def test_reboot_wait(self, mock_cmd, mock_sleep, mock_wait):
        mock_cmd.return_value = ("", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.reboot(wait_for_reconnect=True) is True
        mock_wait.assert_called_once()

    @patch.object(DeviceConnection, "run_command")
    def test_reboot_no_wait(self, mock_cmd):
        mock_cmd.return_value = ("", "", 0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        assert conn.reboot(wait_for_reconnect=False) is True


# ---------------------------------------------------------------------------
# discover_devices
# ---------------------------------------------------------------------------

class TestDiscoverDevices:
    @patch("tools.device_connector.socket.socket")
    def test_finds_device(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 0
        mock_sock.recv.return_value = b"SSH-2.0-OpenSSH"
        mock_socket_cls.return_value = mock_sock
        # Limit to small subnet for speed
        devices = discover_devices(subnet="192.168.1.0/24", timeout=1)
        assert len(devices) > 0
        assert all(isinstance(d, DeviceConfig) for d in devices)

    @patch("tools.device_connector.socket.socket")
    def test_no_devices(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 111
        mock_socket_cls.return_value = mock_sock
        devices = discover_devices(subnet="10.0.0.0/24", timeout=1)
        assert devices == []

    @patch("tools.device_connector.socket.socket")
    def test_socket_error_during_scan(self, mock_socket_cls):
        mock_socket_cls.side_effect = OSError("fail")
        devices = discover_devices(subnet="192.168.1.0/24", timeout=1)
        assert devices == []


# ---------------------------------------------------------------------------
# wait_for_device
# ---------------------------------------------------------------------------

class TestWaitForDevice:
    @patch("tools.device_connector.time.sleep")
    @patch("tools.device_connector.socket.socket")
    def test_immediate_success(self, mock_socket_cls, mock_sleep):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 0
        mock_socket_cls.return_value = mock_sock
        cfg = DeviceConfig(host="192.168.1.100")
        assert wait_for_device(cfg, timeout=5) is True

    @patch("tools.device_connector.time.monotonic")
    @patch("tools.device_connector.time.sleep")
    @patch("tools.device_connector.socket.socket")
    def test_timeout(self, mock_socket_cls, mock_sleep, mock_mono):
        mock_sock = MagicMock()
        mock_sock.connect_ex.return_value = 111
        mock_socket_cls.return_value = mock_sock
        # Simulate time passing beyond the deadline
        mock_mono.side_effect = [0, 0, 130]
        cfg = DeviceConfig(host="192.168.1.100")
        assert wait_for_device(cfg, timeout=120) is False

    @patch("tools.device_connector.time.monotonic")
    @patch("tools.device_connector.time.sleep")
    @patch("tools.device_connector.socket.socket")
    def test_eventual_success(self, mock_socket_cls, mock_sleep, mock_mono):
        mock_sock = MagicMock()
        mock_sock.connect_ex.side_effect = [111, 111, 0]
        mock_socket_cls.return_value = mock_sock
        # monotonic is called: once for deadline, then in while-cond,
        # after connect for remaining, in sleep-min, then loop again
        mock_mono.side_effect = [
            0,   # deadline = 0 + 120
            5,   # while check
            5,   # remaining
            5,   # sleep min
            10,  # while check
            10,  # remaining
            10,  # sleep min
            15,  # while check (connect_ex returns 0, done)
        ]
        cfg = DeviceConfig(host="192.168.1.100")
        assert wait_for_device(cfg, timeout=120) is True


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

class TestParseHelpers:
    def test_parse_meminfo_dict(self):
        text = (
            "MemTotal:       131072 kB\n"
            "MemFree:         50000 kB\n"
            "Buffers:          5000 kB\n"
        )
        result = _parse_meminfo_dict(text)
        assert result["MemTotal"] == 131072
        assert result["MemFree"] == 50000
        assert result["Buffers"] == 5000

    def test_parse_df(self):
        text = (
            "Filesystem  Size Used Avail Use% Mounted\n"
            "/dev/root   50M  30M  20M   60%  /\n"
            "tmpfs       64M  0    64M   0%   /tmp\n"
        )
        result = _parse_df(text)
        assert "/" in result
        assert result["/"]["size"] == "50M"
        assert "/tmp" in result

    def test_parse_mtd(self):
        text = (
            "dev:    size   erasesize  name\n"
            'mtd0: 00100000 00020000 "RedBoot"\n'
            'mtd1: 00400000 00020000 "Kernel"\n'
        )
        result = _parse_mtd(text)
        assert len(result) == 2
        assert result[0]["name"] == "RedBoot"

    def test_parse_active_partition_a(self):
        assert _parse_active_partition("root=/dev/mtdblock4") == "A"

    def test_parse_active_partition_b(self):
        assert _parse_active_partition("root=/dev/mtdblock6") == "B"

    def test_parse_active_partition_unknown(self):
        assert _parse_active_partition("noifo") == "unknown"

    def test_enumerate_hosts_24(self):
        hosts = _enumerate_hosts("192.168.1.0/24")
        assert len(hosts) == 254
        assert "192.168.1.1" in hosts
        assert "192.168.1.254" in hosts

    def test_enumerate_hosts_invalid(self):
        assert _enumerate_hosts("badformat") == []

    def test_enumerate_hosts_bad_prefix(self):
        assert _enumerate_hosts("192.168.1.0/abc") == []


# ---------------------------------------------------------------------------
# Connection error handling
# ---------------------------------------------------------------------------

class TestConnectionErrorHandling:
    @patch("tools.device_connector.subprocess.run")
    def test_run_command_preserves_stderr(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="", stderr="Permission denied\n", returncode=255
        )
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        _, stderr, rc = conn.run_command("ls /root")
        assert "Permission denied" in stderr
        assert rc == 255

    @patch("tools.device_connector.subprocess.run")
    def test_run_command_custom_timeout(self, mock_run):
        mock_run.return_value = MagicMock(stdout="ok", stderr="", returncode=0)
        conn = DeviceConnection(DeviceConfig(host="192.168.1.100"))
        conn.run_command("ls", timeout=60)
        assert mock_run.call_args[1]["timeout"] == 60
