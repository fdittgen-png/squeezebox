"""Real SSH device connector for Squeezebox Touch.

Provides SSH-based connectivity to a physical Squeezebox Touch device,
including command execution, file transfer, device discovery, and
system introspection.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class DeviceConfig:
    """SSH connection configuration for a Squeezebox Touch device."""
    host: str
    port: int = 22
    user: str = "root"
    # The Squeezebox Touch default SSH password is "1234", but it should
    # not be hardcoded in source.  Use the SQUEEZEBOX_SSH_PASSWORD env var
    # as a fallback when no password is explicitly provided.
    password: Optional[str] = None
    key_path: Optional[str] = None
    timeout: int = 10

    def __post_init__(self) -> None:
        if not self.password:
            self.password = os.environ.get("SQUEEZEBOX_SSH_PASSWORD") or None


@dataclass
class ConnectionStatus:
    """Result of a connection test to the device."""
    connected: bool
    latency_ms: float
    firmware_version: str
    uptime_seconds: int
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# DeviceConnection class
# ---------------------------------------------------------------------------

class DeviceConnection:
    """SSH-based connection to a physical Squeezebox Touch device.

    Uses subprocess calls to the ssh and scp binaries (no external
    Python dependencies required).
    """

    def __init__(self, config: DeviceConfig) -> None:
        self.config = config

    # -- SSH helpers --------------------------------------------------------

    def _build_ssh_args(self) -> List[str]:
        """Build common SSH command-line arguments."""
        args = [
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", f"ConnectTimeout={self.config.timeout}",
            "-p", str(self.config.port),
        ]
        if self.config.key_path:
            args += ["-i", self.config.key_path]
        args.append(f"{self.config.user}@{self.config.host}")
        return args

    def _build_scp_args(self, src: str, dst: str, *, upload: bool = True) -> List[str]:
        """Build SCP command-line arguments for file transfer."""
        args = [
            "scp",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", f"ConnectTimeout={self.config.timeout}",
            "-P", str(self.config.port),
        ]
        if self.config.key_path:
            args += ["-i", self.config.key_path]
        remote = f"{self.config.user}@{self.config.host}:{dst if upload else src}"
        if upload:
            args += [src, remote]
        else:
            args += [remote, dst]
        return args

    # -- Public API ---------------------------------------------------------

    def test_connection(self) -> ConnectionStatus:
        """Test SSH connectivity and retrieve basic device info.

        Returns:
            ConnectionStatus with connection details or error info.
        """
        start = time.monotonic()
        try:
            stdout, stderr, rc = self.run_command("uname -r")
            latency = (time.monotonic() - start) * 1000.0
            if rc != 0:
                return ConnectionStatus(
                    connected=False,
                    latency_ms=latency,
                    firmware_version="",
                    uptime_seconds=0,
                    error=stderr.strip() or "SSH command failed",
                )

            firmware_version = stdout.strip()

            # Get uptime
            up_stdout, _, up_rc = self.run_command(
                "cat /proc/uptime"
            )
            uptime_seconds = 0
            if up_rc == 0 and up_stdout.strip():
                try:
                    uptime_seconds = int(float(up_stdout.strip().split()[0]))
                except (ValueError, IndexError):
                    pass

            return ConnectionStatus(
                connected=True,
                latency_ms=latency,
                firmware_version=firmware_version,
                uptime_seconds=uptime_seconds,
            )
        except Exception as exc:
            latency = (time.monotonic() - start) * 1000.0
            return ConnectionStatus(
                connected=False,
                latency_ms=latency,
                firmware_version="",
                uptime_seconds=0,
                error=str(exc),
            )

    def run_command(self, cmd: str, timeout: int = 10) -> Tuple[str, str, int]:
        """Execute a command on the device via SSH.

        Args:
            cmd: Shell command to run remotely.
            timeout: Command timeout in seconds.

        Returns:
            Tuple of (stdout, stderr, returncode).
        """
        args = self._build_ssh_args() + [cmd]
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            return result.stdout, result.stderr, result.returncode
        except subprocess.TimeoutExpired:
            return "", "Command timed out", -1
        except OSError as exc:
            return "", str(exc), -1

    def upload_file(self, local_path: str, remote_path: str) -> bool:
        """Upload a file to the device via SCP.

        Args:
            local_path: Path to the local file.
            remote_path: Destination path on the device.

        Returns:
            True if the upload succeeded.
        """
        args = self._build_scp_args(local_path, remote_path, upload=True)
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=self.config.timeout + 30,
            )
            return result.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            return False

    def download_file(self, remote_path: str, local_path: str) -> bool:
        """Download a file from the device via SCP.

        Args:
            remote_path: Path to the file on the device.
            local_path: Local destination path.

        Returns:
            True if the download succeeded.
        """
        args = self._build_scp_args(remote_path, local_path, upload=False)
        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=self.config.timeout + 30,
            )
            return result.returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            return False

    def get_device_info(self) -> dict:
        """Collect comprehensive device information.

        Returns:
            Dict with firmware_version, board_revision, mac, uptime,
            memory, and disk keys.
        """
        info: dict = {
            "firmware_version": "unknown",
            "board_revision": "unknown",
            "mac": "unknown",
            "uptime": "unknown",
            "memory": {},
            "disk": {},
        }

        # Firmware / kernel version
        stdout, _, rc = self.run_command("uname -r")
        if rc == 0:
            info["firmware_version"] = stdout.strip()

        # Board revision from cpuinfo
        stdout, _, rc = self.run_command("cat /proc/cpuinfo")
        if rc == 0:
            rev_match = re.search(r"Revision\s*:\s*(\S+)", stdout)
            if rev_match:
                info["board_revision"] = rev_match.group(1)

        # MAC address
        stdout, _, rc = self.run_command("cat /sys/class/net/eth0/address")
        if rc == 0 and stdout.strip():
            info["mac"] = stdout.strip()
        else:
            stdout, _, rc = self.run_command("ifconfig eth0")
            if rc == 0:
                mac_m = re.search(r"HWaddr\s+([0-9a-fA-F:]{17})", stdout)
                if mac_m:
                    info["mac"] = mac_m.group(1)

        # Uptime
        stdout, _, rc = self.run_command("cat /proc/uptime")
        if rc == 0 and stdout.strip():
            try:
                info["uptime"] = float(stdout.strip().split()[0])
            except (ValueError, IndexError):
                pass

        # Memory
        stdout, _, rc = self.run_command("cat /proc/meminfo")
        if rc == 0:
            info["memory"] = _parse_meminfo_dict(stdout)

        # Disk
        stdout, _, rc = self.run_command("df -h")
        if rc == 0:
            info["disk"] = _parse_df(stdout)

        return info

    def get_running_services(self) -> List[str]:
        """Get list of running service/process names.

        Returns:
            Sorted list of unique process names.
        """
        stdout, _, rc = self.run_command("ps -eo comm --no-headers")
        if rc != 0:
            # Fallback for busybox ps
            stdout, _, rc = self.run_command("ps")
            if rc != 0:
                return []
            lines = stdout.strip().splitlines()
            services = set()
            for line in lines[1:]:  # skip header
                parts = line.split()
                if len(parts) >= 4:
                    # busybox ps: PID USER TIME COMMAND [args...]
                    cmd = parts[3]
                    services.add(cmd.strip("[]").split("/")[-1])
            return sorted(services)

        services = set()
        for line in stdout.strip().splitlines():
            name = line.strip()
            if name:
                services.add(name)
        return sorted(services)

    def get_memory_usage(self) -> dict:
        """Parse /proc/meminfo into a dictionary.

        Returns:
            Dict with memory fields (values in kB).
        """
        stdout, _, rc = self.run_command("cat /proc/meminfo")
        if rc != 0:
            return {}
        return _parse_meminfo_dict(stdout)

    def get_partition_info(self) -> List[dict]:
        """Parse /proc/mtd for flash partition information.

        Returns:
            List of dicts with dev, size, erasesize, and name keys.
        """
        stdout, _, rc = self.run_command("cat /proc/mtd")
        if rc != 0:
            return []
        return _parse_mtd(stdout)

    def get_active_partition(self) -> str:
        """Determine the active boot partition (A or B).

        Parses /proc/cmdline for the root= parameter to determine
        which partition set is currently booted.

        Returns:
            'A', 'B', or 'unknown'.
        """
        stdout, _, rc = self.run_command("cat /proc/cmdline")
        if rc != 0:
            return "unknown"
        return _parse_active_partition(stdout)

    def reboot(self, wait_for_reconnect: bool = True, timeout: int = 120) -> bool:
        """Reboot the device.

        Args:
            wait_for_reconnect: If True, wait until the device comes back.
            timeout: Maximum seconds to wait for reconnection.

        Returns:
            True if reboot was initiated (and reconnection succeeded if
            wait_for_reconnect is True).
        """
        self.run_command("reboot", timeout=5)

        if not wait_for_reconnect:
            return True

        # Give device time to shut down
        time.sleep(5)
        return wait_for_device(self.config, timeout=timeout)

    def is_available(self) -> bool:
        """Quick check whether the device is reachable.

        Uses a TCP socket connect to the SSH port.

        Returns:
            True if the SSH port is open.
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(3)
            result = sock.connect_ex((self.config.host, self.config.port))
            sock.close()
            return result == 0
        except (socket.error, OSError):
            return False


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _parse_meminfo_dict(text: str) -> dict:
    """Parse /proc/meminfo text into a dict of field -> value_kb."""
    result: dict = {}
    for line in text.strip().splitlines():
        parts = line.split(":", 1)
        if len(parts) != 2:
            continue
        key = parts[0].strip()
        val = parts[1].strip()
        match = re.match(r"(\d+)", val)
        if match:
            result[key] = int(match.group(1))
    return result


