"""Tests for tools/deploy/plugin_installer.py."""

from __future__ import annotations

import socket
from unittest.mock import MagicMock, patch

import pytest

from tools.deploy.plugin_installer import (
    PLUGIN_REGISTRY,
    PluginInstaller,
    StreamingPlugin,
    format_plugin_report,
)


# ---------------------------------------------------------------------------
# StreamingPlugin dataclass tests
# ---------------------------------------------------------------------------

class TestStreamingPlugin:
    def test_create_plugin(self):
        p = StreamingPlugin(
            name="TestPlugin",
            service="TestService",
            repo_url="https://example.com/repo",
            min_lms_version="7.9.0",
            requires_account=False,
            audio_format="MP3 320kbps",
            setup_instructions="Install and go.",
        )
        assert p.name == "TestPlugin"
        assert p.service == "TestService"
        assert p.requires_account is False

    def test_plugin_fields(self):
        p = StreamingPlugin(
            name="X", service="Y", repo_url="http://r",
            min_lms_version="8.0.0", requires_account=True,
            audio_format="FLAC", setup_instructions="Do stuff",
        )
        assert p.min_lms_version == "8.0.0"
        assert p.audio_format == "FLAC"


# ---------------------------------------------------------------------------
# Plugin registry tests
# ---------------------------------------------------------------------------

class TestPluginRegistry:
    def test_registry_not_empty(self):
        assert len(PLUGIN_REGISTRY) > 0

    def test_spotty_in_registry(self):
        assert "Spotty" in PLUGIN_REGISTRY

    def test_youtube_in_registry(self):
        assert "YouTube" in PLUGIN_REGISTRY

    def test_all_entries_are_streaming_plugins(self):
        for name, plugin in PLUGIN_REGISTRY.items():
            assert isinstance(plugin, StreamingPlugin)
            assert plugin.name == name

    def test_registry_has_free_plugins(self):
        free = [p for p in PLUGIN_REGISTRY.values() if not p.requires_account]
        assert len(free) >= 2

    def test_registry_has_paid_plugins(self):
        paid = [p for p in PLUGIN_REGISTRY.values() if p.requires_account]
        assert len(paid) >= 2

    def test_all_plugins_have_repo_url(self):
        for plugin in PLUGIN_REGISTRY.values():
            assert plugin.repo_url.startswith("http")

    def test_all_plugins_have_setup_instructions(self):
        for plugin in PLUGIN_REGISTRY.values():
            assert len(plugin.setup_instructions) > 10


# ---------------------------------------------------------------------------
# PluginInstaller tests
# ---------------------------------------------------------------------------

class TestPluginInstaller:
    def setup_method(self):
        self.installer = PluginInstaller("192.168.1.50")

    def test_init_defaults(self):
        assert self.installer.lms_host == "192.168.1.50"
        assert self.installer.lms_port == 9000
        assert self.installer.cli_port == 9090

    def test_init_custom_port(self):
        inst = PluginInstaller("10.0.0.1", lms_port=8080)
        assert inst.lms_port == 8080

    def test_list_available_plugins(self):
        plugins = self.installer.list_available_plugins()
        assert len(plugins) == len(PLUGIN_REGISTRY)
        assert all(isinstance(p, StreamingPlugin) for p in plugins)

    def test_list_available_plugins_names(self):
        plugins = self.installer.list_available_plugins()
        names = [p.name for p in plugins]
        assert "Spotty" in names
        assert "YouTube" in names

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_check_lms_connection_success(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.recv.return_value = b"version ? 8.3.1\n"
        ok, version = self.installer.check_lms_connection()
        assert ok is True
        assert "8.3.1" in version

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_check_lms_connection_timeout(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.connect.side_effect = socket.timeout("timed out")
        ok, msg = self.installer.check_lms_connection()
        assert ok is False
        assert "timed out" in msg.lower()

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_check_lms_connection_refused(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.connect.side_effect = OSError("Connection refused")
        ok, msg = self.installer.check_lms_connection()
        assert ok is False
        assert "refused" in msg.lower()

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_get_installed_plugins(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.recv.return_value = (
            b"plugins 0 100 count:3 name:Spotty name:YouTube name:TIDAL\n"
        )
        plugins = self.installer.get_installed_plugins()
        assert "Spotty" in plugins
        assert "YouTube" in plugins
        assert "TIDAL" in plugins

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_get_installed_plugins_empty(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.recv.return_value = b"plugins 0 100 count:0\n"
        plugins = self.installer.get_installed_plugins()
        assert plugins == []

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_get_installed_plugins_connection_error(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.connect.side_effect = socket.timeout()
        plugins = self.installer.get_installed_plugins()
        assert plugins == []

    def test_install_plugin_unknown(self):
        ok, msg = self.installer.install_plugin("NonExistent")
        assert ok is False
        assert "Unknown" in msg

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_install_plugin_success(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.recv.return_value = b"ok\n"
        ok, msg = self.installer.install_plugin("Spotty")
        assert ok is True
        assert "installed" in msg.lower()

    @patch("tools.deploy.plugin_installer.socket.socket")
    def test_install_plugin_timeout(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        mock_sock.connect.side_effect = socket.timeout()
        ok, msg = self.installer.install_plugin("Spotty")
        assert ok is False
        assert "timed out" in msg.lower()

    def test_generate_setup_guide_single(self):
        guide = self.installer.generate_setup_guide(["Spotty"])
        assert "Spotty" in guide
        assert "Spotify" in guide
        assert "Setup Steps" in guide

    def test_generate_setup_guide_multiple(self):
        guide = self.installer.generate_setup_guide(["Spotty", "YouTube"])
        assert "Spotty" in guide
        assert "YouTube" in guide

    def test_generate_setup_guide_unknown(self):
        guide = self.installer.generate_setup_guide(["FakePlugin"])
        assert "Unknown plugin" in guide

    def test_recommend_plugins_free_first(self):
        recommended = self.installer.recommend_plugins()
        assert len(recommended) == len(PLUGIN_REGISTRY)
        # All free plugins should come before paid ones
        seen_paid = False
        for p in recommended:
            if p.requires_account:
                seen_paid = True
            elif seen_paid:
                pytest.fail("Free plugin found after paid plugin")

    def test_recommend_plugins_includes_all(self):
        recommended = self.installer.recommend_plugins()
        names = {p.name for p in recommended}
        for name in PLUGIN_REGISTRY:
            assert name in names


# ---------------------------------------------------------------------------
# format_plugin_report tests
# ---------------------------------------------------------------------------

class TestFormatPluginReport:
    def test_basic_report(self):
        plugins = [
            StreamingPlugin(
                name="TestP", service="Svc", repo_url="http://x",
                min_lms_version="7.9.0", requires_account=False,
                audio_format="MP3", setup_instructions="go",
            ),
        ]
        report = format_plugin_report(plugins, [])
        assert "TestP" in report
        assert "Available" in report

    def test_installed_status(self):
        plugins = [
            StreamingPlugin(
                name="MyPlugin", service="Svc", repo_url="http://x",
                min_lms_version="7.9.0", requires_account=True,
                audio_format="FLAC", setup_instructions="go",
            ),
        ]
        report = format_plugin_report(plugins, ["MyPlugin"])
        assert "Installed" in report

    def test_report_counts(self):
        plugins = list(PLUGIN_REGISTRY.values())
        report = format_plugin_report(plugins, ["Spotty", "YouTube"])
        assert "2 installed" in report

    def test_empty_plugins(self):
        report = format_plugin_report([], [])
        assert "0 plugins" in report
