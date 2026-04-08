"""Tests for tools.cross_compile_runner module.

Tests cover:
- CrossCompileResult and CompileRecipe dataclasses
- RECIPES registry (all 3 packages)
- clone_source (mock git clone)
- run_autotools_build (mock subprocess: autogen, configure, make)
- run_cmake_build (mock subprocess: cmake, make)
- generate_cmake_toolchain_file content
- strip_binary (mock strip command, verify size reduction)
- verify_binary (mock file command)
- build_package dispatching (autotools vs cmake)
- build_all
- format_build_results
- Error handling (clone fail, configure fail, make fail)
"""

import os
import subprocess
from unittest import mock

import pytest

from tools.cross_compile_runner import (
    CrossCompileResult,
    CompileRecipe,
    RECIPES,
    clone_source,
    run_autotools_build,
    run_cmake_build,
    generate_cmake_toolchain_file,
    strip_binary,
    verify_binary,
    build_package,
    build_all,
    format_build_results,
)
from tools.toolchain import DEFAULT_TOOLCHAIN, ToolchainConfig


# ---------------------------------------------------------------------------
# CrossCompileResult dataclass
# ---------------------------------------------------------------------------

class TestCrossCompileResult:

    def test_create_success(self):
        r = CrossCompileResult(
            package_name="test", success=True,
            binary_path="/usr/bin/test", binary_size_kb=100.0,
            stripped_size_kb=60.0, duration_seconds=5.0,
        )
        assert r.package_name == "test"
        assert r.success is True
        assert r.binary_size_kb == 100.0
        assert r.stripped_size_kb == 60.0

    def test_create_failure(self):
        r = CrossCompileResult(
            package_name="bad", success=False,
            errors=["make failed"],
        )
        assert r.success is False
        assert "make failed" in r.errors

    def test_default_fields(self):
        r = CrossCompileResult(package_name="x", success=True)
        assert r.binary_path == ""
        assert r.binary_size_kb == 0.0
        assert r.stripped_size_kb == 0.0
        assert r.duration_seconds == 0.0
        assert r.dependencies_built == []
        assert r.errors == []

    def test_dependencies_built(self):
        r = CrossCompileResult(
            package_name="test", success=True,
            dependencies_built=["libconfig", "libpopt"],
        )
        assert len(r.dependencies_built) == 2


# ---------------------------------------------------------------------------
# CompileRecipe dataclass
# ---------------------------------------------------------------------------

class TestCompileRecipe:

    def test_create_autotools(self):
        recipe = CompileRecipe(
            name="pkg", repo_url="https://example.com/pkg",
            build_system="autotools",
            configure_args=["--with-foo"],
            output_binary="pkg",
        )
        assert recipe.build_system == "autotools"
        assert recipe.branch == "master"
        assert recipe.strip_binary is True

    def test_create_cmake(self):
        recipe = CompileRecipe(
            name="pkg", repo_url="https://example.com/pkg",
            build_system="cmake",
            configure_args=["-DFOO=ON"],
            output_binary="pkg",
        )
        assert recipe.build_system == "cmake"

    def test_default_fields(self):
        recipe = CompileRecipe(name="x", repo_url="http://x")
        assert recipe.branch == "master"
        assert recipe.build_system == "autotools"
        assert recipe.configure_args == []
        assert recipe.make_args == []
        assert recipe.strip_binary is True
        assert recipe.output_binary == ""
        assert recipe.init_script_template == ""


# ---------------------------------------------------------------------------
# RECIPES registry
# ---------------------------------------------------------------------------

