"""CI/CD pipeline configuration manager for Squeezebox Touch firmware.

Provides workflow generation, release notes formatting, workflow validation,
and build badge utilities for GitHub Actions CI/CD.

Usage:
    python -m tools.cicd generate   --repo fdittgen-png/squeezebox
    python -m tools.cicd validate   --workflow .github/workflows/build.yml
    python -m tools.cicd badge      --repo fdittgen-png/squeezebox
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class CICDConfig:
    """Configuration for CI/CD pipeline generation."""
    repo: str = "fdittgen-png/squeezebox"
    docker_image: str = "squeezeos-build"
    cache_paths: List[str] = field(default_factory=lambda: [
        "build/sstate-cache",
        "build/downloads",
    ])
    test_command: str = "python -m pytest tests/ -v --tb=short"
    build_command: str = (
        "cd /build/sources/squeezeos && "
        "source poky/oe-init-build-env && "
        "bitbake fab4-image"
    )
    artifact_pattern: str = "output/*.bin"


DEFAULT_CONFIG = CICDConfig()


# ---------------------------------------------------------------------------
# Workflow generation
# ---------------------------------------------------------------------------

def generate_workflow(config: Optional[CICDConfig] = None) -> str:
    """Generate GitHub Actions workflow YAML content.

    Args:
        config: CI/CD configuration. Uses DEFAULT_CONFIG if not provided.

    Returns:
        Complete YAML workflow content as a string.
    """
    if config is None:
        config = DEFAULT_CONFIG

    cache_paths_yaml = "\n".join(f"            {p}" for p in config.cache_paths)

    return textwrap.dedent(f"""\
        name: Build Firmware

        on:
          push:
            branches: [main]
            tags: ["v*"]
          pull_request:
            branches: [main]

        jobs:
          test:
            name: Run Tests
            runs-on: ubuntu-latest
            steps:
              - name: Checkout
                uses: actions/checkout@v4

              - name: Set up Python
                uses: actions/setup-python@v5
                with:
                  python-version: "3.11"

              - name: Install dependencies
                run: pip install -e ".[dev]"

              - name: Run pytest
                run: {config.test_command}

          build:
            name: Build Firmware
            runs-on: ubuntu-latest
            needs: test
            steps:
              - name: Checkout
                uses: actions/checkout@v4

              - name: Cache BitBake
                uses: actions/cache@v4
                with:
                  path: |
        {cache_paths_yaml}
                  key: ${{{{ runner.os }}}}-bitbake-${{{{ hashFiles('build/Dockerfile') }}}}
                  restore-keys: |
                    ${{{{ runner.os }}}}-bitbake-

              - name: Build Docker image
                run: docker build -t {config.docker_image} build/

              - name: Run BitBake build
                run: |
                  docker run --rm \\
                    -v ${{{{ github.workspace }}}}/sources:/build/sources \\
                    -v ${{{{ github.workspace }}}}/output:/build/output \\
                    {config.docker_image} \\
                    /bin/bash -c "{config.build_command}"

              - name: Upload firmware artifact
                uses: actions/upload-artifact@v4
                with:
                  name: firmware
                  path: {config.artifact_pattern}

          release:
            name: Create Release
            runs-on: ubuntu-latest
            needs: build
            if: startsWith(github.ref, 'refs/tags/v')
            permissions:
              contents: write
            steps:
              - name: Checkout
                uses: actions/checkout@v4

              - name: Download firmware artifact
                uses: actions/download-artifact@v4
                with:
                  name: firmware
                  path: output/

              - name: Create GitHub Release
                uses: softprops/action-gh-release@v2
                with:
                  files: {config.artifact_pattern}
                  generate_release_notes: true
    """)


# ---------------------------------------------------------------------------
# Release notes
# ---------------------------------------------------------------------------

def generate_release_notes(version: str, changes: List[str]) -> str:
    """Generate markdown release notes for a firmware version.

    Args:
        version: Version string (e.g., "1.2.3").
        changes: List of change descriptions.

    Returns:
        Markdown-formatted release notes.
    """
    lines = [
        f"# Squeezebox Touch Firmware {version}",
        "",
        "## Changes",
        "",
    ]
    for change in changes:
        lines.append(f"- {change}")

    lines.extend([
        "",
        "## Installation",
        "",
        "1. Download the `.bin` file from the assets below",
        "2. Place it on a FAT32-formatted SD card or USB drive",
        "3. Insert into Squeezebox Touch and reboot",
        "4. The update will be applied automatically",
        "",
        "## Checksums",
        "",
        "See the `checksums.txt` file in the release assets.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Workflow validation
# ---------------------------------------------------------------------------

_REQUIRED_FIELDS = ["name", "on", "jobs"]
_REQUIRED_JOB_FIELDS = ["runs-on", "steps"]


def validate_workflow(yaml_content: str) -> List[str]:
    """Validate a GitHub Actions workflow YAML content for common issues.

    This performs text-based validation without requiring a YAML parser.

    Args:
        yaml_content: The workflow YAML content string.

    Returns:
        List of issue descriptions. Empty list means no issues found.
    """
    issues: List[str] = []

    if not yaml_content or not yaml_content.strip():
        issues.append("Workflow content is empty")
        return issues

    for field_name in _REQUIRED_FIELDS:
        # Check for top-level field (no leading whitespace)
        pattern = rf"^{field_name}\s*:"
        if not re.search(pattern, yaml_content, re.MULTILINE):
            issues.append(f"Missing required top-level field: {field_name}")

    if "jobs:" in yaml_content:
        # Check that at least one job has runs-on
        if "runs-on:" not in yaml_content:
            issues.append("No job defines 'runs-on'")
        if "steps:" not in yaml_content:
            issues.append("No job defines 'steps'")

    if "uses: actions/checkout" not in yaml_content:
        issues.append("No checkout step found")

    return issues


# ---------------------------------------------------------------------------
# Badge formatting
# ---------------------------------------------------------------------------

def format_build_badge(repo: str) -> str:
    """Generate a markdown build status badge for GitHub Actions.

    Args:
        repo: GitHub repository in "owner/name" format.

    Returns:
        Markdown image link for the build badge.
    """
    return (
        f"[![Build Status](https://github.com/{repo}/actions/workflows/"
        f"build.yml/badge.svg)](https://github.com/{repo}/actions/workflows/build.yml)"
    )


# ---------------------------------------------------------------------------
# Version tag parsing
# ---------------------------------------------------------------------------

def parse_version_tag(tag: str) -> Optional[Tuple[int, int, int]]:
    """Parse a version tag into (major, minor, patch) tuple.

    Supports formats: v1.2.3, 1.2.3, v1.2.3-beta, v1.2.3-rc1, etc.
    The optional suffix after a hyphen is ignored.

    Args:
        tag: Version tag string.

    Returns:
        Tuple of (major, minor, patch) or None if tag is invalid.
    """
    match = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", tag)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))
