"""Tests for tools.sd_card_manager module.

Tests cover:
- Boot script generation with various options
- Deploy script generation
- NFS mount script generation
- Debug script generation
- SD card writing
- SD card layout validation
- BootScript and BootScriptType data structures
"""

import pytest

from tools.sd_card_manager import (
    BootScript,
    BootScriptType,
    generate_boot_script,
    generate_deploy_script,
    generate_nfs_mount_script,
    generate_debug_script,
    write_sd_card,
    validate_sd_layout,
)


# ---------------------------------------------------------------------------
# BootScriptType
# ---------------------------------------------------------------------------

class TestBootScriptType:

    def test_every_boot_filename(self):
        assert BootScriptType.EVERY_BOOT.value == "squeezeos-boot.sh"

    def test_post_reset_filename(self):
        assert BootScriptType.POST_RESET.value == "squeezeos-post-reset.sh"

    def test_patch_filename(self):
        assert BootScriptType.PATCH.value == "squeezeos.patch"


# ---------------------------------------------------------------------------
# BootScript dataclass
# ---------------------------------------------------------------------------

class TestBootScript:

    def test_creation(self):
        bs = BootScript(
            name="test.sh",
            content="#!/bin/sh\necho hello",
            description="A test script",
            run_on=BootScriptType.EVERY_BOOT,
        )
        assert bs.name == "test.sh"
        assert bs.content == "#!/bin/sh\necho hello"
        assert bs.description == "A test script"
        assert bs.run_on == BootScriptType.EVERY_BOOT


# ---------------------------------------------------------------------------
# generate_boot_script
# ---------------------------------------------------------------------------

class TestGenerateBootScript:

    def test_basic_services(self):
        script = generate_boot_script(["shairport-sync", "squeezeplay"])
        assert "#!/bin/sh" in script
        assert "/etc/init.d/shairport-sync start" in script
        assert "/etc/init.d/squeezeplay start" in script
        assert "Boot script completed" in script

    def test_no_services(self):
        script = generate_boot_script([])
        assert "#!/bin/sh" in script
        assert "/etc/init.d/" not in script
        assert "Boot script completed" in script

    def test_debug_logging_enabled(self):
        script = generate_boot_script([], debug_logging=True)
        assert "LOG_LEVEL=debug" in script
        assert "Debug logging enabled" in script

    def test_debug_logging_disabled(self):
        script = generate_boot_script([], debug_logging=False)
        assert "LOG_LEVEL" not in script

    def test_nfs_mount(self):
        nfs = {
            "server": "192.168.1.100",
            "path": "/exports/dev",
            "mount_point": "/mnt/nfs",
        }
        script = generate_boot_script([], nfs_mount=nfs)
        assert "mkdir -p /mnt/nfs" in script
        assert "192.168.1.100:/exports/dev" in script
        assert "mount -t nfs" in script

    def test_all_options(self):
        nfs = {
            "server": "10.0.0.1",
            "path": "/share",
            "mount_point": "/mnt/dev",
        }
        script = generate_boot_script(
            ["avahi-daemon", "bluos-facade"],
            debug_logging=True,
            nfs_mount=nfs,
        )
        assert "LOG_LEVEL=debug" in script
        assert "10.0.0.1:/share" in script
        assert "/etc/init.d/avahi-daemon start" in script
        assert "/etc/init.d/bluos-facade start" in script

    def test_single_service(self):
        script = generate_boot_script(["dropbear"])
        assert "/etc/init.d/dropbear start" in script


# ---------------------------------------------------------------------------
# generate_deploy_script
# ---------------------------------------------------------------------------

class TestGenerateDeployScript:

    def test_basic_deploy(self):
        script = generate_deploy_script(
            "/mnt/sd/shairport-sync",
            "/usr/bin/shairport-sync",
        )
        assert "#!/bin/sh" in script
        assert "/mnt/sd/shairport-sync" in script
        assert "/usr/bin/shairport-sync" in script
        assert 'cp "$BINARY_SRC" "$TARGET"' in script
        assert 'chmod +x "$TARGET"' in script

    def test_deploy_with_restart(self):
        script = generate_deploy_script(
            "/mnt/sd/bluos-facade",
            "/usr/bin/bluos-facade",
            restart_service="bluos-facade",
        )
        assert "/etc/init.d/bluos-facade stop" in script
        assert "/etc/init.d/bluos-facade start" in script
        assert "Restarted bluos-facade" in script

    def test_deploy_without_restart(self):
        script = generate_deploy_script(
            "/mnt/sd/binary",
            "/usr/bin/binary",
        )
        assert "/etc/init.d/" not in script

    def test_mkdir_for_target(self):
        script = generate_deploy_script("/src", "/deep/path/binary")
        assert 'mkdir -p "$(dirname "$TARGET")"' in script


# ---------------------------------------------------------------------------
# generate_nfs_mount_script
# ---------------------------------------------------------------------------

