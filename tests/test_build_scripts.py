"""Tests for build shell scripts and C test program.

Tests cover:
- build/build.sh exists and has correct shebang
- build/verify-toolchain.sh exists and has correct shebang
- build/test_toolchain.c exists and contains ARM checks
- Scripts contain required subcommands and content
"""

from pathlib import Path

import pytest


PROJECT_ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = PROJECT_ROOT / "build"


# ---------------------------------------------------------------------------
# build.sh
# ---------------------------------------------------------------------------

class TestBuildSh:

    def test_exists(self):
        assert (BUILD_DIR / "build.sh").exists()

    def test_shebang(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert content.startswith("#!/bin/bash")

    def test_contains_set_euo_pipefail(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "set -euo pipefail" in content

    def test_contains_setup_subcommand(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "setup" in content

    def test_contains_build_subcommand(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "build" in content

    def test_contains_clean_subcommand(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "clean" in content

    def test_contains_verify_subcommand(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "verify" in content

    def test_contains_docker_build(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "docker build" in content

    def test_contains_bitbake(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "bitbake" in content

    def test_contains_git_clone(self):
        content = (BUILD_DIR / "build.sh").read_text()
        assert "git clone" in content


# ---------------------------------------------------------------------------
# verify-toolchain.sh
# ---------------------------------------------------------------------------

class TestVerifyToolchainSh:

    def test_exists(self):
        assert (BUILD_DIR / "verify-toolchain.sh").exists()

    def test_shebang(self):
        content = (BUILD_DIR / "verify-toolchain.sh").read_text()
        assert content.startswith("#!/bin/bash")

    def test_contains_qemu(self):
        content = (BUILD_DIR / "verify-toolchain.sh").read_text()
        assert "qemu-arm" in content

    def test_contains_file_check(self):
        content = (BUILD_DIR / "verify-toolchain.sh").read_text()
        assert "file " in content or "FILE_OUTPUT" in content

    def test_contains_pass_fail(self):
        content = (BUILD_DIR / "verify-toolchain.sh").read_text()
        assert "PASS" in content
        assert "FAIL" in content


# ---------------------------------------------------------------------------
# test_toolchain.c
# ---------------------------------------------------------------------------

class TestToolchainC:

    def test_exists(self):
        assert (BUILD_DIR / "test_toolchain.c").exists()

    def test_contains_arm_arch_check(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "__ARM_ARCH_6__" in content

    def test_contains_vfp_check(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "__VFP_FP__" in content

    def test_contains_arch_arm_output(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert 'arch: ARM' in content

    def test_contains_sizeof_ptr(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "sizeof_ptr" in content

    def test_contains_endian_check(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "endian" in content

    def test_contains_main_function(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "int main" in content

    def test_contains_arm_version_output(self):
        content = (BUILD_DIR / "test_toolchain.c").read_text()
        assert "arm_version" in content
