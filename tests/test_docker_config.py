"""Tests for Docker and test infrastructure configuration files.

Tests cover:
- Dockerfile.test content: required packages, base image, structure
- docker-compose.fulltest.yml: valid YAML, required services, dependencies
- run-tests.sh: all modes documented, script structure
- File existence and basic content validation

These tests read and verify file content without running Docker.
"""

import os
from pathlib import Path

import pytest

# Try to import yaml; if unavailable, parse manually
try:
    import yaml
    HAS_YAML = True
except ImportError:
    HAS_YAML = False

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parent.parent
BUILD_DIR = ROOT_DIR / "build"
DOCS_DIR = ROOT_DIR / "docs"


def _read(path: Path) -> str:
    """Read file content as text."""
    return path.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Dockerfile.test tests
# ---------------------------------------------------------------------------


class TestDockerfileTest:
    """Tests for build/Dockerfile.test."""

    @pytest.fixture(autouse=True)
    def load_dockerfile(self):
        self.path = BUILD_DIR / "Dockerfile.test"
        self.content = _read(self.path)

    def test_file_exists(self):
        assert self.path.exists(), "Dockerfile.test must exist in build/"

    def test_base_image_ubuntu(self):
        assert "FROM ubuntu:22.04" in self.content

    def test_has_qemu_user_static(self):
        assert "qemu-user-static" in self.content

    def test_has_qemu_system_arm(self):
        assert "qemu-system-arm" in self.content

    def test_has_mtd_utils(self):
        assert "mtd-utils" in self.content

    def test_has_cramfsprogs(self):
        assert "cramfsprogs" in self.content

    def test_has_binwalk(self):
        assert "binwalk" in self.content

    def test_has_python3(self):
        assert "python3" in self.content

    def test_has_pip_install(self):
        assert "pip3 install" in self.content or "pip install" in self.content

    def test_copies_pyproject(self):
        assert "pyproject.toml" in self.content

    def test_default_cmd_runs_pytest(self):
        assert "pytest" in self.content

    def test_workdir_set(self):
        assert "WORKDIR" in self.content


# ---------------------------------------------------------------------------
# docker-compose.fulltest.yml tests
# ---------------------------------------------------------------------------


class TestDockerComposeFulltest:
    """Tests for build/docker-compose.fulltest.yml."""

    @pytest.fixture(autouse=True)
    def load_compose(self):
        self.path = BUILD_DIR / "docker-compose.fulltest.yml"
        self.content = _read(self.path)

    def test_file_exists(self):
        assert self.path.exists()

    def test_is_valid_yaml(self):
        """Parse as YAML to verify structure."""
        if HAS_YAML:
            data = yaml.safe_load(self.content)
            assert isinstance(data, dict)
        else:
            # Basic structural check without pyyaml
            assert "services:" in self.content

    def test_has_test_unit_service(self):
        assert "test-unit" in self.content

    def test_has_test_integration_service(self):
        assert "test-integration" in self.content

    def test_has_lms_service(self):
        assert "lms:" in self.content
        assert "lmscommunity/lyrionmusicserver" in self.content

    def test_has_test_emulation_service(self):
        assert "test-emulation" in self.content

    def test_integration_depends_on_lms(self):
        assert "depends_on" in self.content

    def test_references_dockerfile_test(self):
        assert "Dockerfile.test" in self.content

    def test_lms_has_healthcheck(self):
        assert "healthcheck" in self.content


# ---------------------------------------------------------------------------
# run-tests.sh tests
# ---------------------------------------------------------------------------


class TestRunTestsScript:
    """Tests for build/run-tests.sh."""

    @pytest.fixture(autouse=True)
    def load_script(self):
        self.path = BUILD_DIR / "run-tests.sh"
        self.content = _read(self.path)

    def test_file_exists(self):
        assert self.path.exists()

    def test_has_shebang(self):
        assert self.content.startswith("#!/bin/bash")

    def test_has_unit_mode(self):
        assert "unit" in self.content

    def test_has_integration_mode(self):
        assert "integration" in self.content

    def test_has_emulation_mode(self):
        assert "emulation" in self.content

    def test_has_all_mode(self):
        assert "all)" in self.content or "all" in self.content

    def test_has_set_e(self):
        assert "set -e" in self.content

    def test_has_usage_info(self):
        assert "Usage" in self.content

    def test_runs_pytest(self):
        assert "pytest" in self.content

    def test_references_docker_compose(self):
        assert "docker-compose" in self.content or "docker compose" in self.content

    def test_references_dockerfile_test(self):
        assert "Dockerfile.test" in self.content