class TestRecipes:

    def test_has_shairport_sync(self):
        assert "shairport-sync" in RECIPES

    def test_has_snapclient(self):
        assert "snapclient" in RECIPES

    def test_has_gmrender(self):
        assert "gmrender-resurrect" in RECIPES

    def test_shairport_sync_recipe(self):
        r = RECIPES["shairport-sync"]
        assert r.build_system == "autotools"
        assert r.repo_url == "https://github.com/mikebrady/shairport-sync"
        assert "--with-alsa" in r.configure_args
        assert "--with-avahi" in r.configure_args
        assert "--with-ssl=openssl" in r.configure_args
        assert r.output_binary == "shairport-sync"

    def test_snapclient_recipe(self):
        r = RECIPES["snapclient"]
        assert r.build_system == "cmake"
        assert r.repo_url == "https://github.com/badaix/snapcast"
        assert "-DBUILD_SERVER=OFF" in r.configure_args
        assert r.output_binary == "snapclient"

    def test_gmrender_recipe(self):
        r = RECIPES["gmrender-resurrect"]
        assert r.build_system == "autotools"
        assert r.repo_url == "https://github.com/hzeller/gmrender-resurrect"
        assert r.output_binary == "gmrender"

    def test_all_recipes_have_repo_url(self):
        for name, recipe in RECIPES.items():
            assert recipe.repo_url.startswith("https://"), f"{name} has invalid url"

    def test_all_recipes_have_output_binary(self):
        for name, recipe in RECIPES.items():
            assert recipe.output_binary, f"{name} has no output_binary"

    def test_recipe_count(self):
        assert len(RECIPES) == 3


# ---------------------------------------------------------------------------
# clone_source
# ---------------------------------------------------------------------------

class TestCloneSource:

    def test_clone_success(self, tmp_path):
        recipe = CompileRecipe(
            name="testpkg", repo_url="https://example.com/test",
            branch="main",
        )
        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            result = clone_source(recipe, str(tmp_path))
            assert result is True
            mock_run.assert_called_once()
            call_args = mock_run.call_args[0][0]
            assert "git" in call_args
            assert "clone" in call_args
            assert "--branch" in call_args
            assert "main" in call_args

    def test_clone_failure(self, tmp_path):
        recipe = CompileRecipe(
            name="testpkg", repo_url="https://example.com/test",
        )
        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.CalledProcessError(1, "git")
            result = clone_source(recipe, str(tmp_path))
            assert result is False

    def test_clone_timeout(self, tmp_path):
        recipe = CompileRecipe(
            name="testpkg", repo_url="https://example.com/test",
        )
        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.TimeoutExpired("git", 120)
            result = clone_source(recipe, str(tmp_path))
            assert result is False

    def test_clone_skipped_if_dir_exists(self, tmp_path):
        recipe = CompileRecipe(
            name="testpkg", repo_url="https://example.com/test",
        )
        # Create the directory so clone is skipped
        dest = tmp_path / "testpkg"
        dest.mkdir()
        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            result = clone_source(recipe, str(tmp_path))
            assert result is True
            mock_run.assert_not_called()


# ---------------------------------------------------------------------------
# run_autotools_build
# ---------------------------------------------------------------------------

