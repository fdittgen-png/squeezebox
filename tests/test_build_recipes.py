"""Tests for build recipe shell scripts and cross-compile.sh.

Tests cover:
- Each .sh recipe file exists
- Recipes contain correct repo URLs
- Recipes contain configure flags
- cross-compile.sh has all package options
"""

import os

import pytest

# Base directory for the project
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_DIR = os.path.join(BASE_DIR, "build")
RECIPE_DIR = os.path.join(BUILD_DIR, "recipes")


# ---------------------------------------------------------------------------
# Recipe file existence
# ---------------------------------------------------------------------------

class TestRecipeFilesExist:

    def test_cross_compile_sh_exists(self):
        path = os.path.join(BUILD_DIR, "cross-compile.sh")
        assert os.path.isfile(path), f"cross-compile.sh not found at {path}"

    def test_shairport_sync_recipe_exists(self):
        path = os.path.join(RECIPE_DIR, "shairport-sync.sh")
        assert os.path.isfile(path), f"shairport-sync.sh not found"

    def test_snapclient_recipe_exists(self):
        path = os.path.join(RECIPE_DIR, "snapclient.sh")
        assert os.path.isfile(path), f"snapclient.sh not found"

    def test_gmrender_recipe_exists(self):
        path = os.path.join(RECIPE_DIR, "gmrender.sh")
        assert os.path.isfile(path), f"gmrender.sh not found"


# ---------------------------------------------------------------------------
# Recipe content: repo URLs
# ---------------------------------------------------------------------------

class TestRecipeRepoUrls:

    def _read_recipe(self, name: str) -> str:
        path = os.path.join(RECIPE_DIR, name)
        with open(path) as f:
            return f.read()

    def test_shairport_sync_repo_url(self):
        content = self._read_recipe("shairport-sync.sh")
        assert "mikebrady/shairport-sync" in content

    def test_snapclient_repo_url(self):
        content = self._read_recipe("snapclient.sh")
        assert "badaix/snapcast" in content

    def test_gmrender_repo_url(self):
        content = self._read_recipe("gmrender.sh")
        assert "hzeller/gmrender-resurrect" in content


# ---------------------------------------------------------------------------
# Recipe content: configure flags
# ---------------------------------------------------------------------------

class TestRecipeConfigureFlags:

    def _read_recipe(self, name: str) -> str:
        path = os.path.join(RECIPE_DIR, name)
        with open(path) as f:
            return f.read()

    def test_shairport_sync_has_alsa_flag(self):
        content = self._read_recipe("shairport-sync.sh")
        assert "--with-alsa" in content

    def test_shairport_sync_has_avahi_flag(self):
        content = self._read_recipe("shairport-sync.sh")
        assert "--with-avahi" in content

    def test_shairport_sync_has_ssl_flag(self):
        content = self._read_recipe("shairport-sync.sh")
        assert "--with-ssl=openssl" in content

    def test_snapclient_has_cmake_flags(self):
        content = self._read_recipe("snapclient.sh")
        assert "-DBUILD_SERVER=OFF" in content
        assert "-DBUILD_WITH_AVAHI=ON" in content

    def test_shairport_sync_has_host_flag(self):
        content = self._read_recipe("shairport-sync.sh")
        assert "--host=arm-poky-linux-gnueabi" in content

    def test_gmrender_has_host_flag(self):
        content = self._read_recipe("gmrender.sh")
        assert "--host=arm-poky-linux-gnueabi" in content


# ---------------------------------------------------------------------------
# cross-compile.sh content
# ---------------------------------------------------------------------------

class TestCrossCompileScript:

    @pytest.fixture
    def script_content(self):
        path = os.path.join(BUILD_DIR, "cross-compile.sh")
        with open(path) as f:
            return f.read()

    def test_has_shairport_sync_option(self, script_content):
        assert "shairport-sync" in script_content

    def test_has_snapclient_option(self, script_content):
        assert "snapclient" in script_content

    def test_has_gmrender_option(self, script_content):
        assert "gmrender" in script_content

    def test_has_all_option(self, script_content):
        assert "all)" in script_content

    def test_has_shebang(self, script_content):
        assert script_content.startswith("#!/bin/bash")

    def test_has_strict_mode(self, script_content):
        assert "set -euo pipefail" in script_content

    def test_has_usage_function(self, script_content):
        assert "usage" in script_content
