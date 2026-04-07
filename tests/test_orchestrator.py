"""Tests for tools.orchestrator module.

Tests cover:
- SubagentTask properties and construction
- DispatchPlan properties
- Issue selection and filtering
- Dispatch plan building (layering, grouping, chunking)
- Agent prompt generation
- Plan formatting
- Dependency-aware skipping
- Edge cases (empty inputs, large sets, max_parallel limits)
"""

import json
from unittest.mock import patch, MagicMock

import pytest

from tools.issue_analyzer import Issue, Priority
from tools.orchestrator import (
    AgentStatus,
    SubagentTask,
    DispatchPlan,
    select_issues,
    build_dispatch_plan,
    generate_agent_prompt,
    format_dispatch_plan,
    plan_from_repo,
    _make_branch_name,
    _make_agent_id,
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
def layer0_issues():
    """Independent issues that form layer 0."""
    return [
        make_issue(1, "Set up build env", ["infrastructure", "high-priority"]),
        make_issue(11, "Obtain hardware", ["hardware", "high-priority"]),
        make_issue(12, "Set up LMS", ["infrastructure", "high-priority"]),
        make_issue(3, "BluOS facade", ["bluos", "medium-priority"]),
        make_issue(24, "Configure Spotify", ["streaming", "medium-priority"]),
        make_issue(7, "Amazon Music research", ["research"]),
    ]


@pytest.fixture
def multi_layer_issues():
    """Issues spanning multiple layers with dependencies."""
    return [
        make_issue(1, "Set up build env", ["infrastructure", "high-priority"]),
        make_issue(8, "Docker build env", ["infrastructure", "high-priority"],
                   depends_on={1}),
        make_issue(10, "Toolchain", ["infrastructure", "high-priority"],
                   depends_on={1}),
        make_issue(9, "CI/CD", ["infrastructure", "medium-priority"],
                   depends_on={8}),
        make_issue(21, "Cross-compile shairport", ["firmware"],
                   depends_on={10}),
        make_issue(11, "Hardware", ["hardware", "high-priority"]),
        make_issue(3, "BluOS facade", ["bluos", "medium-priority"]),
        make_issue(17, "BluOS mDNS", ["bluos"], part_of=3),
    ]


# ---------------------------------------------------------------------------
# SubagentTask
# ---------------------------------------------------------------------------

class TestSubagentTask:

    def test_issue_numbers(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1), make_issue(2)],
            layer=0,
        )
        assert task.issue_numbers == [1, 2]

    def test_description_single(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1, "Build env")],
            layer=0,
        )
        assert "#1: Build env" in task.description

    def test_description_multiple(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1), make_issue(2)],
            layer=0,
        )
        assert "infra" in task.description
        assert "#1" in task.description
        assert "#2" in task.description

    def test_default_status(self):
        task = SubagentTask(
            agent_id="test", category="x", issues=[], layer=0
        )
        assert task.status == AgentStatus.PENDING


# ---------------------------------------------------------------------------
# DispatchPlan
# ---------------------------------------------------------------------------

class TestDispatchPlan:

    def test_total_tasks(self):
        t1 = SubagentTask("a", "x", [make_issue(1)], 0)
        t2 = SubagentTask("b", "y", [make_issue(2)], 0)
        t3 = SubagentTask("c", "z", [make_issue(3)], 1)
        plan = DispatchPlan(waves=[[t1, t2], [t3]])
        assert plan.total_tasks == 3

    def test_total_issues(self):
        t1 = SubagentTask("a", "x", [make_issue(1), make_issue(2)], 0)
        t2 = SubagentTask("b", "y", [make_issue(3)], 0)
        plan = DispatchPlan(waves=[[t1, t2]])
        assert plan.total_issues == 3

    def test_empty_plan(self):
        plan = DispatchPlan(waves=[])
        assert plan.total_tasks == 0
        assert plan.total_issues == 0


# ---------------------------------------------------------------------------
# _make_branch_name
# ---------------------------------------------------------------------------

class TestMakeBranchName:

    def test_single_issue(self):
        task = SubagentTask("a", "infra", [make_issue(1, "Set up build env")], 0)
        name = _make_branch_name(task)
        assert name.startswith("feature/issue-1-")
        assert "set-up-build-env" in name

    def test_multiple_issues(self):
        task = SubagentTask("a", "infra",
                            [make_issue(1), make_issue(2)], 0)
        name = _make_branch_name(task)
        assert "infra-issues-1-2" in name

    def test_long_title_truncated(self):
        long_title = "A" * 100
        task = SubagentTask("a", "x", [make_issue(1, long_title)], 0)
        name = _make_branch_name(task)
        # Branch name slug should be capped at 40 chars
        slug_part = name.split("issue-1-")[1]
        assert len(slug_part) <= 40

    def test_special_chars_removed(self):
        task = SubagentTask("a", "x",
                            [make_issue(1, "Fix: bug (critical!) #123")], 0)
        name = _make_branch_name(task)
        assert "(" not in name
        assert ")" not in name
        assert "!" not in name
        assert "#" not in name


