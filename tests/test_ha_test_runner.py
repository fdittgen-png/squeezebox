"""Tests for tools.ha_test_runner module.

Tests cover:
- HATestConfig defaults and custom values
- HATestResult dataclass
- check_ha_available (mock urllib: available, unavailable, timeout)
- LMS integration discovery (mock API response with entities)
- Media player control (mock POST requests)
- Automation trigger
- generate_ha_test_config content
- run_ha_test_suite
- format_ha_test_report
"""

import json
from unittest.mock import MagicMock, patch

import pytest

from tools import ha_test_runner
from tools.ha_test_runner import (
    HATestConfig,
    HATestResult,
    check_ha_available,
    generate_ha_test_config,
    run_ha_test_suite,
    format_ha_test_report,
    _ha_request,
)

# Alias functions whose names start with "test_" to avoid pytest
# collecting them as top-level test functions.
_lms_discovery = ha_test_runner.test_lms_integration_discovery
_media_player_control = ha_test_runner.test_media_player_control
_automation_trigger = ha_test_runner.test_automation_trigger


# ---------------------------------------------------------------------------
# HATestConfig
# ---------------------------------------------------------------------------

class TestHATestConfig:

    def test_default_ha_url(self):
        config = HATestConfig()
        assert config.ha_url == "http://localhost:8123"

    def test_default_ha_token(self):
        config = HATestConfig()
        assert config.ha_token == ""

    def test_default_lms_host(self):
        config = HATestConfig()
        assert config.lms_host == "localhost"

    def test_default_lms_port(self):
        config = HATestConfig()
        assert config.lms_port == 9090

    def test_custom_values(self):
        config = HATestConfig(
            ha_url="http://192.168.1.50:8123",
            ha_token="abc123",
            lms_host="10.0.0.5",
            lms_port=9091,
        )
        assert config.ha_url == "http://192.168.1.50:8123"
        assert config.ha_token == "abc123"
        assert config.lms_host == "10.0.0.5"
        assert config.lms_port == 9091


# ---------------------------------------------------------------------------
# HATestResult
# ---------------------------------------------------------------------------

class TestHATestResult:

    def test_creation(self):
        r = HATestResult(
            test_name="example",
            passed=True,
            response_code=200,
            response_body="ok",
            duration_ms=42.5,
        )
        assert r.test_name == "example"
        assert r.passed is True
        assert r.response_code == 200
        assert r.response_body == "ok"
        assert r.duration_ms == 42.5

    def test_failed_result(self):
        r = HATestResult("fail", False, 500, "error", 10.0)
        assert r.passed is False
        assert r.response_code == 500


# ---------------------------------------------------------------------------
# check_ha_available
# ---------------------------------------------------------------------------

class TestCheckHAAvailable:

    @patch("tools.ha_test_runner._ha_request")
    def test_available(self, mock_req):
        mock_req.return_value = (200, '{"message": "API running."}')
        config = HATestConfig(ha_token="tok")
        assert check_ha_available(config) is True

    @patch("tools.ha_test_runner._ha_request")
    def test_unavailable(self, mock_req):
        mock_req.return_value = (0, "Connection refused")
        config = HATestConfig(ha_token="tok")
        assert check_ha_available(config) is False

    @patch("tools.ha_test_runner._ha_request")
    def test_server_error(self, mock_req):
        mock_req.return_value = (500, "Internal Server Error")
        config = HATestConfig(ha_token="tok")
        assert check_ha_available(config) is False

    @patch("tools.ha_test_runner._ha_request")
    def test_timeout_exception(self, mock_req):
        mock_req.side_effect = Exception("timeout")
        config = HATestConfig(ha_token="tok")
        assert check_ha_available(config) is False


# ---------------------------------------------------------------------------
# test_lms_integration_discovery
# ---------------------------------------------------------------------------