class TestRunAutotoolsBuild:

    def _make_recipe(self):
        return CompileRecipe(
            name="testpkg",
            repo_url="https://example.com/test",
            build_system="autotools",
            configure_args=["--with-foo"],
            output_binary="testbin",
        )

    def test_autotools_success(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        # Create fake binary
        binary = src_dir / "testbin"
        binary.write_bytes(b"\x00" * 1024)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(1.0, 0.5)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            result = run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True
        assert result.package_name == "testpkg"

    def test_autotools_autogen_fail(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.CalledProcessError(1, "autoreconf")
            result = run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("autogen" in e or "autoreconf" in e for e in result.errors)

    def test_autotools_configure_fail(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()

        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return subprocess.CompletedProcess([], 0)
            raise subprocess.CalledProcessError(1, "configure")

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = side_effect
            result = run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("configure" in e for e in result.errors)

    def test_autotools_make_fail(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()

        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return subprocess.CompletedProcess([], 0)
            raise subprocess.CalledProcessError(1, "make")

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = side_effect
            result = run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("make" in e for e in result.errors)

    def test_autotools_uses_autogen_if_exists(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        autogen = src_dir / "autogen.sh"
        autogen.write_text("#!/bin/sh\n")
        binary = src_dir / "testbin"
        binary.write_bytes(b"\x00" * 1024)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(1.0, 0.5)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            result = run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True
        # First call should be sh autogen.sh
        first_call = mock_run.call_args_list[0][0][0]
        assert "sh" in first_call[0] or first_call[0] == "sh"

    def test_autotools_configure_args(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        binary = src_dir / "testbin"
        binary.write_bytes(b"\x00" * 512)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(0.5, 0.3)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            run_autotools_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        # The second call should be configure with --with-foo
        configure_call = mock_run.call_args_list[1][0][0]
        assert "--with-foo" in configure_call


# ---------------------------------------------------------------------------
# run_cmake_build
# ---------------------------------------------------------------------------

class TestRunCmakeBuild:

    def _make_recipe(self):
        return CompileRecipe(
            name="cmakepkg",
            repo_url="https://example.com/cmake",
            build_system="cmake",
            configure_args=["-DFOO=ON"],
            output_binary="cmakebin",
        )

    def test_cmake_success(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        build_dir = src_dir / "build" / "bin"
        build_dir.mkdir(parents=True)
        binary = build_dir / "cmakebin"
        binary.write_bytes(b"\x00" * 2048)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(2.0, 1.0)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            result = run_cmake_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True
        assert result.package_name == "cmakepkg"

    def test_cmake_configure_fail(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.CalledProcessError(1, "cmake")
            result = run_cmake_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("cmake" in e for e in result.errors)

    def test_cmake_make_fail(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()

        call_count = 0

        def side_effect(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return subprocess.CompletedProcess([], 0)
            raise subprocess.CalledProcessError(1, "make")

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = side_effect
            result = run_cmake_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("make" in e for e in result.errors)

    def test_cmake_configure_args_passed(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        build_dir = src_dir / "build"
        build_dir.mkdir()
        binary = build_dir / "cmakebin"
        binary.write_bytes(b"\x00" * 512)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(0.5, 0.3)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            run_cmake_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        cmake_call = mock_run.call_args_list[0][0][0]
        assert "-DFOO=ON" in cmake_call

    def test_cmake_binary_fallback_to_build_dir(self, tmp_path):
        recipe = self._make_recipe()
        src_dir = tmp_path / recipe.name
        src_dir.mkdir()
        build_dir = src_dir / "build"
        build_dir.mkdir()
        # Put binary directly in build dir, not build/bin
        binary = build_dir / "cmakebin"
        binary.write_bytes(b"\x00" * 1024)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run, \
             mock.patch("tools.cross_compile_runner.strip_binary", return_value=(1.0, 0.5)):
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            result = run_cmake_build(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True


# ---------------------------------------------------------------------------
# generate_cmake_toolchain_file
# ---------------------------------------------------------------------------

class TestGenerateCmakeToolchainFile:

    def test_contains_system_name(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert "CMAKE_SYSTEM_NAME Linux" in content

    def test_contains_system_processor(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert "CMAKE_SYSTEM_PROCESSOR arm" in content

    def test_contains_sysroot(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert DEFAULT_TOOLCHAIN.sysroot in content

    def test_contains_compilers(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert "CMAKE_C_COMPILER" in content
        assert "CMAKE_CXX_COMPILER" in content

    def test_contains_arch_flags(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert DEFAULT_TOOLCHAIN.arch_flags in content

    def test_contains_find_root_path(self):
        content = generate_cmake_toolchain_file(DEFAULT_TOOLCHAIN)
        assert "CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER" in content
        assert "CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY" in content

    def test_custom_toolchain(self):
        config = ToolchainConfig(
            sysroot="/custom/sysroot",
            prefix="custom-prefix-",
            toolchain_dir="/custom/toolchain",
        )
        content = generate_cmake_toolchain_file(config)
        assert "/custom/sysroot" in content
        assert "/custom/toolchain" in content


# ---------------------------------------------------------------------------
# strip_binary
# ---------------------------------------------------------------------------

class TestStripBinary:

    def test_strip_success(self, tmp_path):
        binary = tmp_path / "testbin"
        binary.write_bytes(b"\x00" * 2048)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            # After strip, simulate smaller file
            def strip_effect(*args, **kwargs):
                binary.write_bytes(b"\x00" * 1024)
                return subprocess.CompletedProcess([], 0)

            mock_run.side_effect = strip_effect
            orig, stripped = strip_binary(str(binary), DEFAULT_TOOLCHAIN)

        assert orig == 2.0
        assert stripped == 1.0

    def test_strip_failure_returns_same_size(self, tmp_path):
        binary = tmp_path / "testbin"
        binary.write_bytes(b"\x00" * 2048)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.side_effect = subprocess.CalledProcessError(1, "strip")
            orig, stripped = strip_binary(str(binary), DEFAULT_TOOLCHAIN)

        assert orig == 2.0
        assert stripped == 2.0

    def test_strip_uses_correct_tool(self, tmp_path):
        binary = tmp_path / "testbin"
        binary.write_bytes(b"\x00" * 1024)

        with mock.patch("tools.cross_compile_runner.subprocess.run") as mock_run:
            mock_run.return_value = subprocess.CompletedProcess([], 0)
            strip_binary(str(binary), DEFAULT_TOOLCHAIN)

        strip_cmd = mock_run.call_args[0][0]
        assert "strip" in strip_cmd[0]


# ---------------------------------------------------------------------------
# verify_binary
# ---------------------------------------------------------------------------

class TestVerifyBinary:

    def test_verify_calls_inspect(self):
        with mock.patch("tools.cross_compile_runner.inspect_binary") as mock_inspect:
            mock_inspect.return_value = {"arch": "ARM", "abi": "EABI5"}
            result = verify_binary("/path/to/bin")

        assert result["arch"] == "ARM"
        mock_inspect.assert_called_once_with("/path/to/bin")

    def test_verify_returns_dict(self):
        with mock.patch("tools.cross_compile_runner.inspect_binary") as mock_inspect:
            mock_inspect.return_value = {"arch": "ARM"}
            result = verify_binary("/path/to/bin")
            assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# build_package
# ---------------------------------------------------------------------------

class TestBuildPackage:

    def test_dispatches_autotools(self, tmp_path):
        recipe = CompileRecipe(
            name="autotest", repo_url="https://example.com/test",
            build_system="autotools", output_binary="autobin",
        )

        with mock.patch("tools.cross_compile_runner.clone_source", return_value=True), \
             mock.patch("tools.cross_compile_runner.run_autotools_build") as mock_auto:
            mock_auto.return_value = CrossCompileResult(
                package_name="autotest", success=True,
            )
            result = build_package(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True
        mock_auto.assert_called_once()

    def test_dispatches_cmake(self, tmp_path):
        recipe = CompileRecipe(
            name="cmaketest", repo_url="https://example.com/test",
            build_system="cmake", output_binary="cmakebin",
        )

        with mock.patch("tools.cross_compile_runner.clone_source", return_value=True), \
             mock.patch("tools.cross_compile_runner.run_cmake_build") as mock_cmake:
            mock_cmake.return_value = CrossCompileResult(
                package_name="cmaketest", success=True,
            )
            result = build_package(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is True
        mock_cmake.assert_called_once()

    def test_clone_failure(self, tmp_path):
        recipe = CompileRecipe(
            name="failpkg", repo_url="https://example.com/test",
        )

        with mock.patch("tools.cross_compile_runner.clone_source", return_value=False):
            result = build_package(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("clone" in e.lower() for e in result.errors)

    def test_unknown_build_system(self, tmp_path):
        recipe = CompileRecipe(
            name="unknownpkg", repo_url="https://example.com/test",
            build_system="meson",
        )

        with mock.patch("tools.cross_compile_runner.clone_source", return_value=True):
            result = build_package(recipe, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert result.success is False
        assert any("Unknown build system" in e for e in result.errors)


# ---------------------------------------------------------------------------
# build_all
# ---------------------------------------------------------------------------

class TestBuildAll:

    def test_builds_all_recipes(self, tmp_path):
        recipes = {
            "pkg1": CompileRecipe(
                name="pkg1", repo_url="https://example.com/pkg1",
                build_system="autotools", output_binary="bin1",
            ),
            "pkg2": CompileRecipe(
                name="pkg2", repo_url="https://example.com/pkg2",
                build_system="cmake", output_binary="bin2",
            ),
        }

        with mock.patch("tools.cross_compile_runner.build_package") as mock_build:
            mock_build.return_value = CrossCompileResult(
                package_name="x", success=True,
            )
            results = build_all(recipes, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert len(results) == 2
        assert mock_build.call_count == 2

    def test_empty_recipes(self, tmp_path):
        results = build_all({}, DEFAULT_TOOLCHAIN, str(tmp_path))
        assert results == []

    def test_mixed_success_failure(self, tmp_path):
        recipes = {
            "good": CompileRecipe(name="good", repo_url="https://example.com/good"),
            "bad": CompileRecipe(name="bad", repo_url="https://example.com/bad"),
        }

        call_count = 0

        def build_side_effect(recipe, tc, wd):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return CrossCompileResult(package_name="good", success=True)
            return CrossCompileResult(
                package_name="bad", success=False, errors=["failed"],
            )

        with mock.patch("tools.cross_compile_runner.build_package") as mock_build:
            mock_build.side_effect = build_side_effect
            results = build_all(recipes, DEFAULT_TOOLCHAIN, str(tmp_path))

        assert len(results) == 2
        successes = [r for r in results if r.success]
        failures = [r for r in results if not r.success]
        assert len(successes) == 1
        assert len(failures) == 1


# ---------------------------------------------------------------------------
# format_build_results
# ---------------------------------------------------------------------------

class TestFormatBuildResults:

    def test_format_empty(self):
        output = format_build_results([])
        assert "0 packages" in output
        assert "0 passed" in output

    def test_format_success(self):
        results = [
            CrossCompileResult(
                package_name="pkg1", success=True,
                binary_size_kb=100.0, stripped_size_kb=60.0,
                duration_seconds=5.5,
            ),
        ]
        output = format_build_results(results)
        assert "pkg1" in output
        assert "PASS" in output
        assert "1 passed" in output

    def test_format_failure(self):
        results = [
            CrossCompileResult(
                package_name="pkg1", success=False,
                errors=["make failed"],
            ),
        ]
        output = format_build_results(results)
        assert "FAIL" in output
        assert "1 failed" in output

    def test_format_multiple(self):
        results = [
            CrossCompileResult(
                package_name="pkg1", success=True,
                binary_size_kb=100.0, stripped_size_kb=60.0,
                duration_seconds=3.0,
            ),
            CrossCompileResult(
                package_name="pkg2", success=False,
                errors=["configure failed"],
            ),
            CrossCompileResult(
                package_name="pkg3", success=True,
                binary_size_kb=200.0, stripped_size_kb=120.0,
                duration_seconds=7.0,
            ),
        ]
        output = format_build_results(results)
        assert "3 packages" in output
        assert "2 passed" in output
        assert "1 failed" in output

    def test_format_contains_header(self):
        output = format_build_results([])
        assert "Cross-Compilation Build Results" in output

    def test_format_truncates_long_errors(self):
        results = [
            CrossCompileResult(
                package_name="pkg1", success=False,
                errors=["This is a very long error message that should be truncated"],
            ),
        ]
        output = format_build_results(results)
        assert "..." in output
