"""Tests for tools.alsa_deployer module.

Tests cover:
- deploy_alsa_config (mock SSH: success, failure, verify failure)
- test_audio_device (mock aplay output: success, failure, device not found)
- test_all_audio_paths (three devices)
- test_dmix (concurrent playback success/failure)
- test_sample_rates (some supported, some not)
- generate_alsa_test_tone (valid WAV header, correct size)
- measure_audio_latency (parsing buffer_size/rate, fallback, failure)
- format_audio_test_report (formatting, counts)
"""

import struct
from unittest.mock import MagicMock

import pytest

from tools import alsa_deployer
from tools.alsa_deployer import (
    ALSATestResult,
    DeployResult,
    deploy_alsa_config,
    measure_audio_latency,
    generate_alsa_test_tone,
    format_audio_test_report,
)

# Import test_* functions under non-test names to prevent pytest collection
_test_audio_device = alsa_deployer.test_audio_device
_test_all_audio_paths = alsa_deployer.test_all_audio_paths
_test_dmix = alsa_deployer.test_dmix
_test_sample_rates = alsa_deployer.test_sample_rates


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_connection(run_results=None):
    """Create a mock DeviceConnection.

    Args:
        run_results: list of (stdout, stderr, rc) tuples returned
                     sequentially by run_command.
    """
    conn = MagicMock()
    if run_results:
        conn.run_command.side_effect = list(run_results)
    else:
        conn.run_command.return_value = ("", "", 0)
    return conn


# ---------------------------------------------------------------------------
# deploy_alsa_config
# ---------------------------------------------------------------------------

class TestDeployAlsaConfig:

    def test_success(self):
        conn = _mock_connection([
            ("", "", 0),   # backup cp
            ("", "", 0),   # write
            ("pcm content", "", 0),  # verify cat
        ])
        result = deploy_alsa_config(conn, "pcm.default { type hw }")
        assert result.success is True
        assert result.remote_path == "/etc/asound.conf"
        assert result.backup_path == "/etc/asound.conf.bak"

    def test_write_failure(self):
        conn = _mock_connection([
            ("", "", 0),   # backup
            ("", "Permission denied", 1),  # write fails
        ])
        result = deploy_alsa_config(conn, "content")
        assert result.success is False
        assert "Permission denied" in result.error

    def test_verify_failure(self):
        conn = _mock_connection([
            ("", "", 0),   # backup
            ("", "", 0),   # write
            ("", "No such file", 1),  # verify fails
        ])
        result = deploy_alsa_config(conn, "content")
        assert result.success is False
        assert result.error is not None

    def test_exception_handling(self):
        conn = MagicMock()
        conn.run_command.side_effect = OSError("Connection refused")
        result = deploy_alsa_config(conn, "content")
        assert result.success is False
        assert "Connection refused" in result.error

    def test_result_dataclass_fields(self):
        r = DeployResult(success=True, remote_path="/etc/asound.conf")
        assert r.success is True
        assert r.backup_path is None
        assert r.error is None


# ---------------------------------------------------------------------------
# test_audio_device
# ---------------------------------------------------------------------------

class TestTestAudioDevice:

    def test_success(self):
        conn = _mock_connection([
            ("Playing raw data...\n", "", 0),
        ])
        result = _test_audio_device(conn, "hw:0,0")
        assert result.passed is True
        assert result.device == "hw:0,0"
        assert result.sample_rate == 44100
        assert result.format == "S16_LE"

    def test_failure(self):
        conn = _mock_connection([
            ("", "aplay: device hw:0,0 busy", 1),
        ])
        result = _test_audio_device(conn, "hw:0,0")
        assert result.passed is False
        assert result.error is not None

    def test_device_not_found(self):
        conn = _mock_connection([
            ("", "aplay: No such device", 1),
        ])
        result = _test_audio_device(conn, "hw:9,0")
        assert result.passed is False
        assert "No such device" in result.error

    def test_custom_sample_rate(self):
        conn = _mock_connection([("", "", 0)])
        result = _test_audio_device(conn, "hw:0,0", sample_rate=96000)
        assert result.sample_rate == 96000

    def test_custom_format(self):
        conn = _mock_connection([("", "", 0)])
        result = _test_audio_device(conn, "hw:0,0", format="S32_LE")
        assert result.format == "S32_LE"

    def test_result_dataclass(self):
        r = ALSATestResult(
            test_name="test",
            passed=True,
            device="hw:0,0",
            sample_rate=44100,
            format="S16_LE",
            output="ok",
        )
        assert r.error is None