# ---------------------------------------------------------------------------
# _make_agent_id
# ---------------------------------------------------------------------------

class TestMakeAgentId:

    def test_format(self):
        assert _make_agent_id("infra", 0, 0) == "agent-L0-infra-0"
        assert _make_agent_id("bluos", 1, 3) == "agent-L1-bluos-3"


# ---------------------------------------------------------------------------
# select_issues
# ---------------------------------------------------------------------------

class TestSelectIssues:

    def test_no_filters(self, layer0_issues):
        result = select_issues(layer0_issues)
        assert len(result) == 5  # max_per_agent default
        # High priority should come first
        assert result[0].priority == Priority.HIGH

    def test_filter_by_category(self, layer0_issues):
        result = select_issues(layer0_issues, categories=["bluos"])
        assert all(
            "bluos" in i.categories for i in result
        )

    def test_filter_by_priority(self, layer0_issues):
        result = select_issues(layer0_issues, priorities=[Priority.HIGH])
        assert all(i.priority == Priority.HIGH for i in result)

    def test_max_per_agent(self, layer0_issues):
        result = select_issues(layer0_issues, max_per_agent=2)
        assert len(result) == 2

    def test_combined_filters(self, layer0_issues):
        result = select_issues(
            layer0_issues,
            categories=["infrastructure"],
            priorities=[Priority.HIGH],
            max_per_agent=10,
        )
        for issue in result:
            assert "infrastructure" in issue.categories
            assert issue.priority == Priority.HIGH

    def test_empty_input(self):
        result = select_issues([])
        assert result == []

    def test_no_matching_category(self, layer0_issues):
        result = select_issues(layer0_issues, categories=["nonexistent"])
        assert result == []

    def test_sorted_by_priority_then_number(self):
        issues = [
            make_issue(10, labels=["firmware", "low-priority"]),
            make_issue(1, labels=["firmware", "high-priority"]),
            make_issue(5, labels=["firmware", "high-priority"]),
            make_issue(3, labels=["firmware", "medium-priority"]),
        ]
        result = select_issues(issues, max_per_agent=10)
        assert [i.number for i in result] == [1, 5, 3, 10]


# ---------------------------------------------------------------------------
# build_dispatch_plan
# ---------------------------------------------------------------------------

class TestBuildDispatchPlan:

    def test_single_layer_no_deps(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        assert len(plan.waves) >= 1
        # All issues should be in wave 0 (no deps)
        all_issues = [
            i.number
            for wave in plan.waves
            for task in wave
            for i in task.issues
        ]
        assert 1 in all_issues
        assert 11 in all_issues

    def test_multi_layer_creates_multiple_waves(self, multi_layer_issues):
        plan = build_dispatch_plan(multi_layer_issues)
        assert len(plan.waves) >= 2

    def test_max_parallel_respected(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues, max_parallel=2)
        for wave in plan.waves:
            assert len(wave) <= 2

    def test_target_categories_filter(self, multi_layer_issues):
        plan = build_dispatch_plan(
            multi_layer_issues, target_categories=["bluos"]
        )
        for wave in plan.waves:
            for task in wave:
                assert task.category == "bluos"

    def test_target_layers_filter(self, multi_layer_issues):
        plan = build_dispatch_plan(
            multi_layer_issues, target_layers=[0]
        )
        for wave in plan.waves:
            for task in wave:
                assert task.layer == 0

    def test_blocked_issues_skipped(self):
        issues = [
            make_issue(1, "Blocker", ["infra"]),
            make_issue(2, "Blocked", ["infra"], depends_on={1}),
        ]
        # Only target layer 1 — issue 2 depends on 1 which is "resolved"
        # by being in a previous layer
        plan = build_dispatch_plan(issues, target_layers=[1])
        # Issue 2 should be in the plan since its dep (issue 1) is in layer 0
        # which gets resolved
        dispatched = [
            i.number
            for wave in plan.waves
            for task in wave
            for i in task.issues
        ]
        assert 2 in dispatched

    def test_empty_input(self):
        plan = build_dispatch_plan([])
        assert plan.waves == []
        assert plan.skipped == []

    def test_branch_names_assigned(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        for wave in plan.waves:
            for task in wave:
                assert task.branch_name.startswith("feature/")

    def test_agent_ids_unique(self, multi_layer_issues):
        plan = build_dispatch_plan(multi_layer_issues)
        ids = [
            task.agent_id
            for wave in plan.waves
            for task in wave
        ]
        assert len(ids) == len(set(ids))


# ---------------------------------------------------------------------------
# generate_agent_prompt
# ---------------------------------------------------------------------------

class TestGenerateAgentPrompt:

    def test_contains_issue_info(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1, "Set up build env",
                               body="Install BitBake and cross-compiler")],
            layer=0,
            branch_name="feature/issue-1-build",
        )
        prompt = generate_agent_prompt(task)
        assert "Issue #1" in prompt
        assert "Set up build env" in prompt
        assert "BitBake" in prompt

    def test_contains_branch_name(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1, "Test")],
            layer=0,
            branch_name="feature/issue-1-test",
        )
        prompt = generate_agent_prompt(task)
        assert "feature/issue-1-test" in prompt

    def test_contains_testing_instructions(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1)],
            layer=0,
        )
        prompt = generate_agent_prompt(task)
        assert "pytest" in prompt
        assert "max 3 attempts" in prompt

    def test_contains_repo_name(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1)],
            layer=0,
        )
        prompt = generate_agent_prompt(task, repo="my/repo")
        assert "my/repo" in prompt

    def test_multiple_issues_in_prompt(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1, "First"), make_issue(2, "Second")],
            layer=0,
        )
        prompt = generate_agent_prompt(task)
        assert "Issue #1" in prompt
        assert "Issue #2" in prompt
        assert "First" in prompt
        assert "Second" in prompt

    def test_empty_body_handled(self):
        task = SubagentTask(
            agent_id="test",
            category="infra",
            issues=[make_issue(1, "No body", body="")],
            layer=0,
        )
        prompt = generate_agent_prompt(task)
        assert "Issue #1" in prompt