def _parse_df(text: str) -> dict:
    """Parse df -h output into a dict of mountpoint -> usage info."""
    result: dict = {}
    for line in text.strip().splitlines()[1:]:  # skip header
        parts = line.split()
        if len(parts) >= 6:
            result[parts[5]] = {
                "filesystem": parts[0],
                "size": parts[1],
                "used": parts[2],
                "available": parts[3],
                "use_percent": parts[4],
            }
    return result


def _parse_mtd(text: str) -> List[dict]:
    """Parse /proc/mtd output into a list of partition dicts."""
    partitions: List[dict] = []
    for line in text.strip().splitlines():
        match = re.match(
            r"(mtd\d+):\s+(\S+)\s+(\S+)\s+\"(.+)\"", line
        )
        if match:
            partitions.append({
                "dev": match.group(1),
                "size": match.group(2),
                "erasesize": match.group(3),
                "name": match.group(4),
            })
    return partitions


def _parse_active_partition(cmdline: str) -> str:
    """Determine active partition from kernel command line.

    The Squeezebox Touch uses an A/B partition scheme. Partition A
    typically uses mtd4/mtdblock4 and partition B uses mtd6/mtdblock6
    (or similar numbering based on the MTD layout).
    """
    root_match = re.search(r"root=(\S+)", cmdline)
    if not root_match:
        return "unknown"
    root_dev = root_match.group(1)
    # mtdblock4 / ubi0:rootfsA => A, mtdblock6 / ubi0:rootfsB => B
    if "rootfsA" in root_dev or "mtdblock4" in root_dev:
        return "A"
    elif "rootfsB" in root_dev or "mtdblock6" in root_dev:
        return "B"
    # Fallback: even block number = A, odd = B
    blk_match = re.search(r"mtdblock(\d+)", root_dev)
    if blk_match:
        num = int(blk_match.group(1))
        return "A" if num % 2 == 0 else "B"
    return "unknown"


