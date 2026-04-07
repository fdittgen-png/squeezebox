"""Tests for tools.cicd module.

Tests cover:
- CICDConfig defaults and custom values
- Workflow generation (valid YAML structure, required fields, custom config)
- Release notes formatting
- Workflow validation (missing fields, empty content, valid workflow)
- Build badge formatting
- Version tag parsing (valid tags, invalid tags, edge cases)
"""

import pytest

from tools.cicd import (
    CICDConfig,
    DEFAULT_CONFIG,
    generate_workflow,
    generate_release_notes,
    validate_workflow,
    format_build_badge,
    parse_version_tag,
)


# ---------------------------------------------------------------------------
# CICDConfig defaults
# ---------------------------------------------------------------------------

class TestCICDConfig:

    def test_default_repo(self):
        config = CICDConfig()
        assert config.repo == "fdittgen-png/squeezebox"

    def test_default_docker_image(self):
        config = CICDConfig()
        assert config.docker_image == "squeezeos-build"

    def test_default_cache_paths(self):
        config = CICDConfig()
        assert "build/sstate-cache" in config.cache_paths
        assert "build/downloads" in config.cache_paths

    def test_default_test_command(self):
        config = CICDConfig()
        assert "pytest" in config.test_command

    def test_default_build_command(self):
        config = CICDConfig()
        assert "bitbake" in config.build_command
        assert "fab4-image" in config.build_command

    def test_default_artifact_pattern(self):
        config = CICDConfig()
        assert config.artifact_pattern == "output/*.bin"

    def test_custom_repo(self):
        config = CICDConfig(repo="user/repo")
        assert config.repo == "user/repo"

    def test_custom_docker_image(self):
        config = CICDConfig(docker_image="my-image:latest")
        assert config.docker_image == "my-image:latest"

    def test_custom_cache_paths(self):
        config = CICDConfig(cache_paths=["/tmp/cache"])
        assert config.cache_paths == ["/tmp/cache"]

    def test_default_config_exists(self):
        assert DEFAULT_CONFIG is not None
        assert isinstance(DEFAULT_CONFIG, CICDConfig)


# ---------------------------------------------------------------------------
# Workflow generation
# ---------------------------------------------------------------------------

class TestGenerateWorkflow:

    def test_returns_string(self):
        result = generate_workflow()
        assert isinstance(result, str)

    def test_contains_name(self):
        result = generate_workflow()
        assert "name:" in result

    def test_contains_on_trigger(self):
        result = generate_workflow()
        assert "on:" in result

    def test_contains_push_trigger(self):
        result = generate_workflow()
        assert "push:" in result

    def test_contains_pull_request_trigger(self):
        result = generate_workflow()
        assert "pull_request:" in result

    def test_contains_tag_trigger(self):
        result = generate_workflow()
        assert "tags:" in result
        assert "v*" in result

    def test_contains_jobs(self):
        result = generate_workflow()
        assert "jobs:" in result

    def test_contains_test_job(self):
        result = generate_workflow()
        assert "test:" in result

    def test_contains_build_job(self):
        result = generate_workflow()
        assert "build:" in result

    def test_contains_release_job(self):
        result = generate_workflow()
        assert "release:" in result

    def test_contains_checkout_step(self):
        result = generate_workflow()
        assert "actions/checkout" in result

    def test_contains_cache_step(self):
        result = generate_workflow()
        assert "actions/cache" in result

    def test_contains_docker_build(self):
        result = generate_workflow()
        assert "docker build" in result

    def test_contains_pytest(self):
        result = generate_workflow()
        assert "pytest" in result

    def test_contains_upload_artifact(self):
        result = generate_workflow()
        assert "actions/upload-artifact" in result

    def test_contains_release_action(self):
        result = generate_workflow()
        assert "action-gh-release" in result

    def test_uses_default_config(self):
        result = generate_workflow()
        assert DEFAULT_CONFIG.docker_image in result

    def test_custom_docker_image(self):
        config = CICDConfig(docker_image="custom-build")
        result = generate_workflow(config)
        assert "custom-build" in result

    def test_custom_artifact_pattern(self):
        config = CICDConfig(artifact_pattern="dist/*.fw")
        result = generate_workflow(config)
        assert "dist/*.fw" in result

    def test_custom_test_command(self):
        config = CICDConfig(test_command="make test")
        result = generate_workflow(config)
        assert "make test" in result

    def test_custom_build_command(self):
        config = CICDConfig(build_command="make firmware")
        result = generate_workflow(config)
        assert "make firmware" in result

    def test_cache_paths_in_workflow(self):
        result = generate_workflow()
        assert "sstate-cache" in result
        assert "downloads" in result

    def test_release_only_on_tags(self):
        result = generate_workflow()
        assert "startsWith(github.ref, 'refs/tags/v')" in result

    def test_build_needs_test(self):
        result = generate_workflow()
        # build job should depend on test
        assert "needs: test" in result

    def test_release_needs_build(self):
        result = generate_workflow()
        assert "needs: build" in result


# ---------------------------------------------------------------------------
# Release notes
# ---------------------------------------------------------------------------

