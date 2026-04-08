"""Mock SqueezeOS filesystem simulator for testing without a physical device.

Generates realistic /proc, network, and audio outputs matching the
Squeezebox Touch hardware (ARM1136J-S, i.MX35, 128 MB RAM).  The
SimulatedDevice class routes shell commands to the appropriate generators
so that hardware_tester and resource_profiler tests can run offline.

Addresses GitHub issues #60-63: Simulation infrastructure.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# Device profile
# ---------------------------------------------------------------------------

@dataclass
class DeviceProfile:
    """Hardware profile describing a Squeezebox Touch device."""
    board_revision: str = "0004"
    serial: str = "0000000012345678"
    mac_address: str = "00:04:20:aa:bb:cc"
    firmware_version: str = "9.0.1_r17084"
    kernel_version: str = "2.6.26"
    mem_total_kb: int = 131072
    cpu_model: str = "ARM1136J-S"


DEFAULT_PROFILE = DeviceProfile()


# ---------------------------------------------------------------------------
# /proc generators
# ---------------------------------------------------------------------------

def generate_proc_cpuinfo(profile: Optional[DeviceProfile] = None) -> str:
    """Generate realistic /proc/cpuinfo for ARM1136J-S (i.MX35).

    Args:
        profile: Device profile; defaults to DEFAULT_PROFILE.

    Returns:
        Multi-line string matching the kernel's cpuinfo format.
    """
    if profile is None:
        profile = DEFAULT_PROFILE

    return textwrap.dedent(f"""\
        Processor\t: {profile.cpu_model} rev 1 (v6l)
        BogoMIPS\t: 532.48
        Features\t: swp half thumb fastmult vfp edsp java
        CPU implementer\t: 0x41
        CPU architecture: 6TEJ
        CPU variant\t: 0x1
        CPU part\t: 0xb36
        CPU revision\t: 1

        Hardware\t: Freescale MX35 Fabula board
        Revision\t: {profile.board_revision}
        Serial\t\t: {profile.serial}
    """)


def generate_proc_meminfo(
    profile: Optional[DeviceProfile] = None,
    used_percent: int = 50,
) -> str:
    """Generate realistic /proc/meminfo content.

    Args:
        profile: Device profile; defaults to DEFAULT_PROFILE.
        used_percent: Percentage of memory reported as used (0-100).

    Returns:
        Multi-line string matching the kernel's meminfo format.
    """
    if profile is None:
        profile = DEFAULT_PROFILE

    total = profile.mem_total_kb
    used = total * used_percent // 100
    free = total - used
    buffers = total * 3 // 100
    cached = total * 12 // 100
    # Adjust free so that free + buffers + cached = total - used
    mem_free = free - buffers - cached
    if mem_free < 0:
        mem_free = 0

    return textwrap.dedent(f"""\
        MemTotal:       {total:>8} kB
        MemFree:        {mem_free:>8} kB
        Buffers:        {buffers:>8} kB
        Cached:         {cached:>8} kB
        SwapCached:            0 kB
        Active:         {used * 40 // 100:>8} kB
        Inactive:       {used * 30 // 100:>8} kB
        SwapTotal:             0 kB
        SwapFree:              0 kB
        Dirty:               128 kB
        Writeback:             0 kB
        AnonPages:      {used * 25 // 100:>8} kB
        Mapped:         {used * 15 // 100:>8} kB
        Slab:           {total * 2 // 100:>8} kB
        PageTables:          512 kB
        NFS_Unstable:          0 kB
        Bounce:                0 kB
        CommitLimit:    {total // 2:>8} kB
        Committed_AS:   {used * 60 // 100:>8} kB
        VmallocTotal:     245760 kB
        VmallocUsed:        8192 kB
        VmallocChunk:     233472 kB
    """)


def generate_proc_mtd() -> str:
    """Generate realistic /proc/mtd content for Squeezebox Touch flash layout.

    Returns:
        Multi-line string matching the kernel's mtd format.
    """
    return textwrap.dedent("""\
        dev:    size   erasesize  name
        mtd0: 00040000 00020000 "RedBoot"
        mtd1: 00020000 00020000 "RedBoot config"
        mtd2: 01600000 00020000 "Kernel"
        mtd3: 01600000 00020000 "Kernel2"
        mtd4: 01400000 00020000 "Root"
    """)


# ---------------------------------------------------------------------------
# Process / service generators
# ---------------------------------------------------------------------------

_DEFAULT_SERVICES: List[Dict[str, object]] = [
    {"pid": 1, "comm": "init", "cpu": 0.0, "rss": 256, "vsz": 1024},
    {"pid": 102, "comm": "squeezeplay", "cpu": 12.5, "rss": 35840, "vsz": 65536},
    {"pid": 200, "comm": "shairport-sync", "cpu": 2.1, "rss": 8192, "vsz": 16384},
    {"pid": 210, "comm": "bluos-facade", "cpu": 1.0, "rss": 5120, "vsz": 10240},
    {"pid": 250, "comm": "dropbear", "cpu": 0.1, "rss": 1024, "vsz": 2048},
    {"pid": 260, "comm": "udhcpc", "cpu": 0.0, "rss": 512, "vsz": 1024},
]


def generate_ps_output(
    services: Optional[List[Dict[str, object]]] = None,
) -> str:
    """Generate realistic ``ps -eo pid,comm,%cpu,rss,vsz --no-headers`` output.

    Args:
        services: List of dicts with keys pid, comm, cpu, rss, vsz.
            Defaults to a typical Squeezebox Touch service set.

    Returns:
        Multi-line string with one process per line.
    """
    if services is None:
        services = _DEFAULT_SERVICES

    lines: List[str] = []
    for svc in services:
        lines.append(
            f"{svc['pid']:>5} {svc['comm']:<15} {svc['cpu']:>5.1f} "
            f"{svc['rss']:>8} {svc['vsz']:>8}"
        )
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Network generators
# ---------------------------------------------------------------------------

def generate_ifconfig_output(
    profile: Optional[DeviceProfile] = None,
    wifi: bool = True,
    ethernet: bool = True,
) -> str:
    """Generate realistic ifconfig output for eth0 and/or wlan0.

    Args:
        profile: Device profile; defaults to DEFAULT_PROFILE.
        wifi: Include wlan0 section.
        ethernet: Include eth0 section.

    Returns:
        Multi-line string matching BusyBox ifconfig format.
    """
    if profile is None:
        profile = DEFAULT_PROFILE

    sections: List[str] = []

    if ethernet:
        sections.append(textwrap.dedent(f"""\
            eth0      Link encap:Ethernet  HWaddr {profile.mac_address}
                      inet addr:192.168.1.100  Bcast:192.168.1.255  Mask:255.255.255.0
                      UP BROADCAST RUNNING MULTICAST  MTU:1500  Metric:1
                      RX packets:12345 errors:0 dropped:0 overruns:0 frame:0
                      TX packets:6789 errors:0 dropped:0 overruns:0 carrier:0
                      collisions:0 txqueuelen:1000
                      RX bytes:1234567 (1.1 MiB)  TX bytes:567890 (554.5 KiB)
                      Interrupt:50 Base address:0x8000
        """))

    if wifi:
        # Derive a wifi MAC (last octet incremented)
        mac_parts = profile.mac_address.split(":")
        mac_parts[-1] = format((int(mac_parts[-1], 16) + 1) % 256, "02x")
        wifi_mac = ":".join(mac_parts)
        sections.append(textwrap.dedent(f"""\
            wlan0     Link encap:Ethernet  HWaddr {wifi_mac}
                      inet addr:192.168.1.101  Bcast:192.168.1.255  Mask:255.255.255.0
                      UP BROADCAST RUNNING MULTICAST  MTU:1500  Metric:1
                      RX packets:54321 errors:0 dropped:0 overruns:0 frame:0
                      TX packets:9876 errors:0 dropped:0 overruns:0 carrier:0
                      collisions:0 txqueuelen:1000
                      RX bytes:7654321 (7.3 MiB)  TX bytes:1234567 (1.1 MiB)
        """))

    return "\n".join(sections)


def generate_iwconfig_output(
    profile: Optional[DeviceProfile] = None,
) -> str:
    """Generate realistic iwconfig wlan0 output with Marvell driver info.

    Args:
        profile: Device profile; defaults to DEFAULT_PROFILE.

    Returns:
        Multi-line string matching iwconfig output format.
    """
    if profile is None:
        profile = DEFAULT_PROFILE

    return textwrap.dedent("""\
        wlan0     Marvell 802.11 Adapter
                  Mode:Managed  Frequency:2.437 GHz  Access Point: 00:11:22:33:44:55
                  Bit Rate=54 Mb/s   Tx-Power=15 dBm
                  Retry min limit:7   RTS thr:off   Fragment thr:off
                  Encryption key:****-****-****-****-****-****-****-****
                  Power Management:off
                  Link Quality=70/100  Signal level=-45 dBm  Noise level=-95 dBm
                  Rx invalid nwid:0  Rx invalid crypt:0  Rx invalid frag:0
                  Tx excessive retries:0  Invalid misc:0   Missed beacon:0
    """)


# ---------------------------------------------------------------------------
# Audio generators
# ---------------------------------------------------------------------------

def generate_aplay_output() -> str:
    """Generate realistic ``aplay -l`` output for Squeezebox Touch.

    Returns:
        Multi-line string listing audio cards and subdevices.
    """
    return textwrap.dedent("""\
        **** List of PLAYBACK Hardware Devices ****
        card 0: imxssi [i.MX SSI], device 0: imx-pcm-audio imx-pcm-audio-0 []
          Subdevices: 1/1
          Subdevice #0: subdevice #0
        card 0: imxssi [i.MX SSI], device 1: imx-pcm-audio imx-pcm-audio-1 [S/PDIF]
          Subdevices: 1/1
          Subdevice #0: subdevice #0
    """)


# ---------------------------------------------------------------------------
# Simulated device
# ---------------------------------------------------------------------------

class SimulatedDevice:
    """Mock device that routes shell commands to output generators.

    This allows hardware_tester and resource_profiler code to run
    against simulated data without SSH or a physical Squeezebox Touch.
    """

    def __init__(self, profile: Optional[DeviceProfile] = None) -> None:
        self.profile = profile or DEFAULT_PROFILE
        self._services: Optional[List[Dict[str, object]]] = None

    def set_services(self, services: List[Dict[str, object]]) -> None:
        """Override the default process list for ps output."""
        self._services = services

    def run_command(self, cmd: str) -> Tuple[str, int]:
        """Execute a command against the simulated device.

        Args:
            cmd: Shell command string to simulate.

        Returns:
            Tuple of (stdout_text, return_code). Unknown commands
            return ("", 1).
        """
        cmd = cmd.strip()

        # Exact-match table
        dispatch: Dict[str, Tuple[str, int]] = {
            "cat /proc/cpuinfo": (
                generate_proc_cpuinfo(self.profile), 0
            ),
            "cat /proc/meminfo": (
                generate_proc_meminfo(self.profile), 0
            ),
            "cat /proc/mtd": (
                generate_proc_mtd(), 0
            ),
            "aplay -l": (
                generate_aplay_output(), 0
            ),
            "iwconfig wlan0": (
                generate_iwconfig_output(self.profile), 0
            ),
            "ifconfig eth0": (
                generate_ifconfig_output(self.profile, wifi=False, ethernet=True), 0
            ),
            "ifconfig": (
                generate_ifconfig_output(self.profile, wifi=True, ethernet=True), 0
            ),
            "uname -r": (
                self.profile.kernel_version + "\n", 0
            ),
            "ls /dev/mmcblk0": (
                "/dev/mmcblk0\n", 0
            ),
            "ls /sys/bus/usb/devices/": (
                "1-0:1.0  usb1\n", 0
            ),
            "ls /dev/input/": (
                "event0  event1  mice\n", 0
            ),
        }

        if cmd in dispatch:
            return dispatch[cmd]

        # ps command
        if cmd.startswith("ps "):
            return (generate_ps_output(self._services), 0)

        # Unknown
        return ("", 1)

    def as_ssh_mock(self) -> MagicMock:
        """Return a mock suitable for replacing ``subprocess.run`` in SSH calls.

        The mock inspects the command list passed to subprocess.run,
        extracts the remote command (last positional argument after the
        ssh flags), runs it through ``run_command``, and returns a
        CompletedProcess-like object.

        Returns:
            unittest.mock.MagicMock configured as a subprocess.run replacement.
        """
        device = self

        def _fake_run(cmd_list, **kwargs):
            # The remote command is the last element in the ssh invocation
            if isinstance(cmd_list, (list, tuple)):
                remote_cmd = cmd_list[-1]
            else:
                remote_cmd = str(cmd_list)

            stdout, returncode = device.run_command(remote_cmd)

            mock_result = MagicMock()
            mock_result.stdout = stdout
            mock_result.stderr = ""
            mock_result.returncode = returncode
            return mock_result

        mock = MagicMock(side_effect=_fake_run)
        return mock