class TestLMSIntegrationDiscovery:

    @patch("tools.ha_test_runner._ha_request")
    def test_entities_found(self, mock_req):
        states = [
            {"entity_id": "media_player.squeezebox_touch", "state": "idle"},
            {"entity_id": "light.living_room", "state": "on"},
        ]
        mock_req.return_value = (200, json.dumps(states))
        config = HATestConfig(ha_token="tok")
        result = _lms_discovery(config)
        assert result.passed is True
        assert result.response_code == 200
        body = json.loads(result.response_body)
        assert "media_player.squeezebox_touch" in body

    @patch("tools.ha_test_runner._ha_request")
    def test_no_entities(self, mock_req):
        states = [
            {"entity_id": "light.living_room", "state": "on"},
        ]
        mock_req.return_value = (200, json.dumps(states))
        config = HATestConfig(ha_token="tok")
        result = _lms_discovery(config)
        assert result.passed is False

    @patch("tools.ha_test_runner._ha_request")
    def test_api_error(self, mock_req):
        mock_req.return_value = (401, "Unauthorized")
        config = HATestConfig(ha_token="bad")
        result = _lms_discovery(config)
        assert result.passed is False
        assert result.response_code == 401

    @patch("tools.ha_test_runner._ha_request")
    def test_invalid_json(self, mock_req):
        mock_req.return_value = (200, "not json")
        config = HATestConfig(ha_token="tok")
        result = _lms_discovery(config)
        assert result.passed is False
        assert "Invalid JSON" in result.response_body

    @patch("tools.ha_test_runner._ha_request")
    def test_multiple_squeezebox_entities(self, mock_req):
        states = [
            {"entity_id": "media_player.squeezebox_touch", "state": "playing"},
            {"entity_id": "media_player.squeezebox_radio", "state": "idle"},
        ]
        mock_req.return_value = (200, json.dumps(states))
        config = HATestConfig(ha_token="tok")
        result = _lms_discovery(config)
        assert result.passed is True
        body = json.loads(result.response_body)
        assert len(body) == 2


# ---------------------------------------------------------------------------
# test_media_player_control
# ---------------------------------------------------------------------------

class TestMediaPlayerControl:

    @patch("tools.ha_test_runner._ha_request")
    def test_all_services_pass(self, mock_req):
        mock_req.return_value = (200, "[]")
        config = HATestConfig(ha_token="tok")
        results = _media_player_control(config,"media_player.squeezebox_touch")
        assert len(results) == 4
        assert all(r.passed for r in results)

    @patch("tools.ha_test_runner._ha_request")
    def test_service_names(self, mock_req):
        mock_req.return_value = (200, "[]")
        config = HATestConfig(ha_token="tok")
        results = _media_player_control(config,"media_player.squeezebox_touch")
        names = [r.test_name for r in results]
        assert "media_player_media_play" in names
        assert "media_player_media_pause" in names
        assert "media_player_volume_set" in names
        assert "media_player_media_next_track" in names

    @patch("tools.ha_test_runner._ha_request")
    def test_service_failure(self, mock_req):
        mock_req.return_value = (404, "Not Found")
        config = HATestConfig(ha_token="tok")
        results = _media_player_control(config,"media_player.missing")
        assert all(not r.passed for r in results)

    @patch("tools.ha_test_runner._ha_request")
    def test_partial_failure(self, mock_req):
        mock_req.side_effect = [
            (200, "[]"),  # play
            (500, "err"),  # pause
            (200, "[]"),  # volume_set
            (200, "[]"),  # next_track
        ]
        config = HATestConfig(ha_token="tok")
        results = _media_player_control(config,"media_player.squeezebox_touch")
        assert results[0].passed is True
        assert results[1].passed is False
        assert results[2].passed is True
        assert results[3].passed is True

    @patch("tools.ha_test_runner._ha_request")
    def test_duration_recorded(self, mock_req):
        mock_req.return_value = (200, "[]")
        config = HATestConfig(ha_token="tok")
        results = _media_player_control(config,"media_player.squeezebox_touch")
        for r in results:
            assert r.duration_ms >= 0


# ---------------------------------------------------------------------------
# test_automation_trigger
# ---------------------------------------------------------------------------

class TestAutomationTrigger:

    @patch("tools.ha_test_runner._ha_request")
    def test_trigger_success(self, mock_req):
        mock_req.return_value = (200, "[]")
        config = HATestConfig(ha_token="tok")
        result = _automation_trigger(config,"automation.morning_music")
        assert result.passed is True
        assert result.response_code == 200

    @patch("tools.ha_test_runner._ha_request")
    def test_trigger_failure(self, mock_req):
        mock_req.return_value = (404, "Not Found")
        config = HATestConfig(ha_token="tok")
        result = _automation_trigger(config,"automation.nonexistent")
        assert result.passed is False

    @patch("tools.ha_test_runner._ha_request")
    def test_trigger_name_includes_id(self, mock_req):
        mock_req.return_value = (200, "[]")
        config = HATestConfig(ha_token="tok")
        result = _automation_trigger(config,"automation.test_123")
        assert "test_123" in result.test_name


