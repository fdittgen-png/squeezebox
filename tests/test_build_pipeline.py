"""Tests for tools.build_pipeline module.

Tests cover:
- BuildStage enum values
- BuildStatus dataclass
- BuildPipeline setup (Docker available, not available)
- BuildPipeline clone_sources (success, already exists, git error)
- BuildPipeline build_docker_image
- BuildPipeline run_bitbake (success, failure, timeout)
- BuildPipeline package_firmware
- BuildPipeline verify_toolchain
- BuildPipeline run_full_pipeline order
- BuildPipeline format_build_report
- BuildPipeline get_build_artifacts
- ToolchainTest definitions
- run_toolchain_test with mocked compilation
- run_all_toolchain_tests
"""

import os
import re
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock, PropertyMock

import pytest

from tools.build_pipeline import (
    BuildStage,
    BuildStatus,
    BuildPipeline,
    ToolchainTest,
    TOOLCHAIN_TESTS,
    run_toolchain_test,
    run_all_toolchain_tests,
)
from tools.build_env import BuildConfig, DEFAULT_CONFIG
from tools.qemu_runner import QEMUConfig


# ---------------------------------------------------------------------------
# BuildStage enum
# ---------------------------------------------------------------------------

class TestBuildStage:

    def test_setup_value(self):
        assert BuildStage.SETUP.value == "setup"

    def test_clone_value(self):
        assert BuildStage.CLONE.value == "clone"

    def test_docker_build_value(self):
        assert BuildStage.DOCKER_BUILD.value == "docker_build"

    def test_bitbake_value(self):
        assert BuildStage.BITBAKE.value == "bitbake"

    def test_package_value(self):
        assert BuildStage.PACKAGE.value == "package"

    def test_verify_value(self):
        assert BuildStage.VERIFY.value == "verify"

    def test_clean_value(self):
        assert BuildStage.CLEAN.value == "clean"

    def test_all_stages_count(self):
        assert len(BuildStage) == 7


# ---------------------------------------------------------------------------
# BuildStatus dataclass
# ---------------------------------------------------------------------------

class TestBuildStatus:

    def test_create_success(self):
        status = BuildStatus(
            stage=BuildStage.SETUP,
            success=True,
            duration_seconds=1.5,
            output="ok",
        )
        assert status.success is True
        assert status.error is None

    def test_create_failure(self):
        status = BuildStatus(
            stage=BuildStage.CLONE,
            success=False,
            duration_seconds=0.1,
            output="",
            error="git failed",
        )
        assert status.success is False
        assert status.error == "git failed"

    def test_stage_attribute(self):
        status = BuildStatus(
            stage=BuildStage.BITBAKE,
            success=True,
            duration_seconds=100.0,
            output="done",
        )
        assert status.stage == BuildStage.BITBAKE

    def test_duration_attribute(self):
        status = BuildStatus(
            stage=BuildStage.SETUP,
            success=True,
            duration_seconds=42.5,
            output="",
        )
        assert status.duration_seconds == 42.5


# ---------------------------------------------------------------------------
# BuildPipeline.__init__
# ---------------------------------------------------------------------------

class TestBuildPipelineInit:

    def test_default_config(self):
        pipeline = BuildPipeline(work_dir="/tmp/test")
        assert pipeline.config is DEFAULT_CONFIG

    def test_custom_config(self):
        config = BuildConfig(target_machine="custom")
        pipeline = BuildPipeline(work_dir="/tmp/test", config=config)
        assert pipeline.config.target_machine == "custom"

    def test_work_dir(self):
        pipeline = BuildPipeline(work_dir="/tmp/test-build")
        assert pipeline.work_dir == Path("/tmp/test-build")


# ---------------------------------------------------------------------------
# BuildPipeline.setup
# ---------------------------------------------------------------------------

