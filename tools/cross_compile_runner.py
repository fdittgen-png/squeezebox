"""Cross-compilation orchestrator for Squeezebox Touch third-party packages.

Provides a Python-level build driver that clones sources, runs autotools
or cmake cross-compilation, strips binaries, and verifies the output.

Addresses GitHub issues #57 (shairport-sync), #58 (snapclient),
#59 (gmrender-resurrect).
"""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from tools.toolchain import DEFAULT_TOOLCHAIN, ToolchainConfig, get_env_vars
from tools.qemu_runner import inspect_binary


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class CrossCompileResult:
    """Result of cross-compiling a single package."""
    package_name: str
    success: bool
    binary_path: str = ""
    binary_size_kb: float = 0.0
    stripped_size_kb: float = 0.0
    duration_seconds: float = 0.0
    dependencies_built: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


@dataclass
class CompileRecipe:
    """Recipe describing how to cross-compile a package."""
    name: str
    repo_url: str
    branch: str = "master"
    build_system: str = "autotools"  # "autotools" or "cmake"
    configure_args: List[str] = field(default_factory=list)
    make_args: List[str] = field(default_factory=list)
    strip_binary: bool = True
    output_binary: str = ""
    init_script_template: str = ""


# ---------------------------------------------------------------------------
# Recipe registry
# ---------------------------------------------------------------------------

RECIPES: Dict[str, CompileRecipe] = {
    "shairport-sync": CompileRecipe(
        name="shairport-sync",
        repo_url="https://github.com/mikebrady/shairport-sync",
        branch="master",
        build_system="autotools",
        configure_args=["--with-alsa", "--with-avahi", "--with-ssl=openssl"],
        output_binary="shairport-sync",
        init_script_template=(
            "#!/bin/sh\n"
            "# shairport-sync init script\n"
            "DAEMON=/usr/bin/shairport-sync\n"
            'case "$1" in\n'
            "  start) $DAEMON -d ;;\n"
            "  stop) killall shairport-sync ;;\n"
            "esac\n"
        ),
    ),
    "snapclient": CompileRecipe(
        name="snapclient",
        repo_url="https://github.com/badaix/snapcast",
        branch="master",
        build_system="cmake",
        configure_args=["-DBUILD_SERVER=OFF", "-DBUILD_WITH_AVAHI=ON"],
        output_binary="snapclient",
        init_script_template=(
            "#!/bin/sh\n"
            "# snapclient init script\n"
            "DAEMON=/usr/bin/snapclient\n"
            'case "$1" in\n'
            "  start) $DAEMON -d ;;\n"
            "  stop) killall snapclient ;;\n"
            "esac\n"
        ),
    ),
    "gmrender-resurrect": CompileRecipe(
        name="gmrender-resurrect",
        repo_url="https://github.com/hzeller/gmrender-resurrect",
        branch="master",
        build_system="autotools",
        configure_args=[],
        output_binary="gmrender",
        init_script_template=(
            "#!/bin/sh\n"
            "# gmrender init script\n"
            "DAEMON=/usr/bin/gmrender\n"
            'case "$1" in\n'
            "  start) $DAEMON -d ;;\n"
            "  stop) killall gmrender ;;\n"
            "esac\n"
        ),
    ),
}


# ---------------------------------------------------------------------------
# Source management
# ---------------------------------------------------------------------------

