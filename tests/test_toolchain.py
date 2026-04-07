"""Tests for tools.toolchain module.

Tests cover:
- ToolchainConfig defaults (arch, cpu, fpu, endian, prefix)
- Environment variable generation (CC, CXX, CFLAGS, LDFLAGS)
- Environment script generation (export statements, source-able)
- Toolchain validation (sysroot, binaries existence)
- Cross-compile command generation (make, cmake)
- Human-readable toolchain info formatting
"""

from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from tools.toolchain import (
    ToolchainConfig,
    DEFAULT_TOOLCHAIN,
    get_env_vars,
    generate_env_script,
    validate_toolchain,
    cross_compile_command,
    format_toolchain_info,
)


# ---------------------------------------------------------------------------
# ToolchainConfig defaults
# ---------------------------------------------------------------------------

class TestToolchainConfig:

    def test_default_arch(self):
        config = ToolchainConfig()
        assert config.arch == "arm"

    def test_default_cpu(self):
        config = ToolchainConfig()
        assert config.cpu == "arm1136jf-s"

    def test_default_fpu(self):
        config = ToolchainConfig()
        assert config.fpu == "vfp"

    def test_default_endian(self):
        config = ToolchainConfig()
        assert config.endian == "little"

    def test_default_prefix(self):
        config = ToolchainConfig()
        assert config.prefix == "arm-poky-linux-gnueabi-"

    def test_default_sysroot(self):
        config = ToolchainConfig()
        assert "armv6" in config.sysroot

    def test_default_toolchain_matches(self):
        assert DEFAULT_TOOLCHAIN.cpu == "arm1136jf-s"
        assert DEFAULT_TOOLCHAIN.arch == "arm"

    def test_custom_config(self):
        config = ToolchainConfig(
            arch="aarch64",
            cpu="cortex-a53",
            prefix="aarch64-linux-gnu-",
        )
        assert config.arch == "aarch64"
        assert config.cpu == "cortex-a53"
        assert config.prefix == "aarch64-linux-gnu-"

    def test_default_arch_flags(self):
        config = ToolchainConfig()
        assert "armv6" in config.arch_flags
        assert "arm1136jf-s" in config.arch_flags
        assert "vfp" in config.arch_flags


# ---------------------------------------------------------------------------
# get_env_vars
# ---------------------------------------------------------------------------

class TestGetEnvVars:

    def test_cc_contains_prefix(self):
        env = get_env_vars()
        assert DEFAULT_TOOLCHAIN.prefix in env["CC"]

    def test_cxx_contains_prefix(self):
        env = get_env_vars()
        assert DEFAULT_TOOLCHAIN.prefix in env["CXX"]

    def test_ar_contains_prefix(self):
        env = get_env_vars()
        assert DEFAULT_TOOLCHAIN.prefix in env["AR"]

    def test_ranlib_contains_prefix(self):
        env = get_env_vars()
        assert DEFAULT_TOOLCHAIN.prefix in env["RANLIB"]

    def test_strip_contains_prefix(self):
        env = get_env_vars()
        assert DEFAULT_TOOLCHAIN.prefix in env["STRIP"]

    def test_cflags_contains_arch(self):
        env = get_env_vars()
        assert "armv6" in env["CFLAGS"]

    def test_cflags_contains_cpu(self):
        env = get_env_vars()
        assert "arm1136jf-s" in env["CFLAGS"]

    def test_cflags_contains_fpu(self):
        env = get_env_vars()
        assert "vfp" in env["CFLAGS"]

    def test_cflags_contains_sysroot(self):
        env = get_env_vars()
        assert "--sysroot=" in env["CFLAGS"]

    def test_cxxflags_matches_cflags_arch(self):
        env = get_env_vars()
        # CXXFLAGS should have the same arch flags
        assert "armv6" in env["CXXFLAGS"]

    def test_ldflags_contains_sysroot(self):
        env = get_env_vars()
        assert "--sysroot=" in env["LDFLAGS"]

    def test_cross_compile_var(self):
        env = get_env_vars()
        assert env["CROSS_COMPILE"] == DEFAULT_TOOLCHAIN.prefix

    def test_arch_var(self):
        env = get_env_vars()
        assert env["ARCH"] == "arm"

    def test_sysroot_var(self):
        env = get_env_vars()
        assert env["SYSROOT"] == DEFAULT_TOOLCHAIN.sysroot

    def test_pkg_config_sysroot(self):
        env = get_env_vars()
        assert env["PKG_CONFIG_SYSROOT_DIR"] == DEFAULT_TOOLCHAIN.sysroot

    def test_custom_config(self):
        config = ToolchainConfig(
            prefix="custom-",
            toolchain_dir="/custom/bin",
            sysroot="/custom/sysroot",
            arch_flags="-march=custom",
        )
        env = get_env_vars(config)
        assert "custom-" in env["CC"]
        assert "/custom/bin" in env["CC"]
        assert "-march=custom" in env["CFLAGS"]
        assert "/custom/sysroot" in env["LDFLAGS"]

    def test_none_uses_default(self):
        env = get_env_vars(None)
        assert DEFAULT_TOOLCHAIN.prefix in env["CC"]

    def test_all_tool_vars_present(self):
        env = get_env_vars()
        expected = {"CC", "CXX", "AR", "AS", "LD", "NM", "RANLIB",
                    "STRIP", "OBJCOPY", "OBJDUMP"}
        assert expected.issubset(set(env.keys()))


