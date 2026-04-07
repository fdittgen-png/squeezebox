"""Tests for tools.research_docs module.

Tests cover:
- ResearchTopic enum completeness
- ResearchFinding dataclass fields
- RESEARCH_FINDINGS registry completeness and content
- Research report generation (markdown format, sections)
- Research summary generation
- Feasibility matrix formatting
- Edge cases (empty blockers, unknown topics)
"""

import pytest

from tools.research_docs import (
    ResearchTopic,
    ResearchFinding,
    RESEARCH_FINDINGS,
    generate_research_report,
    generate_research_summary,
    format_feasibility_matrix,
)


# ---------------------------------------------------------------------------
# ResearchTopic enum
# ---------------------------------------------------------------------------

class TestResearchTopic:

    def test_four_topics(self):
        assert len(list(ResearchTopic)) == 4

    def test_expected_members(self):
        expected = {"AMAZON_MUSIC", "KERNEL_PORT", "BLUOS_PROTOCOL", "HOME_ASSISTANT"}
        assert set(t.name for t in ResearchTopic) == expected

    def test_values(self):
        assert ResearchTopic.AMAZON_MUSIC.value == "amazon_music"
        assert ResearchTopic.KERNEL_PORT.value == "kernel_port"
        assert ResearchTopic.BLUOS_PROTOCOL.value == "bluos_protocol"
        assert ResearchTopic.HOME_ASSISTANT.value == "home_assistant"


# ---------------------------------------------------------------------------
# ResearchFinding dataclass
# ---------------------------------------------------------------------------

class TestResearchFinding:

    def test_required_fields(self):
        finding = ResearchFinding(
            topic=ResearchTopic.AMAZON_MUSIC,
            title="Test",
            feasibility="unknown",
            effort_estimate="1 week",
            summary="Test summary",
            details="Test details",
        )
        assert finding.topic == ResearchTopic.AMAZON_MUSIC
        assert finding.feasibility == "unknown"
        assert finding.blockers == []
        assert finding.alternatives == []

    def test_optional_lists(self):
        finding = ResearchFinding(
            topic=ResearchTopic.AMAZON_MUSIC,
            title="Test",
            feasibility="unknown",
            effort_estimate="1 week",
            summary="Test summary",
            details="Test details",
            blockers=["blocker1"],
            alternatives=["alt1"],
        )
        assert finding.blockers == ["blocker1"]
        assert finding.alternatives == ["alt1"]


# ---------------------------------------------------------------------------
# RESEARCH_FINDINGS registry
# ---------------------------------------------------------------------------

class TestResearchFindings:

    def test_all_topics_covered(self):
        for topic in ResearchTopic:
            assert topic in RESEARCH_FINDINGS, f"Missing finding for {topic.name}"

    def test_amazon_music_infeasible(self):
        f = RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC]
        assert f.feasibility == "infeasible"
        assert len(f.blockers) > 0
        assert len(f.alternatives) > 0

    def test_amazon_music_alternatives(self):
        f = RESEARCH_FINDINGS[ResearchTopic.AMAZON_MUSIC]
        alt_text = " ".join(f.alternatives).lower()
        assert "airplay" in alt_text
        assert "music assistant" in alt_text

    def test_kernel_port_difficult(self):
        f = RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT]
        assert f.feasibility == "difficult"
        assert len(f.blockers) > 0

    def test_kernel_port_blockers_mention_wifi(self):
        f = RESEARCH_FINDINGS[ResearchTopic.KERNEL_PORT]
        blocker_text = " ".join(f.blockers).lower()
        assert "wifi" in blocker_text

    def test_bluos_unknown(self):
        f = RESEARCH_FINDINGS[ResearchTopic.BLUOS_PROTOCOL]
        assert f.feasibility == "unknown"

    def test_bluos_alternatives_mention_facade(self):
        f = RESEARCH_FINDINGS[ResearchTopic.BLUOS_PROTOCOL]
        alt_text = " ".join(f.alternatives).lower()
        assert "facade" in alt_text or "control" in alt_text

    def test_home_assistant_feasible(self):
        f = RESEARCH_FINDINGS[ResearchTopic.HOME_ASSISTANT]
        assert f.feasibility == "feasible"
        assert len(f.blockers) == 0

    def test_all_findings_have_titles(self):
        for topic, finding in RESEARCH_FINDINGS.items():
            assert finding.title, f"Missing title for {topic.name}"

    def test_all_findings_have_summaries(self):
        for topic, finding in RESEARCH_FINDINGS.items():
            assert len(finding.summary) > 20, f"Summary too short for {topic.name}"


# ---------------------------------------------------------------------------
# generate_research_report
# ---------------------------------------------------------------------------

class TestGenerateResearchReport:

    def test_markdown_heading(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert report.startswith("# ")

    def test_contains_feasibility(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert "**Feasibility:**" in report
        assert "infeasible" in report

    def test_contains_summary_section(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert "## Summary" in report

    def test_contains_details_section(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert "## Details" in report

    def test_contains_blockers_section(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert "## Blockers" in report

    def test_contains_alternatives_section(self):
        report = generate_research_report(ResearchTopic.AMAZON_MUSIC)
        assert "## Alternatives" in report

    def test_no_blockers_section_when_empty(self):
        report = generate_research_report(ResearchTopic.HOME_ASSISTANT)
        assert "## Blockers" not in report

    def test_all_topics_generate(self):
        for topic in ResearchTopic:
            report = generate_research_report(topic)
            assert len(report) > 50


# ---------------------------------------------------------------------------
# generate_research_summary
# ---------------------------------------------------------------------------

class TestGenerateResearchSummary:

    def test_contains_heading(self):
        summary = generate_research_summary()
        assert "# Research Summary" in summary

    def test_contains_all_topics(self):
        summary = generate_research_summary()
        for topic in ResearchTopic:
            finding = RESEARCH_FINDINGS[topic]
            assert finding.title in summary

    def test_contains_matrix(self):
        summary = generate_research_summary()
        assert "Topic" in summary
        assert "Feasibility" in summary


# ---------------------------------------------------------------------------
# format_feasibility_matrix
# ---------------------------------------------------------------------------

class TestFormatFeasibilityMatrix:

    def test_contains_header(self):
        matrix = format_feasibility_matrix(RESEARCH_FINDINGS)
        assert "Topic" in matrix
        assert "Feasibility" in matrix
        assert "Effort" in matrix

    def test_contains_separator(self):
        matrix = format_feasibility_matrix(RESEARCH_FINDINGS)
        assert "---" in matrix

    def test_contains_all_feasibility_values(self):
        matrix = format_feasibility_matrix(RESEARCH_FINDINGS)
        assert "infeasible" in matrix
        assert "difficult" in matrix
        assert "unknown" in matrix
        assert "feasible" in matrix

    def test_empty_findings(self):
        matrix = format_feasibility_matrix({})
        assert "Topic" in matrix
        lines = matrix.strip().split("\n")
        assert len(lines) == 2  # header + separator only