class TestGenerateNfsMountScript:

    def test_basic_nfs(self):
        script = generate_nfs_mount_script(
            "192.168.1.100", "/exports/dev", "/mnt/nfs",
        )
        assert "#!/bin/sh" in script
        assert "192.168.1.100" in script
        assert "/exports/dev" in script
        assert "/mnt/nfs" in script
        assert "mount -t nfs" in script

    def test_already_mounted_check(self):
        script = generate_nfs_mount_script("host", "/path", "/mnt")
        assert "Already mounted" in script

    def test_error_handling(self):
        script = generate_nfs_mount_script("host", "/path", "/mnt")
        assert "ERROR: Failed to mount NFS" in script
        assert "exit 1" in script

    def test_mkdir(self):
        script = generate_nfs_mount_script("host", "/path", "/mnt/dev")
        assert 'mkdir -p "$MOUNT_POINT"' in script


# ---------------------------------------------------------------------------
# generate_debug_script
# ---------------------------------------------------------------------------

class TestGenerateDebugScript:

    def test_single_service(self):
        script = generate_debug_script(["squeezeplay"])
        assert "#!/bin/sh" in script
        assert "squeezeplay" in script
        assert "log_level" in script

    def test_multiple_services(self):
        script = generate_debug_script(["shairport-sync", "bluos-facade"])
        assert "shairport-sync" in script
        assert "bluos-facade" in script

    def test_custom_log_level(self):
        script = generate_debug_script(["squeezeplay"], log_level="trace")
        assert "trace" in script

    def test_default_log_level(self):
        script = generate_debug_script(["squeezeplay"])
        assert "debug" in script

    def test_config_file_handling(self):
        script = generate_debug_script(["squeezeplay"])
        assert "/etc/squeezeplay.conf" in script
        assert "sed -i" in script

    def test_empty_services(self):
        script = generate_debug_script([])
        assert "#!/bin/sh" in script
        assert "Debug logging configured" in script


# ---------------------------------------------------------------------------
# write_sd_card
# ---------------------------------------------------------------------------

class TestWriteSdCard:

    def test_write_single_script(self, tmp_path):
        script = BootScript(
            name="squeezeos-boot.sh",
            content="#!/bin/sh\necho hello\n",
            description="Boot script",
            run_on=BootScriptType.EVERY_BOOT,
        )
        written = write_sd_card([script], str(tmp_path))
        assert len(written) == 1
        assert (tmp_path / "squeezeos-boot.sh").exists()
        assert (tmp_path / "squeezeos-boot.sh").read_text() == "#!/bin/sh\necho hello\n"

    def test_write_multiple_scripts(self, tmp_path):
        scripts = [
            BootScript("a.sh", "#!/bin/sh\n", "Script A", BootScriptType.EVERY_BOOT),
            BootScript("b.sh", "#!/bin/sh\n", "Script B", BootScriptType.POST_RESET),
        ]
        written = write_sd_card(scripts, str(tmp_path))
        assert len(written) == 2
        assert (tmp_path / "a.sh").exists()
        assert (tmp_path / "b.sh").exists()

    def test_write_to_nonexistent_path(self):
        script = BootScript("a.sh", "content", "desc", BootScriptType.EVERY_BOOT)
        with pytest.raises(FileNotFoundError):
            write_sd_card([script], "/nonexistent/path/that/does/not/exist")

    def test_write_empty_list(self, tmp_path):
        written = write_sd_card([], str(tmp_path))
        assert written == []


# ---------------------------------------------------------------------------
# validate_sd_layout
# ---------------------------------------------------------------------------

class TestValidateSdLayout:

    def test_valid_layout_with_boot_script(self, tmp_path):
        (tmp_path / "squeezeos-boot.sh").write_text("#!/bin/sh\n")
        result = validate_sd_layout(str(tmp_path))
        assert result["valid"] is True
        assert "squeezeos-boot.sh" in result["found_scripts"]
        assert len(result["errors"]) == 0

    def test_valid_layout_with_all_scripts(self, tmp_path):
        (tmp_path / "squeezeos-boot.sh").write_text("#!/bin/sh\n")
        (tmp_path / "squeezeos-post-reset.sh").write_text("#!/bin/sh\n")
        (tmp_path / "squeezeos.patch").write_text("patch content\n")
        result = validate_sd_layout(str(tmp_path))
        assert result["valid"] is True
        assert len(result["found_scripts"]) == 3
        assert len(result["warnings"]) == 0

    def test_invalid_no_scripts(self, tmp_path):
        result = validate_sd_layout(str(tmp_path))
        assert result["valid"] is False
        assert any("No boot scripts" in e for e in result["errors"])

    def test_invalid_path(self):
        result = validate_sd_layout("/nonexistent/path")
        assert result["valid"] is False
        assert any("does not exist" in e for e in result["errors"])

    def test_empty_script_warning(self, tmp_path):
        (tmp_path / "squeezeos-boot.sh").write_text("")
        result = validate_sd_layout(str(tmp_path))
        # Empty file found but warned about
        assert "squeezeos-boot.sh" in result["found_scripts"]
        assert any("empty" in w for w in result["warnings"])

    def test_partial_scripts(self, tmp_path):
        (tmp_path / "squeezeos.patch").write_text("patch\n")
        result = validate_sd_layout(str(tmp_path))
        assert result["valid"] is True
        assert "squeezeos.patch" in result["found_scripts"]
        # Warnings for missing scripts
        assert any("squeezeos-boot.sh" in w for w in result["warnings"])
