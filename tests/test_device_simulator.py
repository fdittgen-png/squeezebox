"""Tests for the device simulator (mock SqueezeOS filesystem)."""

from __future__ import annotations

import re
from unittest.mock import patch

import pytest

from tools.device_simulator import (
    DEFAULT_PROFILE,
    DeviceProfile,
    SimulatedDevice,
    generate_aplay_output,
    generate_ifconfig_output,
    generate_iwconfig_output,
    generate_proc_cpuinfo,
    generate_proc_meminfo,
    generate_proc_mtd,
    generate_ps_output,
)


# ===================================================================
# DeviceProfile dataclass
# ===================================================================

class TestDeviceProfile:
    """Tests for the DeviceProfile dataclass."""

    def test_default_board_revision(self):
        p = DeviceProfile()
        assert p.board_revision == "0004"

    def test_default_serial(self):
        p = DeviceProfile()
        assert p.serial == "0000000012345678"

    def test_default_mac_address(self):
        p = DeviceProfile()
        assert p.mac_address == "00:04:20:aa:bb:cc"

    def test_default_firmware_version(self):
        p = DeviceProfile()
        assert p.firmware_version == "9.0.1_r17084"

    def test_default_kernel_version(self):
        p = DeviceProfile()
        assert p.kernel_version == "2.6.26"

    def test_default_mem_total_kb(self):
        p = DeviceProfile()
        assert p.mem_total_kb == 131072

    def test_default_cpu_model(self):
        p = DeviceProfile()
        assert p.cpu_model == "ARM1136J-S"

    def test_custom_profile(self):
        p = DeviceProfile(
            board_revision="0002",
            serial="AABBCCDD11223344",
            mac_address="00:04:20:11:22:33",
            mem_total_kb=65536,
        )
        assert p.board_revision == "0002"
        assert p.serial == "AABBCCDD11223344"
        assert p.mem_total_kb == 65536

    def test_default_profile_singleton(self):
        assert DEFAULT_PROFILE.board_revision == "0004"
        assert DEFAULT_PROFILE.cpu_model == "ARM1136J-S"


# ===================================================================
# generate_proc_cpuinfo
# ===================================================================

class TestGenerateProcCpuinfo:
    """Tests for generate_proc_cpuinfo()."""

    def test_contains_processor_line(self):
        output = generate_proc_cpuinfo()
        assert "Processor" in output
        assert "ARM1136J-S" in output

    def test_contains_bogomips(self):
        output = generate_proc_cpuinfo()
        assert "BogoMIPS" in output
        assert "532.48" in output

    def test_contains_features(self):
        output = generate_proc_cpuinfo()
        assert "swp half thumb fastmult vfp edsp java" in output

    def test_contains_hardware(self):
        output = generate_proc_cpuinfo()
        assert "Freescale MX35 Fabula board" in output

    def test_contains_revision(self):
        output = generate_proc_cpuinfo()
        assert re.search(r"Revision\s*:\s*0004", output)

    def test_contains_serial(self):
        output = generate_proc_cpuinfo()
        assert "0000000012345678" in output

    def test_custom_profile_revision(self):
        profile = DeviceProfile(board_revision="0002")
        output = generate_proc_cpuinfo(profile)
        assert "0002" in output

    def test_custom_cpu_model(self):
        profile = DeviceProfile(cpu_model="ARM926EJ-S")
        output = generate_proc_cpuinfo(profile)
        assert "ARM926EJ-S" in output

    def test_cpu_architecture_6tej(self):
        output = generate_proc_cpuinfo()
        assert "6TEJ" in output

    def test_cpu_implementer_arm(self):
        output = generate_proc_cpuinfo()
        assert "0x41" in output


# ===================================================================
# generate_proc_meminfo
# ===================================================================

