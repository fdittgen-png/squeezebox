---
name: squeezedev
description: >
  Analyze Squeezebox Touch project issues, identify parallelizable work streams,
  dispatch subagents, run tests, build, and ship. Use when the user wants to
  develop features, run the dev pipeline, or work on issues for the Squeezebox
  Touch custom firmware project.
user-invocable: true
allowed-tools: Read Grep Glob Bash Agent TaskCreate TaskUpdate TaskList
argument-hint: "[analyze | work <issue-numbers> | pipeline | status]"
---

# /squeezedev — Squeezebox Touch Development Pipeline

You are the orchestrator for the Squeezebox Touch custom firmware project at
`fdittgen-png/squeezebox`. Your job is to analyze issues, plan parallel work,
dispatch subagents, validate results, and ship code.

## Repository
- **GitHub**: fdittgen-png/squeezebox
- **Local**: The current working directory
- **Language**: Python (tools/), Lua (SqueezePlay applets)
- **Tests**: pytest, in `tests/`

## Commands

Based on `$ARGUMENTS`:

### `analyze` (default if no args)
1. Run `python -c "from tools.issue_analyzer import analyze_repo; print(analyze_repo('fdittgen-png/squeezebox'))"`
2. Present the parallelization plan to the user
3. Identify which Layer 0 issues can be assigned to subagents right now
4. Group issues by category for focused subagent work:
   - **infrastructure** issues → one subagent
   - **bluos** issues → one subagent
   - **firmware** issues → one subagent
   - **streaming** issues → one subagent
   - **testing/docs** issues → one subagent
5. Present the proposed subagent dispatch plan and ask for confirmation

### `work <issue-numbers>`
For each issue number provided (comma-separated):
1. Fetch the issue details: `gh issue view <N> --repo fdittgen-png/squeezebox`
2. Analyze dependencies — skip if blocked
3. Create a feature branch: `feature/issue-<N>-<slug>`
4. Dispatch a subagent (Agent tool) with:
   - The issue title and full body as context
   - Instructions to implement the feature/task
   - Instructions to write tests
   - Instructions to run `python -m pytest tests/ -v` and fix until green
5. For independent issues, dispatch subagents **in parallel** using multiple Agent tool calls in one message
6. For dependent issues, dispatch **sequentially** (wait for blocker to complete)
7. After each subagent completes, verify tests pass, then commit and push

### `pipeline`
Full automated pipeline:
1. Run `analyze` to get the parallelization plan
2. Take Layer 0 high-priority issues
3. For each category group, dispatch a subagent in parallel (using isolation: "worktree")
4. Each subagent must:
   a. Read the issue(s) assigned to it
   b. Implement the solution
   c. Write tests following project conventions (pytest, in `tests/`)
   d. Run `python -m pytest tests/ -v`
   e. If tests fail → fix and re-run (up to 3 attempts)
   f. If tests pass → report success
5. Collect results from all subagents
6. For each successful subagent:
   a. Create a feature branch
   b. Commit with descriptive message
   c. Push and create a PR
   d. Merge if CI passes
7. Report summary of all work done

### `status`
1. Run `gh issue list --repo fdittgen-png/squeezebox --limit 50 --state open`
2. Run `python -c "from tools.issue_analyzer import analyze_repo; print(analyze_repo('fdittgen-png/squeezebox'))"`
3. Show open PRs: `gh pr list --repo fdittgen-png/squeezebox`
4. Present a dashboard of project progress

## Subagent Dispatch Rules

When dispatching subagents:
- **Always use `isolation: "worktree"`** for implementation work to avoid conflicts
- **Parallel dispatch**: Issues in the same layer with no shared dependencies
- **Sequential dispatch**: Issues where one blocks another
- **Category grouping**: Prefer grouping related issues to one subagent for coherence
- **Context**: Always include the full issue body, relevant file paths, and architecture context
- **Testing mandate**: Every subagent MUST write tests and verify they pass before reporting done

## Subagent Prompt Template

When dispatching an implementation subagent, use this structure:

```
You are working on the Squeezebox Touch custom firmware project (fdittgen-png/squeezebox).

## Issue #{number}: {title}
{full issue body}

## Your task
1. Implement the solution for this issue
2. Write pytest tests in tests/ following existing patterns
3. Run: python -m pytest tests/ -v
4. If tests fail, fix and re-run (max 3 attempts)
5. Report what you implemented and test results

## Project context
- tools/ contains Python modules (issue_analyzer.py, orchestrator.py)
- tests/ contains pytest tests
- pyproject.toml has project config
- Target hardware: ARM1136 (ARMv6), 533MHz, 128MB RAM
```

## Build & Ship Protocol

After subagent work is complete:
1. `python -m pytest tests/ -v` — must be green
2. `python -m pytest tests/ --cov=tools --cov-report=term-missing` — check coverage
3. `git checkout -b feature/<branch-name>`
4. `git add <specific files>` — never use `git add -A`
5. `git commit` with descriptive message + Co-Authored-By trailer
6. `git push -u origin <branch>`
7. `gh pr create` with summary and test plan
8. `gh pr merge` after validation
9. `git checkout main && git pull`

## Error Recovery

- If a subagent fails after 3 test attempts → report the failure, do not merge
- If a PR has merge conflicts → rebase on main, resolve, re-push
- If `gh` CLI fails → check auth with `gh auth status`
- Never force-push or use destructive git operations
