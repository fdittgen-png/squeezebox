"""Tests for tools.test_runner module.

Tests cover:
- TestCategory enum values
- TestCase, TestResult, TestSuite dataclasses
- Playback test definition (completeness and correctness)
- Stress test definition
- Test execution via mocked SSH
- Suite execution (sequential)
- Result formatting (pass/fail counts, categories, edge cases)
- JSON export (structure, content, file writing)
- Timeout and error handling
"""

import json
import os
import subprocess
from unittest.mock import patch, MagicMock

import pytest

from tools.test_runner import (
    TestCategory,
    TestCase,
    TestResult,
    TestSuite,
    define_playback_tests,
    define_stress_tests,
    run_test,
    run_suite,
    format_results,
    export_results_json,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_test_case(name="test_example", category=TestCategory.LMS_PLAYBACK,
                   description="A test", command="echo OK",
                   expected_result="OK", timeout=10):
    return TestCase(
        name=name, category=category, description=description,
        command=command, expected_result=expected_result, timeout=timeout,
    )


def make_test_result(test_case=None, passed=True, actual_result="OK",
                     duration=0.5, error=None):
    if test_case is None:
        test_case = make_test_case()
    return TestResult(
        test_case=test_case, passed=passed, actual_result=actual_result,
        duration=duration, error=error,
    )


# ---------------------------------------------------------------------------
# TestCategory enum
# ---------------------------------------------------------------------------

class TestTestCategory:

    def test_all_categories_exist(self):
        assert TestCategory.LMS_PLAYBACK.value == "lms_playback"
        assert TestCategory.AIRPLAY.value == "airplay"
        assert TestCategory.BLUOS.value == "bluos"
        assert TestCategory.UPNP.value == "upnp"
        assert TestCategory.AUDIO_OUTPUT.value == "audio_output"
        assert TestCategory.STRESS.value == "stress"

    def test_category_count(self):
        assert len(TestCategory) == 6


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

class TestDataclasses:

    def test_test_case_defaults(self):
        tc = TestCase(
            name="t", category=TestCategory.AIRPLAY,
            description="d", command="c", expected_result="e",
        )
        assert tc.timeout == 30

    def test_test_case_custom_timeout(self):
        tc = make_test_case(timeout=120)
        assert tc.timeout == 120

    def test_test_result_no_error(self):
        r = make_test_result()
        assert r.error is None

    def test_test_result_with_error(self):
        r = make_test_result(passed=False, error="connection refused")
        assert r.error == "connection refused"

    def test_test_suite_defaults(self):
        s = TestSuite(name="my suite")
        assert s.test_cases == []
        assert s.results == []

    def test_test_suite_with_cases(self):
        tc = make_test_case()
        s = TestSuite(name="s", test_cases=[tc])
        assert len(s.test_cases) == 1
        assert s.test_cases[0].name == "test_example"


# ---------------------------------------------------------------------------
# define_playback_tests
# ---------------------------------------------------------------------------

class TestDefinePlaybackTests:

    def test_returns_list(self):
        tests = define_playback_tests()
        assert isinstance(tests, list)
        assert len(tests) > 0

    def test_all_are_test_cases(self):
        for tc in define_playback_tests():
            assert isinstance(tc, TestCase)

    def test_covers_lms(self):
        tests = define_playback_tests()
        lms = [t for t in tests if t.category == TestCategory.LMS_PLAYBACK]
        assert len(lms) >= 2

    def test_covers_airplay(self):
        tests = define_playback_tests()
        airplay = [t for t in tests if t.category == TestCategory.AIRPLAY]
        assert len(airplay) >= 2

    def test_covers_bluos(self):
        tests = define_playback_tests()
        bluos = [t for t in tests if t.category == TestCategory.BLUOS]
        assert len(bluos) >= 2

    def test_covers_upnp(self):
        tests = define_playback_tests()
        upnp = [t for t in tests if t.category == TestCategory.UPNP]
        assert len(upnp) >= 1

    def test_covers_audio_output(self):
        tests = define_playback_tests()
        audio = [t for t in tests if t.category == TestCategory.AUDIO_OUTPUT]
        assert len(audio) >= 2

    def test_no_stress_in_playback(self):
        tests = define_playback_tests()
        stress = [t for t in tests if t.category == TestCategory.STRESS]
        assert len(stress) == 0

    def test_all_have_commands(self):
        for tc in define_playback_tests():
            assert tc.command.strip() != ""

    def test_all_have_expected_results(self):
        for tc in define_playback_tests():
            assert tc.expected_result != ""

    def test_unique_names(self):
        tests = define_playback_tests()
        names = [t.name for t in tests]
        assert len(names) == len(set(names))


# ---------------------------------------------------------------------------
# define_stress_tests
# ---------------------------------------------------------------------------

class TestDefineStressTests:

    def test_returns_list(self):
        tests = define_stress_tests()
        assert isinstance(tests, list)
        assert len(tests) > 0

    def test_all_stress_category(self):
        for tc in define_stress_tests():
            assert tc.category == TestCategory.STRESS

    def test_higher_timeouts(self):
        tests = define_stress_tests()
        assert any(tc.timeout >= 30 for tc in tests)

    def test_unique_names(self):
        tests = define_stress_tests()
        names = [t.name for t in tests]
        assert len(names) == len(set(names))

    def test_no_overlap_with_playback(self):
        playback_names = {t.name for t in define_playback_tests()}
        stress_names = {t.name for t in define_stress_tests()}
        assert playback_names.isdisjoint(stress_names)


# ---------------------------------------------------------------------------
# run_test (mocked SSH)
# ---------------------------------------------------------------------------

class TestRunTest:

    def test_passing_test(self):
        tc = make_test_case(command="echo OK", expected_result="OK")
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="OK\n", stderr="", returncode=0,
            )
            result = run_test(tc, "root@device")

        assert result.passed is True
        assert result.actual_result == "OK"
        assert result.error is None
        assert result.duration >= 0

    def test_failing_test(self):
        tc = make_test_case(command="echo FAIL", expected_result="OK")
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="FAIL\n", stderr="", returncode=0,
            )
            result = run_test(tc, "root@device")

        assert result.passed is False
        assert result.actual_result == "FAIL"

    def test_ssh_error(self):
        tc = make_test_case()
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="", stderr="Connection refused", returncode=255,
            )
            result = run_test(tc, "root@device")

        assert result.passed is False
        assert result.error == "Connection refused"

    def test_timeout(self):
        tc = make_test_case(timeout=5)
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.TimeoutExpired(
                cmd="ssh", timeout=5,
            )
            result = run_test(tc, "root@device")

        assert result.passed is False
        assert "Timeout" in result.error

    def test_os_error(self):
        tc = make_test_case()
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.side_effect = OSError("ssh not found")
            result = run_test(tc, "root@device")

        assert result.passed is False
        assert "ssh not found" in result.error

    def test_multiline_output_uses_last_line(self):
        tc = make_test_case(expected_result="OK")
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="some debug output\nOK\n", stderr="", returncode=0,
            )
            result = run_test(tc, "root@device")

        assert result.passed is True
        assert result.actual_result == "OK"

    def test_empty_stdout(self):
        tc = make_test_case(expected_result="OK")
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="", stderr="", returncode=0,
            )
            result = run_test(tc, "root@device")

        assert result.passed is False
        assert result.actual_result == ""

    def test_ssh_command_constructed_correctly(self):
        tc = make_test_case(command="pgrep -x squeezeplay")
        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="OK\n", stderr="", returncode=0,
            )
            run_test(tc, "root@192.168.1.100")

        args = mock_run.call_args[0][0]
        assert "ssh" in args
        assert "root@192.168.1.100" in args
        assert "pgrep -x squeezeplay" in args


