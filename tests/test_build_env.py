"""Tests for tools.build_env module.

Tests cover:
- BuildConfig defaults
- Dockerfile generation (FROM, apt-get, WORKDIR, MACHINE)
- Docker Compose generation (services, volumes, environment)
- Build prerequisite validation (Docker, git checks)
- Source clone command generation
- Build command generation
- Build instructions formatting
"""

from unittest.mock import patch, MagicMock

import pytest

from tools.build_env import (
    BuildConfig,
    DEFAULT_CONFIG,
    generate_dockerfile,
    generate_docker_compose,
    validate_build_prerequisites,
    clone_sources,
    build_firmware,
    format_build_instructions,
)


# ---------------------------------------------------------------------------
# BuildConfig defaults
# ---------------------------------------------------------------------------

class TestBuildConfig:

    def test_default_squeezeos_repo(self):
        config = BuildConfig()
        assert "ralph-irving/squeezeos" in config.squeezeos_repo

    def test_default_squeezeplay_repo(self):
        config = BuildConfig()
        assert "ralph-irving/squeezeos-squeezeplay" in config.squeezeplay_repo

    def test_default_branch(self):
        config = BuildConfig()
        assert config.branch == "public/9.0"

    def test_default_target_machine(self):
        config = BuildConfig()
        assert config.target_machine == "fab4"

    def test_default_output_dir(self):
        config = BuildConfig()
        assert config.output_dir == "output"

    def test_default_base_image(self):
        config = BuildConfig()
        assert "ubuntu" in config.base_image

    def test_default_config_matches(self):
        assert DEFAULT_CONFIG.target_machine == "fab4"
        assert DEFAULT_CONFIG.branch == "public/9.0"

    def test_custom_config(self):
        config = BuildConfig(
            target_machine="custom",
            branch="main",
            output_dir="build-out",
        )
        assert config.target_machine == "custom"
        assert config.branch == "main"
        assert config.output_dir == "build-out"


# ---------------------------------------------------------------------------
# generate_dockerfile
# ---------------------------------------------------------------------------

class TestGenerateDockerfile:

    def test_contains_from(self):
        content = generate_dockerfile()
        assert "FROM" in content

    def test_contains_base_image(self):
        content = generate_dockerfile()
        assert DEFAULT_CONFIG.base_image in content

    def test_contains_apt_get(self):
        content = generate_dockerfile()
        assert "apt-get" in content

    def test_contains_build_essential(self):
        content = generate_dockerfile()
        assert "build-essential" in content

    def test_contains_workdir(self):
        content = generate_dockerfile()
        assert "WORKDIR /build" in content

    def test_contains_machine(self):
        content = generate_dockerfile()
        assert "MACHINE=fab4" in content

    def test_contains_git(self):
        content = generate_dockerfile()
        assert "git" in content

    def test_contains_python(self):
        content = generate_dockerfile()
        assert "python" in content

    def test_contains_texinfo(self):
        content = generate_dockerfile()
        assert "texinfo" in content

    def test_contains_diffstat(self):
        content = generate_dockerfile()
        assert "diffstat" in content

    def test_contains_chrpath(self):
        content = generate_dockerfile()
        assert "chrpath" in content

    def test_custom_config(self):
        config = BuildConfig(
            base_image="ubuntu:20.04",
            target_machine="custom-board",
            bb_threads=8,
        )
        content = generate_dockerfile(config)
        assert "FROM ubuntu:20.04" in content
        assert "MACHINE=custom-board" in content
        assert "BB_NUMBER_THREADS=8" in content

    def test_none_uses_default(self):
        content = generate_dockerfile(None)
        assert "FROM" in content
        assert "fab4" in content

    def test_contains_locale(self):
        content = generate_dockerfile()
        assert "locale" in content.lower() or "LANG" in content

    def test_contains_cmd(self):
        content = generate_dockerfile()
        assert "CMD" in content


