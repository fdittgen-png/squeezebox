"""Tests for streaming_config plugin installation functions."""

from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.lms_client import LMSConfig, LMSCommand, LMSResponse
from tools.streaming_config import (
    StreamingService,
    PLUGIN_REGISTRY,
    install_plugin,
    verify_plugin_installed,
    install_all_plugins,
    get_plugin_status,
    format_plugin_status,
)


def _mock_lms_config():
    return LMSConfig(host="localhost", cli_port=9090)


def _ok_response(raw="ok"):
    return LMSResponse(raw=raw, parsed={}, ok=True)


def _fail_response():
    return LMSResponse(raw="error", parsed={}, ok=False)


class TestInstallPlugin(unittest.TestCase):
    @patch("tools.streaming_config.send_command")
    def test_install_spotify(self, mock_send):
        mock_send.return_value = _ok_response()
        result = install_plugin(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertTrue(result)
        self.assertTrue(mock_send.called)

    @patch("tools.streaming_config.send_command")
    def test_install_tidal(self, mock_send):
        mock_send.return_value = _ok_response()
        result = install_plugin(_mock_lms_config(), StreamingService.TIDAL)
        self.assertTrue(result)

    @patch("tools.streaming_config.send_command")
    def test_install_connection_error(self, mock_send):
        mock_send.side_effect = ConnectionError("refused")
        result = install_plugin(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertFalse(result)

    @patch("tools.streaming_config.send_command")
    def test_install_timeout_error(self, mock_send):
        mock_send.side_effect = TimeoutError("timeout")
        result = install_plugin(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertFalse(result)

    @patch("tools.streaming_config.send_command")
    def test_install_failed_response(self, mock_send):
        mock_send.return_value = _fail_response()
        result = install_plugin(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertFalse(result)

    @patch("tools.streaming_config.send_command")
    def test_install_sends_correct_commands(self, mock_send):
        mock_send.return_value = _ok_response()
        install_plugin(_mock_lms_config(), StreamingService.SPOTIFY)
        # Should send two commands: enable and set URL
        self.assertEqual(mock_send.call_count, 2)

    @patch("tools.streaming_config.send_command")
    def test_install_all_services(self, mock_send):
        mock_send.return_value = _ok_response()
        for service in StreamingService:
            result = install_plugin(_mock_lms_config(), service)
            self.assertTrue(result, f"Failed for {service}")


class TestVerifyPluginInstalled(unittest.TestCase):
    @patch("tools.streaming_config.send_command")
    def test_plugin_enabled(self, mock_send):
        mock_send.return_value = _ok_response("pref plugin.Plugins::Spotty.enabled 1")
        result = verify_plugin_installed(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertTrue(result)

    @patch("tools.streaming_config.send_command")
    def test_plugin_disabled(self, mock_send):
        mock_send.return_value = _ok_response("pref plugin.Plugins::Spotty.enabled 0")
        result = verify_plugin_installed(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertFalse(result)

    @patch("tools.streaming_config.send_command")
    def test_plugin_connection_error(self, mock_send):
        mock_send.side_effect = ConnectionError("refused")
        result = verify_plugin_installed(_mock_lms_config(), StreamingService.SPOTIFY)
        self.assertFalse(result)

    @patch("tools.streaming_config.send_command")
    def test_verify_all_services(self, mock_send):
        mock_send.return_value = _ok_response("enabled 1")
        for service in StreamingService:
            result = verify_plugin_installed(_mock_lms_config(), service)
            self.assertTrue(result, f"Failed for {service}")


class TestInstallAllPlugins(unittest.TestCase):
    @patch("tools.streaming_config.send_command")
    def test_install_all_default(self, mock_send):
        mock_send.return_value = _ok_response()
        results = install_all_plugins(_mock_lms_config())
        self.assertEqual(len(results), len(StreamingService))
        for service_name, success in results.items():
            self.assertTrue(success, f"{service_name} should succeed")

    @patch("tools.streaming_config.send_command")
    def test_install_subset(self, mock_send):
        mock_send.return_value = _ok_response()
        subset = [StreamingService.SPOTIFY, StreamingService.TIDAL]
        results = install_all_plugins(_mock_lms_config(), services=subset)
        self.assertEqual(len(results), 2)
        self.assertIn("spotify", results)
        self.assertIn("tidal", results)

    @patch("tools.streaming_config.send_command")
    def test_install_partial_failure(self, mock_send):
        call_count = [0]
        def side_effect(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] <= 2:
                return _ok_response()
            raise ConnectionError("failed")
        mock_send.side_effect = side_effect
        results = install_all_plugins(
            _mock_lms_config(),
            services=[StreamingService.SPOTIFY, StreamingService.TIDAL]
        )
        self.assertTrue(results["spotify"])
        self.assertFalse(results["tidal"])


class TestGetPluginStatus(unittest.TestCase):
    @patch("tools.streaming_config.send_command")
    def test_all_installed(self, mock_send):
        mock_send.return_value = _ok_response("enabled 1")
        status = get_plugin_status(_mock_lms_config())
        self.assertEqual(len(status), len(StreamingService))
        for name, info in status.items():
            self.assertTrue(info["installed"])
            self.assertTrue(info["enabled"])
            self.assertIn("plugin_name", info)
            self.assertIn("plugin_id", info)

    @patch("tools.streaming_config.send_command")
    def test_none_installed(self, mock_send):
        mock_send.return_value = _ok_response("enabled 0")
        status = get_plugin_status(_mock_lms_config())
        for name, info in status.items():
            self.assertFalse(info["installed"])


class TestFormatPluginStatus(unittest.TestCase):
    def test_format_output(self):
        status = {
            "spotify": {"installed": True, "enabled": True, "plugin_name": "Spotty", "plugin_id": "Plugins::Spotty"},
            "tidal": {"installed": False, "enabled": False, "plugin_name": "TIDAL", "plugin_id": "Plugins::TIDAL"},
        }
        output = format_plugin_status(status)
        self.assertIn("spotify", output)
        self.assertIn("tidal", output)
        self.assertIn("Yes", output)
        self.assertIn("No", output)

    def test_format_has_header(self):
        status = {"spotify": {"installed": True, "enabled": True, "plugin_name": "Spotty", "plugin_id": "x"}}
        output = format_plugin_status(status)
        self.assertIn("Service", output)
        self.assertIn("Installed", output)
        self.assertIn("Enabled", output)

    def test_format_empty(self):
        output = format_plugin_status({})
        self.assertIn("Service", output)
        lines = output.strip().split("\n")
        self.assertEqual(len(lines), 2)  # header + separator only


class TestPluginRegistry(unittest.TestCase):
    def test_all_services_in_registry(self):
        for service in StreamingService:
            self.assertIn(service, PLUGIN_REGISTRY)

    def test_plugin_info_fields(self):
        for service, info in PLUGIN_REGISTRY.items():
            self.assertIsNotNone(info.plugin_name)
            self.assertIsNotNone(info.plugin_id)
            self.assertIsNotNone(info.install_url)
            self.assertTrue(info.install_url.startswith("https://"))

    def test_spotify_requires_premium(self):
        self.assertTrue(PLUGIN_REGISTRY[StreamingService.SPOTIFY].requires_premium)

    def test_youtube_no_premium(self):
        self.assertFalse(PLUGIN_REGISTRY[StreamingService.YOUTUBE].requires_premium)


class TestGenerateInstallCommands(unittest.TestCase):
    def test_generates_two_commands_per_service(self):
        from tools.streaming_config import generate_install_commands
        cmds = generate_install_commands([StreamingService.SPOTIFY])
        self.assertEqual(len(cmds), 2)
        self.assertIn("enabled 1", cmds[0])
        self.assertIn("url", cmds[1])

    def test_empty_service_list(self):
        from tools.streaming_config import generate_install_commands
        cmds = generate_install_commands([])
        self.assertEqual(len(cmds), 0)


class TestValidatePluginConfig(unittest.TestCase):
    def test_valid_config(self):
        from tools.streaming_config import validate_plugin_config
        result = validate_plugin_config(
            StreamingService.SPOTIFY, {"username": "user", "password": "pass"}
        )
        self.assertTrue(result["valid"])
        self.assertEqual(result["missing"], [])

    def test_missing_fields(self):
        from tools.streaming_config import validate_plugin_config
        result = validate_plugin_config(StreamingService.SPOTIFY, {})
        self.assertFalse(result["valid"])
        self.assertIn("username", result["missing"])

    def test_youtube_no_required_fields(self):
        from tools.streaming_config import validate_plugin_config
        result = validate_plugin_config(StreamingService.YOUTUBE, {})
        self.assertTrue(result["valid"])


if __name__ == "__main__":
    unittest.main()