# ---------------------------------------------------------------------------
# run_suite
# ---------------------------------------------------------------------------

class TestRunSuite:

    def test_sequential_execution(self):
        tc1 = make_test_case(name="t1", expected_result="OK")
        tc2 = make_test_case(name="t2", expected_result="OK")
        suite = TestSuite(name="test", test_cases=[tc1, tc2])

        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="OK\n", stderr="", returncode=0,
            )
            result_suite = run_suite(suite, "root@device")

        assert len(result_suite.results) == 2
        assert all(r.passed for r in result_suite.results)

    def test_parallel_fallback(self):
        tc = make_test_case()
        suite = TestSuite(name="test", test_cases=[tc])

        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="OK\n", stderr="", returncode=0,
            )
            result_suite = run_suite(suite, "root@device", parallel=True)

        assert len(result_suite.results) == 1

    def test_empty_suite(self):
        suite = TestSuite(name="empty")
        with patch("tools.test_runner.subprocess.run"):
            result_suite = run_suite(suite, "root@device")
        assert result_suite.results == []

    def test_results_cleared_on_rerun(self):
        tc = make_test_case()
        suite = TestSuite(name="test", test_cases=[tc])
        suite.results = [make_test_result()]  # pre-existing results

        with patch("tools.test_runner.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                stdout="OK\n", stderr="", returncode=0,
            )
            result_suite = run_suite(suite, "root@device")

        assert len(result_suite.results) == 1


