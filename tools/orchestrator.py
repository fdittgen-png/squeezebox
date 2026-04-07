"""Orchestrator for dispatching parallelizable issue work to subagents.

Takes the output of issue_analyzer and produces concrete subagent dispatch
plans: which issues to work on, grouped by category, ordered by layer,
with dependency constraints respected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from tools.issue_analyzer import (
    Issue,
    ParallelPlan,
    Priority,
    analyze_issues,
    build_dependency_graph,
    fetch_issues,
    group_by_category,
    topological_layers,
)


class AgentStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class SubagentTask:
    """A unit of work to be dispatched to a subagent."""
    agent_id: str
    category: str
    issues: list[Issue]
    layer: int
    status: AgentStatus = AgentStatus.PENDING
    branch_name: str = ""
    error: Optional[str] = None

    @property
    def issue_numbers(self) -> list[int]:
        return [i.number for i in self.issues]

    @property
    def description(self) -> str:
        if len(self.issues) == 1:
            return f"#{self.issues[0].number}: {self.issues[0].title}"
        nums = ", ".join(f"#{i.number}" for i in self.issues)
        return f"[{self.category}] {nums}"


@dataclass
class DispatchPlan:
    """A complete plan for dispatching subagents across layers."""
    waves: list[list[SubagentTask]]
    skipped: list[Issue] = field(default_factory=list)

    @property
    def total_tasks(self) -> int:
        return sum(len(wave) for wave in self.waves)

    @property
    def total_issues(self) -> int:
        return sum(
            len(task.issues)
            for wave in self.waves
            for task in wave
        )


def _make_branch_name(task: SubagentTask) -> str:
    """Generate a git branch name for a subagent task."""
    if len(task.issues) == 1:
        issue = task.issues[0]
        slug = issue.title.lower()
        slug = slug.replace(" ", "-")
        # Keep only alphanumeric and hyphens
        slug = "".join(c for c in slug if c.isalnum() or c == "-")
        slug = slug.strip("-")[:40]
        return f"feature/issue-{issue.number}-{slug}"
    nums = "-".join(str(i.number) for i in task.issues)
    return f"feature/{task.category}-issues-{nums}"


def _make_agent_id(category: str, layer: int, index: int) -> str:
    """Generate a unique agent ID."""
    return f"agent-L{layer}-{category}-{index}"


def select_issues(
    issues: list[Issue],
    layer: Optional[int] = None,
    categories: Optional[list[str]] = None,
    priorities: Optional[list[Priority]] = None,
    max_per_agent: int = 5,
) -> list[Issue]:
    """Filter and select issues based on criteria.

    Args:
        issues: All available issues.
        layer: If set, only include issues from this parallelization layer.
        categories: If set, only include issues with at least one of these labels.
        priorities: If set, only include issues with one of these priorities.
        max_per_agent: Maximum issues to return.

    Returns:
        Filtered and sorted list of issues.
    """
    result = list(issues)

    if categories is not None:
        cat_set = set(categories)
        result = [i for i in result if cat_set & set(i.categories)]

    if priorities is not None:
        pri_set = set(priorities)
        result = [i for i in result if i.priority in pri_set]

    # Sort by priority (high first), then by issue number
    priority_order = {Priority.HIGH: 0, Priority.MEDIUM: 1, Priority.LOW: 2, Priority.NONE: 3}
    result.sort(key=lambda i: (priority_order.get(i.priority, 99), i.number))

    return result[:max_per_agent]


def build_dispatch_plan(
    issues: list[Issue],
    max_parallel: int = 5,
    max_per_agent: int = 5,
    target_categories: Optional[list[str]] = None,
    target_layers: Optional[list[int]] = None,
) -> DispatchPlan:
    """Build a dispatch plan from analyzed issues.

    Groups issues by category within each parallelization layer, creating
    one subagent task per category per layer. Tasks in the same wave can
    run in parallel; waves must run sequentially.

    Args:
        issues: All issues to consider.
        max_parallel: Maximum subagents to run in parallel per wave.
        max_per_agent: Maximum issues to assign to one subagent.
        target_categories: Only dispatch these categories (None = all).
        target_layers: Only dispatch these layers (None = all).

    Returns:
        A DispatchPlan with waves of SubagentTasks.
    """
    plan = analyze_issues(issues)
    graph = build_dependency_graph(issues)
    issue_map = {i.number: i for i in issues}

    waves: list[list[SubagentTask]] = []
    skipped: list[Issue] = []
    resolved_issues: set[int] = set()

    for layer_idx, layer_issues in enumerate(plan.layers):
        if target_layers is not None and layer_idx not in target_layers:
            resolved_issues.update(i.number for i in layer_issues)
            continue

        # Group this layer's issues by category
        cat_groups = group_by_category(layer_issues)

        wave: list[SubagentTask] = []
        agent_index = 0

        for category, cat_issues in sorted(cat_groups.items()):
            if target_categories is not None and category not in target_categories:
                skipped.extend(cat_issues)
                continue

            # Check that all dependencies are resolved
            ready = []
            for issue in cat_issues:
                deps = graph.get(issue.number, set()) & set(issue_map.keys())
                unresolved = deps - resolved_issues
                if unresolved:
                    skipped.append(issue)
                else:
                    ready.append(issue)

            if not ready:
                continue

            # Sort and chunk into subagent-sized groups
            selected = select_issues(ready, max_per_agent=len(ready))
            for chunk_start in range(0, len(selected), max_per_agent):
                chunk = selected[chunk_start:chunk_start + max_per_agent]
                agent_id = _make_agent_id(category, layer_idx, agent_index)
                task = SubagentTask(
                    agent_id=agent_id,
                    category=category,
                    issues=chunk,
                    layer=layer_idx,
                )
                task.branch_name = _make_branch_name(task)
                wave.append(task)
                agent_index += 1

        # Respect max_parallel by splitting into sub-waves
        for i in range(0, len(wave), max_parallel):
            waves.append(wave[i:i + max_parallel])

        resolved_issues.update(i.number for i in layer_issues)

    return DispatchPlan(waves=waves, skipped=skipped)


def generate_agent_prompt(task: SubagentTask, repo: str = "fdittgen-png/squeezebox") -> str:
    """Generate the prompt to send to a subagent for a task.

    Args:
        task: The SubagentTask to generate a prompt for.
        repo: The GitHub repository identifier.

    Returns:
        A formatted prompt string for the subagent.
    """
    lines = [
        f"You are working on the Squeezebox Touch custom firmware project ({repo}).",
        "",
    ]

    for issue in task.issues:
        lines.append(f"## Issue #{issue.number}: {issue.title}")
        if issue.body:
            lines.append(issue.body)
        lines.append("")

    lines.extend([
        "## Your task",
        "1. Implement the solution for the issue(s) above",
        "2. Write pytest tests in tests/ following existing test patterns",
        "3. Run: python -m pytest tests/ -v",
        "4. If tests fail, fix and re-run (max 3 attempts)",
        "5. Report what you implemented and test results",
        "",
        "## Project context",
        "- tools/ contains Python modules (issue_analyzer.py, orchestrator.py)",
        "- tests/ contains pytest tests",
        "- pyproject.toml has project config",
        "- Target hardware: Squeezebox Touch — ARM1136 (ARMv6), 533MHz, 128MB RAM",
        f"- Branch to use: {task.branch_name}",
    ])

    return "\n".join(lines)


def format_dispatch_plan(plan: DispatchPlan) -> str:
    """Format a DispatchPlan as a human-readable string."""
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("SUBAGENT DISPATCH PLAN")
    lines.append("=" * 60)

    for wave_idx, wave in enumerate(plan.waves):
        lines.append(f"\n--- Wave {wave_idx} ({len(wave)} parallel agents) ---")
        for task in wave:
            issue_nums = ", ".join(f"#{n}" for n in task.issue_numbers)
            lines.append(
                f"  [{task.agent_id}] {task.category}: {issue_nums}"
            )
            for issue in task.issues:
                lines.append(
                    f"    #{issue.number:3d} {issue.title}"
                )
            lines.append(f"    branch: {task.branch_name}")

    if plan.skipped:
        lines.append(f"\n--- Skipped ({len(plan.skipped)} issues) ---")
        for issue in plan.skipped:
            reason = "filtered" if not issue.depends_on else "blocked"
            lines.append(f"  #{issue.number:3d} {issue.title} ({reason})")

    lines.append(f"\nTotal: {plan.total_tasks} agents, "
                 f"{plan.total_issues} issues, "
                 f"{len(plan.waves)} waves")

    return "\n".join(lines)


def plan_from_repo(
    repo: str = "fdittgen-png/squeezebox",
    max_parallel: int = 5,
    target_categories: Optional[list[str]] = None,
    target_layers: Optional[list[int]] = None,
) -> str:
    """Fetch issues from a repo and return a formatted dispatch plan."""
    issues = fetch_issues(repo)
    plan = build_dispatch_plan(
        issues,
        max_parallel=max_parallel,
        target_categories=target_categories,
        target_layers=target_layers,
    )
    return format_dispatch_plan(plan)