# ---------------------------------------------------------------------------
# generate_docker_compose
# ---------------------------------------------------------------------------

class TestGenerateDockerCompose:

    def test_contains_services(self):
        content = generate_docker_compose()
        assert "services:" in content

    def test_contains_volumes(self):
        content = generate_docker_compose()
        assert "volumes:" in content

    def test_contains_build_service(self):
        content = generate_docker_compose()
        assert "build:" in content

    def test_contains_machine_env(self):
        content = generate_docker_compose()
        assert "MACHINE=fab4" in content

    def test_contains_source_mount(self):
        content = generate_docker_compose()
        assert "/build/sources" in content

    def test_contains_output_mount(self):
        content = generate_docker_compose()
        assert "/build/output" in content

    def test_contains_working_dir(self):
        content = generate_docker_compose()
        assert "working_dir: /build" in content

    def test_custom_config(self):
        config = BuildConfig(
            target_machine="custom-board",
            output_dir="my-output",
            bb_threads=16,
        )
        content = generate_docker_compose(config)
        assert "MACHINE=custom-board" in content
        assert "my-output" in content
        assert "BB_NUMBER_THREADS=16" in content

    def test_none_uses_default(self):
        content = generate_docker_compose(None)
        assert "services:" in content
        assert "fab4" in content

    def test_contains_version(self):
        content = generate_docker_compose()
        assert "version:" in content


# ---------------------------------------------------------------------------
# validate_build_prerequisites
# ---------------------------------------------------------------------------

class TestValidateBuildPrerequisites:

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_all_present(self, mock_which, mock_run):
        mock_which.return_value = "/usr/bin/docker"
        mock_run.return_value = MagicMock(returncode=0)
        issues = validate_build_prerequisites()
        assert issues == []

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_docker_missing(self, mock_which, mock_run):
        def which_side_effect(cmd):
            if cmd == "docker":
                return None
            return "/usr/bin/" + cmd
        mock_which.side_effect = which_side_effect
        # docker compose check will fail since docker is missing
        mock_run.side_effect = OSError("not found")
        issues = validate_build_prerequisites()
        assert any("Docker" in i for i in issues)

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_docker_not_running(self, mock_which, mock_run):
        mock_which.return_value = "/usr/bin/docker"
        mock_run.return_value = MagicMock(returncode=1)
        issues = validate_build_prerequisites()
        assert any("daemon" in i.lower() or "running" in i.lower() for i in issues)

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_git_missing(self, mock_which, mock_run):
        def which_side_effect(cmd):
            if cmd == "git":
                return None
            if cmd == "docker-compose":
                return "/usr/bin/docker-compose"
            return "/usr/bin/" + cmd
        mock_which.side_effect = which_side_effect
        mock_run.return_value = MagicMock(returncode=0)
        issues = validate_build_prerequisites()
        assert any("Git" in i for i in issues)

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_compose_missing(self, mock_which, mock_run):
        def which_side_effect(cmd):
            if cmd == "docker-compose":
                return None
            return "/usr/bin/" + cmd
        mock_which.side_effect = which_side_effect
        # docker info succeeds, docker compose version fails
        def run_side_effect(args, **kwargs):
            if args == ["docker", "info"]:
                return MagicMock(returncode=0)
            if args == ["docker", "compose", "version"]:
                return MagicMock(returncode=1)
            return MagicMock(returncode=0)
        mock_run.side_effect = run_side_effect
        issues = validate_build_prerequisites()
        assert any("docker-compose" in i.lower() or "compose" in i.lower() for i in issues)

    @patch("tools.build_pipeline.subprocess.run")
    @patch("tools.build_pipeline.shutil.which")
    def test_docker_timeout(self, mock_which, mock_run):
        import subprocess
        mock_which.return_value = "/usr/bin/docker"
        mock_run.side_effect = subprocess.TimeoutExpired("docker", 10)
        issues = validate_build_prerequisites()
        assert any("responding" in i.lower() or "timeout" in i.lower() for i in issues)