class TestGenerateReleaseNotes:

    def test_returns_string(self):
        result = generate_release_notes("1.0.0", ["First release"])
        assert isinstance(result, str)

    def test_contains_version(self):
        result = generate_release_notes("1.2.3", ["Fix bug"])
        assert "1.2.3" in result

    def test_contains_changes_header(self):
        result = generate_release_notes("1.0.0", ["Change"])
        assert "## Changes" in result

    def test_contains_all_changes(self):
        changes = ["Added feature A", "Fixed bug B", "Updated C"]
        result = generate_release_notes("1.0.0", changes)
        for c in changes:
            assert c in result

    def test_changes_as_bullet_points(self):
        result = generate_release_notes("1.0.0", ["Change one"])
        assert "- Change one" in result

    def test_contains_installation_section(self):
        result = generate_release_notes("1.0.0", ["Change"])
        assert "## Installation" in result

    def test_contains_checksums_section(self):
        result = generate_release_notes("1.0.0", ["Change"])
        assert "## Checksums" in result

    def test_empty_changes(self):
        result = generate_release_notes("1.0.0", [])
        assert "## Changes" in result
        assert "1.0.0" in result

    def test_multiple_changes(self):
        changes = [f"Change {i}" for i in range(5)]
        result = generate_release_notes("2.0.0", changes)
        for c in changes:
            assert f"- {c}" in result


# ---------------------------------------------------------------------------
# Workflow validation
# ---------------------------------------------------------------------------

class TestValidateWorkflow:

    def test_valid_workflow_no_issues(self):
        workflow = generate_workflow()
        issues = validate_workflow(workflow)
        assert issues == []

    def test_empty_content(self):
        issues = validate_workflow("")
        assert any("empty" in i.lower() for i in issues)

    def test_whitespace_only(self):
        issues = validate_workflow("   \n  \n  ")
        assert any("empty" in i.lower() for i in issues)

    def test_missing_name(self):
        content = "on:\n  push:\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4"
        issues = validate_workflow(content)
        assert any("name" in i for i in issues)

    def test_missing_on(self):
        content = "name: Build\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4"
        issues = validate_workflow(content)
        assert any("on" in i for i in issues)

    def test_missing_jobs(self):
        content = "name: Build\non:\n  push:\n"
        issues = validate_workflow(content)
        assert any("jobs" in i for i in issues)

    def test_missing_runs_on(self):
        content = "name: Build\non:\n  push:\njobs:\n  build:\n    steps:\n      - uses: actions/checkout@v4"
        issues = validate_workflow(content)
        assert any("runs-on" in i.lower() for i in issues)

    def test_missing_steps(self):
        content = "name: Build\non:\n  push:\njobs:\n  build:\n    runs-on: ubuntu-latest"
        issues = validate_workflow(content)
        assert any("steps" in i.lower() for i in issues)

    def test_missing_checkout(self):
        content = "name: Build\non:\n  push:\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hello"
        issues = validate_workflow(content)
        assert any("checkout" in i.lower() for i in issues)

    def test_returns_list(self):
        issues = validate_workflow("name: Build\non:\n  push:\njobs:\n  b:\n    runs-on: x\n    steps:\n      - uses: actions/checkout@v4")
        assert isinstance(issues, list)


# ---------------------------------------------------------------------------
# Build badge
# ---------------------------------------------------------------------------

class TestFormatBuildBadge:

    def test_returns_string(self):
        result = format_build_badge("user/repo")
        assert isinstance(result, str)

    def test_contains_repo(self):
        result = format_build_badge("fdittgen-png/squeezebox")
        assert "fdittgen-png/squeezebox" in result

    def test_contains_badge_url(self):
        result = format_build_badge("user/repo")
        assert "badge.svg" in result

    def test_markdown_image_link(self):
        result = format_build_badge("user/repo")
        assert result.startswith("[![")
        assert "](https://" in result

    def test_links_to_actions(self):
        result = format_build_badge("user/repo")
        assert "actions/workflows/build.yml" in result

    def test_different_repos(self):
        r1 = format_build_badge("a/b")
        r2 = format_build_badge("c/d")
        assert "a/b" in r1
        assert "c/d" in r2
        assert r1 != r2


# ---------------------------------------------------------------------------
# Version tag parsing
# ---------------------------------------------------------------------------

class TestParseVersionTag:

    def test_simple_version(self):
        assert parse_version_tag("v1.2.3") == (1, 2, 3)

    def test_no_prefix(self):
        assert parse_version_tag("1.2.3") == (1, 2, 3)

    def test_zero_version(self):
        assert parse_version_tag("v0.0.0") == (0, 0, 0)

    def test_large_numbers(self):
        assert parse_version_tag("v10.20.30") == (10, 20, 30)

    def test_beta_suffix(self):
        assert parse_version_tag("v1.2.3-beta") == (1, 2, 3)

    def test_rc_suffix(self):
        assert parse_version_tag("v1.2.3-rc1") == (1, 2, 3)

    def test_invalid_empty(self):
        assert parse_version_tag("") is None

    def test_invalid_no_dots(self):
        assert parse_version_tag("v123") is None

    def test_invalid_text(self):
        assert parse_version_tag("latest") is None

    def test_invalid_partial(self):
        assert parse_version_tag("v1.2") is None

    def test_single_digit(self):
        assert parse_version_tag("v1.0.0") == (1, 0, 0)

    def test_nightly_suffix(self):
        assert parse_version_tag("v2.0.0-nightly.20250101") == (2, 0, 0)