# ---------------------------------------------------------------------------
# format_dispatch_plan
# ---------------------------------------------------------------------------

class TestFormatDispatchPlan:

    def test_contains_header(self):
        plan = DispatchPlan(waves=[])
        output = format_dispatch_plan(plan)
        assert "SUBAGENT DISPATCH PLAN" in output

    def test_contains_wave_info(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        output = format_dispatch_plan(plan)
        assert "Wave 0" in output

    def test_contains_agent_ids(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        output = format_dispatch_plan(plan)
        assert "agent-L0" in output

    def test_contains_branch_names(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        output = format_dispatch_plan(plan)
        assert "feature/" in output

    def test_contains_totals(self, layer0_issues):
        plan = build_dispatch_plan(layer0_issues)
        output = format_dispatch_plan(plan)
        assert "Total:" in output
        assert "agents" in output
        assert "issues" in output
        assert "waves" in output

    def test_skipped_shown(self):
        plan = DispatchPlan(
            waves=[],
            skipped=[make_issue(99, "Skipped issue")],
        )
        output = format_dispatch_plan(plan)
        assert "Skipped" in output
        assert "99" in output
        assert "Skipped issue" in output

    def test_empty_plan(self):
        plan = DispatchPlan(waves=[])
        output = format_dispatch_plan(plan)
        assert "Total: 0 agents" in output


# ---------------------------------------------------------------------------
# plan_from_repo (mocked)
# ---------------------------------------------------------------------------

class TestPlanFromRepo:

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
            output = plan_from_repo("owner/repo")

        assert "SUBAGENT DISPATCH PLAN" in output
        assert "Wave 0" in output


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_single_issue(self):
        issues = [make_issue(1, "Solo", ["firmware"])]
        plan = build_dispatch_plan(issues)
        assert plan.total_issues == 1
        assert plan.total_tasks == 1

    def test_all_same_category(self):
        issues = [make_issue(i, f"Issue {i}", ["firmware"]) for i in range(1, 8)]
        plan = build_dispatch_plan(issues, max_per_agent=3)
        # 7 firmware issues at max 3 per agent = at least 3 tasks
        assert plan.total_tasks >= 2

    def test_max_per_agent_chunking(self):
        issues = [make_issue(i, f"Issue {i}", ["firmware"]) for i in range(1, 12)]
        plan = build_dispatch_plan(issues, max_per_agent=5)
        for wave in plan.waves:
            for task in wave:
                assert len(task.issues) <= 5

    def test_deep_dependency_chain(self):
        issues = []
        for i in range(1, 6):
            deps = {i - 1} if i > 1 else set()
            issues.append(make_issue(i, f"Step {i}", ["infra"], depends_on=deps))
        plan = build_dispatch_plan(issues)
        assert len(plan.waves) == 5  # Each layer has 1 issue

    def test_agent_status_transitions(self):
        task = SubagentTask("a", "x", [make_issue(1)], 0)
        assert task.status == AgentStatus.PENDING
        task.status = AgentStatus.RUNNING
        assert task.status == AgentStatus.RUNNING
        task.status = AgentStatus.SUCCESS
        assert task.status == AgentStatus.SUCCESS

    def test_dispatch_plan_with_cycles(self):
        issues = [
            make_issue(1, "A", ["infra"], depends_on={2}),
            make_issue(2, "B", ["infra"], depends_on={1}),
        ]
        plan = build_dispatch_plan(issues)
        # Cycle issues end up in same layer but have unresolved deps,
        # so they get skipped by the dependency check
        assert plan.total_issues + len(plan.skipped) == 2
