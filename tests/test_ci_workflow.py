"""Tests for .github/workflows/build.yml CI workflow.

Validates the workflow YAML structure has all required jobs,
correct triggers, and expected configuration.
"""

from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_workflow() -> str:
    """Read the build.yml workflow file."""
    repo_root = Path(__file__).resolve().parent.parent
    workflow = repo_root / ".github" / "workflows" / "build.yml"
    assert workflow.exists(), f"Workflow file not found: {workflow}"
    return workflow.read_text()


# ---------------------------------------------------------------------------
# Job presence
# ---------------------------------------------------------------------------

class TestWorkflowJobs:

    def test_has_test_job(self):
        content = _read_workflow()
        assert "\n  test:" in content

    def test_has_integration_job(self):
        content = _read_workflow()
        assert "\n  integration:" in content

    def test_has_build_job(self):
        content = _read_workflow()
        assert "\n  build:" in content

    def test_has_release_job(self):
        content = _read_workflow()
        assert "\n  release:" in content


# ---------------------------------------------------------------------------
# Test job
# ---------------------------------------------------------------------------

class TestTestJob:

    def test_runs_pytest(self):
        content = _read_workflow()
        assert "pytest tests/" in content

    def test_ignores_integration_tests(self):
        content = _read_workflow()
        assert "--ignore=tests/integration" in content

    def test_uploads_coverage(self):
        content = _read_workflow()
        assert "coverage" in content.lower()


# ---------------------------------------------------------------------------
# Integration job
# ---------------------------------------------------------------------------

class TestIntegrationJob:

    def test_uses_docker_compose(self):
        content = _read_workflow()
        assert "docker-compose" in content
        assert "docker-compose.test.yml" in content

    def test_runs_integration_tests(self):
        content = _read_workflow()
        assert "tests/integration/" in content
        assert "-m integration" in content

    def test_tears_down(self):
        content = _read_workflow()
        assert "down" in content


# ---------------------------------------------------------------------------
# Build job
# ---------------------------------------------------------------------------

class TestBuildJob:

    def test_clones_sources(self):
        content = _read_workflow()
        assert "sources/" in content or "sources" in content

    def test_builds_docker_image(self):
        content = _read_workflow()
        assert "docker build" in content

    def test_caches_sstate(self):
        content = _read_workflow()
        assert "sstate-cache" in content
        assert "downloads" in content

    def test_uploads_build_log_on_failure(self):
        content = _read_workflow()
        assert "build-log" in content
        assert "if: failure()" in content


# ---------------------------------------------------------------------------
# Release job
# ---------------------------------------------------------------------------

class TestReleaseJob:

    def test_triggers_on_tags(self):
        content = _read_workflow()
        assert "startsWith(github.ref, 'refs/tags/v')" in content

    def test_creates_github_release(self):
        content = _read_workflow()
        assert "action-gh-release" in content

    def test_uploads_bin_artifact(self):
        content = _read_workflow()
        assert "output/*.bin" in content


# ---------------------------------------------------------------------------
# Build badge
# ---------------------------------------------------------------------------

class TestBuildBadge:

    def test_badge_comment_present(self):
        content = _read_workflow()
        assert "badge.svg" in content
        assert "fdittgen-png/squeezebox" in content
