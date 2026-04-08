"""Tests for research_docs validation tracking functions."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from tools.research_docs import (
    ResearchTopic,
    ResearchFinding,
    RESEARCH_FINDINGS,
    ValidationResult,
    VALIDATION_TESTS,
    run_amazon_music_tests,
    run_kernel_port_analysis,
    generate_validation_report,
    update_research_findings,
)


class TestValidationResult(unittest.TestCase):
    def test_create_result(self):
        r = ValidationResult(
            topic=ResearchTopic.AMAZON_MUSIC,
            test_name="Test 1",
            tested=True,
            result="pass",
            tested_date="2026-01-01",
            notes="All good",
        )
        self.assertEqual(r.topic, ResearchTopic.AMAZON_MUSIC)
        self.assertTrue(r.tested)
        self.assertEqual(r.result, "pass")

    def test_default_notes(self):
        r = ValidationResult(
            topic=ResearchTopic.KERNEL_PORT,
            test_name="Test 2",
            tested=False,
            result="not_tested",
            tested_date="2026-01-01",
        )
        self.assertEqual(r.notes, "")


class TestValidationTests(unittest.TestCase):
    def test_all_topics_have_tests(self):
        for topic in ResearchTopic:
            self.assertIn(topic, VALIDATION_TESTS, f"Missing tests for {topic}")

    def test_amazon_music_tests(self):
        tests = VALIDATION_TESTS[ResearchTopic.AMAZON_MUSIC]
        self.assertEqual(len(tests), 3)
        self.assertIn("AirPlay from iPhone", tests)
        self.assertIn("Alexa Cast discovery", tests)
        self.assertIn("Music Assistant path", tests)

    def test_kernel_port_tests(self):
        tests = VALIDATION_TESTS[ResearchTopic.KERNEL_PORT]
        self.assertEqual(len(tests), 2)
        self.assertIn("Mainline i.MX35 support check", tests)
        self.assertIn("Binary blob dependency audit", tests)

    def test_bluos_tests(self):
        tests = VALIDATION_TESTS[ResearchTopic.BLUOS_PROTOCOL]
        self.assertEqual(len(tests), 2)
        self.assertIn("Wireshark capture between real devices", tests)
        self.assertIn("Packet format analysis", tests)

    def test_home_assistant_tests(self):
        tests = VALIDATION_TESTS[ResearchTopic.HOME_ASSISTANT]
        self.assertEqual(len(tests), 3)
        self.assertIn("LMS integration discovery", tests)
        self.assertIn("Media player entity test", tests)
        self.assertIn("Automation trigger test", tests)

    def test_no_empty_test_lists(self):
        for topic, tests in VALIDATION_TESTS.items():
            self.assertTrue(len(tests) > 0, f"{topic} has empty test list")


class TestRunAmazonMusicTests(unittest.TestCase):
    def test_returns_three_results(self):
        results = run_amazon_music_tests()
        self.assertEqual(len(results), 3)

    def test_all_not_tested(self):
        results = run_amazon_music_tests()
        for r in results:
            self.assertFalse(r.tested)
            self.assertEqual(r.result, "not_tested")

    def test_all_amazon_music_topic(self):
        results = run_amazon_music_tests()
        for r in results:
            self.assertEqual(r.topic, ResearchTopic.AMAZON_MUSIC)

    def test_has_notes(self):
        results = run_amazon_music_tests()
        for r in results:
            self.assertTrue(len(r.notes) > 0)

    def test_test_names_match_registry(self):
        results = run_amazon_music_tests()
        expected = VALIDATION_TESTS[ResearchTopic.AMAZON_MUSIC]
        result_names = [r.test_name for r in results]
        for name in expected:
            self.assertIn(name, result_names)


class TestRunKernelPortAnalysis(unittest.TestCase):
    def test_returns_two_results(self):
        results = run_kernel_port_analysis()
        self.assertEqual(len(results), 2)

    def test_all_kernel_topic(self):
        results = run_kernel_port_analysis()
        for r in results:
            self.assertEqual(r.topic, ResearchTopic.KERNEL_PORT)

    def test_all_not_tested(self):
        results = run_kernel_port_analysis()
        for r in results:
            self.assertFalse(r.tested)


class TestGenerateValidationReport(unittest.TestCase):
    def test_report_has_header(self):
        results = run_amazon_music_tests()
        report = generate_validation_report(results)
        self.assertIn("Validation Test Report", report)

    def test_report_has_test_matrix(self):
        results = run_amazon_music_tests()
        report = generate_validation_report(results)
        self.assertIn("Test Matrix", report)

    def test_report_has_summary(self):
        results = run_amazon_music_tests()
        report = generate_validation_report(results)
        self.assertIn("Summary", report)
        self.assertIn("Total tests: 3", report)

    def test_report_has_details(self):
        results = run_amazon_music_tests()
        report = generate_validation_report(results)
        self.assertIn("Test Details", report)
        self.assertIn("AirPlay from iPhone", report)

    def test_report_empty_results(self):
        report = generate_validation_report([])
        self.assertIn("Total tests: 0", report)


class TestUpdateResearchFindings(unittest.TestCase):
    def test_update_with_passed_tests(self):
        # Make a copy to avoid modifying global state
        import copy
        original = copy.deepcopy(RESEARCH_FINDINGS[ResearchTopic.HOME_ASSISTANT])
        RESEARCH_FINDINGS[ResearchTopic.HOME_ASSISTANT] = copy.deepcopy(original)

        results = [
            ValidationResult(ResearchTopic.HOME_ASSISTANT, "Test 1", True, "pass", "2026-01-01"),
        ]
        update_research_findings(ResearchTopic.HOME_ASSISTANT, results)
        finding = RESEARCH_FINDINGS[ResearchTopic.HOME_ASSISTANT]
        self.assertIn("Validation results", finding.details)

        # Restore
        RESEARCH_FINDINGS[ResearchTopic.HOME_ASSISTANT] = original

    def test_update_with_no_tested(self):
        import copy
        original = copy.deepcopy(RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC])
        RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC] = copy.deepcopy(original)

        results = [
            ValidationResult(ResearchTopic.AMAZON_MUSIC, "Test 1", False, "not_tested", "2026-01-01"),
        ]
        original_details = RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC].details
        update_research_findings(ResearchTopic.AMAZON_MUSIC, results)
        # Should not modify details if nothing was tested
        self.assertEqual(RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC].details, original_details)

        RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC] = original

    def test_update_with_failures_adds_blocker(self):
        import copy
        original = copy.deepcopy(RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT])
        RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT] = copy.deepcopy(original)

        results = [
            ValidationResult(ResearchTopic.KERNEL_PORT, "Blob check", True, "fail", "2026-01-01"),
        ]
        update_research_findings(ResearchTopic.KERNEL_PORT, results)
        finding = RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT]
        blocker_text = " ".join(finding.blockers)
        self.assertIn("Failed tests", blocker_text)

        RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT] = original


if __name__ == "__main__":
    unittest.main()