# ---------------------------------------------------------------------------
# generate_ha_test_config
# ---------------------------------------------------------------------------

class TestGenerateHATestConfig:

    def test_returns_dict(self):
        result = generate_ha_test_config("192.168.1.10", "00:04:20:aa:bb:cc")
        assert isinstance(result, dict)

    def test_media_player_platform(self):
        result = generate_ha_test_config("192.168.1.10", "00:04:20:aa:bb:cc")
        assert result["media_player"][0]["platform"] == "squeezebox"

    def test_lms_host(self):
        result = generate_ha_test_config("10.0.0.5", "00:04:20:aa:bb:cc")
        assert result["media_player"][0]["host"] == "10.0.0.5"

    def test_lms_port(self):
        result = generate_ha_test_config("host", "00:04:20:aa:bb:cc")
        assert result["media_player"][0]["port"] == 9000

    def test_automation_present(self):
        result = generate_ha_test_config("host", "00:04:20:aa:bb:cc")
        assert "automation" in result
        assert len(result["automation"]) > 0

    def test_mac_in_entity_id(self):
        result = generate_ha_test_config("host", "AA:BB:CC:DD:EE:FF")
        trigger = result["automation"][0]["trigger"][0]
        assert "aa_bb_cc_dd_ee_ff" in trigger["entity_id"]


# ---------------------------------------------------------------------------
# run_ha_test_suite
# ---------------------------------------------------------------------------

class TestRunHATestSuite:

    @patch("tools.ha_test_runner._ha_request")
    def test_returns_list(self, mock_req):
        mock_req.return_value = (0, "Connection refused")
        config = HATestConfig(ha_token="tok")
        results = run_ha_test_suite(config)
        assert isinstance(results, list)
        assert len(results) >= 1

    @patch("tools.ha_test_runner.check_ha_available")
    def test_stops_when_unavailable(self, mock_avail):
        mock_avail.return_value = False
        config = HATestConfig(ha_token="tok")
        results = run_ha_test_suite(config)
        assert results[0].test_name == "ha_available"
        assert results[0].passed is False
        # Only the availability result when HA is down
        assert len(results) == 1

    @patch("tools.ha_test_runner._ha_request")
    @patch("tools.ha_test_runner.check_ha_available")
    def test_runs_discovery_when_available(self, mock_avail, mock_req):
        mock_avail.return_value = True
        states = [
            {"entity_id": "media_player.squeezebox_touch", "state": "idle"},
        ]
        mock_req.return_value = (200, json.dumps(states))
        config = HATestConfig(ha_token="tok")
        results = run_ha_test_suite(config)
        names = [r.test_name for r in results]
        assert "lms_integration_discovery" in names


# ---------------------------------------------------------------------------
# format_ha_test_report
# ---------------------------------------------------------------------------

class TestFormatHATestReport:

    def test_empty_results(self):
        report = format_ha_test_report([])
        assert "Integration Test Report" in report
        assert "Passed: 0" in report

    def test_single_pass(self):
        results = [HATestResult("test1", True, 200, "ok", 10.0)]
        report = format_ha_test_report(results)
        assert "[PASS]" in report
        assert "test1" in report
        assert "Passed: 1" in report

    def test_single_fail(self):
        results = [HATestResult("test1", False, 500, "err", 10.0)]
        report = format_ha_test_report(results)
        assert "[FAIL]" in report
        assert "Failed: 1" in report

    def test_mixed_results(self):
        results = [
            HATestResult("t1", True, 200, "ok", 5.0),
            HATestResult("t2", False, 500, "err", 3.0),
            HATestResult("t3", True, 200, "ok", 7.0),
        ]
        report = format_ha_test_report(results)
        assert "Passed: 2" in report
        assert "Failed: 1" in report
        assert "Total: 3" in report

    def test_contains_http_codes(self):
        results = [HATestResult("t1", True, 200, "ok", 10.0)]
        report = format_ha_test_report(results)
        assert "HTTP 200" in report

    def test_contains_duration(self):
        results = [HATestResult("t1", True, 200, "ok", 123.456)]
        report = format_ha_test_report(results)
        assert "123ms" in report