# ---------------------------------------------------------------------------
# clone_sources
# ---------------------------------------------------------------------------

class TestCloneSources:

    def test_returns_list_of_commands(self):
        cmds = clone_sources()
        assert isinstance(cmds, list)
        assert len(cmds) >= 2

    def test_contains_mkdir(self):
        cmds = clone_sources()
        assert any("mkdir" in c for c in cmds)

    def test_contains_git_clone(self):
        cmds = clone_sources()
        clone_cmds = [c for c in cmds if "git clone" in c]
        assert len(clone_cmds) == 2

    def test_contains_squeezeos_repo(self):
        cmds = clone_sources()
        assert any("ralph-irving/squeezeos.git" in c for c in cmds)

    def test_contains_squeezeplay_repo(self):
        cmds = clone_sources()
        assert any("squeezeos-squeezeplay" in c for c in cmds)

    def test_contains_branch(self):
        cmds = clone_sources()
        assert any("public/9.0" in c for c in cmds)

    def test_custom_work_dir(self):
        cmds = clone_sources(work_dir="/tmp/build")
        assert any("/tmp/build" in c for c in cmds)

    def test_custom_config(self):
        config = BuildConfig(
            squeezeos_repo="https://example.com/sos.git",
            branch="custom-branch",
        )
        cmds = clone_sources(config)
        assert any("example.com/sos.git" in c for c in cmds)
        assert any("custom-branch" in c for c in cmds)

    def test_none_uses_defaults(self):
        cmds = clone_sources(None, None)
        assert any("ralph-irving" in c for c in cmds)


# ---------------------------------------------------------------------------
# build_firmware
# ---------------------------------------------------------------------------

class TestBuildFirmware:

    def test_returns_list(self):
        cmds = build_firmware()
        assert isinstance(cmds, list)
        assert len(cmds) >= 3

    def test_contains_source_oe_init(self):
        cmds = build_firmware()
        assert any("oe-init-build-env" in c for c in cmds)

    def test_contains_bitbake(self):
        cmds = build_firmware()
        assert any("bitbake" in c for c in cmds)

    def test_contains_machine(self):
        cmds = build_firmware()
        assert any("fab4" in c for c in cmds)

    def test_custom_config(self):
        config = BuildConfig(target_machine="custom")
        cmds = build_firmware(config)
        assert any("custom" in c for c in cmds)

    def test_none_uses_default(self):
        cmds = build_firmware(None)
        assert any("fab4" in c for c in cmds)


# ---------------------------------------------------------------------------
# format_build_instructions
# ---------------------------------------------------------------------------

class TestFormatBuildInstructions:

    def test_contains_header(self):
        output = format_build_instructions()
        assert "SqueezeOS Build Instructions" in output

    def test_contains_target(self):
        output = format_build_instructions()
        assert "fab4" in output

    def test_contains_prerequisites(self):
        output = format_build_instructions()
        assert "Prerequisites" in output
        assert "Docker" in output

    def test_contains_clone_step(self):
        output = format_build_instructions()
        assert "Clone" in output or "clone" in output

    def test_contains_docker_build(self):
        output = format_build_instructions()
        assert "docker build" in output or "Docker" in output

    def test_contains_bitbake(self):
        output = format_build_instructions()
        assert "bitbake" in output

    def test_contains_output_path(self):
        output = format_build_instructions()
        assert "deploy/images" in output

    def test_custom_config(self):
        config = BuildConfig(target_machine="custom", output_dir="my-out")
        output = format_build_instructions(config)
        assert "custom" in output
        assert "my-out" in output

    def test_none_uses_default(self):
        output = format_build_instructions(None)
        assert "fab4" in output

    def test_contains_separator(self):
        output = format_build_instructions()
        assert "=" * 10 in output
