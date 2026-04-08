"""Extended tests for security_auditor — NVD API, SSH scanning, comparison, HTML, cache."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch, mock_open

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.security_auditor import (
    CVEEntry,
    CVESeverity,
    SystemComponent,
    KNOWN_CVES,
    SYSTEM_COMPONENTS,
    NVD_API_URL,
    NVD_MAX_RETRIES,
    _NvdRateLimiter,
    _public_rate_limiter,
    _keyed_rate_limiter,
    query_nvd_api,
    scan_device_versions,
    compare_versions_against_cves,
    generate_html_report,
    cache_cve_data,
    load_cve_cache,
    _map_nvd_severity,
    _parse_nvd_cve,
    _parse_version,
)


# ---------------------------------------------------------------------------
# Sample NVD API response fixtures
# ---------------------------------------------------------------------------

def _make_nvd_response(vulns=None):
    """Build a fake NVD API JSON response."""
    if vulns is None:
        vulns = [_make_nvd_vuln()]
    return json.dumps({
        "resultsPerPage": len(vulns),
        "startIndex": 0,
        "totalResults": len(vulns),
        "vulnerabilities": vulns,
    }).encode("utf-8")


def _make_nvd_vuln(cve_id="CVE-2023-0001", score=7.5, desc="Test vuln"):
    return {
        "cve": {
            "id": cve_id,
            "descriptions": [{"lang": "en", "value": desc}],
            "metrics": {
                "cvssMetricV31": [{
                    "cvssData": {"baseScore": score},
                }],
            },
        },
    }


class TestMapNvdSeverity(unittest.TestCase):
    def test_critical(self):
        self.assertEqual(_map_nvd_severity(9.5), CVESeverity.CRITICAL)

    def test_high(self):
        self.assertEqual(_map_nvd_severity(7.5), CVESeverity.HIGH)

    def test_medium(self):
        self.assertEqual(_map_nvd_severity(5.0), CVESeverity.MEDIUM)

    def test_low(self):
        self.assertEqual(_map_nvd_severity(2.0), CVESeverity.LOW)

    def test_informational(self):
        self.assertEqual(_map_nvd_severity(0.0), CVESeverity.INFORMATIONAL)

    def test_boundary_critical(self):
        self.assertEqual(_map_nvd_severity(9.0), CVESeverity.CRITICAL)

    def test_boundary_high(self):
        self.assertEqual(_map_nvd_severity(7.0), CVESeverity.HIGH)

    def test_boundary_medium(self):
        self.assertEqual(_map_nvd_severity(4.0), CVESeverity.MEDIUM)


class TestParseNvdCve(unittest.TestCase):
    def test_basic_parse(self):
        vuln = _make_nvd_vuln("CVE-2023-9999", 8.0, "A kernel vulnerability")
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.cve_id, "CVE-2023-9999")
        self.assertEqual(entry.severity, CVESeverity.HIGH)
        self.assertEqual(entry.component, "kernel")
        self.assertFalse(entry.mitigated)

    def test_openssl_component(self):
        vuln = _make_nvd_vuln(desc="OpenSSL buffer overflow in TLS handshake")
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.component, "openssl")

    def test_dropbear_component(self):
        vuln = _make_nvd_vuln(desc="Dropbear SSH format string issue")
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.component, "dropbear")

    def test_busybox_component(self):
        vuln = _make_nvd_vuln(desc="BusyBox DHCP client flaw")
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.component, "busybox")

    def test_glibc_component(self):
        vuln = _make_nvd_vuln(desc="glibc realpath buffer issue")
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.component, "glibc")

    def test_long_description_truncated(self):
        long_desc = "x" * 300
        vuln = _make_nvd_vuln(desc=long_desc)
        entry = _parse_nvd_cve(vuln)
        self.assertLessEqual(len(entry.description), 200)

    def test_missing_metrics(self):
        vuln = {"cve": {"id": "CVE-2023-0002", "descriptions": [{"lang": "en", "value": "test"}], "metrics": {}}}
        entry = _parse_nvd_cve(vuln)
        self.assertEqual(entry.severity, CVESeverity.INFORMATIONAL)


class TestQueryNvdApi(unittest.TestCase):
    def setUp(self):
        # Reset module-level rate limiters before each test so state
        # does not leak between tests.
        _public_rate_limiter.reset()
        _keyed_rate_limiter.reset()

    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_query_with_cpe(self, mock_urlopen, mock_limiter):
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        results = query_nvd_api("cpe:2.3:o:linux:linux_kernel:2.6.26:*:*:*:*:*:*:*")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].cve_id, "CVE-2023-0001")
        mock_limiter.wait.assert_called()

    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_query_with_keyword(self, mock_urlopen, mock_limiter):
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(len(results), 1)

    @patch("tools.security_auditor._keyed_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_query_with_api_key_uses_keyed_limiter(self, mock_urlopen, mock_keyed):
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        results = query_nvd_api("linux kernel 2.6", api_key="test-key")
        mock_keyed.wait.assert_called()

    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_query_api_connection_error_returns_empty(self, mock_urlopen, mock_limiter):
        mock_urlopen.side_effect = urllib.error.URLError("connection refused")
        results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(results, [])

    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_query_multiple_results(self, mock_urlopen, mock_limiter):
        vulns = [
            _make_nvd_vuln("CVE-2023-0001", 9.8, "kernel cve 1"),
            _make_nvd_vuln("CVE-2023-0002", 5.5, "kernel cve 2"),
            _make_nvd_vuln("CVE-2023-0003", 3.1, "kernel cve 3"),
        ]
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response(vulns)
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(len(results), 3)

    # --- HTTP 403 retry with exponential back-off ---
    @patch("tools.security_auditor.time.sleep")
    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_retry_on_403_then_success(self, mock_urlopen, mock_limiter, mock_sleep):
        """First call returns 403, second succeeds."""
        error_403 = urllib.error.HTTPError(
            url="https://example.com", code=403, msg="Forbidden",
            hdrs=None, fp=None,
        )
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.side_effect = [error_403, mock_resp]

        results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(len(results), 1)
        # sleep(1) for first back-off (2**0)
        mock_sleep.assert_any_call(1)

    @patch("tools.security_auditor.time.sleep")
    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_retry_on_403_all_fail(self, mock_urlopen, mock_limiter, mock_sleep):
        """All retries return 403 — should return empty."""
        error_403 = urllib.error.HTTPError(
            url="https://example.com", code=403, msg="Forbidden",
            hdrs=None, fp=None,
        )
        mock_urlopen.side_effect = error_403
        results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(results, [])
        # Should have been called NVD_MAX_RETRIES times
        self.assertEqual(mock_urlopen.call_count, NVD_MAX_RETRIES)

    # --- HTTP 404 graceful skip ---
    @patch("tools.security_auditor._public_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_404_returns_empty(self, mock_urlopen, mock_limiter):
        error_404 = urllib.error.HTTPError(
            url="https://example.com", code=404, msg="Not Found",
            hdrs=None, fp=None,
        )
        mock_urlopen.side_effect = error_404
        results = query_nvd_api("nonexistent cpe")
        self.assertEqual(results, [])

    # --- NVD_API_KEY environment variable ---
    @patch("tools.security_auditor._keyed_rate_limiter")
    @patch("tools.security_auditor.urllib.request.urlopen")
    def test_env_api_key_used(self, mock_urlopen, mock_keyed):
        mock_resp = MagicMock()
        mock_resp.read.return_value = _make_nvd_response()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.__exit__ = MagicMock(return_value=False)
        mock_urlopen.return_value = mock_resp

        with patch.dict(os.environ, {"NVD_API_KEY": "env-key-123"}):
            results = query_nvd_api("linux kernel 2.6")
        self.assertEqual(len(results), 1)
        # Should use keyed limiter because env var is set
        mock_keyed.wait.assert_called()


class TestScanDeviceVersions(unittest.TestCase):
    @patch("tools.security_auditor.subprocess.run")
    def test_successful_scan(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="2.6.26\n", stderr="", returncode=0
        )
        versions = scan_device_versions("192.168.1.100")
        self.assertIn("kernel", versions)
        self.assertIn("openssl", versions)
        self.assertIn("dropbear", versions)
        self.assertIn("busybox", versions)

    @patch("tools.security_auditor.subprocess.run")
    def test_scan_uses_ssh(self, mock_run):
        mock_run.return_value = MagicMock(stdout="test", stderr="", returncode=0)
        scan_device_versions("10.0.0.1", ssh_user="admin")
        # Check SSH was called with the right target
        first_call = mock_run.call_args_list[0]
        cmd_list = first_call[0][0]
        self.assertIn("ssh", cmd_list)
        self.assertIn("admin@10.0.0.1", cmd_list)

    @patch("tools.security_auditor.subprocess.run")
    def test_scan_timeout_returns_unknown(self, mock_run):
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="ssh", timeout=10)
        versions = scan_device_versions("192.168.1.100")
        for v in versions.values():
            self.assertEqual(v, "unknown")

    @patch("tools.security_auditor.subprocess.run")
    def test_scan_stderr_fallback(self, mock_run):
        mock_run.return_value = MagicMock(stdout="", stderr="Dropbear v2022.83", returncode=0)
        versions = scan_device_versions("192.168.1.100")
        self.assertEqual(versions["dropbear"], "Dropbear v2022.83")


class TestParseVersion(unittest.TestCase):
    def test_simple_version(self):
        self.assertEqual(_parse_version("2.6.26"), (2, 6, 26))

    def test_version_with_prefix(self):
        self.assertEqual(_parse_version("OpenSSL 1.0.1g"), (1, 0, 1))

    def test_no_version(self):
        self.assertEqual(_parse_version("unknown"), (0,))


class TestCompareVersionsAgainstCves(unittest.TestCase):
    def test_vulnerable_kernel(self):
        versions = {"kernel": "2.6.26"}
        kernel_cves = [c for c in KNOWN_CVES if c.component == "kernel" and c.affects_arm]
        results = compare_versions_against_cves(versions, kernel_cves)
        self.assertTrue(len(results) > 0)
        # 2.6.26 should be in vulnerable range
        for comp, cve, affected in results:
            self.assertEqual(comp, "kernel")
            self.assertTrue(affected)

    def test_component_not_in_versions(self):
        versions = {"kernel": "2.6.26"}
        openssl_cves = [c for c in KNOWN_CVES if c.component == "openssl"]
        results = compare_versions_against_cves(versions, openssl_cves)
        self.assertEqual(len(results), 0)

    def test_non_vulnerable_version(self):
        versions = {"openssl": "3.0.0"}
        openssl_cves = [c for c in KNOWN_CVES if c.component == "openssl"]
        results = compare_versions_against_cves(versions, openssl_cves)
        for comp, cve, affected in results:
            self.assertFalse(affected)

    def test_vulnerable_openssl(self):
        versions = {"openssl": "0.9.8"}
        openssl_cves = [c for c in KNOWN_CVES if c.component == "openssl"]
        results = compare_versions_against_cves(versions, openssl_cves)
        for comp, cve, affected in results:
            self.assertTrue(affected)


class TestGenerateHtmlReport(unittest.TestCase):
    def test_creates_file(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            path = f.name
        try:
            generate_html_report(KNOWN_CVES, SYSTEM_COMPONENTS, path)
            self.assertTrue(os.path.exists(path))
            with open(path, "r") as f:
                content = f.read()
            self.assertIn("<!DOCTYPE html>", content)
            self.assertIn("Security Audit Report", content)
        finally:
            os.unlink(path)

    def test_contains_severity_heatmap(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            path = f.name
        try:
            generate_html_report(KNOWN_CVES, SYSTEM_COMPONENTS, path)
            with open(path, "r") as f:
                content = f.read()
            self.assertIn("Severity Heatmap", content)
            self.assertIn("CRITICAL", content)
        finally:
            os.unlink(path)

    def test_contains_cve_table(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            path = f.name
        try:
            generate_html_report(KNOWN_CVES, SYSTEM_COMPONENTS, path)
            with open(path, "r") as f:
                content = f.read()
            self.assertIn("CVE-2016-5195", content)
            self.assertIn("Component Status", content)
        finally:
            os.unlink(path)

    def test_contains_recommendations(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            path = f.name
        try:
            generate_html_report(KNOWN_CVES, SYSTEM_COMPONENTS, path)
            with open(path, "r") as f:
                content = f.read()
            self.assertIn("Recommendations", content)
        finally:
            os.unlink(path)

    def test_empty_cves(self):
        with tempfile.NamedTemporaryFile(suffix=".html", delete=False) as f:
            path = f.name
        try:
            generate_html_report([], SYSTEM_COMPONENTS, path)
            with open(path, "r") as f:
                content = f.read()
            self.assertIn("0 total", content)
        finally:
            os.unlink(path)


class TestCacheCveData(unittest.TestCase):
    def test_save_and_load(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            cache_cve_data(KNOWN_CVES, path)
            loaded = load_cve_cache(path, max_age_days=7)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded), len(KNOWN_CVES))
            self.assertEqual(loaded[0].cve_id, KNOWN_CVES[0].cve_id)
        finally:
            os.unlink(path)

    def test_load_missing_file(self):
        result = load_cve_cache("/nonexistent/path.json")
        self.assertIsNone(result)

    def test_stale_cache(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            # Write cache with old timestamp
            data = {
                "cached_at": (datetime.now() - timedelta(days=30)).isoformat(),
                "cves": [],
            }
            with open(path, "w") as f:
                json.dump(data, f)
            result = load_cve_cache(path, max_age_days=7)
            self.assertIsNone(result)
        finally:
            os.unlink(path)

    def test_invalid_json(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            f.write("not valid json{{{")
            path = f.name
        try:
            result = load_cve_cache(path)
            self.assertIsNone(result)
        finally:
            os.unlink(path)

    def test_cache_preserves_severity(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            cves = [CVEEntry("CVE-TEST", CVESeverity.CRITICAL, "kernel", "test", True, False, "notes")]
            cache_cve_data(cves, path)
            loaded = load_cve_cache(path)
            self.assertEqual(loaded[0].severity, CVESeverity.CRITICAL)
            self.assertEqual(loaded[0].mitigation_notes, "notes")
        finally:
            os.unlink(path)

    def test_cache_missing_timestamp(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            json.dump({"cves": []}, f)
            path = f.name
        try:
            result = load_cve_cache(path)
            self.assertIsNone(result)
        finally:
            os.unlink(path)

    def test_fresh_cache_loads(self):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            cache_cve_data(KNOWN_CVES[:2], path)
            loaded = load_cve_cache(path, max_age_days=1)
            self.assertIsNotNone(loaded)
            self.assertEqual(len(loaded), 2)
        finally:
            os.unlink(path)


class TestNvdRateLimiter(unittest.TestCase):
    """Unit tests for the _NvdRateLimiter helper class."""

    @patch("tools.security_auditor.time.sleep")
    @patch("tools.security_auditor.time.monotonic")
    def test_no_sleep_under_limit(self, mock_mono, mock_sleep):
        """Requests under the limit should not trigger a sleep."""
        limiter = _NvdRateLimiter(max_requests=3, window=30.0)
        # Simulate three calls at t=0, t=1, t=2
        mock_mono.side_effect = [0.0, 0.0, 1.0, 1.0, 2.0, 2.0]
        limiter.wait()
        limiter.wait()
        limiter.wait()
        mock_sleep.assert_not_called()

    @patch("tools.security_auditor.time.sleep")
    @patch("tools.security_auditor.time.monotonic")
    def test_sleeps_when_limit_reached(self, mock_mono, mock_sleep):
        """Fourth request within window should cause a sleep."""
        limiter = _NvdRateLimiter(max_requests=2, window=10.0)
        # First two calls at t=0 and t=1
        mock_mono.side_effect = [
            0.0, 0.0,   # first wait(): check + record
            1.0, 1.0,   # second wait(): check + record
            2.0,         # third wait(): check (limit reached, oldest=0.0)
            # after sleep: monotonic for discard + record
            10.5, 10.5,
        ]
        limiter.wait()
        limiter.wait()
        limiter.wait()
        mock_sleep.assert_called_once()
        # Sleep duration should be ~8.0 (window 10 - elapsed 2)
        sleep_arg = mock_sleep.call_args[0][0]
        self.assertAlmostEqual(sleep_arg, 8.0, places=1)

    def test_reset_clears_timestamps(self):
        limiter = _NvdRateLimiter(max_requests=5, window=30.0)
        limiter._timestamps.append(1.0)
        limiter._timestamps.append(2.0)
        limiter.reset()
        self.assertEqual(len(limiter._timestamps), 0)


if __name__ == "__main__":
    unittest.main()