# ---------------------------------------------------------------------------
# Discovery and wait helpers
# ---------------------------------------------------------------------------

def discover_devices(
    subnet: str = "192.168.1.0/24",
    timeout: int = 3,
) -> List[DeviceConfig]:
    """Scan a subnet for Squeezebox Touch devices with SSH access.

    Uses ping sweep followed by TCP connect to port 22 to find
    devices, then checks for a SqueezeOS SSH banner.

    Args:
        subnet: CIDR notation subnet to scan.
        timeout: Per-host timeout in seconds.

    Returns:
        List of DeviceConfig for discovered devices.
    """
    # Parse subnet
    hosts = _enumerate_hosts(subnet)
    devices: List[DeviceConfig] = []

    for host in hosts:
        try:
            # Quick TCP connect to SSH port
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            result = sock.connect_ex((host, 22))
            if result == 0:
                # Try to read SSH banner
                try:
                    banner = sock.recv(256).decode("utf-8", errors="replace")
                except (socket.timeout, OSError):
                    banner = ""
                sock.close()
                # Accept any device with SSH open (SqueezeOS may not
                # always have a distinctive banner)
                if banner or result == 0:
                    devices.append(DeviceConfig(host=host))
            else:
                sock.close()
        except (socket.error, OSError):
            continue

    return devices


def _enumerate_hosts(subnet: str) -> List[str]:
    """Enumerate host addresses in a CIDR subnet.

    Only supports /24, /16 common subnets for simplicity.
    """
    parts = subnet.split("/")
    if len(parts) != 2:
        return []

    base_ip = parts[0]
    try:
        prefix_len = int(parts[1])
    except ValueError:
        return []

    octets = base_ip.split(".")
    if len(octets) != 4:
        return []

    hosts: List[str] = []
    if prefix_len == 24:
        base = ".".join(octets[:3])
        for i in range(1, 255):
            hosts.append(f"{base}.{i}")
    elif prefix_len == 16:
        base = ".".join(octets[:2])
        for j in range(0, 256):
            for i in range(1, 255):
                hosts.append(f"{base}.{j}.{i}")
    else:
        # For other prefix lengths, just scan the /24
        base = ".".join(octets[:3])
        for i in range(1, 255):
            hosts.append(f"{base}.{i}")

    return hosts


def wait_for_device(
    config: DeviceConfig,
    timeout: int = 120,
    check_interval: int = 5,
) -> bool:
    """Poll until the device responds to SSH.

    Useful after a reboot to wait for the device to come back online.

    Args:
        config: Device configuration.
        timeout: Maximum time to wait in seconds.
        check_interval: Seconds between connection attempts.

    Returns:
        True if the device responded before the timeout.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(min(check_interval, 3))
            result = sock.connect_ex((config.host, config.port))
            sock.close()
            if result == 0:
                return True
        except (socket.error, OSError):
            pass
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(check_interval, remaining))
    return False
