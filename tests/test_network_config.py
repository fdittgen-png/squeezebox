"""Tests for tools/deploy/network_config.py."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from tools.deploy.network_config import (
    NetworkConfig,
    NetworkConfigurator,
    _validate_ip,
    format_network_report,
)


# ---------------------------------------------------------------------------
# NetworkConfig dataclass tests
# ---------------------------------------------------------------------------

class TestNetworkConfig:
    def test_defaults(self):
        cfg = NetworkConfig()
        assert cfg.mode == "dhcp"
        assert cfg.static_ip == ""
        assert cfg.netmask == "255.255.255.0"
        assert cfg.gateway == ""
        assert cfg.dns_servers == ["8.8.8.8", "8.8.4.4"]
        assert cfg.wifi_ssid == ""
        assert cfg.wifi_password == ""
        assert cfg.wifi_security == "wpa2"

    def test_custom_values(self):
        cfg = NetworkConfig(
            mode="static",
            static_ip="10.0.0.5",
            gateway="10.0.0.1",
            dns_servers=["1.1.1.1"],
        )
        assert cfg.mode == "static"
        assert cfg.static_ip == "10.0.0.5"
        assert cfg.dns_servers == ["1.1.1.1"]

    def test_wifi_config(self):
        cfg = NetworkConfig(
            wifi_ssid="MyNetwork",
            wifi_password="secret123",
            wifi_security="wpa2",
        )
        assert cfg.wifi_ssid == "MyNetwork"
        assert cfg.wifi_password == "secret123"

    def test_dns_default_is_independent(self):
        """Each instance should get its own list."""
        c1 = NetworkConfig()
        c2 = NetworkConfig()
        c1.dns_servers.append("9.9.9.9")
        assert "9.9.9.9" not in c2.dns_servers


# ---------------------------------------------------------------------------
# IP validation tests
# ---------------------------------------------------------------------------

class TestValidateIp:
    def test_valid_ips(self):
        assert _validate_ip("192.168.1.1") is True
        assert _validate_ip("10.0.0.1") is True
        assert _validate_ip("255.255.255.0") is True
        assert _validate_ip("0.0.0.0") is True

    def test_invalid_ips(self):
        assert _validate_ip("") is False
        assert _validate_ip("abc") is False
        assert _validate_ip("192.168.1") is False
        assert _validate_ip("192.168.1.256") is False
        assert _validate_ip("192.168.1.-1") is False
        assert _validate_ip("192.168.1.1.1") is False


# ---------------------------------------------------------------------------
# NetworkConfigurator tests
# ---------------------------------------------------------------------------

class TestNetworkConfigurator:
    def setup_method(self):
        self.nc = NetworkConfigurator("192.168.1.100", password="1234")

    def test_init_defaults(self):
        nc = NetworkConfigurator("10.0.0.1")
        assert nc.host == "10.0.0.1"
        assert nc.port == 22
        assert nc.user == "root"
        assert nc.password == ""

    def test_init_custom(self):
        assert self.nc.host == "192.168.1.100"
        assert self.nc.password == "1234"

    def test_build_ssh_args(self):
        args = self.nc._build_ssh_args()
        assert "ssh" in args
        assert "root@192.168.1.100" in args
        assert "-p" in args

    @patch.object(NetworkConfigurator, "_run_command")
    def test_get_current_config_ethernet(self, mock_run):
        def side_effect(cmd, **kwargs):
            if "ifconfig eth0" in cmd:
                return (
                    "eth0  Link encap:Ethernet  HWaddr 00:11:22:33:44:55\n"
                    "      inet addr:192.168.1.50  Bcast:192.168.1.255  "
                    "Mask:255.255.255.0\n",
                    "", 0,
                )
            if "route -n" in cmd:
                return (
                    "Destination  Gateway      Genmask         Flags\n"
                    "0.0.0.0      192.168.1.1  0.0.0.0         UG\n",
                    "", 0,
                )
            if "resolv.conf" in cmd:
                return "nameserver 8.8.8.8\nnameserver 8.8.4.4\n", "", 0
            if "udhcpc" in cmd:
                return "123 root udhcpc", "", 0
            return "", "", 1
        mock_run.side_effect = side_effect

        config = self.nc.get_current_config()
        assert config["ip"] == "192.168.1.50"
        assert config["netmask"] == "255.255.255.0"
        assert config["gateway"] == "192.168.1.1"
        assert config["mac"] == "00:11:22:33:44:55"
        assert config["mode"] == "dhcp"

    @patch.object(NetworkConfigurator, "_run_command")
    def test_get_current_config_static(self, mock_run):
        def side_effect(cmd, **kwargs):
            if "ifconfig eth0" in cmd:
                return (
                    "eth0  Link encap:Ethernet  HWaddr AA:BB:CC:DD:EE:FF\n"
                    "      inet addr:10.0.0.5  Mask:255.255.255.0\n",
                    "", 0,
                )
            if "route -n" in cmd:
                return (
                    "Destination  Gateway   Genmask\n"
                    "0.0.0.0      10.0.0.1  0.0.0.0  UG\n",
                    "", 0,
                )
            if "resolv.conf" in cmd:
                return "nameserver 1.1.1.1\n", "", 0
            if "udhcpc" in cmd:
                return "", "", 1  # No DHCP client running
            return "", "", 1
        mock_run.side_effect = side_effect

        config = self.nc.get_current_config()
        assert config["mode"] == "static"
        assert config["ip"] == "10.0.0.5"

    # -- configure_ethernet tests ---

    def test_configure_ethernet_invalid_mode(self):
        cfg = NetworkConfig(mode="invalid")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Invalid mode" in msg

    def test_configure_ethernet_static_no_ip(self):
        cfg = NetworkConfig(mode="static", gateway="192.168.1.1")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Static IP required" in msg

    def test_configure_ethernet_static_no_gateway(self):
        cfg = NetworkConfig(mode="static", static_ip="192.168.1.50")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Gateway required" in msg

    def test_configure_ethernet_invalid_ip(self):
        cfg = NetworkConfig(mode="static", static_ip="999.999.999.999", gateway="192.168.1.1")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Invalid IP" in msg

    def test_configure_ethernet_invalid_gateway(self):
        cfg = NetworkConfig(mode="static", static_ip="192.168.1.50", gateway="bad")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Invalid gateway" in msg

    def test_configure_ethernet_dry_run(self):
        cfg = NetworkConfig(mode="dhcp")
        ok, msg = self.nc.configure_ethernet(cfg, dry_run=True)
        assert ok is True
        assert "Dry run" in msg
        assert "eth0" in msg

    @patch.object(NetworkConfigurator, "_run_command")
    def test_configure_ethernet_dhcp_success(self, mock_run):
        mock_run.return_value = ("", "", 0)
        cfg = NetworkConfig(mode="dhcp")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is True
        assert "successfully" in msg.lower()

    @patch.object(NetworkConfigurator, "_run_command")
    def test_configure_ethernet_write_failure(self, mock_run):
        mock_run.return_value = ("", "Permission denied", 1)
        cfg = NetworkConfig(mode="dhcp")
        ok, msg = self.nc.configure_ethernet(cfg)
        assert ok is False
        assert "Failed" in msg

    # -- configure_wifi tests ---

    def test_configure_wifi_no_ssid(self):
        cfg = NetworkConfig(wifi_ssid="")
        ok, msg = self.nc.configure_wifi(cfg)
        assert ok is False
        assert "SSID" in msg

    def test_configure_wifi_invalid_security(self):
        cfg = NetworkConfig(wifi_ssid="Net", wifi_security="wpa3")
        ok, msg = self.nc.configure_wifi(cfg)
        assert ok is False
        assert "Invalid security" in msg

    def test_configure_wifi_wpa_no_password(self):
        cfg = NetworkConfig(wifi_ssid="Net", wifi_security="wpa2", wifi_password="")
        ok, msg = self.nc.configure_wifi(cfg)
        assert ok is False
        assert "Password required" in msg

    def test_configure_wifi_dry_run(self):
        cfg = NetworkConfig(
            wifi_ssid="MyNet", wifi_password="pass1234", wifi_security="wpa2",
        )
        ok, msg = self.nc.configure_wifi(cfg, dry_run=True)
        assert ok is True
        assert "Dry run" in msg
        assert "wpa_supplicant" in msg

    @patch.object(NetworkConfigurator, "_run_command")
    def test_configure_wifi_success(self, mock_run):
        mock_run.return_value = ("", "", 0)
        cfg = NetworkConfig(
            wifi_ssid="MyNet", wifi_password="pass1234", wifi_security="wpa2",
        )
        ok, msg = self.nc.configure_wifi(cfg)
        assert ok is True
        assert "successfully" in msg.lower()

    # -- generate config tests ---

    def test_generate_interfaces_dhcp_ethernet(self):
        cfg = NetworkConfig(mode="dhcp")
        content = self.nc.generate_interfaces_config(cfg)
        assert "auto eth0" in content
        assert "iface eth0 inet dhcp" in content

    def test_generate_interfaces_static_ethernet(self):
        cfg = NetworkConfig(
            mode="static", static_ip="192.168.1.50",
            gateway="192.168.1.1", netmask="255.255.255.0",
        )
        content = self.nc.generate_interfaces_config(cfg)
        assert "iface eth0 inet static" in content
        assert "address 192.168.1.50" in content
        assert "gateway 192.168.1.1" in content

    def test_generate_interfaces_wifi(self):
        cfg = NetworkConfig(mode="dhcp", wifi_ssid="MyNet")
        content = self.nc.generate_interfaces_config(cfg)
        assert "auto wlan0" in content
        assert "wpa-conf" in content

    def test_generate_wpa_open(self):
        cfg = NetworkConfig(wifi_ssid="OpenNet", wifi_security="open")
        content = self.nc.generate_wpa_supplicant_config(cfg)
        assert 'ssid="OpenNet"' in content
        assert "key_mgmt=NONE" in content

    def test_generate_wpa_wep(self):
        cfg = NetworkConfig(
            wifi_ssid="WepNet", wifi_security="wep", wifi_password="12345",
        )
        content = self.nc.generate_wpa_supplicant_config(cfg)
        assert "wep_key0" in content

    def test_generate_wpa_wpa2(self):
        cfg = NetworkConfig(
            wifi_ssid="Secure", wifi_security="wpa2", wifi_password="mypass",
        )
        content = self.nc.generate_wpa_supplicant_config(cfg)
        assert "WPA-PSK" in content
        assert "proto=RSN" in content
        assert 'psk="mypass"' in content

    def test_generate_wpa_wpa(self):
        cfg = NetworkConfig(
            wifi_ssid="OldNet", wifi_security="wpa", wifi_password="pass",
        )
        content = self.nc.generate_wpa_supplicant_config(cfg)
        assert "proto=WPA" in content

    # -- scan / connectivity ---

    @patch.object(NetworkConfigurator, "_run_command")
    def test_scan_wifi_networks(self, mock_run):
        def side_effect(cmd, **kwargs):
            if "ifconfig" in cmd:
                return "", "", 0
            if "iwlist" in cmd:
                return (
                    "wlan0     Scan completed :\n"
                    "          Cell 01 - Address: 00:11:22:33:44:55\n"
                    '                    ESSID:"HomeWifi"\n'
                    "                    Channel:6\n"
                    "                    Signal level=-45 dBm\n"
                    "                    IE: WPA2 Version 1\n"
                    "          Cell 02 - Address: AA:BB:CC:DD:EE:FF\n"
                    '                    ESSID:"OpenNet"\n'
                    "                    Channel:11\n"
                    "                    Signal level=-70 dBm\n",
                    "", 0,
                )
            return "", "", 1
        mock_run.side_effect = side_effect

        networks = self.nc.scan_wifi_networks()
        assert len(networks) == 2
        assert networks[0]["ssid"] == "HomeWifi"
        assert networks[0]["security"] == "wpa2"
        assert networks[1]["ssid"] == "OpenNet"

    @patch.object(NetworkConfigurator, "_run_command")
    def test_scan_wifi_empty(self, mock_run):
        mock_run.return_value = ("", "", 1)
        networks = self.nc.scan_wifi_networks()
        assert networks == []

    @patch.object(NetworkConfigurator, "_run_command")
    def test_test_connectivity_success(self, mock_run):
        def side_effect(cmd, **kwargs):
            if "route" in cmd:
                return (
                    "Destination  Gateway   Genmask\n"
                    "0.0.0.0      192.168.1.1  0.0.0.0  UG\n",
                    "", 0,
                )
            if "ping" in cmd:
                return "1 packets received", "", 0
            if "nslookup" in cmd or "host" in cmd:
                return "lyrion.org has address 1.2.3.4", "", 0
            return "", "", 1
        mock_run.side_effect = side_effect

        ok, msg = self.nc.test_connectivity()
        assert ok is True
        assert "OK" in msg

    @patch.object(NetworkConfigurator, "_run_command")
    def test_test_connectivity_no_gateway(self, mock_run):
        mock_run.return_value = ("", "", 1)
        ok, msg = self.nc.test_connectivity()
        assert ok is False
        assert "NOT FOUND" in msg


# ---------------------------------------------------------------------------
# format_network_report tests
# ---------------------------------------------------------------------------

class TestFormatNetworkReport:
    def test_basic_report(self):
        config = {
            "interface": "eth0",
            "mode": "dhcp",
            "ip": "192.168.1.50",
            "netmask": "255.255.255.0",
            "gateway": "192.168.1.1",
            "dns": "8.8.8.8, 8.8.4.4",
            "mac": "00:11:22:33:44:55",
        }
        report = format_network_report(config)
        assert "192.168.1.50" in report
        assert "eth0" in report
        assert "dhcp" in report

    def test_empty_config(self):
        report = format_network_report({})
        assert "unknown" in report

    def test_report_structure(self):
        config = {"ip": "10.0.0.1", "mode": "static"}
        report = format_network_report(config)
        assert "Network Configuration Report" in report
        assert "=" in report