# ---------------------------------------------------------------------------
# test_all_audio_paths
# ---------------------------------------------------------------------------

class TestTestAllAudioPaths:

    def test_returns_three_results(self):
        conn = _mock_connection([
            ("ok", "", 0),  # internal DAC
            ("ok", "", 0),  # spdif
            ("ok", "", 0),  # usb dac
        ])
        results = _test_all_audio_paths(conn)
        assert len(results) == 3

    def test_names_match_paths(self):
        conn = _mock_connection([
            ("ok", "", 0),
            ("ok", "", 0),
            ("", "No such device", 1),
        ])
        results = _test_all_audio_paths(conn)
        names = [r.test_name for r in results]
        assert "audio_path_internal_dac" in names
        assert "audio_path_spdif" in names
        assert "audio_path_usb_dac" in names

    def test_partial_failure(self):
        conn = _mock_connection([
            ("ok", "", 0),
            ("ok", "", 0),
            ("", "No such device", 1),
        ])
        results = _test_all_audio_paths(conn)
        assert results[0].passed is True
        assert results[1].passed is True
        assert results[2].passed is False


# ---------------------------------------------------------------------------
# test_dmix
# ---------------------------------------------------------------------------

class TestTestDmix:

    def test_success(self):
        conn = _mock_connection([
            ("fg=0 bg=0", "", 0),
        ])
        result = _test_dmix(conn)
        assert result.passed is True
        assert result.device == "dmix"

    def test_failure_fg_nonzero(self):
        conn = _mock_connection([
            ("fg=1 bg=0", "", 0),
        ])
        result = _test_dmix(conn)
        assert result.passed is False

    def test_failure_bg_nonzero(self):
        conn = _mock_connection([
            ("fg=0 bg=1", "", 0),
        ])
        result = _test_dmix(conn)
        assert result.passed is False

    def test_failure_rc_nonzero(self):
        conn = _mock_connection([
            ("fg=0 bg=0", "", 1),
        ])
        result = _test_dmix(conn)
        assert result.passed is False


# ---------------------------------------------------------------------------
# test_sample_rates
# ---------------------------------------------------------------------------

class TestTestSampleRates:

    def test_returns_four_results(self):
        conn = _mock_connection([
            ("ok", "", 0),  # 44100
            ("ok", "", 0),  # 48000
            ("ok", "", 0),  # 96000
            ("ok", "", 0),  # 192000
        ])
        results = _test_sample_rates(conn, "hw:0,0")
        assert len(results) == 4

    def test_rates_in_results(self):
        conn = _mock_connection([
            ("ok", "", 0),
            ("ok", "", 0),
            ("", "unsupported rate", 1),
            ("", "unsupported rate", 1),
        ])
        results = _test_sample_rates(conn, "hw:0,0")
        rates = [r.sample_rate for r in results]
        assert rates == [44100, 48000, 96000, 192000]

    def test_mixed_pass_fail(self):
        conn = _mock_connection([
            ("ok", "", 0),
            ("ok", "", 0),
            ("", "fail", 1),
            ("", "fail", 1),
        ])
        results = _test_sample_rates(conn, "hw:0,0")
        assert results[0].passed is True
        assert results[1].passed is True
        assert results[2].passed is False
        assert results[3].passed is False

    def test_test_names(self):
        conn = _mock_connection([
            ("ok", "", 0),
            ("ok", "", 0),
            ("ok", "", 0),
            ("ok", "", 0),
        ])
        results = _test_sample_rates(conn, "hw:0,0")
        names = [r.test_name for r in results]
        assert "sample_rate_44100" in names
        assert "sample_rate_192000" in names


# ---------------------------------------------------------------------------
# generate_alsa_test_tone
# ---------------------------------------------------------------------------