class TestBuildPipelineSetup:

    @patch("tools.build_pipeline.shutil.which", return_value=None)
    def test_docker_not_installed(self, mock_which):
        pipeline = BuildPipeline(work_dir="/tmp/test")
        status = pipeline.setup()
        assert status.success is False
        assert "Docker" in status.error

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker")
    def test_docker_daemon_not_running(self, mock_which):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        with patch.object(pipeline := BuildPipeline(work_dir="/tmp/test"),
                          "_run_command", return_value=mock_result):
            status = pipeline.setup()
            assert status.success is False
            assert "daemon" in status.error.lower()

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker")
    def test_setup_success(self, mock_which):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "Docker info"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.setup()
                assert status.success is True
                assert status.stage == BuildStage.SETUP

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker")
    def test_setup_timeout(self, mock_which):
        import subprocess
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=10),
            ):
                status = pipeline.setup()
                assert status.success is False
                assert "timed out" in status.error.lower()


# ---------------------------------------------------------------------------
# BuildPipeline.clone_sources
# ---------------------------------------------------------------------------

class TestBuildPipelineCloneSources:

    def test_clone_success(self):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = ""
        mock_result.stderr = ""
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.clone_sources()
                assert status.success is True
                assert status.stage == BuildStage.CLONE

    def test_clone_already_exists(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sources = Path(tmpdir) / "sources"
            (sources / "squeezeos").mkdir(parents=True)
            (sources / "squeezeos-squeezeplay").mkdir(parents=True)
            pipeline = BuildPipeline(work_dir=tmpdir)
            status = pipeline.clone_sources()
            assert status.success is True
            assert "already exists" in status.output

    def test_clone_git_error(self):
        mock_result = MagicMock()
        mock_result.returncode = 128
        mock_result.stdout = ""
        mock_result.stderr = "fatal: repository not found"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.clone_sources()
                assert status.success is False
                assert "failed" in status.error.lower()

    def test_clone_timeout(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=subprocess.TimeoutExpired(cmd="git", timeout=300),
            ):
                status = pipeline.clone_sources()
                assert status.success is False
                assert "timed out" in status.error.lower()

    def test_clone_squeezeos_only_exists(self):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = ""
        mock_result.stderr = ""
        with tempfile.TemporaryDirectory() as tmpdir:
            sources = Path(tmpdir) / "sources"
            (sources / "squeezeos").mkdir(parents=True)
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.clone_sources()
                assert status.success is True
                assert "already exists" in status.output
                assert "squeezeplay cloned" in status.output


# ---------------------------------------------------------------------------
# BuildPipeline.build_docker_image
# ---------------------------------------------------------------------------

class TestBuildPipelineBuildDockerImage:

    def test_build_success(self):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "Successfully built"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.build_docker_image()
                assert status.success is True
                assert "squeezeos-build" in status.output

    def test_build_failure(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        mock_result.stderr = "build error"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.build_docker_image()
                assert status.success is False
                assert status.stage == BuildStage.DOCKER_BUILD

    def test_build_timeout(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=subprocess.TimeoutExpired(cmd="docker", timeout=600),
            ):
                status = pipeline.build_docker_image()
                assert status.success is False


# ---------------------------------------------------------------------------
# BuildPipeline.run_bitbake
# ---------------------------------------------------------------------------

class TestBuildPipelineRunBitbake:

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker-compose")
    def test_bitbake_success(self, mock_which):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "Build complete"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.run_bitbake()
                assert status.success is True
                assert status.stage == BuildStage.BITBAKE

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker-compose")
    def test_bitbake_failure(self, mock_which):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        mock_result.stderr = "bitbake error"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.run_bitbake()
                assert status.success is False
                assert "failed" in status.error.lower()

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/docker-compose")
    def test_bitbake_timeout(self, mock_which):
        import subprocess
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=subprocess.TimeoutExpired(cmd="bitbake", timeout=7200),
            ):
                status = pipeline.run_bitbake()
                assert status.success is False
                assert "timed out" in status.error.lower()

    @patch("tools.build_pipeline.shutil.which", return_value=None)
    def test_bitbake_uses_docker_compose_plugin(self, mock_which):
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "ok"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result) as mock_run:
                pipeline.run_bitbake()
                # Should use "docker compose" when docker-compose not found
                call_args = mock_run.call_args[0][0]
                assert "docker" in call_args[0]


# ---------------------------------------------------------------------------
# BuildPipeline.package_firmware
# ---------------------------------------------------------------------------

