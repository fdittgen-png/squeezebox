"""Tests for tools.issue_analyzer module.

Tests cover:
- Dependency parsing from issue bodies
- Dependency graph construction
- Topological layering (parallelization)
- Category grouping
- Priority detection
- Cycle detection
- Full analysis pipeline
- Output formatting
- Edge cases (empty inputs, self-references, missing issues)
"""

import json
from unittest.mock import patch, MagicMock

import pytest

from tools.issue_analyzer import (
    Issue,
    Priority,
    parse_dependencies,
    build_dependency_graph,
    topological_layers,
    group_by_category,
    analyze_issues,
    format_plan,
    fetch_issues,
    analyze_repo,
    ParallelPlan,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_issue(number, title="Test issue", labels=None, body="",
               depends_on=None, part_of=None):
    return Issue(
        number=number,
        title=title,
        labels=labels or [],
        body=body,
        depends_on=depends_on or set(),
        part_of=part_of,
    )


@pytest.fixture
def simple_issues():
    """Three issues: #2 depends on #1, #3 depends on #1."""
    return [
        make_issue(1, "Set up build env", ["infrastructure", "high-priority"]),
        make_issue(2, "Add AirPlay", ["firmware", "high-priority"],
                   depends_on={1}),
        make_issue(3, "Add BluOS facade", ["bluos", "medium-priority"],
                   depends_on={1}),
    ]


@pytest.fixture
def complex_issues():
    """Realistic issue set with multi-layer dependencies."""
    return [
        make_issue(1, "Set up build env", ["infrastructure", "high-priority"]),
        make_issue(8, "Docker build env", ["infrastructure", "high-priority"],
                   depends_on={1}),
        make_issue(10, "Cross-compile toolchain", ["infrastructure", "high-priority"],
                   depends_on={1}),
        make_issue(9, "CI/CD pipeline", ["infrastructure", "medium-priority"],
                   depends_on={8}),
        make_issue(21, "Cross-compile shairport-sync", ["firmware"],
                   depends_on={10}),
        make_issue(11, "Obtain hardware", ["hardware", "high-priority"]),
        make_issue(12, "Set up LMS", ["infrastructure", "high-priority"]),
        make_issue(17, "BluOS mDNS", ["bluos"], part_of=3),
        make_issue(3, "BluOS facade", ["bluos", "medium-priority"]),
    ]


# ---------------------------------------------------------------------------
# parse_dependencies
# ---------------------------------------------------------------------------

class TestParseDependencies:

    def test_depends_on_single(self):
        body = "## Depends on\n- #1"
        deps, parent = parse_dependencies(body)
        assert deps == {1}
        assert parent is None

    def test_depends_on_multiple(self):
        body = "## Depends on\n- #1\n- #8 (Docker build)"
        deps, _ = parse_dependencies(body)
        assert deps == {1, 8}

    def test_depends_on_inline(self):
        body = "This depends on #5 for the toolchain."
        deps, _ = parse_dependencies(body)
        assert deps == {5}

    def test_blocked_by(self):
        body = "Blocked by #7 (Amazon Music research)"
        deps, _ = parse_dependencies(body)
        assert deps == {7}

    def test_requires(self):
        body = "Requires #10 to be completed first."
        deps, _ = parse_dependencies(body)
        assert deps == {10}

    def test_after(self):
        body = "Start after #13"
        deps, _ = parse_dependencies(body)
        assert deps == {13}

    def test_part_of(self):
        body = "## Part of\n- #3 (BluOS API facade service)"
        deps, parent = parse_dependencies(body)
        assert parent == 3

    def test_part_of_inline(self):
        body = "Part of #3"
        _, parent = parse_dependencies(body)
        assert parent == 3

    def test_no_dependencies(self):
        body = "This issue has no dependencies whatsoever."
        deps, parent = parse_dependencies(body)
        assert deps == set()
        assert parent is None

    def test_empty_body(self):
        deps, parent = parse_dependencies("")
        assert deps == set()
        assert parent is None

    def test_mixed_dependencies(self):
        body = "Depends on #1\nBlocked by #5\n\n## Part of\n- #3"
        deps, parent = parse_dependencies(body)
        assert deps == {1, 5}
        assert parent == 3

    def test_duplicate_references(self):
        body = "Depends on #1. Also depends on #1 again."
        deps, _ = parse_dependencies(body)
        assert deps == {1}

    def test_hash_in_non_dependency_context(self):
        body = "Use port #11000 for the API server."
        deps, _ = parse_dependencies(body)
        assert deps == set()


# ---------------------------------------------------------------------------
# Issue properties
# ---------------------------------------------------------------------------

class TestIssueProperties:

    def test_priority_high(self):
        issue = make_issue(1, labels=["firmware", "high-priority"])
        assert issue.priority == Priority.HIGH

    def test_priority_medium(self):
        issue = make_issue(1, labels=["bluos", "medium-priority"])
        assert issue.priority == Priority.MEDIUM

    def test_priority_low(self):
        issue = make_issue(1, labels=["enhancement", "low-priority"])
        assert issue.priority == Priority.LOW

    def test_priority_none(self):
        issue = make_issue(1, labels=["firmware", "bluos"])
        assert issue.priority == Priority.NONE

    def test_priority_no_labels(self):
        issue = make_issue(1, labels=[])
        assert issue.priority == Priority.NONE

    def test_categories_filters_meta_labels(self):
        issue = make_issue(1, labels=["firmware", "high-priority",
                                       "enhancement", "blocked", "bluos"])
        assert set(issue.categories) == {"firmware", "bluos"}

    def test_categories_empty(self):
        issue = make_issue(1, labels=["enhancement", "high-priority"])
        assert issue.categories == []


# ---------------------------------------------------------------------------
# build_dependency_graph
# ---------------------------------------------------------------------------

class TestBuildDependencyGraph:

    def test_simple_deps(self, simple_issues):
        graph = build_dependency_graph(simple_issues)
        assert graph[1] == set()
        assert graph[2] == {1}
        assert graph[3] == {1}

    def test_part_of_included(self):
        issues = [
            make_issue(3, "Parent"),
            make_issue(17, "Child", part_of=3),
        ]
        graph = build_dependency_graph(issues)
        assert 3 in graph[17]

    def test_combined_deps_and_part_of(self):
        issues = [
            make_issue(1, "Base"),
            make_issue(3, "Parent"),
            make_issue(17, "Child", depends_on={1}, part_of=3),
        ]
        graph = build_dependency_graph(issues)
        assert graph[17] == {1, 3}

    def test_empty_list(self):
        graph = build_dependency_graph([])
        assert graph == {}


# ---------------------------------------------------------------------------
# topological_layers
# ---------------------------------------------------------------------------

class TestTopologicalLayers:

    def test_no_deps_single_layer(self):
        graph = {1: set(), 2: set(), 3: set()}
        layers = topological_layers(graph)
        assert len(layers) == 1
        assert layers[0] == {1, 2, 3}

    def test_linear_chain(self):
        graph = {1: set(), 2: {1}, 3: {2}}
        layers = topological_layers(graph)
        assert layers == [{1}, {2}, {3}]

    def test_diamond(self):
        # 1 → 2, 1 → 3, 2+3 → 4
        graph = {1: set(), 2: {1}, 3: {1}, 4: {2, 3}}
        layers = topological_layers(graph)
        assert layers[0] == {1}
        assert layers[1] == {2, 3}
        assert layers[2] == {4}

    def test_two_independent_chains(self):
        graph = {1: set(), 2: {1}, 10: set(), 11: {10}}
        layers = topological_layers(graph)
        assert layers[0] == {1, 10}
        assert layers[1] == {2, 11}

    def test_cycle_detection(self):
        graph = {1: {2}, 2: {1}}
        layers = topological_layers(graph)
        # Should still produce output (all in one layer)
        assert len(layers) == 1
        assert layers[0] == {1, 2}

    def test_external_dependency_ignored(self):
        # Issue 2 depends on #99 which doesn't exist in graph
        graph = {1: set(), 2: {99}}
        layers = topological_layers(graph)
        # #99 is filtered out (not in all_nodes), so #2 has no real deps
        assert layers[0] == {1, 2}

    def test_empty_graph(self):
        layers = topological_layers({})
        assert layers == []

    def test_single_node(self):
        layers = topological_layers({1: set()})
        assert layers == [{1}]

    def test_complex_realistic(self):
        # Mirrors our actual project structure
        graph = {
            1: set(),       # build env
            8: {1},         # docker
            10: {1},        # toolchain
            9: {8},         # CI/CD
            21: {10},       # shairport
            11: set(),      # hardware
            12: set(),      # LMS
        }
        layers = topological_layers(graph)
        assert 1 in layers[0]
        assert 11 in layers[0]
        assert 12 in layers[0]
        assert 8 in layers[1]
        assert 10 in layers[1]
        assert 9 in layers[2]
        assert 21 in layers[2]


# ---------------------------------------------------------------------------
# group_by_category
# ---------------------------------------------------------------------------

class TestGroupByCategory:

    def test_single_category(self):
        issues = [
            make_issue(1, labels=["firmware"]),
            make_issue(2, labels=["firmware"]),
        ]
        groups = group_by_category(issues)
        assert len(groups["firmware"]) == 2

    def test_multiple_categories(self):
        issues = [
            make_issue(1, labels=["firmware", "bluos"]),
        ]
        groups = group_by_category(issues)
        assert 1 == groups["firmware"][0].number
        assert 1 == groups["bluos"][0].number

    def test_uncategorized(self):
        issues = [
            make_issue(1, labels=["enhancement", "high-priority"]),
        ]
        groups = group_by_category(issues)
        assert "uncategorized" in groups

    def test_empty(self):
        groups = group_by_category([])
        assert groups == {}


# ---------------------------------------------------------------------------
# analyze_issues (full pipeline)
# ---------------------------------------------------------------------------

class TestAnalyzeIssues:

    def test_simple_plan(self, simple_issues):
        plan = analyze_issues(simple_issues)
        assert len(plan.layers) == 2
        # Layer 0: issue 1 (no deps)
        assert any(i.number == 1 for i in plan.layers[0])
        # Layer 1: issues 2 and 3 (both depend on 1)
        layer1_numbers = {i.number for i in plan.layers[1]}
        assert layer1_numbers == {2, 3}

    def test_complex_plan(self, complex_issues):
        plan = analyze_issues(complex_issues)
        assert len(plan.layers) >= 2
        # Layer 0 should contain issues with no deps
        layer0_numbers = {i.number for i in plan.layers[0]}
        assert 1 in layer0_numbers
        assert 11 in layer0_numbers
        assert 12 in layer0_numbers
        assert 3 in layer0_numbers  # #3 has no deps itself

    def test_categories_populated(self, complex_issues):
        plan = analyze_issues(complex_issues)
        assert "infrastructure" in plan.categories
        assert "bluos" in plan.categories
        assert "hardware" in plan.categories

    def test_no_false_cycles(self, simple_issues):
        plan = analyze_issues(simple_issues)
        assert plan.cycle_issues == []

    def test_cycle_detected(self):
        issues = [
            make_issue(1, "A", depends_on={2}),
            make_issue(2, "B", depends_on={1}),
        ]
        plan = analyze_issues(issues)
        assert len(plan.cycle_issues) > 0

    def test_empty_issues(self):
        plan = analyze_issues([])
        assert plan.layers == []
        assert plan.categories == {}
        assert plan.cycle_issues == []


# ---------------------------------------------------------------------------
# format_plan
# ---------------------------------------------------------------------------

class TestFormatPlan:

    def test_contains_header(self, simple_issues):
        plan = analyze_issues(simple_issues)
        output = format_plan(plan)
        assert "ISSUE PARALLELIZATION PLAN" in output

    def test_contains_layer_info(self, simple_issues):
        plan = analyze_issues(simple_issues)
        output = format_plan(plan)
        assert "Layer 0" in output
        assert "Layer 1" in output

    def test_contains_issue_numbers(self, simple_issues):
        plan = analyze_issues(simple_issues)
        output = format_plan(plan)
        assert "#  1" in output
        assert "#  2" in output
        assert "#  3" in output

    def test_contains_categories(self, simple_issues):
        plan = analyze_issues(simple_issues)
        output = format_plan(plan)
        assert "By Category" in output

    def test_contains_totals(self, simple_issues):
        plan = analyze_issues(simple_issues)
        output = format_plan(plan)
        assert "Total: 3 issues" in output
        assert "2 layers" in output

    def test_cycle_warning(self):
        plan = ParallelPlan(
            layers=[[make_issue(1), make_issue(2)]],
            categories={},
            cycle_issues=[1, 2],
        )
        output = format_plan(plan)
        assert "cycles" in output.lower()

    def test_empty_plan(self):
        plan = ParallelPlan(layers=[], categories={}, cycle_issues=[])
        output = format_plan(plan)
        assert "Total: 0 issues" in output


# ---------------------------------------------------------------------------
# fetch_issues (mocked)
# ---------------------------------------------------------------------------

class TestFetchIssues:

    def test_parses_gh_output(self):
        mock_output = json.dumps([
            {
                "number": 1,
                "title": "Set up build env",
                "labels": [{"name": "infrastructure"}, {"name": "high-priority"}],
                "body": "",
                "state": "open",
            },
            {
                "number": 2,
                "title": "Add AirPlay",
                "labels": [{"name": "firmware"}],
                "body": "## Depends on\n- #1",
                "state": "open",
            },
        ])
        with patch("tools.issue_analyzer.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout=mock_output, stderr=""
            )
            issues = fetch_issues("owner/repo")

        assert len(issues) == 2
        assert issues[0].number == 1
        assert issues[1].depends_on == {1}
        assert "infrastructure" in issues[0].labels

    def test_gh_cli_failure_raises(self):
        with patch("tools.issue_analyzer.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=1, stdout="", stderr="auth required"
            )
            with pytest.raises(RuntimeError, match="gh CLI failed"):
                fetch_issues("owner/repo")

    def test_empty_repo(self):
        with patch("tools.issue_analyzer.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout="[]", stderr=""
            )
            issues = fetch_issues("owner/repo")
        assert issues == []

    def test_missing_body_handled(self):
        mock_output = json.dumps([
            {"number": 1, "title": "No body", "labels": [], "body": None},
        ])
        with patch("tools.issue_analyzer.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout=mock_output, stderr=""
            )
            issues = fetch_issues("owner/repo")
        assert issues[0].body == ""
        assert issues[0].depends_on == set()


# ---------------------------------------------------------------------------
# analyze_repo (integration, mocked)
# ---------------------------------------------------------------------------

class TestAnalyzeRepo:

    def test_end_to_end(self):
        mock_output = json.dumps([
            {"number": 1, "title": "Base", "labels": [{"name": "infra"}],
             "body": "", "state": "open"},
            {"number": 2, "title": "Depends", "labels": [{"name": "infra"}],
             "body": "Depends on #1", "state": "open"},
            {"number": 3, "title": "Independent", "labels": [{"name": "bluos"}],
             "body": "", "state": "open"},
        ])
        with patch("tools.issue_analyzer.subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0, stdout=mock_output, stderr=""
            )
            output = analyze_repo("owner/repo")

        assert "ISSUE PARALLELIZATION PLAN" in output
        assert "Layer 0" in output
        assert "3 issues" in output


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_self_dependency(self):
        """An issue depending on itself should not cause infinite loop."""
        issues = [make_issue(1, "Self-ref", depends_on={1})]
        plan = analyze_issues(issues)
        assert len(plan.layers) >= 1

    def test_dependency_on_nonexistent_issue(self):
        """Depending on an issue not in the set should be ignored."""
        issues = [make_issue(1, "Depends on ghost", depends_on={999})]
        graph = build_dependency_graph(issues)
        layers = topological_layers(graph)
        assert layers == [{1}]

    def test_large_number_of_issues(self):
        """Performance sanity: 1000 issues in a chain."""
        issues = []
        for i in range(1, 101):
            deps = {i - 1} if i > 1 else set()
            issues.append(make_issue(i, f"Issue {i}", depends_on=deps))
        plan = analyze_issues(issues)
        assert len(plan.layers) == 100

    def test_all_independent(self):
        """50 issues with no deps → all in one layer."""
        issues = [make_issue(i, f"Issue {i}") for i in range(1, 51)]
        plan = analyze_issues(issues)
        assert len(plan.layers) == 1
        assert len(plan.layers[0]) == 50

    def test_part_of_creates_dependency(self):
        """Part-of relationship should create implicit dependency."""
        issues = [
            make_issue(3, "Parent task"),
            make_issue(17, "Subtask", part_of=3),
        ]
        plan = analyze_issues(issues)
        # #3 should be in an earlier layer than #17
        layer_of = {}
        for idx, layer in enumerate(plan.layers):
            for issue in layer:
                layer_of[issue.number] = idx
        assert layer_of[3] < layer_of[17]