class TestGenerateAlsaTestTone:

    def test_returns_bytes(self):
        data = generate_alsa_test_tone()
        assert isinstance(data, bytes)

    def test_valid_wav_header_riff(self):
        data = generate_alsa_test_tone()
        assert data[:4] == b"RIFF"

    def test_valid_wav_header_wave(self):
        data = generate_alsa_test_tone()
        assert data[8:12] == b"WAVE"

    def test_valid_wav_header_fmt(self):
        data = generate_alsa_test_tone()
        assert data[12:16] == b"fmt "

    def test_valid_wav_header_data(self):
        data = generate_alsa_test_tone()
        assert data[36:40] == b"data"

    def test_pcm_format(self):
        data = generate_alsa_test_tone()
        # audio format at offset 20, should be 1 (PCM)
        audio_format = struct.unpack_from("<H", data, 20)[0]
        assert audio_format == 1

    def test_stereo(self):
        data = generate_alsa_test_tone()
        channels = struct.unpack_from("<H", data, 22)[0]
        assert channels == 2

    def test_sample_rate_in_header(self):
        data = generate_alsa_test_tone(sample_rate=48000)
        rate = struct.unpack_from("<I", data, 24)[0]
        assert rate == 48000

    def test_correct_data_size(self):
        duration = 1
        sample_rate = 44100
        data = generate_alsa_test_tone(duration=duration, sample_rate=sample_rate)
        expected_data_size = sample_rate * duration * 2 * 2  # stereo, 16-bit
        data_size = struct.unpack_from("<I", data, 40)[0]
        assert data_size == expected_data_size

    def test_total_file_size(self):
        data = generate_alsa_test_tone(duration=1, sample_rate=44100)
        expected_data_size = 44100 * 1 * 2 * 2
        expected_total = 44 + expected_data_size
        assert len(data) == expected_total

    def test_custom_frequency(self):
        # Should not error with different frequencies
        data = generate_alsa_test_tone(frequency=1000, duration=1)
        assert len(data) > 44


# ---------------------------------------------------------------------------
# measure_audio_latency
# ---------------------------------------------------------------------------

class TestMeasureAudioLatency:

    def test_parse_buffer_and_rate(self):
        output = (
            "Playing raw data...\n"
            "buffer_size : 8192\n"
            "rate : 44100\n"
        )
        conn = _mock_connection([(output, "", 0)])
        latency = measure_audio_latency(conn, "hw:0,0")
        assert latency is not None
        # 8192/44100 * 1000 = ~185.76 ms
        assert abs(latency - 185.76) < 0.1

    def test_parse_latency_line(self):
        output = "Latency: 23.5 ms\n"
        conn = _mock_connection([(output, "", 0)])
        latency = measure_audio_latency(conn, "hw:0,0")
        assert latency == 23.5

    def test_failure_returns_none(self):
        conn = _mock_connection([("", "error", 1)])
        latency = measure_audio_latency(conn, "hw:0,0")
        assert latency is None

    def test_no_parseable_output_returns_none(self):
        conn = _mock_connection([("some random output", "", 0)])
        latency = measure_audio_latency(conn, "hw:0,0")
        assert latency is None


# ---------------------------------------------------------------------------
# format_audio_test_report
# ---------------------------------------------------------------------------

class TestFormatAudioTestReport:

    def _make_results(self):
        return [
            ALSATestResult("dac_test", True, "hw:0,0", 44100, "S16_LE", "ok"),
            ALSATestResult("spdif_test", True, "hw:0,1", 44100, "S16_LE", "ok"),
            ALSATestResult("usb_test", False, "hw:1,0", 44100, "S16_LE", "", error="No device"),
        ]

    def test_contains_header(self):
        report = format_audio_test_report(self._make_results())
        assert "Audio Test Report" in report

    def test_contains_pass_fail(self):
        report = format_audio_test_report(self._make_results())
        assert "PASS" in report
        assert "FAIL" in report

    def test_counts(self):
        report = format_audio_test_report(self._make_results())
        assert "Passed: 2" in report
        assert "Failed: 1" in report
        assert "Total: 3" in report

    def test_contains_error_message(self):
        report = format_audio_test_report(self._make_results())
        assert "No device" in report

    def test_empty_results(self):
        report = format_audio_test_report([])
        assert "Total: 0" in report
        assert "Passed: 0" in report

    def test_all_pass(self):
        results = [
            ALSATestResult("test1", True, "hw:0,0", 44100, "S16_LE", "ok"),
            ALSATestResult("test2", True, "hw:0,1", 48000, "S16_LE", "ok"),
        ]
        report = format_audio_test_report(results)
        assert "FAIL" not in report
        assert "Passed: 2" in report
