"""Analyze GitHub issues to identify parallelizable work streams for subagents.

Fetches issues from a GitHub repository, parses dependency relationships
(e.g., "Depends on #1", "Part of #3", "Blocked by #5"), builds a dependency
graph, and groups independent issues into parallel execution lanes.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Priority(Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    NONE = "none"


@dataclass
class Issue:
    number: int
    title: str
    labels: list[str] = field(default_factory=list)
    body: str = ""
    state: str = "open"
    depends_on: set[int] = field(default_factory=set)
    blocks: set[int] = field(default_factory=set)
    part_of: Optional[int] = None

    @property
    def priority(self) -> Priority:
        for label in self.labels:
            if "high-priority" in label:
                return Priority.HIGH
            if "medium-priority" in label:
                return Priority.MEDIUM
            if "low-priority" in label:
                return Priority.LOW
        return Priority.NONE

    @property
    def categories(self) -> list[str]:
        skip = {"high-priority", "medium-priority", "low-priority",
                "enhancement", "bug", "blocked"}
        return [label for label in self.labels if label not in skip]


def parse_dependencies(body: str) -> tuple[set[int], Optional[int]]:
    """Extract dependency issue numbers and parent issue from an issue body.

    Recognizes patterns like:
      - "Depends on #1"
      - "Depends on\\n- #1\\n- #8"
      - "Blocked by #5"
      - "Part of\\n- #3"
      - "## Depends on\\n- #1 (title)"

    Returns (depends_on, part_of).
    """
    depends_on: set[int] = set()
    part_of: Optional[int] = None

    # Inline patterns: "depends on #1", "blocked by #5", etc.
    inline_patterns = [
        r"[Dd]epends?\s+on\s+#(\d+)",
        r"[Bb]locked\s+by\s+#(\d+)",
        r"[Rr]equires\s+#(\d+)",
        r"[Aa]fter\s+#(\d+)",
    ]
    for pattern in inline_patterns:
        depends_on.update(int(m) for m in re.findall(pattern, body))

    # Block patterns: "Depends on\n- #1\n- #8" (header followed by list items)
    block_patterns = [
        r"[Dd]epends?\s+on\s*\n((?:\s*-\s*#\d+[^\n]*\n?)+)",
        r"[Bb]locked\s+by\s*\n((?:\s*-\s*#\d+[^\n]*\n?)+)",
    ]
    for pattern in block_patterns:
        for block in re.findall(pattern, body):
            depends_on.update(int(m) for m in re.findall(r"#(\d+)", block))

    part_of_match = re.findall(r"[Pp]art\s+of\s*\n?\s*-?\s*#(\d+)", body)
    if part_of_match:
        part_of = int(part_of_match[0])

    return depends_on, part_of


def fetch_issues(repo: str) -> list[Issue]:
    """Fetch all open issues from a GitHub repository using the gh CLI.

    Args:
        repo: Repository in "owner/repo" format.

    Returns:
        List of Issue objects.

    Raises:
        RuntimeError: If gh CLI fails.
    """
    result = subprocess.run(
        ["gh", "issue", "list", "--repo", repo, "--limit", "200",
         "--state", "open", "--json", "number,title,labels,body,state"],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(f"gh CLI failed: {result.stderr.strip()}")

    raw_issues = json.loads(result.stdout)
    issues = []
    for raw in raw_issues:
        label_names = [lbl["name"] for lbl in raw.get("labels", [])]
        body = raw.get("body", "") or ""
        deps, parent = parse_dependencies(body)
        issues.append(Issue(
            number=raw["number"],
            title=raw["title"],
            labels=label_names,
            body=body,
            state=raw.get("state", "open"),
            depends_on=deps,
            part_of=parent,
        ))
    return issues


def build_dependency_graph(issues: list[Issue]) -> dict[int, set[int]]:
    """Build a mapping of issue number → set of issue numbers it depends on.

    Includes both explicit depends_on and implicit part_of relationships.
    """
    graph: dict[int, set[int]] = {}
    for issue in issues:
        deps = set(issue.depends_on)
        if issue.part_of is not None:
            deps.add(issue.part_of)
        graph[issue.number] = deps
    return graph


def topological_layers(graph: dict[int, set[int]]) -> list[set[int]]:
    """Compute layers of issues that can be executed in parallel.

    Uses Kahn's algorithm variant. Each layer contains issues whose
    dependencies are all satisfied by previous layers.

    Returns:
        List of sets, where each set is a parallel execution layer.
        Layer 0 has no dependencies, layer 1 depends only on layer 0, etc.
    """
    all_nodes = set(graph.keys())
    remaining = {node: deps & all_nodes for node, deps in graph.items()}

    layers: list[set[int]] = []
    resolved: set[int] = set()

    while remaining:
        layer = {n for n, deps in remaining.items() if not (deps - resolved)}
        if not layer:
            # Cycle detected — put remaining in a final layer
            layer = set(remaining.keys())
        layers.append(layer)
        resolved |= layer
        for n in layer:
            del remaining[n]

    return layers


def group_by_category(issues: list[Issue]) -> dict[str, list[Issue]]:
    """Group issues by their primary category label.

    Issues with multiple category labels appear in each group.
    Issues with no category go into "uncategorized".
    """
    groups: dict[str, list[Issue]] = {}
    for issue in issues:
        cats = issue.categories
        if not cats:
            cats = ["uncategorized"]
        for cat in cats:
            groups.setdefault(cat, []).append(issue)
    return groups


@dataclass
class ParallelPlan:
    """A plan showing which issues can be worked on in parallel."""
    layers: list[list[Issue]]
    categories: dict[str, list[Issue]]
    cycle_issues: list[int] = field(default_factory=list)


def analyze_issues(issues: list[Issue]) -> ParallelPlan:
    """Analyze issues and produce a parallelization plan.

    Returns a ParallelPlan with:
      - layers: ordered list of parallel execution groups
      - categories: issues grouped by label category
      - cycle_issues: issues involved in dependency cycles
    """
    graph = build_dependency_graph(issues)
    layers_sets = topological_layers(graph)
    issue_map = {i.number: i for i in issues}

    # Detect cycles: issues that ended up in a layer despite unresolved deps
    all_nodes = set(graph.keys())
    cycle_issues: list[int] = []
    resolved: set[int] = set()
    for layer_set in layers_sets:
        for n in layer_set:
            unresolved = graph.get(n, set()) & all_nodes - resolved
            if unresolved:
                cycle_issues.append(n)
        resolved |= layer_set

    layers = [
        sorted([issue_map[n] for n in layer_set if n in issue_map],
               key=lambda i: (i.priority.value, i.number))
        for layer_set in layers_sets
    ]

    categories = group_by_category(issues)

    return ParallelPlan(
        layers=layers,
        categories=categories,
        cycle_issues=cycle_issues,
    )


def format_plan(plan: ParallelPlan) -> str:
    """Format a ParallelPlan as a human-readable string."""
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("ISSUE PARALLELIZATION PLAN")
    lines.append("=" * 60)

    for i, layer in enumerate(plan.layers):
        lines.append(f"\n--- Layer {i} (parallel group) ---")
        if i == 0:
            lines.append("  No dependencies — can start immediately")
        else:
            lines.append(f"  Requires all Layer 0..{i-1} issues to complete")
        for issue in layer:
            deps_str = ""
            if issue.depends_on:
                deps_str = f" [depends: {', '.join(f'#{d}' for d in sorted(issue.depends_on))}]"
            lines.append(
                f"  #{issue.number:3d} [{issue.priority.value:6s}] "
                f"{issue.title}{deps_str}"
            )

    lines.append("\n--- By Category ---")
    for cat, issues in sorted(plan.categories.items()):
        lines.append(f"\n  [{cat}]")
        for issue in sorted(issues, key=lambda i: i.number):
            lines.append(f"    #{issue.number:3d} {issue.title}")

    if plan.cycle_issues:
        lines.append(f"\n⚠ Dependency cycles detected in: "
                      f"{', '.join(f'#{n}' for n in plan.cycle_issues)}")

    lines.append(f"\nTotal: {sum(len(layer) for layer in plan.layers)} issues, "
                 f"{len(plan.layers)} layers, "
                 f"{len(plan.categories)} categories")
    return "\n".join(lines)


def analyze_repo(repo: str) -> str:
    """Fetch issues from a repo and return a formatted parallelization plan."""
    issues = fetch_issues(repo)
    plan = analyze_issues(issues)
    return format_plan(plan)