# ---------------------------------------------------------------------------
# generate_env_script
# ---------------------------------------------------------------------------

class TestGenerateEnvScript:

    def test_contains_shebang(self):
        script = generate_env_script()
        assert script.startswith("#!/bin/bash")

    def test_contains_export(self):
        script = generate_env_script()
        assert "export CC=" in script
        assert "export CXX=" in script

    def test_contains_all_env_vars(self):
        script = generate_env_script()
        env = get_env_vars()
        for name in env:
            assert f"export {name}=" in script

    def test_contains_path_addition(self):
        script = generate_env_script()
        assert "PATH=" in script

    def test_sourceable_format(self):
        """Script should be source-able (no syntax errors in key lines)."""
        script = generate_env_script()
        for line in script.split("\n"):
            stripped = line.strip()
            if stripped.startswith("export "):
                # Should be export NAME="value"
                assert "=" in stripped

    def test_contains_cpu_info(self):
        script = generate_env_script()
        assert "arm1136jf-s" in script

    def test_contains_prefix_info(self):
        script = generate_env_script()
        assert DEFAULT_TOOLCHAIN.prefix in script

    def test_custom_config(self):
        config = ToolchainConfig(
            cpu="cortex-a7",
            prefix="arm-custom-",
            toolchain_dir="/custom/bin",
        )
        script = generate_env_script(config)
        assert "cortex-a7" in script
        assert "arm-custom-" in script
        assert "/custom/bin" in script

    def test_none_uses_default(self):
        script = generate_env_script(None)
        assert "arm1136jf-s" in script

    def test_ends_with_newline(self):
        script = generate_env_script()
        assert script.endswith("\n")


# ---------------------------------------------------------------------------
# validate_toolchain
# ---------------------------------------------------------------------------

class TestValidateToolchain:

    def test_missing_sysroot(self, tmp_path):
        config = ToolchainConfig(
            sysroot=str(tmp_path / "nonexistent"),
            toolchain_dir=str(tmp_path / "nonexistent-bin"),
        )
        issues = validate_toolchain(config)
        assert any("Sysroot" in i or "sysroot" in i for i in issues)

    def test_missing_toolchain_dir(self, tmp_path):
        config = ToolchainConfig(
            sysroot=str(tmp_path),  # exists
            toolchain_dir=str(tmp_path / "nonexistent-bin"),
        )
        issues = validate_toolchain(config)
        assert any("Toolchain directory" in i or "toolchain" in i.lower() for i in issues)

    def test_missing_binaries(self, tmp_path):
        toolchain_dir = tmp_path / "bin"
        toolchain_dir.mkdir()
        config = ToolchainConfig(
            sysroot=str(tmp_path),
            toolchain_dir=str(toolchain_dir),
        )
        issues = validate_toolchain(config)
        assert any("binary" in i.lower() or "gcc" in i.lower() for i in issues)

    def test_all_present(self, tmp_path):
        toolchain_dir = tmp_path / "bin"
        toolchain_dir.mkdir()
        sysroot = tmp_path / "sysroot"
        sysroot.mkdir()
        prefix = "arm-poky-linux-gnueabi-"
        for tool in ["gcc", "g++", "ar", "ld", "strip"]:
            (toolchain_dir / f"{prefix}{tool}").touch()

        config = ToolchainConfig(
            sysroot=str(sysroot),
            toolchain_dir=str(toolchain_dir),
            prefix=prefix,
        )
        issues = validate_toolchain(config)
        assert issues == []

    def test_none_uses_default(self):
        # Default paths won't exist on test machine
        issues = validate_toolchain(None)
        assert len(issues) > 0  # Should report missing sysroot/toolchain

    def test_partial_binaries(self, tmp_path):
        toolchain_dir = tmp_path / "bin"
        toolchain_dir.mkdir()
        sysroot = tmp_path / "sysroot"
        sysroot.mkdir()
        prefix = "arm-poky-linux-gnueabi-"
        # Only create gcc, not the others
        (toolchain_dir / f"{prefix}gcc").touch()

        config = ToolchainConfig(
            sysroot=str(sysroot),
            toolchain_dir=str(toolchain_dir),
            prefix=prefix,
        )
        issues = validate_toolchain(config)
        # Should report missing g++, ar, ld, strip
        assert len(issues) >= 4


