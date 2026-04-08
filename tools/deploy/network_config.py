"""Network configuration tool for Squeezebox Touch.

Manages ethernet and WiFi network configuration on the Squeezebox Touch
device via SSH. Supports DHCP and static IP configuration, WiFi scanning,
and connectivity testing.

The device runs a Linux-based OS (SqueezeOS) with standard networking
tools including ifconfig, iwconfig, wpa_supplicant, and udhcpc.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class NetworkConfig:
    """Network configuration for the Squeezebox Touch."""
    mode: str = "dhcp"              # dhcp or static
    static_ip: str = ""            # e.g. "192.168.1.100"
    netmask: str = "255.255.255.0"
    gateway: str = ""
    dns_servers: List[str] = field(default_factory=lambda: ["8.8.8.8", "8.8.4.4"])
    wifi_ssid: str = ""
    wifi_password: str = ""
    wifi_security: str = "wpa2"    # open, wep, wpa, wpa2


# ---------------------------------------------------------------------------
# NetworkConfigurator class
# ---------------------------------------------------------------------------

class NetworkConfigurator:
    """Manages network configuration on a Squeezebox Touch device via SSH."""

    VALID_MODES = ("dhcp", "static")
    VALID_SECURITY = ("open", "wep", "wpa", "wpa2")

    def __init__(
        self,
        host: str,
        port: int = 22,
        user: str = "root",
        password: str = "",
    ) -> None:
        """Initialize configurator with SSH connection details.

        Args:
            host: Device hostname or IP address.
            port: SSH port (default 22).
            user: SSH username (default "root").
            password: SSH password.
        """
        self.host = host
        self.port = port
        self.user = user
        self.password = password

    # -- SSH helpers --------------------------------------------------------

    def _build_ssh_args(self) -> List[str]:
        """Build common SSH command-line arguments."""
        args = [
            "ssh",
            "-o", "StrictHostKeyChecking=no",
            "-o", "UserKnownHostsFile=/dev/null",
            "-o", "ConnectTimeout=10",
            "-p", str(self.port),
            f"{self.user}@{self.host}",
        ]
        return args

    def _run_command(self, cmd: str, timeout: int = 10) -> Tuple[str, str, int]:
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

    # -- Public API ---------------------------------------------------------

    def get_current_config(self) -> Dict[str, str]:
        """Read current network configuration from the device.

        Queries ifconfig, route, and resolv.conf to build a config dict.

        Returns:
            Dict with keys: ip, netmask, gateway, dns, mac, interface, mode.
        """
        config: Dict[str, str] = {
            "ip": "",
            "netmask": "",
            "gateway": "",
            "dns": "",
            "mac": "",
            "interface": "",
            "mode": "unknown",
        }

        # Get ethernet info
        stdout, _, rc = self._run_command("ifconfig eth0")
        if rc == 0:
            config["interface"] = "eth0"
            ip_match = re.search(r"inet addr:(\S+)", stdout)
            if ip_match:
                config["ip"] = ip_match.group(1)
            mask_match = re.search(r"Mask:(\S+)", stdout)
            if mask_match:
                config["netmask"] = mask_match.group(1)
            mac_match = re.search(r"HWaddr\s+(\S+)", stdout)
            if mac_match:
                config["mac"] = mac_match.group(1)

        # Try wireless if no ethernet IP
        if not config["ip"]:
            stdout, _, rc = self._run_command("ifconfig wlan0")
            if rc == 0:
                config["interface"] = "wlan0"
                ip_match = re.search(r"inet addr:(\S+)", stdout)
                if ip_match:
                    config["ip"] = ip_match.group(1)
                mask_match = re.search(r"Mask:(\S+)", stdout)
                if mask_match:
                    config["netmask"] = mask_match.group(1)
                mac_match = re.search(r"HWaddr\s+(\S+)", stdout)
                if mac_match:
                    config["mac"] = mac_match.group(1)

        # Get gateway
        stdout, _, rc = self._run_command("route -n")
        if rc == 0:
            for line in stdout.strip().splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "0.0.0.0":
                    config["gateway"] = parts[1]
                    break

        # Get DNS
        stdout, _, rc = self._run_command("cat /etc/resolv.conf")
        if rc == 0:
            dns_servers = []
            for line in stdout.strip().splitlines():
                if line.startswith("nameserver"):
                    parts = line.split()
                    if len(parts) >= 2:
                        dns_servers.append(parts[1])
            config["dns"] = ", ".join(dns_servers)

        # Detect mode -- check if udhcpc is running (DHCP client)
        stdout, _, rc = self._run_command("ps | grep udhcpc | grep -v grep")
        if rc == 0 and stdout.strip():
            config["mode"] = "dhcp"
        else:
            config["mode"] = "static"

        return config

    def configure_ethernet(
        self,
        config: NetworkConfig,
        dry_run: bool = False,
    ) -> Tuple[bool, str]:
        """Configure wired ethernet (DHCP or static).

        Args:
            config: Network configuration to apply.
            dry_run: If True, generate config but don't apply.

        Returns:
            Tuple of (success, message).
        """
        if config.mode not in self.VALID_MODES:
            return False, f"Invalid mode: {config.mode}. Use 'dhcp' or 'static'."

        if config.mode == "static":
            if not config.static_ip:
                return False, "Static IP required for static mode."
            if not config.gateway:
                return False, "Gateway required for static mode."
            if not _validate_ip(config.static_ip):
                return False, f"Invalid IP address: {config.static_ip}"
            if not _validate_ip(config.gateway):
                return False, f"Invalid gateway: {config.gateway}"

        interfaces_content = self.generate_interfaces_config(config)

        if dry_run:
            return True, f"Dry run -- generated config:\n{interfaces_content}"

        # Write interfaces file
        escaped = interfaces_content.replace("'", "'\\''")
        cmd = f"printf '%s' '{escaped}' > /etc/network/interfaces"
        _, stderr, rc = self._run_command(cmd)
        if rc != 0:
            return False, f"Failed to write interfaces file: {stderr}"

        # Restart networking
        _, stderr, rc = self._run_command("ifdown eth0 && ifup eth0", timeout=15)
        if rc != 0:
            return False, f"Failed to restart networking: {stderr}"

        return True, "Ethernet configured successfully."

    def configure_wifi(
        self,
        config: NetworkConfig,
        dry_run: bool = False,
    ) -> Tuple[bool, str]:
        """Configure WiFi connection.

        Args:
            config: Network configuration with WiFi details.
            dry_run: If True, generate config but don't apply.

        Returns:
            Tuple of (success, message).
        """
        if not config.wifi_ssid:
            return False, "WiFi SSID is required."

        if config.wifi_security not in self.VALID_SECURITY:
            return False, (
                f"Invalid security type: {config.wifi_security}. "
                f"Use one of: {', '.join(self.VALID_SECURITY)}"
            )

        if config.wifi_security in ("wpa", "wpa2") and not config.wifi_password:
            return False, "Password required for WPA/WPA2."

        wpa_content = self.generate_wpa_supplicant_config(config)
        interfaces_content = self.generate_interfaces_config(config)

        if dry_run:
            return True, (
                f"Dry run -- generated configs:\n\n"
                f"--- /etc/network/interfaces ---\n{interfaces_content}\n\n"
                f"--- /etc/wpa_supplicant.conf ---\n{wpa_content}"
            )

        # Write wpa_supplicant config
        escaped_wpa = wpa_content.replace("'", "'\\''")
        cmd = f"printf '%s' '{escaped_wpa}' > /etc/wpa_supplicant.conf"
        _, stderr, rc = self._run_command(cmd)
        if rc != 0:
            return False, f"Failed to write wpa_supplicant.conf: {stderr}"

        # Write interfaces file
        escaped_iface = interfaces_content.replace("'", "'\\''")
        cmd = f"printf '%s' '{escaped_iface}' > /etc/network/interfaces"
        _, stderr, rc = self._run_command(cmd)
        if rc != 0:
            return False, f"Failed to write interfaces file: {stderr}"

        # Restart WiFi
        _, stderr, rc = self._run_command(
            "ifdown wlan0; wpa_supplicant -B -i wlan0 "
            "-c /etc/wpa_supplicant.conf && ifup wlan0",
            timeout=20,
        )
        if rc != 0:
            return False, f"Failed to restart WiFi: {stderr}"

        return True, "WiFi configured successfully."

    def scan_wifi_networks(self) -> List[Dict[str, str]]:
        """Scan for available WiFi networks.

        Uses iwlist to scan and parses the output.

        Returns:
            List of dicts with ssid, signal, security, channel keys.
        """
        # Bring up interface for scanning
        self._run_command("ifconfig wlan0 up", timeout=5)

        stdout, _, rc = self._run_command("iwlist wlan0 scan", timeout=15)
        if rc != 0:
            return []

        networks: List[Dict[str, str]] = []
        current: Dict[str, str] = {}

        for line in stdout.splitlines():
            line = line.strip()

            if line.startswith("Cell"):
                if current.get("ssid"):
                    networks.append(current)
                current = {"ssid": "", "signal": "", "security": "open", "channel": ""}

            ssid_match = re.search(r'ESSID:"(.+)"', line)
            if ssid_match:
                current["ssid"] = ssid_match.group(1)

            signal_match = re.search(r"Signal level[=:](-?\d+)", line)
            if signal_match:
                current["signal"] = f"{signal_match.group(1)} dBm"

            channel_match = re.search(r"Channel:(\d+)", line)
            if channel_match:
                current["channel"] = channel_match.group(1)

            if "WPA2" in line:
                current["security"] = "wpa2"
            elif "WPA" in line:
                current["security"] = "wpa"
            elif "WEP" in line:
                current["security"] = "wep"

        if current.get("ssid"):
            networks.append(current)

        return networks

    def generate_interfaces_config(self, config: NetworkConfig) -> str:
        """Generate /etc/network/interfaces content.

        Args:
            config: Network configuration.

        Returns:
            File content string for /etc/network/interfaces.
        """
        lines = [
            "# Auto-generated network configuration",
            "auto lo",
            "iface lo inet loopback",
            "",
        ]

        if config.wifi_ssid:
            iface = "wlan0"
            lines.append(f"auto {iface}")
            if config.mode == "dhcp":
                lines.append(f"iface {iface} inet dhcp")
            else:
                lines.append(f"iface {iface} inet static")
                lines.append(f"    address {config.static_ip}")
                lines.append(f"    netmask {config.netmask}")
                lines.append(f"    gateway {config.gateway}")
                for dns in config.dns_servers:
                    lines.append(f"    dns-nameserver {dns}")
            lines.append(
                "    wpa-conf /etc/wpa_supplicant.conf"
            )
        else:
            iface = "eth0"
            lines.append(f"auto {iface}")
            if config.mode == "dhcp":
                lines.append(f"iface {iface} inet dhcp")
            else:
                lines.append(f"iface {iface} inet static")
                lines.append(f"    address {config.static_ip}")
                lines.append(f"    netmask {config.netmask}")
                lines.append(f"    gateway {config.gateway}")
                for dns in config.dns_servers:
                    lines.append(f"    dns-nameserver {dns}")

        lines.append("")
        return "\n".join(lines)

    def generate_wpa_supplicant_config(self, config: NetworkConfig) -> str:
        """Generate wpa_supplicant.conf content.

        Args:
            config: Network configuration with WiFi details.

        Returns:
            File content string for /etc/wpa_supplicant.conf.
        """
        lines = [
            "# Auto-generated wpa_supplicant configuration",
            "ctrl_interface=/var/run/wpa_supplicant",
            "update_config=1",
            "",
            "network={",
            f'    ssid="{config.wifi_ssid}"',
        ]

        if config.wifi_security == "open":
            lines.append("    key_mgmt=NONE")
        elif config.wifi_security == "wep":
            lines.append("    key_mgmt=NONE")
            lines.append(f'    wep_key0="{config.wifi_password}"')
            lines.append("    wep_tx_keyidx=0")
        elif config.wifi_security == "wpa":
            lines.append("    key_mgmt=WPA-PSK")
            lines.append("    proto=WPA")
            lines.append(f'    psk="{config.wifi_password}"')
        elif config.wifi_security == "wpa2":
            lines.append("    key_mgmt=WPA-PSK")
            lines.append("    proto=RSN")
            lines.append("    pairwise=CCMP")
            lines.append(f'    psk="{config.wifi_password}"')

        lines.append("}")
        lines.append("")
        return "\n".join(lines)

    def test_connectivity(self) -> Tuple[bool, str]:
        """Ping gateway and DNS to verify network connectivity.

        Returns:
            Tuple of (success, message with details).
        """
        results: List[str] = []

        # Get gateway
        stdout, _, rc = self._run_command("route -n")
        gateway = ""
        if rc == 0:
            for line in stdout.strip().splitlines():
                parts = line.split()
                if len(parts) >= 3 and parts[0] == "0.0.0.0":
                    gateway = parts[1]
                    break

        # Ping gateway
        if gateway:
            _, _, rc = self._run_command(f"ping -c 2 -W 3 {gateway}")
            if rc == 0:
                results.append(f"Gateway ({gateway}): OK")
            else:
                results.append(f"Gateway ({gateway}): UNREACHABLE")
                return False, "\n".join(results)
        else:
            results.append("Gateway: NOT FOUND")
            return False, "\n".join(results)

        # Ping DNS
        for dns in ["8.8.8.8", "1.1.1.1"]:
            _, _, rc = self._run_command(f"ping -c 2 -W 3 {dns}")
            if rc == 0:
                results.append(f"DNS ({dns}): OK")
                break
            else:
                results.append(f"DNS ({dns}): UNREACHABLE")

        # Test DNS resolution
        _, _, rc = self._run_command(
            "nslookup lyrion.org 2>/dev/null || host lyrion.org"
        )
        if rc == 0:
            results.append("DNS resolution: OK")
        else:
            results.append("DNS resolution: FAILED")

        all_ok = all("UNREACHABLE" not in r and "FAILED" not in r for r in results)
        return all_ok, "\n".join(results)


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _validate_ip(ip: str) -> bool:
    """Validate an IPv4 address string.

    Args:
        ip: IP address string to validate.

    Returns:
        True if valid IPv4 address.
    """
    parts = ip.split(".")
    if len(parts) != 4:
        return False
    for part in parts:
        try:
            num = int(part)
            if num < 0 or num > 255:
                return False
        except ValueError:
            return False
    return True


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_network_report(config: Dict[str, str]) -> str:
    """Format current network configuration as a human-readable report.

    Args:
        config: Dict from NetworkConfigurator.get_current_config().

    Returns:
        Formatted multi-line report string.
    """
    lines = [
        "=" * 45,
        "Network Configuration Report",
        "=" * 45,
        f"  Interface:  {config.get('interface', 'unknown')}",
        f"  Mode:       {config.get('mode', 'unknown')}",
        f"  IP Address: {config.get('ip', 'not set')}",
        f"  Netmask:    {config.get('netmask', 'not set')}",
        f"  Gateway:    {config.get('gateway', 'not set')}",
        f"  DNS:        {config.get('dns', 'not set')}",
        f"  MAC:        {config.get('mac', 'unknown')}",
        "=" * 45,
    ]
    return "\n".join(lines)