# ---------------------------------------------------------------------------
# format_results
# ---------------------------------------------------------------------------

class TestFormatResults:

    def test_header(self):
        suite = TestSuite(name="Playback Tests")
        output = format_results(suite)
        assert "TEST RESULTS: Playback Tests" in output

    def test_no_tests(self):
        suite = TestSuite(name="empty")
        output = format_results(suite)
        assert "No tests were run" in output
        assert "0 tests" in output

    def test_all_passing(self):
        r1 = make_test_result(
            test_case=make_test_case(name="t1", category=TestCategory.AIRPLAY),
            passed=True,
        )
        suite = TestSuite(name="s", results=[r1])
        output = format_results(suite)
        assert "[PASS]" in output
        assert "1 passed" in output
        assert "0 failed" in output

    def test_mixed_results(self):
        r1 = make_test_result(passed=True)
        r2 = make_test_result(
            test_case=make_test_case(name="t2"),
            passed=False, actual_result="FAIL", error="something broke",
        )
        suite = TestSuite(name="s", results=[r1, r2])
        output = format_results(suite)
        assert "[PASS]" in output
        assert "[FAIL]" in output
        assert "1 passed" in output
        assert "1 failed" in output
        assert "something broke" in output

    def test_shows_expected_vs_actual(self):
        r = make_test_result(
            passed=False, actual_result="FAIL",
        )
        suite = TestSuite(name="s", results=[r])
        output = format_results(suite)
        assert "Expected:" in output
        assert "Actual:" in output

    def test_groups_by_category(self):
        r1 = make_test_result(
            test_case=make_test_case(category=TestCategory.AIRPLAY),
        )
        r2 = make_test_result(
            test_case=make_test_case(name="t2", category=TestCategory.BLUOS),
        )
        suite = TestSuite(name="s", results=[r1, r2])
        output = format_results(suite)
        assert "airplay" in output
        assert "bluos" in output

    def test_shows_duration(self):
        r = make_test_result(duration=1.234)
        suite = TestSuite(name="s", results=[r])
        output = format_results(suite)
        assert "1.23" in output


# ---------------------------------------------------------------------------
# export_results_json
# ---------------------------------------------------------------------------

class TestExportResultsJson:

    def test_creates_file(self, tmp_path):
        suite = TestSuite(name="s", results=[make_test_result()])
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        assert os.path.exists(path)

    def test_valid_json(self, tmp_path):
        suite = TestSuite(name="s", results=[make_test_result()])
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        with open(path) as f:
            data = json.load(f)
        assert isinstance(data, dict)

    def test_structure(self, tmp_path):
        r = make_test_result(passed=True, duration=0.5)
        suite = TestSuite(name="my_suite", results=[r])
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        with open(path) as f:
            data = json.load(f)

        assert data["suite_name"] == "my_suite"
        assert data["total"] == 1
        assert data["passed"] == 1
        assert data["failed"] == 0
        assert len(data["results"]) == 1
        result_entry = data["results"][0]
        assert result_entry["name"] == "test_example"
        assert result_entry["passed"] is True
        assert result_entry["duration"] == 0.5
        assert result_entry["category"] == "lms_playback"

    def test_empty_results(self, tmp_path):
        suite = TestSuite(name="empty")
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        with open(path) as f:
            data = json.load(f)
        assert data["total"] == 0
        assert data["results"] == []

    def test_error_included(self, tmp_path):
        r = make_test_result(passed=False, error="timeout")
        suite = TestSuite(name="s", results=[r])
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        with open(path) as f:
            data = json.load(f)
        assert data["results"][0]["error"] == "timeout"

    def test_multiple_results(self, tmp_path):
        r1 = make_test_result(passed=True)
        r2 = make_test_result(
            test_case=make_test_case(name="t2", category=TestCategory.AIRPLAY),
            passed=False, error="fail",
        )
        suite = TestSuite(name="s", results=[r1, r2])
        path = str(tmp_path / "results.json")
        export_results_json(suite, path)
        with open(path) as f:
            data = json.load(f)
        assert data["total"] == 2
        assert data["passed"] == 1
        assert data["failed"] == 1