# ---------------------------------------------------------------------------
# cross_compile_command
# ---------------------------------------------------------------------------

class TestCrossCompileCommand:

    def test_make_default(self):
        cmd = cross_compile_command()
        assert "make" in cmd
        assert "CROSS_COMPILE=" in cmd

    def test_make_contains_cc(self):
        cmd = cross_compile_command()
        assert "CC=" in cmd

    def test_make_contains_cflags(self):
        cmd = cross_compile_command()
        assert "CFLAGS=" in cmd

    def test_make_contains_ldflags(self):
        cmd = cross_compile_command()
        assert "LDFLAGS=" in cmd

    def test_make_custom_source_dir(self):
        cmd = cross_compile_command(source_dir="/src/myproject")
        assert "/src/myproject" in cmd

    def test_make_custom_target(self):
        cmd = cross_compile_command(target="install")
        assert "install" in cmd

    def test_cmake_build_system(self):
        cmd = cross_compile_command(build_system="cmake")
        assert "cmake" in cmd
        assert "CMAKE_C_COMPILER" in cmd
        assert "CMAKE_CXX_COMPILER" in cmd

    def test_cmake_contains_sysroot(self):
        cmd = cross_compile_command(build_system="cmake")
        assert "CMAKE_SYSROOT" in cmd

    def test_cmake_contains_flags(self):
        cmd = cross_compile_command(build_system="cmake")
        assert "CMAKE_C_FLAGS" in cmd
        assert "CMAKE_CXX_FLAGS" in cmd

    def test_cmake_mkdir_build(self):
        cmd = cross_compile_command(build_system="cmake")
        assert "mkdir -p build" in cmd

    def test_custom_config(self):
        config = ToolchainConfig(prefix="custom-")
        cmd = cross_compile_command(config)
        assert "custom-" in cmd

    def test_none_uses_default(self):
        cmd = cross_compile_command(None)
        assert DEFAULT_TOOLCHAIN.prefix in cmd


# ---------------------------------------------------------------------------
# format_toolchain_info
# ---------------------------------------------------------------------------

class TestFormatToolchainInfo:

    def test_contains_header(self):
        output = format_toolchain_info()
        assert "Cross-Compilation Toolchain Summary" in output

    def test_contains_cpu(self):
        output = format_toolchain_info()
        assert "arm1136jf-s" in output

    def test_contains_arch(self):
        output = format_toolchain_info()
        assert "ARMv6" in output

    def test_contains_fpu(self):
        output = format_toolchain_info()
        assert "vfp" in output

    def test_contains_endian(self):
        output = format_toolchain_info()
        assert "little" in output

    def test_contains_prefix(self):
        output = format_toolchain_info()
        assert DEFAULT_TOOLCHAIN.prefix in output

    def test_contains_sysroot(self):
        output = format_toolchain_info()
        assert DEFAULT_TOOLCHAIN.sysroot in output

    def test_contains_cflags(self):
        output = format_toolchain_info()
        assert "CFLAGS" in output

    def test_contains_ldflags(self):
        output = format_toolchain_info()
        assert "LDFLAGS" in output

    def test_contains_cc_path(self):
        output = format_toolchain_info()
        assert "CC:" in output

    def test_contains_separator(self):
        output = format_toolchain_info()
        assert "=" * 10 in output

    def test_custom_config(self):
        config = ToolchainConfig(
            cpu="cortex-a7",
            prefix="arm-custom-",
            sysroot="/custom/sysroot",
        )
        output = format_toolchain_info(config)
        assert "cortex-a7" in output
        assert "arm-custom-" in output
        assert "/custom/sysroot" in output

    def test_none_uses_default(self):
        output = format_toolchain_info(None)
        assert "arm1136jf-s" in output