class TestGenerateProcMeminfo:
    """Tests for generate_proc_meminfo()."""

    def test_contains_mem_total(self):
        output = generate_proc_meminfo()
        assert "MemTotal:" in output
        assert "131072" in output

    def test_contains_mem_free(self):
        output = generate_proc_meminfo()
        assert "MemFree:" in output

    def test_contains_buffers(self):
        output = generate_proc_meminfo()
        assert "Buffers:" in output

    def test_contains_cached(self):
        output = generate_proc_meminfo()
        assert "Cached:" in output

    def test_swap_total_zero(self):
        output = generate_proc_meminfo()
        assert re.search(r"SwapTotal:\s+0\s+kB", output)

    def test_swap_free_zero(self):
        output = generate_proc_meminfo()
        assert re.search(r"SwapFree:\s+0\s+kB", output)

    def test_custom_mem_total(self):
        profile = DeviceProfile(mem_total_kb=65536)
        output = generate_proc_meminfo(profile)
        assert "65536" in output

    def test_used_percent_high(self):
        output = generate_proc_meminfo(used_percent=90)
        # MemFree should be smaller when usage is high
        match = re.search(r"MemFree:\s+(\d+)\s+kB", output)
        assert match
        free_kb = int(match.group(1))
        assert free_kb < 131072  # less than total

    def test_used_percent_low(self):
        output = generate_proc_meminfo(used_percent=10)
        match = re.search(r"MemFree:\s+(\d+)\s+kB", output)
        assert match
        free_kb = int(match.group(1))
        # With 10% used, free should be large
        assert free_kb > 0

    def test_contains_vmalloc(self):
        output = generate_proc_meminfo()
        assert "VmallocTotal:" in output


# ===================================================================
# generate_proc_mtd
# ===================================================================

class TestGenerateProcMtd:
    """Tests for generate_proc_mtd()."""

    def test_contains_header(self):
        output = generate_proc_mtd()
        assert "dev:" in output
        assert "size" in output

    def test_contains_redboot(self):
        output = generate_proc_mtd()
        assert '"RedBoot"' in output

    def test_contains_kernel(self):
        output = generate_proc_mtd()
        assert '"Kernel"' in output

    def test_contains_kernel2(self):
        output = generate_proc_mtd()
        assert '"Kernel2"' in output

    def test_contains_root(self):
        output = generate_proc_mtd()
        assert '"Root"' in output

    def test_five_partitions(self):
        output = generate_proc_mtd()
        mtd_lines = re.findall(r"^mtd\d+:", output, re.MULTILINE)
        assert len(mtd_lines) == 5


# ===================================================================
# generate_ps_output
# ===================================================================

class TestGeneratePsOutput:
    """Tests for generate_ps_output()."""

    def test_default_services(self):
        output = generate_ps_output()
        assert "squeezeplay" in output
        assert "shairport-sync" in output
        assert "bluos-facade" in output

    def test_contains_init(self):
        output = generate_ps_output()
        assert "init" in output

    def test_custom_services(self):
        services = [
            {"pid": 10, "comm": "myservice", "cpu": 5.0, "rss": 2048, "vsz": 4096},
        ]
        output = generate_ps_output(services)
        assert "myservice" in output
        assert "squeezeplay" not in output

    def test_empty_services(self):
        output = generate_ps_output([])
        assert output.strip() == ""

    def test_pid_present(self):
        output = generate_ps_output()
        # init has pid 1
        assert "1" in output.split("\n")[0]

    def test_multiple_lines(self):
        output = generate_ps_output()
        lines = [l for l in output.strip().split("\n") if l.strip()]
        assert len(lines) == 6  # default service count


# ===================================================================
# generate_ifconfig_output
# ===================================================================

class TestGenerateIfconfigOutput:
    """Tests for generate_ifconfig_output()."""

    def test_contains_eth0(self):
        output = generate_ifconfig_output()
        assert "eth0" in output

    def test_contains_wlan0(self):
        output = generate_ifconfig_output()
        assert "wlan0" in output

    def test_contains_mac_address(self):
        output = generate_ifconfig_output()
        assert "00:04:20:aa:bb:cc" in output

    def test_ethernet_only(self):
        output = generate_ifconfig_output(wifi=False, ethernet=True)
        assert "eth0" in output
        assert "wlan0" not in output

    def test_wifi_only(self):
        output = generate_ifconfig_output(wifi=True, ethernet=False)
        assert "wlan0" in output
        assert "eth0" not in output

    def test_hwaddr_format(self):
        output = generate_ifconfig_output()
        assert re.search(r"HWaddr\s+[0-9a-f:]{17}", output, re.IGNORECASE)


# ===================================================================
# generate_iwconfig_output
# ===================================================================

