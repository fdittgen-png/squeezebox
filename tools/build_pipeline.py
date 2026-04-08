"""End-to-end firmware build pipeline for Squeezebox Touch.

Orchestrates Docker-based cross-compilation, BitBake builds, firmware
packaging, and toolchain verification.

Addresses GitHub issues:
  #56: End-to-end firmware build pipeline: Docker -> BitBake -> .bin
  #79: Toolchain verification: Test ARM cross-compiler produces runnable binaries

Usage:
    python -m tools.build_pipeline run     --work-dir ./work
    python -m tools.build_pipeline verify  --work-dir ./work
    python -m tools.build_pipeline report  --work-dir ./work
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Dict, List, Optional


from tools.build_env import BuildConfig, DEFAULT_CONFIG
from tools.toolchain import ToolchainConfig, DEFAULT_TOOLCHAIN, get_env_vars
from tools.qemu_runner import QEMUConfig


# ---------------------------------------------------------------------------
# Enums and data classes
# ---------------------------------------------------------------------------

class BuildStage(Enum):
    """Stages in the firmware build pipeline."""
    SETUP = "setup"
    CLONE = "clone"
    DOCKER_BUILD = "docker_build"
    BITBAKE = "bitbake"
    PACKAGE = "package"
    VERIFY = "verify"
    CLEAN = "clean"


@dataclass
class BuildStatus:
    """Result of a single build stage."""
    stage: BuildStage
    success: bool
    duration_seconds: float
    output: str
    error: Optional[str] = None


@dataclass
class ToolchainTest:
    """Definition of a single toolchain verification test."""
    name: str
    source_code: str
    compile_args: List[str]
    expected_output_pattern: str
    requires_libs: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Toolchain test definitions
# ---------------------------------------------------------------------------

TOOLCHAIN_TESTS: List[ToolchainTest] = [
    ToolchainTest(
        name="hello_arm",
        source_code=(
            '#include <stdio.h>\n'
            'int main() {\n'
            '    printf("arch: ARM\\n");\n'
            '    #if defined(__ARM_ARCH_6__) || defined(__ARM_ARCH_6J__)\n'
            '    printf("arm_version: 6\\n");\n'
            '    #endif\n'
            '    return 0;\n'
            '}\n'
        ),
        compile_args=[],
        expected_output_pattern=r"arch: ARM",
    ),
    ToolchainTest(
        name="vfp_check",
        source_code=(
            '#include <stdio.h>\n'
            'int main() {\n'
            '    volatile float a = 1.5f, b = 2.5f;\n'
            '    float c = a + b;\n'
            '    printf("vfp_result: %.1f\\n", c);\n'
            '    #if defined(__VFP_FP__) || defined(__ARM_PCS_VFP)\n'
            '    printf("vfp: yes\\n");\n'
            '    #else\n'
            '    printf("vfp: no\\n");\n'
            '    #endif\n'
            '    return 0;\n'
            '}\n'
        ),
        compile_args=[],
        expected_output_pattern=r"vfp_result: 4\.0",
    ),
    ToolchainTest(
        name="alsa_link",
        source_code=(
            '#include <stdio.h>\n'
            '#include <alsa/asoundlib.h>\n'
            'int main() {\n'
            '    printf("alsa_version: %s\\n", snd_asoundlib_version());\n'
            '    return 0;\n'
            '}\n'
        ),
        compile_args=["-lasound"],
        expected_output_pattern=r"alsa_version: ",
        requires_libs=["libasound"],
    ),
]


# ---------------------------------------------------------------------------
# BuildPipeline
# ---------------------------------------------------------------------------

class BuildPipeline:
    """Orchestrates the full firmware build pipeline."""

    def __init__(
        self,
        work_dir: str,
        config: Optional[BuildConfig] = None,
    ) -> None:
        self.work_dir = Path(work_dir)
        self.config = config or DEFAULT_CONFIG
        self._statuses: List[BuildStatus] = []

    def _run_command(
        self,
        cmd: List[str],
        timeout: int = 600,
        cwd: Optional[str] = None,
    ) -> subprocess.CompletedProcess:
        """Run a shell command and return the result."""
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
        )

    def setup(self) -> BuildStatus:
        """Verify Docker is available and create work directory."""
        start = time.monotonic()
        try:
            # Check Docker
            if shutil.which("docker") is None:
                return BuildStatus(
                    stage=BuildStage.SETUP,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output="",
                    error="Docker is not installed or not in PATH",
                )

            result = self._run_command(["docker", "info"], timeout=10)
            if result.returncode != 0:
                return BuildStatus(
                    stage=BuildStage.SETUP,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=result.stdout,
                    error="Docker daemon is not running",
                )

            # Create work directory
            self.work_dir.mkdir(parents=True, exist_ok=True)

            return BuildStatus(
                stage=BuildStage.SETUP,
                success=True,
                duration_seconds=time.monotonic() - start,
                output="Docker available, work directory created",
            )

        except subprocess.TimeoutExpired:
            return BuildStatus(
                stage=BuildStage.SETUP,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error="Docker info timed out",
            )
        except OSError as exc:
            return BuildStatus(
                stage=BuildStage.SETUP,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def clone_sources(self) -> BuildStatus:
        """Clone SqueezeOS source repositories."""
        start = time.monotonic()
        sources_dir = self.work_dir / "sources"

        try:
            sources_dir.mkdir(parents=True, exist_ok=True)
            messages: List[str] = []

            # Clone squeezeos
            squeezeos_dir = sources_dir / "squeezeos"
            if squeezeos_dir.exists():
                messages.append("squeezeos already exists, skipping")
            else:
                result = self._run_command(
                    [
                        "git", "clone", "-b", self.config.branch,
                        self.config.squeezeos_repo,
                        str(squeezeos_dir),
                    ],
                    timeout=300,
                )
                if result.returncode != 0:
                    return BuildStatus(
                        stage=BuildStage.CLONE,
                        success=False,
                        duration_seconds=time.monotonic() - start,
                        output=result.stdout,
                        error=f"git clone squeezeos failed: {result.stderr}",
                    )
                messages.append("squeezeos cloned")

            # Clone squeezeos-squeezeplay
            squeezeplay_dir = sources_dir / "squeezeos-squeezeplay"
            if squeezeplay_dir.exists():
                messages.append("squeezeos-squeezeplay already exists, skipping")
            else:
                result = self._run_command(
                    [
                        "git", "clone",
                        self.config.squeezeplay_repo,
                        str(squeezeplay_dir),
                    ],
                    timeout=300,
                )
                if result.returncode != 0:
                    return BuildStatus(
                        stage=BuildStage.CLONE,
                        success=False,
                        duration_seconds=time.monotonic() - start,
                        output=result.stdout,
                        error=f"git clone squeezeplay failed: {result.stderr}",
                    )
                messages.append("squeezeos-squeezeplay cloned")

            return BuildStatus(
                stage=BuildStage.CLONE,
                success=True,
                duration_seconds=time.monotonic() - start,
                output="; ".join(messages),
            )

        except subprocess.TimeoutExpired:
            return BuildStatus(
                stage=BuildStage.CLONE,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error="git clone timed out",
            )
        except OSError as exc:
            return BuildStatus(
                stage=BuildStage.CLONE,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def build_docker_image(self) -> BuildStatus:
        """Build the Docker image from build/Dockerfile."""
        start = time.monotonic()
        try:
            build_dir = self.work_dir / "build"
            if not build_dir.exists():
                # Fall back to project-level build dir
                build_dir = Path(__file__).resolve().parent.parent / "build"

            result = self._run_command(
                ["docker", "build", "-t", "squeezeos-build:latest", str(build_dir)],
                timeout=600,
            )
            if result.returncode != 0:
                return BuildStatus(
                    stage=BuildStage.DOCKER_BUILD,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=result.stdout,
                    error=f"docker build failed: {result.stderr}",
                )

            return BuildStatus(
                stage=BuildStage.DOCKER_BUILD,
                success=True,
                duration_seconds=time.monotonic() - start,
                output="Docker image built: squeezeos-build:latest",
            )

        except subprocess.TimeoutExpired:
            return BuildStatus(
                stage=BuildStage.DOCKER_BUILD,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error="docker build timed out",
            )
        except OSError as exc:
            return BuildStatus(
                stage=BuildStage.DOCKER_BUILD,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def run_bitbake(self) -> BuildStatus:
        """Run BitBake inside Docker via docker-compose."""
        start = time.monotonic()
        try:
            compose_file = self.work_dir / "build" / "docker-compose.yml"
            if not compose_file.exists():
                compose_file = (
                    Path(__file__).resolve().parent.parent
                    / "build" / "docker-compose.yml"
                )

            # Determine compose command
            compose_cmd: List[str] = []
            if shutil.which("docker-compose"):
                compose_cmd = ["docker-compose"]
            else:
                compose_cmd = ["docker", "compose"]

            cmd = compose_cmd + [
                "-f", str(compose_file),
                "run", "--rm", "build",
                "/bin/bash", "-c",
                (
                    "cd /build/sources/squeezeos && "
                    "source poky/oe-init-build-env && "
                    f"bitbake {self.config.target_machine}-image"
                ),
            ]

            result = self._run_command(cmd, timeout=7200)
            if result.returncode != 0:
                return BuildStatus(
                    stage=BuildStage.BITBAKE,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=result.stdout,
                    error=f"BitBake build failed: {result.stderr}",
                )

            return BuildStatus(
                stage=BuildStage.BITBAKE,
                success=True,
                duration_seconds=time.monotonic() - start,
                output=result.stdout,
            )

        except subprocess.TimeoutExpired:
            return BuildStatus(
                stage=BuildStage.BITBAKE,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error="BitBake build timed out",
            )
        except OSError as exc:
            return BuildStatus(
                stage=BuildStage.BITBAKE,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def package_firmware(self, version: str = "9.0.0_r1") -> BuildStatus:
        """Package firmware artifacts into a .bin file."""
        start = time.monotonic()
        try:
            from tools.firmware_packager import (
                FirmwareManifest,
                FirmwareVersion,
                package_firmware,
            )

            # Parse version string
            parts = version.replace("_r", ".").split(".")
            fw_version = FirmwareVersion(
                major=int(parts[0]) if len(parts) > 0 else 9,
                minor=int(parts[1]) if len(parts) > 1 else 0,
                patch=int(parts[2]) if len(parts) > 2 else 0,
                revision=int(parts[3]) if len(parts) > 3 else 1,
            )

            output_dir = self.work_dir / "output"
            kernel_path = output_dir / "zImage"
            rootfs_path = output_dir / "root.cramfs"

            if not kernel_path.exists():
                return BuildStatus(
                    stage=BuildStage.PACKAGE,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output="",
                    error=f"Kernel not found: {kernel_path}",
                )

            if not rootfs_path.exists():
                return BuildStatus(
                    stage=BuildStage.PACKAGE,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output="",
                    error=f"Root filesystem not found: {rootfs_path}",
                )

            manifest = FirmwareManifest(
                version=fw_version,
                board_type=self.config.target_machine,
                kernel_path=str(kernel_path),
                rootfs_path=str(rootfs_path),
            )

            bin_path = str(output_dir / "fab4-firmware.bin")
            result_path = package_firmware(manifest, bin_path)

            return BuildStatus(
                stage=BuildStage.PACKAGE,
                success=True,
                duration_seconds=time.monotonic() - start,
                output=f"Firmware packaged: {result_path}",
            )

        except Exception as exc:
            return BuildStatus(
                stage=BuildStage.PACKAGE,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def verify_toolchain(self) -> BuildStatus:
        """Compile and test an ARM binary to verify the toolchain."""
        start = time.monotonic()
        try:
            env_vars = get_env_vars()
            cc = env_vars["CC"]
            cflags = env_vars["CFLAGS"]

            # Find test_toolchain.c
            test_src = Path(__file__).resolve().parent.parent / "build" / "test_toolchain.c"
            if not test_src.exists():
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output="",
                    error=f"test_toolchain.c not found: {test_src}",
                )

            # Compile
            output_binary = self.work_dir / "test_toolchain_arm"
            compile_cmd = [cc] + cflags.split() + [
                "-o", str(output_binary), str(test_src),
            ]

            result = self._run_command(compile_cmd, timeout=30)
            if result.returncode != 0:
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=result.stdout,
                    error=f"Compilation failed: {result.stderr}",
                )

            # Verify with file command
            file_result = self._run_command(
                ["file", str(output_binary)], timeout=10,
            )
            file_output = file_result.stdout

            if "ARM" not in file_output:
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=file_output,
                    error="Binary is not ARM architecture",
                )

            # Run with QEMU
            qemu_cmd = "qemu-arm"
            if shutil.which("qemu-arm") is None:
                if shutil.which("qemu-arm-static") is not None:
                    qemu_cmd = "qemu-arm-static"
                else:
                    return BuildStatus(
                        stage=BuildStage.VERIFY,
                        success=False,
                        duration_seconds=time.monotonic() - start,
                        output=file_output,
                        error="qemu-arm not found",
                    )

            sysroot = env_vars.get("SYSROOT", "")
            run_cmd = [qemu_cmd]
            if sysroot:
                run_cmd.extend(["-L", sysroot])
            run_cmd.append(str(output_binary))

            run_result = self._run_command(run_cmd, timeout=10)
            output = run_result.stdout

            checks_passed = (
                "arch: ARM" in output
                and "arm_version: 6" in output
            )

            if not checks_passed:
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=output,
                    error="Output validation failed",
                )

            return BuildStatus(
                stage=BuildStage.VERIFY,
                success=True,
                duration_seconds=time.monotonic() - start,
                output=output,
            )

        except subprocess.TimeoutExpired:
            return BuildStatus(
                stage=BuildStage.VERIFY,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error="Toolchain verification timed out",
            )
        except OSError as exc:
            return BuildStatus(
                stage=BuildStage.VERIFY,
                success=False,
                duration_seconds=time.monotonic() - start,
                output="",
                error=str(exc),
            )

    def run_full_pipeline(self) -> List[BuildStatus]:
        """Run the full build pipeline: setup, clone, docker, bitbake, package."""
        statuses: List[BuildStatus] = []

        stages = [
            (BuildStage.SETUP, self.setup),
            (BuildStage.CLONE, self.clone_sources),
            (BuildStage.DOCKER_BUILD, self.build_docker_image),
            (BuildStage.BITBAKE, self.run_bitbake),
            (BuildStage.PACKAGE, lambda: self.package_firmware()),
        ]

        for stage, func in stages:
            status = func()
            statuses.append(status)
            if not status.success:
                break

        self._statuses = statuses
        return statuses

    def get_build_artifacts(self) -> List[str]:
        """Return paths to output files."""
        output_dir = self.work_dir / "output"
        artifacts: List[str] = []

        if output_dir.exists():
            for item in output_dir.iterdir():
                if item.is_file():
                    artifacts.append(str(item))

        return sorted(artifacts)

    @staticmethod
    def format_build_report(statuses: List[BuildStatus]) -> str:
        """Format a human-readable report with timing."""
        lines = [
            "=" * 60,
            "BUILD PIPELINE REPORT",
            "=" * 60,
            "",
        ]

        total_duration = 0.0
        all_passed = True

        for status in statuses:
            icon = "PASS" if status.success else "FAIL"
            lines.append(
                f"  [{icon}] {status.stage.value:<15} "
                f"{status.duration_seconds:6.1f}s"
            )
            if status.error:
                lines.append(f"         Error: {status.error}")
            total_duration += status.duration_seconds
            if not status.success:
                all_passed = False

        lines.extend([
            "",
            "-" * 60,
            f"  Total duration: {total_duration:.1f}s",
            f"  Overall: {'PASS' if all_passed else 'FAIL'}",
            "=" * 60,
        ])

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Toolchain test runner
# ---------------------------------------------------------------------------

def run_toolchain_test(
    test: ToolchainTest,
    toolchain_config: Optional[ToolchainConfig] = None,
    qemu_config: Optional[QEMUConfig] = None,
) -> BuildStatus:
    """Run a single toolchain verification test.

    Compiles the test source, optionally runs it under QEMU, and checks
    the output against the expected pattern.

    Args:
        test: The toolchain test to run.
        toolchain_config: Toolchain configuration.
        qemu_config: QEMU configuration for running the binary.

    Returns:
        BuildStatus indicating pass/fail.
    """
    if toolchain_config is None:
        toolchain_config = DEFAULT_TOOLCHAIN
    if qemu_config is None:
        qemu_config = QEMUConfig()

    start = time.monotonic()
    env_vars = get_env_vars(toolchain_config)

    try:
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = Path(tmpdir) / f"{test.name}.c"
            bin_path = Path(tmpdir) / test.name

            src_path.write_text(test.source_code)

            # Build compile command
            cc = env_vars["CC"]
            cflags = env_vars["CFLAGS"].split()
            cmd = [cc] + cflags + ["-o", str(bin_path), str(src_path)]
            cmd.extend(test.compile_args)

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=30,
            )

            if result.returncode != 0:
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=result.stdout,
                    error=f"Compilation failed for {test.name}: {result.stderr}",
                )

            # Run with QEMU
            qemu_cmd = qemu_config.qemu_binary
            run_cmd = [qemu_cmd]
            if qemu_config.sysroot_path:
                run_cmd.extend(["-L", qemu_config.sysroot_path])
            run_cmd.append(str(bin_path))

            run_result = subprocess.run(
                run_cmd, capture_output=True, text=True, timeout=10,
            )

            output = run_result.stdout
            if re.search(test.expected_output_pattern, output):
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=True,
                    duration_seconds=time.monotonic() - start,
                    output=output,
                )
            else:
                return BuildStatus(
                    stage=BuildStage.VERIFY,
                    success=False,
                    duration_seconds=time.monotonic() - start,
                    output=output,
                    error=(
                        f"Output did not match expected pattern "
                        f"'{test.expected_output_pattern}'"
                    ),
                )

    except subprocess.TimeoutExpired:
        return BuildStatus(
            stage=BuildStage.VERIFY,
            success=False,
            duration_seconds=time.monotonic() - start,
            output="",
            error=f"Test {test.name} timed out",
        )
    except OSError as exc:
        return BuildStatus(
            stage=BuildStage.VERIFY,
            success=False,
            duration_seconds=time.monotonic() - start,
            output="",
            error=f"Test {test.name} failed: {exc}",
        )


def run_all_toolchain_tests(
    toolchain_config: Optional[ToolchainConfig] = None,
    qemu_config: Optional[QEMUConfig] = None,
) -> List[BuildStatus]:
    """Run all toolchain verification tests.

    Args:
        toolchain_config: Toolchain configuration.
        qemu_config: QEMU configuration.

    Returns:
        List of BuildStatus, one per test.
    """
    results: List[BuildStatus] = []
    for test in TOOLCHAIN_TESTS:
        status = run_toolchain_test(test, toolchain_config, qemu_config)
        results.append(status)
    return results