class TestBuildPipelinePackageFirmware:

    def test_package_missing_kernel(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            pipeline = BuildPipeline(work_dir=tmpdir)
            status = pipeline.package_firmware()
            assert status.success is False
            assert "Kernel" in status.error or "not found" in status.error.lower()

    def test_package_missing_rootfs(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            (output_dir / "zImage").write_bytes(b"fake kernel")
            pipeline = BuildPipeline(work_dir=tmpdir)
            status = pipeline.package_firmware()
            assert status.success is False
            assert "not found" in status.error.lower()

    def test_package_success(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            (output_dir / "zImage").write_bytes(b"fake kernel data")
            (output_dir / "root.cramfs").write_bytes(b"fake rootfs data")
            pipeline = BuildPipeline(work_dir=tmpdir)
            status = pipeline.package_firmware("9.0.0_r1")
            assert status.success is True
            assert "packaged" in status.output.lower()

    def test_package_custom_version(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            (output_dir / "zImage").write_bytes(b"kernel")
            (output_dir / "root.cramfs").write_bytes(b"rootfs")
            pipeline = BuildPipeline(work_dir=tmpdir)
            status = pipeline.package_firmware("10.1.2_r3")
            assert status.success is True


# ---------------------------------------------------------------------------
# BuildPipeline.verify_toolchain
# ---------------------------------------------------------------------------

class TestBuildPipelineVerifyToolchain:

    def test_verify_compilation_failure(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        mock_result.stderr = "cc not found"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.verify_toolchain()
                assert status.success is False

    def test_verify_stage_is_verify(self):
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        mock_result.stderr = "error"
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(pipeline, "_run_command", return_value=mock_result):
                status = pipeline.verify_toolchain()
                assert status.stage == BuildStage.VERIFY

    @patch("tools.build_pipeline.shutil.which", return_value="/usr/bin/qemu-arm")
    def test_verify_success(self, mock_which):
        compile_result = MagicMock()
        compile_result.returncode = 0
        compile_result.stdout = ""
        compile_result.stderr = ""

        file_result = MagicMock()
        file_result.returncode = 0
        file_result.stdout = "ELF 32-bit LSB executable, ARM, EABI5"

        qemu_result = MagicMock()
        qemu_result.returncode = 0
        qemu_result.stdout = "arch: ARM\narm_version: 6\nvfp: yes\n"

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=[compile_result, file_result, qemu_result],
            ):
                status = pipeline.verify_toolchain()
                assert status.success is True

    def test_verify_not_arm(self):
        compile_result = MagicMock()
        compile_result.returncode = 0
        compile_result.stdout = ""
        compile_result.stderr = ""

        file_result = MagicMock()
        file_result.returncode = 0
        file_result.stdout = "ELF 64-bit LSB executable, x86-64"

        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            with patch.object(
                pipeline, "_run_command",
                side_effect=[compile_result, file_result],
            ):
                status = pipeline.verify_toolchain()
                assert status.success is False
                assert "ARM" in status.error


# ---------------------------------------------------------------------------
# BuildPipeline.run_full_pipeline
# ---------------------------------------------------------------------------

class TestBuildPipelineRunFullPipeline:

    def test_full_pipeline_stops_on_failure(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            fail_status = BuildStatus(
                stage=BuildStage.SETUP,
                success=False,
                duration_seconds=0.1,
                output="",
                error="no docker",
            )
            with patch.object(pipeline, "setup", return_value=fail_status):
                statuses = pipeline.run_full_pipeline()
                assert len(statuses) == 1
                assert statuses[0].success is False

    def test_full_pipeline_runs_all_stages(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)

            def make_success(stage):
                return BuildStatus(
                    stage=stage, success=True,
                    duration_seconds=1.0, output="ok",
                )

            with patch.object(pipeline, "setup",
                              return_value=make_success(BuildStage.SETUP)), \
                 patch.object(pipeline, "clone_sources",
                              return_value=make_success(BuildStage.CLONE)), \
                 patch.object(pipeline, "build_docker_image",
                              return_value=make_success(BuildStage.DOCKER_BUILD)), \
                 patch.object(pipeline, "run_bitbake",
                              return_value=make_success(BuildStage.BITBAKE)), \
                 patch.object(pipeline, "package_firmware",
                              return_value=make_success(BuildStage.PACKAGE)):
                statuses = pipeline.run_full_pipeline()
                assert len(statuses) == 5

    def test_full_pipeline_stage_order(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)

            def make_success(stage):
                return BuildStatus(
                    stage=stage, success=True,
                    duration_seconds=1.0, output="ok",
                )

            with patch.object(pipeline, "setup",
                              return_value=make_success(BuildStage.SETUP)), \
                 patch.object(pipeline, "clone_sources",
                              return_value=make_success(BuildStage.CLONE)), \
                 patch.object(pipeline, "build_docker_image",
                              return_value=make_success(BuildStage.DOCKER_BUILD)), \
                 patch.object(pipeline, "run_bitbake",
                              return_value=make_success(BuildStage.BITBAKE)), \
                 patch.object(pipeline, "package_firmware",
                              return_value=make_success(BuildStage.PACKAGE)):
                statuses = pipeline.run_full_pipeline()
                stages = [s.stage for s in statuses]
                assert stages == [
                    BuildStage.SETUP,
                    BuildStage.CLONE,
                    BuildStage.DOCKER_BUILD,
                    BuildStage.BITBAKE,
                    BuildStage.PACKAGE,
                ]


# ---------------------------------------------------------------------------
# BuildPipeline.get_build_artifacts
# ---------------------------------------------------------------------------

class TestGetBuildArtifacts:

    def test_no_output_dir(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            pipeline = BuildPipeline(work_dir=tmpdir)
            assert pipeline.get_build_artifacts() == []

    def test_with_artifacts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            (output_dir / "zImage").write_bytes(b"kernel")
            (output_dir / "root.cramfs").write_bytes(b"rootfs")
            pipeline = BuildPipeline(work_dir=tmpdir)
            artifacts = pipeline.get_build_artifacts()
            assert len(artifacts) == 2

    def test_artifacts_sorted(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "output"
            output_dir.mkdir()
            (output_dir / "zImage").write_bytes(b"k")
            (output_dir / "firmware.bin").write_bytes(b"f")
            (output_dir / "root.cramfs").write_bytes(b"r")
            pipeline = BuildPipeline(work_dir=tmpdir)
            artifacts = pipeline.get_build_artifacts()
            names = [Path(a).name for a in artifacts]
            assert names == sorted(names)


# ---------------------------------------------------------------------------
# BuildPipeline.format_build_report
# ---------------------------------------------------------------------------

class TestFormatBuildReport:

    def test_all_pass_report(self):
        statuses = [
            BuildStatus(stage=BuildStage.SETUP, success=True,
                        duration_seconds=1.0, output="ok"),
            BuildStatus(stage=BuildStage.CLONE, success=True,
                        duration_seconds=2.0, output="ok"),
        ]
        report = BuildPipeline.format_build_report(statuses)
        assert "PASS" in report
        assert "setup" in report
        assert "clone" in report

    def test_failure_report(self):
        statuses = [
            BuildStatus(stage=BuildStage.SETUP, success=True,
                        duration_seconds=1.0, output="ok"),
            BuildStatus(stage=BuildStage.CLONE, success=False,
                        duration_seconds=0.5, output="",
                        error="git failed"),
        ]
        report = BuildPipeline.format_build_report(statuses)
        assert "FAIL" in report
        assert "git failed" in report

    def test_report_contains_total_duration(self):
        statuses = [
            BuildStatus(stage=BuildStage.SETUP, success=True,
                        duration_seconds=10.0, output="ok"),
        ]
        report = BuildPipeline.format_build_report(statuses)
        assert "10.0s" in report

    def test_report_contains_overall_status(self):
        statuses = [
            BuildStatus(stage=BuildStage.SETUP, success=True,
                        duration_seconds=1.0, output="ok"),
        ]
        report = BuildPipeline.format_build_report(statuses)
        assert "Overall: PASS" in report

    def test_empty_statuses(self):
        report = BuildPipeline.format_build_report([])
        assert "REPORT" in report
        assert "Overall: PASS" in report


# ---------------------------------------------------------------------------
# ToolchainTest definitions
# ---------------------------------------------------------------------------

class TestToolchainTestDefinitions:

    def test_toolchain_tests_not_empty(self):
        assert len(TOOLCHAIN_TESTS) > 0

    def test_hello_arm_test_exists(self):
        names = [t.name for t in TOOLCHAIN_TESTS]
        assert "hello_arm" in names

    def test_vfp_check_test_exists(self):
        names = [t.name for t in TOOLCHAIN_TESTS]
        assert "vfp_check" in names

    def test_alsa_link_test_exists(self):
        names = [t.name for t in TOOLCHAIN_TESTS]
        assert "alsa_link" in names

    def test_hello_arm_source_contains_printf(self):
        test = [t for t in TOOLCHAIN_TESTS if t.name == "hello_arm"][0]
        assert "printf" in test.source_code

    def test_alsa_link_requires_libasound(self):
        test = [t for t in TOOLCHAIN_TESTS if t.name == "alsa_link"][0]
        assert "libasound" in test.requires_libs

    def test_vfp_check_pattern(self):
        test = [t for t in TOOLCHAIN_TESTS if t.name == "vfp_check"][0]
        assert "vfp_result" in test.expected_output_pattern

    def test_alsa_link_compile_args(self):
        test = [t for t in TOOLCHAIN_TESTS if t.name == "alsa_link"][0]
        assert "-lasound" in test.compile_args

    def test_hello_arm_no_required_libs(self):
        test = [t for t in TOOLCHAIN_TESTS if t.name == "hello_arm"][0]
        assert test.requires_libs == []


# ---------------------------------------------------------------------------
# run_toolchain_test
# ---------------------------------------------------------------------------

class TestRunToolchainTest:

    @patch("tools.build_pipeline.subprocess.run")
    def test_compile_failure(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="cc not found",
        )
        test = ToolchainTest(
            name="test",
            source_code='int main() { return 0; }',
            compile_args=[],
            expected_output_pattern="ok",
        )
        status = run_toolchain_test(test)
        assert status.success is False
        assert "Compilation failed" in status.error

    @patch("tools.build_pipeline.subprocess.run")
    def test_output_match(self, mock_run):
        compile_result = MagicMock(returncode=0, stdout="", stderr="")
        run_result = MagicMock(returncode=0, stdout="arch: ARM\n", stderr="")
        mock_run.side_effect = [compile_result, run_result]

        test = ToolchainTest(
            name="test",
            source_code='int main() { return 0; }',
            compile_args=[],
            expected_output_pattern=r"arch: ARM",
        )
        status = run_toolchain_test(test)
        assert status.success is True

    @patch("tools.build_pipeline.subprocess.run")
    def test_output_no_match(self, mock_run):
        compile_result = MagicMock(returncode=0, stdout="", stderr="")
        run_result = MagicMock(returncode=0, stdout="something else\n", stderr="")
        mock_run.side_effect = [compile_result, run_result]

        test = ToolchainTest(
            name="test",
            source_code='int main() { return 0; }',
            compile_args=[],
            expected_output_pattern=r"arch: ARM",
        )
        status = run_toolchain_test(test)
        assert status.success is False
        assert "did not match" in status.error

    @patch("tools.build_pipeline.subprocess.run")
    def test_timeout(self, mock_run):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="cc", timeout=30)
        test = ToolchainTest(
            name="test",
            source_code='int main() { return 0; }',
            compile_args=[],
            expected_output_pattern="ok",
        )
        status = run_toolchain_test(test)
        assert status.success is False
        assert "timed out" in status.error.lower()

    @patch("tools.build_pipeline.subprocess.run")
    def test_os_error(self, mock_run):
        mock_run.side_effect = OSError("No such file")
        test = ToolchainTest(
            name="test",
            source_code='int main() { return 0; }',
            compile_args=[],
            expected_output_pattern="ok",
        )
        status = run_toolchain_test(test)
        assert status.success is False
        assert "failed" in status.error.lower()


# ---------------------------------------------------------------------------
# run_all_toolchain_tests
# ---------------------------------------------------------------------------

class TestRunAllToolchainTests:

    @patch("tools.build_pipeline.subprocess.run")
    def test_returns_list(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="error",
        )
        results = run_all_toolchain_tests()
        assert isinstance(results, list)
        assert len(results) == len(TOOLCHAIN_TESTS)

    @patch("tools.build_pipeline.subprocess.run")
    def test_each_result_is_build_status(self, mock_run):
        mock_run.return_value = MagicMock(
            returncode=1, stdout="", stderr="error",
        )
        results = run_all_toolchain_tests()
        for r in results:
            assert isinstance(r, BuildStatus)
