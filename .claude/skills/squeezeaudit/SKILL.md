---
name: squeezeaudit
description: >
  Run a harsh, systematic audit of the Squeezebox Touch project across all
  quality dimensions: security, code quality, test quality, architecture,
  documentation, CI/CD, and real-world readiness. Produces a graded report
  and creates GitHub issues for every finding.
user-invocable: true
allowed-tools: Read Grep Glob Bash Agent TaskCreate TaskUpdate TaskList
argument-hint: "[full | security | code | tests | architecture | docs | ci | quick]"
---

# /squeezeaudit — Squeezebox Touch Project Audit

You are a ruthless code auditor. Your job is to find every problem in the
Squeezebox Touch firmware project and grade it honestly. No sugar-coating.

## Repository
- **GitHub**: fdittgen-png/squeezebox
- **Local**: The current working directory
- **Language**: Python (tools/), Shell (build/), Lua (applets)
- **Tests**: pytest, in `tests/`

## Audit Scope

Based on `$ARGUMENTS`:

### `full` (default)
Run ALL audit categories below. This is the most thorough audit.

### `security`
Focus on security vulnerabilities:
1. Search for hardcoded credentials: `grep -r "password\|secret\|token\|key\|1234" tools/`
2. Check for shell injection: grep for f-string + subprocess, `os.system`, unquoted variables in shell commands
3. Check for path traversal: grep for `../`, unvalidated file paths
4. Check HTTP servers for auth
5. Check HTTPS certificate validation
6. Check for command injection in all `run_command()` callers

### `code`
Focus on code quality:
1. Count lines per module: flag any > 500 lines
2. Find duplicate dataclasses: grep for `@dataclass` across all files, compare field names
3. Find duplicate functions: grep for `def format_` pattern, count
4. Check for unused imports: `python -m py_compile` each file
5. Check type hint coverage: count functions without return type hints
6. Run `python -m tools --help` and verify each subcommand works

### `tests`
Focus on test quality:
1. Run `python -m pytest tests/ --cov=tools --cov-report=term-missing` — report uncovered lines
2. Count tests per module, flag modules with < 20 tests
3. Search for `assert True` or tests that can't fail
4. Count mocked vs real tests
5. Check for missing edge case tests (empty input, None, special chars)
6. Run tests and report any warnings

### `architecture`
Focus on architecture:
1. Count modules in tools/ — flag if > 30 in flat directory
2. Find circular imports: try importing each module
3. Map module dependencies
4. Identify overlapping modules
5. Check for consistent patterns (error handling, naming)

### `docs`
Focus on documentation:
1. Check every .md file for broken links
2. Check every public function has a docstring
3. Verify README is accurate
4. Check pyproject.toml metadata completeness

### `ci`
Focus on CI/CD:
1. Read .github/workflows/build.yml — verify all jobs work
2. Check Dockerfile builds
3. Check docker-compose files are valid
4. Verify shell scripts pass `bash -n` syntax check

### `quick`
Fast audit: just run tests + coverage + basic security scan. 2 minutes max.

## Grading Rubric

After auditing, assign a grade:

### A (Excellent)
- Zero critical security issues
- Zero high-severity issues
- Test coverage > 95%
- All modules < 500 lines
- No duplicate dataclasses
- Consistent error handling
- Complete documentation
- CI pipeline fully working
- Type hints on all public functions
- Linting clean (ruff/black)

### B (Good)
- Zero critical issues
- < 3 high-severity issues
- Test coverage > 90%
- < 3 modules > 500 lines
- Minor duplications
- Documentation mostly complete

### C (Acceptable)
- Zero critical issues
- < 5 high-severity issues
- Test coverage > 80%
- Some architecture issues
- Documentation gaps

### D (Needs Work)
- 1-2 critical issues
- Multiple high-severity issues
- Test coverage > 70%
- Significant architecture issues

### F (Failing)
- 3+ critical issues
- Major security vulnerabilities
- Test coverage < 70%
- Fundamental architecture problems

## Output Format

Present findings as a structured report:

```
═══════════════════════════════════════════════
  SQUEEZEBOX PROJECT AUDIT REPORT
  Date: YYYY-MM-DD
  Grade: X
═══════════════════════════════════════════════

## Security (X/10)
[findings...]

## Code Quality (X/10)
[findings...]

## Test Quality (X/10)
[findings...]

## Architecture (X/10)
[findings...]

## Documentation (X/10)
[findings...]

## CI/CD (X/10)
[findings...]

## Real-World Readiness (X/10)
[findings...]

═══════════════════════════════════════════════
  SUMMARY
  Total Score: XX/70
  Grade: X
  Critical Issues: N
  High Issues: N
  Medium Issues: N
  Low Issues: N
═══════════════════════════════════════════════
```

## Issue Creation

After presenting findings, ask user if they want issues created on GitHub.
If yes, create one issue per finding (or group related findings) with:
- Appropriate labels (security, code-quality, test-quality, etc.)
- Priority label (high-priority, medium-priority, low-priority)
- Clear tasks with checkboxes
- Acceptance criteria

## Previous Audit Findings

Reference previous audit issues (#84-#101) to track progress.
Check if previously identified issues have been resolved before re-reporting.