def clone_source(recipe: CompileRecipe, work_dir: str) -> bool:
    """Clone the source repository for a recipe.

    Args:
        recipe: The compile recipe with repo information.
        work_dir: Working directory for the clone.

    Returns:
        True if clone succeeded, False otherwise.
    """
    dest = os.path.join(work_dir, recipe.name)

    if os.path.isdir(dest):
        return True

    try:
        subprocess.run(
            [
                "git", "clone",
                "--branch", recipe.branch,
                "--depth", "1",
                recipe.repo_url,
                dest,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=120,
        )
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return False


# ---------------------------------------------------------------------------
# Autotools build
# ---------------------------------------------------------------------------

def run_autotools_build(
    recipe: CompileRecipe,
    toolchain_config: ToolchainConfig,
    work_dir: str,
) -> CrossCompileResult:
    """Run an autotools-based cross-compilation.

    Executes: autogen.sh / autoreconf -> configure -> make

    Args:
        recipe: Compile recipe.
        toolchain_config: Toolchain configuration.
        work_dir: Working directory containing the cloned source.

    Returns:
        CrossCompileResult with build outcome.
    """
    start = time.monotonic()
    src_dir = os.path.join(work_dir, recipe.name)
    env = get_env_vars(toolchain_config)
    errors: List[str] = []

    host = toolchain_config.prefix.rstrip("-")

    # Step 1: autogen.sh or autoreconf
    autogen = os.path.join(src_dir, "autogen.sh")
    if os.path.isfile(autogen):
        cmd = ["sh", autogen]
    else:
        cmd = ["autoreconf", "-i", "-f"]

    try:
        subprocess.run(
            cmd, cwd=src_dir, capture_output=True, text=True,
            check=True, timeout=120, env={**os.environ, **env},
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        errors.append(f"autogen/autoreconf failed: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Step 2: configure
    configure_cmd = [
        "./configure",
        f"--host={host}",
        "--prefix=/usr",
    ] + recipe.configure_args

    try:
        subprocess.run(
            configure_cmd, cwd=src_dir, capture_output=True, text=True,
            check=True, timeout=120, env={**os.environ, **env},
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        errors.append(f"configure failed: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Step 3: make
    make_cmd = ["make"] + recipe.make_args

    try:
        subprocess.run(
            make_cmd, cwd=src_dir, capture_output=True, text=True,
            check=True, timeout=600, env={**os.environ, **env},
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        errors.append(f"make failed: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Locate output binary
    binary_path = os.path.join(src_dir, recipe.output_binary)
    binary_size_kb = 0.0
    stripped_size_kb = 0.0

    if os.path.isfile(binary_path):
        binary_size_kb = os.path.getsize(binary_path) / 1024.0

        if recipe.strip_binary:
            orig, stripped = strip_binary(binary_path, toolchain_config)
            binary_size_kb = orig
            stripped_size_kb = stripped
    else:
        errors.append(f"Output binary not found: {binary_path}")

    duration = time.monotonic() - start
    return CrossCompileResult(
        package_name=recipe.name,
        success=len(errors) == 0,
        binary_path=binary_path,
        binary_size_kb=binary_size_kb,
        stripped_size_kb=stripped_size_kb,
        duration_seconds=duration,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# CMake build
# ---------------------------------------------------------------------------

def generate_cmake_toolchain_file(toolchain_config: ToolchainConfig) -> str:
    """Generate CMake toolchain file content for ARM cross-compilation.

    Args:
        toolchain_config: Toolchain configuration.

    Returns:
        CMake toolchain file content as a string.
    """
    env = get_env_vars(toolchain_config)

    return (
        "# Auto-generated CMake toolchain for Squeezebox Touch\n"
        "set(CMAKE_SYSTEM_NAME Linux)\n"
        "set(CMAKE_SYSTEM_PROCESSOR arm)\n"
        "\n"
        f"set(CMAKE_SYSROOT {toolchain_config.sysroot})\n"
        "\n"
        f"set(CMAKE_C_COMPILER {env['CC']})\n"
        f"set(CMAKE_CXX_COMPILER {env['CXX']})\n"
        f"set(CMAKE_AR {env['AR']})\n"
        f"set(CMAKE_RANLIB {env['RANLIB']})\n"
        f"set(CMAKE_STRIP {env['STRIP']})\n"
        "\n"
        f'set(CMAKE_C_FLAGS "{toolchain_config.arch_flags}" CACHE STRING "" FORCE)\n'
        f'set(CMAKE_CXX_FLAGS "{toolchain_config.arch_flags}" CACHE STRING "" FORCE)\n'
        "\n"
        f"set(CMAKE_FIND_ROOT_PATH {toolchain_config.sysroot})\n"
        "set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)\n"
        "set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)\n"
        "set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)\n"
        "set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)\n"
    )


def run_cmake_build(
    recipe: CompileRecipe,
    toolchain_config: ToolchainConfig,
    work_dir: str,
) -> CrossCompileResult:
    """Run a CMake-based cross-compilation.

    Creates a toolchain file, runs cmake, then make.

    Args:
        recipe: Compile recipe.
        toolchain_config: Toolchain configuration.
        work_dir: Working directory containing the cloned source.

    Returns:
        CrossCompileResult with build outcome.
    """
    start = time.monotonic()
    src_dir = os.path.join(work_dir, recipe.name)
    errors: List[str] = []

    # Write toolchain file
    toolchain_file = os.path.join(work_dir, f"{recipe.name}-toolchain.cmake")
    toolchain_content = generate_cmake_toolchain_file(toolchain_config)

    try:
        with open(toolchain_file, "w") as fh:
            fh.write(toolchain_content)
    except OSError as exc:
        errors.append(f"Failed to write toolchain file: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Create build directory
    build_dir = os.path.join(src_dir, "build")
    os.makedirs(build_dir, exist_ok=True)

    # Step 1: cmake
    cmake_cmd = [
        "cmake",
        f"-DCMAKE_TOOLCHAIN_FILE={toolchain_file}",
        "-DCMAKE_INSTALL_PREFIX=/usr",
    ] + recipe.configure_args + [".."]

    try:
        subprocess.run(
            cmake_cmd, cwd=build_dir, capture_output=True, text=True,
            check=True, timeout=120,
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        errors.append(f"cmake failed: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Step 2: make
    make_cmd = ["make"] + recipe.make_args

    try:
        subprocess.run(
            make_cmd, cwd=build_dir, capture_output=True, text=True,
            check=True, timeout=600,
        )
    except (subprocess.CalledProcessError, OSError) as exc:
        errors.append(f"make failed: {exc}")
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            duration_seconds=time.monotonic() - start,
            errors=errors,
        )

    # Locate output binary
    binary_path = os.path.join(build_dir, "bin", recipe.output_binary)
    if not os.path.isfile(binary_path):
        # Try directly in build dir
        binary_path = os.path.join(build_dir, recipe.output_binary)

    binary_size_kb = 0.0
    stripped_size_kb = 0.0

    if os.path.isfile(binary_path):
        binary_size_kb = os.path.getsize(binary_path) / 1024.0

        if recipe.strip_binary:
            orig, stripped = strip_binary(binary_path, toolchain_config)
            binary_size_kb = orig
            stripped_size_kb = stripped
    else:
        errors.append(f"Output binary not found: {binary_path}")

    duration = time.monotonic() - start
    return CrossCompileResult(
        package_name=recipe.name,
        success=len(errors) == 0,
        binary_path=binary_path,
        binary_size_kb=binary_size_kb,
        stripped_size_kb=stripped_size_kb,
        duration_seconds=duration,
        errors=errors,
    )


# ---------------------------------------------------------------------------
# Binary stripping
# ---------------------------------------------------------------------------

def strip_binary(
    binary_path: str,
    toolchain_config: ToolchainConfig,
) -> tuple[float, float]:
    """Strip debug symbols from a binary.

    Args:
        binary_path: Path to the binary to strip.
        toolchain_config: Toolchain config (for the strip tool path).

    Returns:
        Tuple of (original_size_kb, stripped_size_kb).
    """
    env = get_env_vars(toolchain_config)
    strip_tool = env["STRIP"]

    original_size = os.path.getsize(binary_path) / 1024.0

    try:
        subprocess.run(
            [strip_tool, binary_path],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    except (subprocess.CalledProcessError, OSError):
        return (original_size, original_size)

    stripped_size = os.path.getsize(binary_path) / 1024.0
    return (original_size, stripped_size)


# ---------------------------------------------------------------------------
# Binary verification
# ---------------------------------------------------------------------------

def verify_binary(binary_path: str) -> Dict[str, object]:
    """Verify a cross-compiled binary using qemu_runner.inspect_binary.

    Args:
        binary_path: Path to the ARM binary.

    Returns:
        Dictionary with binary inspection results.
    """
    return inspect_binary(binary_path)


# ---------------------------------------------------------------------------
# Build dispatching
# ---------------------------------------------------------------------------

def build_package(
    recipe: CompileRecipe,
    toolchain_config: ToolchainConfig,
    work_dir: str,
) -> CrossCompileResult:
    """Build a package by dispatching to the appropriate build system.

    Args:
        recipe: Compile recipe.
        toolchain_config: Toolchain configuration.
        work_dir: Working directory.

    Returns:
        CrossCompileResult with build outcome.
    """
    # Clone source first
    if not clone_source(recipe, work_dir):
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            errors=[f"Failed to clone {recipe.repo_url}"],
        )

    if recipe.build_system == "autotools":
        return run_autotools_build(recipe, toolchain_config, work_dir)
    elif recipe.build_system == "cmake":
        return run_cmake_build(recipe, toolchain_config, work_dir)
    else:
        return CrossCompileResult(
            package_name=recipe.name,
            success=False,
            errors=[f"Unknown build system: {recipe.build_system}"],
        )


def build_all(
    recipes: Dict[str, CompileRecipe],
    toolchain_config: ToolchainConfig,
    work_dir: str,
) -> List[CrossCompileResult]:
    """Build all packages in the recipe registry.

    Args:
        recipes: Dictionary of recipe name to CompileRecipe.
        toolchain_config: Toolchain configuration.
        work_dir: Working directory.

    Returns:
        List of CrossCompileResult, one per package.
    """
    results: List[CrossCompileResult] = []
    for name, recipe in recipes.items():
        result = build_package(recipe, toolchain_config, work_dir)
        results.append(result)
    return results


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_build_results(results: List[CrossCompileResult]) -> str:
    """Format build results as a human-readable table.

    Args:
        results: List of CrossCompileResult from build_all.

    Returns:
        Formatted table string with sizes, times, and pass/fail status.
    """
    header = (
        f"{'Package':<22} {'Status':<8} {'Size (KB)':<12} "
        f"{'Stripped (KB)':<14} {'Time (s)':<10} {'Errors':<30}"
    )
    separator = "-" * len(header)

    lines = [
        "Cross-Compilation Build Results",
        "=" * len(header),
        header,
        separator,
    ]

    passed = 0
    failed = 0

    for r in results:
        status = "PASS" if r.success else "FAIL"
        if r.success:
            passed += 1
        else:
            failed += 1

        error_str = "; ".join(r.errors[:2]) if r.errors else ""
        if len(error_str) > 28:
            error_str = error_str[:25] + "..."

        lines.append(
            f"{r.package_name:<22} {status:<8} {r.binary_size_kb:<12.1f} "
            f"{r.stripped_size_kb:<14.1f} {r.duration_seconds:<10.2f} {error_str:<30}"
        )

    lines.append(separator)
    lines.append(f"Total: {len(results)} packages, {passed} passed, {failed} failed")

    return "\n".join(lines)