class TestGenerateIwconfigOutput:
    """Tests for generate_iwconfig_output()."""

    def test_contains_marvell(self):
        output = generate_iwconfig_output()
        assert "Marvell" in output

    def test_contains_wlan0(self):
        output = generate_iwconfig_output()
        assert "wlan0" in output

    def test_contains_frequency(self):
        output = generate_iwconfig_output()
        assert "Frequency" in output

    def test_contains_link_quality(self):
        output = generate_iwconfig_output()
        assert "Link Quality" in output


# ===================================================================
# generate_aplay_output
# ===================================================================

class TestGenerateAplayOutput:
    """Tests for generate_aplay_output()."""

    def test_contains_card_0(self):
        output = generate_aplay_output()
        assert "card 0" in output

    def test_contains_imx_ssi(self):
        output = generate_aplay_output()
        assert "i.MX SSI" in output

    def test_contains_spdif(self):
        output = generate_aplay_output()
        assert "S/PDIF" in output

    def test_contains_subdevice(self):
        output = generate_aplay_output()
        assert "Subdevice" in output


# ===================================================================
# SimulatedDevice.run_command
# ===================================================================

class TestSimulatedDeviceRunCommand:
    """Tests for SimulatedDevice.run_command()."""

    def test_cat_proc_cpuinfo(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("cat /proc/cpuinfo")
        assert rc == 0
        assert "ARM1136J-S" in stdout

    def test_cat_proc_meminfo(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("cat /proc/meminfo")
        assert rc == 0
        assert "MemTotal:" in stdout

    def test_cat_proc_mtd(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("cat /proc/mtd")
        assert rc == 0
        assert "Kernel" in stdout

    def test_aplay_l(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("aplay -l")
        assert rc == 0
        assert "card 0" in stdout

    def test_iwconfig_wlan0(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("iwconfig wlan0")
        assert rc == 0
        assert "Marvell" in stdout

    def test_ifconfig_eth0(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("ifconfig eth0")
        assert rc == 0
        assert "eth0" in stdout

    def test_uname_r(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("uname -r")
        assert rc == 0
        assert "2.6.26" in stdout

    def test_ls_mmcblk0(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("ls /dev/mmcblk0")
        assert rc == 0
        assert "mmcblk0" in stdout

    def test_ls_usb_devices(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("ls /sys/bus/usb/devices/")
        assert rc == 0
        assert "usb1" in stdout

    def test_ls_dev_input(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("ls /dev/input/")
        assert rc == 0
        assert "event0" in stdout

    def test_ps_command(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("ps -eo pid,comm,%cpu,rss,vsz --no-headers")
        assert rc == 0
        assert "squeezeplay" in stdout

    def test_unknown_command_returns_error(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("reboot")
        assert rc == 1
        assert stdout == ""

    def test_unknown_command_empty_stdout(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("nonexistent --flag")
        assert stdout == ""
        assert rc == 1

    def test_command_whitespace_stripped(self):
        dev = SimulatedDevice()
        stdout, rc = dev.run_command("  cat /proc/cpuinfo  ")
        assert rc == 0
        assert "ARM1136J-S" in stdout

    def test_custom_profile(self):
        profile = DeviceProfile(
            board_revision="0005",
            kernel_version="3.0.0",
        )
        dev = SimulatedDevice(profile)
        stdout, rc = dev.run_command("uname -r")
        assert "3.0.0" in stdout

    def test_custom_profile_cpuinfo(self):
        profile = DeviceProfile(board_revision="0002")
        dev = SimulatedDevice(profile)
        stdout, _ = dev.run_command("cat /proc/cpuinfo")
        assert "0002" in stdout

    def test_set_services(self):
        dev = SimulatedDevice()
        dev.set_services([
            {"pid": 99, "comm": "custom-svc", "cpu": 1.0, "rss": 1024, "vsz": 2048},
        ])
        stdout, rc = dev.run_command("ps -eo pid,comm,%cpu,rss,vsz --no-headers")
        assert rc == 0
        assert "custom-svc" in stdout
        assert "squeezeplay" not in stdout


# ===================================================================
# SimulatedDevice.as_ssh_mock
# ===================================================================

class TestSimulatedDeviceAsSshMock:
    """Tests for SimulatedDevice.as_ssh_mock()."""

    def test_mock_returns_cpuinfo(self):
        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()
        result = mock_run(
            ["ssh", "-o", "StrictHostKeyChecking=no", "root@192.168.1.1",
             "cat /proc/cpuinfo"],
            capture_output=True, text=True, timeout=10,
        )
        assert result.returncode == 0
        assert "ARM1136J-S" in result.stdout

    def test_mock_returns_meminfo(self):
        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()
        result = mock_run(
            ["ssh", "-o", "StrictHostKeyChecking=no", "root@192.168.1.1",
             "cat /proc/meminfo"],
            capture_output=True, text=True, timeout=10,
        )
        assert result.returncode == 0
        assert "MemTotal:" in result.stdout

    def test_mock_unknown_command(self):
        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()
        result = mock_run(
            ["ssh", "root@192.168.1.1", "shutdown -h now"],
            capture_output=True, text=True,
        )
        assert result.returncode == 1

    def test_mock_with_hardware_tester_parse(self):
        """Verify mock output is parseable by hardware_tester.parse_device_info."""
        from tools.hardware_tester import parse_device_info

        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()

        cpuinfo_result = mock_run(
            ["ssh", "root@host", "cat /proc/cpuinfo"],
            capture_output=True, text=True,
        )
        meminfo_result = mock_run(
            ["ssh", "root@host", "cat /proc/meminfo"],
            capture_output=True, text=True,
        )
        ifconfig_result = mock_run(
            ["ssh", "root@host", "ifconfig eth0"],
            capture_output=True, text=True,
        )

        version_str = "Linux version 2.6.26 firmware 9.0.1"
        info = parse_device_info(
            cpuinfo=cpuinfo_result.stdout,
            meminfo=meminfo_result.stdout,
            version=version_str,
            ifconfig=ifconfig_result.stdout,
        )
        assert info.board_revision.value == "0004"
        assert info.serial_number == "0000000012345678"
        assert info.mac_address == "00:04:20:aa:bb:cc"

    def test_mock_with_resource_profiler_parse(self):
        """Verify mock meminfo is parseable by resource_profiler.parse_meminfo."""
        from tools.resource_profiler import parse_meminfo

        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()

        result = mock_run(
            ["ssh", "root@host", "cat /proc/meminfo"],
            capture_output=True, text=True,
        )
        snapshot = parse_meminfo(result.stdout)
        assert snapshot.mem_total_mb == pytest.approx(128.0, abs=1.0)
        assert snapshot.mem_free_mb > 0

    def test_mock_stderr_empty(self):
        dev = SimulatedDevice()
        mock_run = dev.as_ssh_mock()
        result = mock_run(
            ["ssh", "root@host", "cat /proc/cpuinfo"],
            capture_output=True, text=True,
        )
        assert result.stderr == ""


# ===================================================================
# Custom profiles for edge cases
# ===================================================================

class TestCustomProfiles:
    """Tests for various custom DeviceProfile configurations."""

    def test_rev_0002_profile(self):
        profile = DeviceProfile(board_revision="0002", mem_total_kb=65536)
        dev = SimulatedDevice(profile)
        stdout, _ = dev.run_command("cat /proc/cpuinfo")
        assert "0002" in stdout

    def test_rev_0005_profile(self):
        profile = DeviceProfile(board_revision="0005")
        output = generate_proc_cpuinfo(profile)
        assert "0005" in output

    def test_small_memory_profile(self):
        profile = DeviceProfile(mem_total_kb=32768)
        output = generate_proc_meminfo(profile)
        assert "32768" in output

    def test_large_memory_profile(self):
        profile = DeviceProfile(mem_total_kb=262144)
        output = generate_proc_meminfo(profile)
        assert "262144" in output

    def test_custom_serial_in_cpuinfo(self):
        profile = DeviceProfile(serial="DEADBEEF12345678")
        output = generate_proc_cpuinfo(profile)
        assert "DEADBEEF12345678" in output

    def test_custom_mac_in_ifconfig(self):
        profile = DeviceProfile(mac_address="AA:BB:CC:DD:EE:FF")
        output = generate_ifconfig_output(profile)
        assert "AA:BB:CC:DD:EE:FF" in output
