"""Tests for the end-to-end deployment pipeline orchestrator."""

from __future__ import annotations

import hashlib
import textwrap
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch, call

import pytest

from tools.deploy.pipeline import (
    DeployPipeline,
    DeployPipelineConfig,
    PipelineStage,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    STATUS_SKIPPED,
    STATUS_SUCCESS,
    format_pipeline_report,
    _make_device_config,
    _ssh_cmd,
)
from tools.deploy.deployer import DeployResult
from tools.device.connector import ConnectionStatus, DeviceConfig


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def base_config():
    """Minimal pipeline config for testing."""
    return DeployPipelineConfig(
        host="192.168.1.100",
        port=22,
        user="root",
        password="1234",
        skip_firmware=True,
        skip_provision=True,
        skip_services=True,
    )


@pytest.fixture
def full_config(tmp_path):
    """Full pipeline config with all stages enabled."""
    fw_path = tmp_path / "firmware.bin"
    fw_path.write_bytes(b"fake firmware content for testing")
    return DeployPipelineConfig(
        host="192.168.1.100",
        port=22,
        user="root",
        password="1234",
        firmware_path=str(fw_path),
        services=["shairport-sync", "snapclient"],
        audio_path="internal-dac",
        enable_tmpfs=True,
        enable_logrotate=True,
        skip_firmware=False,
        skip_provision=False,
        skip_services=False,
        dry_run=False,
    )


def _mock_connection_ok():
    """Return a mock DeviceConnection that reports healthy device."""
    mock_conn = MagicMock()
    mock_conn.test_connection.return_value = ConnectionStatus(
        connected=True,
        latency_ms=12.5,
        firmware_version="2.6.35-squeezeos",
        uptime_seconds=3600,
    )
    mock_conn.get_active_partition.return_value = "A"
    mock_conn.get_memory_usage.return_value = {
        "MemTotal": 65536,
        "MemFree": 32000,
    }
    mock_conn.get_running_services.return_value = [
        "sshd", "squeezelite", "shairport-sync",
    ]
    mock_conn.upload_file.return_value = True
    return mock_conn


def _mock_connection_fail():
    """Return a mock DeviceConnection that reports unreachable device."""
    mock_conn = MagicMock()
    mock_conn.test_connection.return_value = ConnectionStatus(
        connected=False,
        latency_ms=0.0,
        firmware_version="",
        uptime_seconds=0,
        error="Connection refused",
    )
    return mock_conn


# ---------------------------------------------------------------------------
# DeployPipelineConfig tests
# ---------------------------------------------------------------------------


class TestDeployPipelineConfig:
    def test_defaults(self):
        cfg = DeployPipelineConfig(host="10.0.0.1")
        assert cfg.port == 22
        assert cfg.user == "root"
        assert cfg.password == ""
        assert cfg.firmware_path == ""
        assert cfg.services == []
        assert cfg.audio_path == "internal-dac"
        assert cfg.enable_tmpfs is True
        assert cfg.enable_logrotate is True
        assert cfg.skip_firmware is False
        assert cfg.skip_provision is False
        assert cfg.skip_services is False
        assert cfg.dry_run is False

    def test_custom_values(self):
        cfg = DeployPipelineConfig(
            host="10.0.0.2",
            port=2222,
            user="admin",
            password="secret",
            services=["snapclient"],
            skip_firmware=True,
        )
        assert cfg.port == 2222
        assert cfg.user == "admin"
        assert cfg.skip_firmware is True
        assert cfg.services == ["snapclient"]


# ---------------------------------------------------------------------------
# PipelineStage tests
# ---------------------------------------------------------------------------


class TestPipelineStage:
    def test_defaults(self):
        s = PipelineStage(name="test")
        assert s.name == "test"
        assert s.status == STATUS_PENDING
        assert s.duration_seconds == 0.0
        assert s.message == ""
        assert s.substeps == []

    def test_custom(self):
        s = PipelineStage(
            name="firmware",
            status=STATUS_SUCCESS,
            duration_seconds=4.2,
            message="Flashed OK",
            substeps=["step1", "step2"],
        )
        assert s.duration_seconds == 4.2
        assert len(s.substeps) == 2


# ---------------------------------------------------------------------------
# Helper function tests
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_make_device_config(self):
        cfg = DeployPipelineConfig(host="10.0.0.1", port=2222, user="admin", password="pw")
        dc = _make_device_config(cfg)
        assert isinstance(dc, DeviceConfig)
        assert dc.host == "10.0.0.1"
        assert dc.port == 2222
        assert dc.user == "admin"

    def test_make_device_config_empty_password(self):
        cfg = DeployPipelineConfig(host="10.0.0.1", password="")
        dc = _make_device_config(cfg)
        assert dc.password is None


# ---------------------------------------------------------------------------
# Preflight stage tests
# ---------------------------------------------------------------------------


class TestPreflightStage:
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_preflight_success(self, mock_dc_cls, base_config):
        mock_dc_cls.return_value = _mock_connection_ok()
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_preflight()
        assert stage.status == STATUS_SUCCESS
        assert "Preflight checks passed" in stage.message
        assert any("reachable" in s.lower() for s in stage.substeps)

    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_preflight_device_unreachable(self, mock_dc_cls, base_config):
        mock_dc_cls.return_value = _mock_connection_fail()
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_preflight()
        assert stage.status == STATUS_FAILED
        assert "not reachable" in stage.message.lower()

    def test_preflight_dry_run(self, base_config):
        base_config.dry_run = True
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_preflight(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)


# ---------------------------------------------------------------------------
# Firmware stage tests
# ---------------------------------------------------------------------------


class TestFirmwareStage:
    def test_firmware_no_path(self, base_config):
        base_config.firmware_path = ""
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_firmware()
        assert stage.status == STATUS_FAILED
        assert "No firmware path" in stage.message

    def test_firmware_file_not_found(self, base_config):
        base_config.firmware_path = "/nonexistent/firmware.bin"
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_firmware()
        assert stage.status == STATUS_FAILED
        assert "not found" in stage.message.lower()

    def test_firmware_dry_run(self, base_config, tmp_path):
        fw = tmp_path / "test.bin"
        fw.write_bytes(b"firmware")
        base_config.firmware_path = str(fw)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_firmware(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)

    @patch("tools.deploy.pipeline.wait_for_device", return_value=True)
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_firmware_full_flow(self, mock_dc_cls, mock_ssh, mock_wait, full_config):
        fw_data = Path(full_config.firmware_path).read_bytes()
        expected_checksum = hashlib.sha256(fw_data).hexdigest()

        mock_conn = _mock_connection_ok()
        mock_dc_cls.return_value = mock_conn

        # ssh_cmd responses: sha256sum, flash, fw_setenv, reboot
        mock_ssh.side_effect = [
            (expected_checksum + "\n", "", 0),  # sha256sum
            ("", "", 0),                          # flash_eraseall && nandwrite
            ("", "", 0),                          # fw_setenv
            ("", "", 0),                          # reboot
        ]

        pipeline = DeployPipeline(full_config)
        pipeline._device_info["active_partition"] = "A"
        stage = pipeline._stage_firmware()

        assert stage.status == STATUS_SUCCESS
        assert "partition b" in stage.message.lower()

    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_firmware_checksum_mismatch(self, mock_dc_cls, mock_ssh, full_config):
        mock_dc_cls.return_value = _mock_connection_ok()
        mock_ssh.return_value = ("badchecksum\n", "", 0)

        pipeline = DeployPipeline(full_config)
        pipeline._device_info["active_partition"] = "A"
        stage = pipeline._stage_firmware()

        assert stage.status == STATUS_FAILED
        assert "checksum" in stage.message.lower()

    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_firmware_upload_fails(self, mock_dc_cls, mock_ssh, full_config):
        mock_conn = _mock_connection_ok()
        mock_conn.upload_file.return_value = False
        mock_dc_cls.return_value = mock_conn

        pipeline = DeployPipeline(full_config)
        pipeline._device_info["active_partition"] = "A"
        stage = pipeline._stage_firmware()

        assert stage.status == STATUS_FAILED
        assert "upload" in stage.message.lower()


# ---------------------------------------------------------------------------
# Provision stage tests
# ---------------------------------------------------------------------------


class TestProvisionStage:
    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd", return_value=("", "", 0))
    def test_provision_success(self, mock_ssh, mock_deploy, base_config):
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/fstab.d/tmpfs.conf", success=True
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_provision()
        assert stage.status == STATUS_SUCCESS
        assert mock_deploy.call_count == 2  # tmpfs + logrotate

    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd", return_value=("", "", 0))
    def test_provision_tmpfs_only(self, mock_ssh, mock_deploy, base_config):
        base_config.enable_logrotate = False
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/fstab.d/tmpfs.conf", success=True
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_provision()
        assert stage.status == STATUS_SUCCESS
        assert mock_deploy.call_count == 1

    @patch("tools.deploy.pipeline.deploy_config")
    def test_provision_tmpfs_failure(self, mock_deploy, base_config):
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/fstab.d/tmpfs.conf",
            success=False,
            error="Permission denied",
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_provision()
        assert stage.status == STATUS_FAILED
        assert "tmpfs" in stage.message.lower()

    def test_provision_dry_run(self, base_config):
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_provision(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)

    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd", return_value=("", "", 0))
    def test_provision_both_disabled(self, mock_ssh, mock_deploy, base_config):
        base_config.enable_tmpfs = False
        base_config.enable_logrotate = False
        mock_deploy.return_value = DeployResult(
            remote_path="", success=True
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_provision()
        assert stage.status == STATUS_SUCCESS
        assert mock_deploy.call_count == 0


# ---------------------------------------------------------------------------
# Audio stage tests
# ---------------------------------------------------------------------------


class TestAudioStage:
    @patch("tools.deploy.pipeline.deploy_config")
    def test_audio_success(self, mock_deploy, base_config):
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf", success=True, diff=""
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_audio()
        assert stage.status == STATUS_SUCCESS
        assert "audio" in stage.message.lower()

    @patch("tools.deploy.pipeline.deploy_config")
    def test_audio_failure(self, mock_deploy, base_config):
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf",
            success=False,
            error="Write failed",
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_audio()
        assert stage.status == STATUS_FAILED

    def test_audio_dry_run(self, base_config):
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_audio(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)

    @patch("tools.deploy.pipeline.deploy_config")
    def test_audio_reports_config_change(self, mock_deploy, base_config):
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf",
            success=True,
            diff="--- a\n+++ b\n@@ -1 +1 @@\n-old\n+new",
        )
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_audio()
        assert stage.status == STATUS_SUCCESS
        assert any("changed" in s.lower() for s in stage.substeps)


# ---------------------------------------------------------------------------
# Services stage tests
# ---------------------------------------------------------------------------


class TestServicesStage:
    def test_services_empty_list(self, base_config):
        base_config.services = []
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_services()
        assert stage.status == STATUS_SUCCESS
        assert "No services" in stage.message

    @patch("tools.deploy.pipeline._ssh_cmd")
    def test_services_install_success(self, mock_ssh, base_config):
        base_config.services = ["shairport-sync"]
        mock_ssh.side_effect = [
            ("", "", 0),  # opkg install
            ("", "", 0),  # enable + start
        ]
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_services()
        assert stage.status == STATUS_SUCCESS
        assert "1 service" in stage.message

    @patch("tools.deploy.pipeline._ssh_cmd")
    def test_services_install_fails(self, mock_ssh, base_config):
        base_config.services = ["broken-service"]
        mock_ssh.return_value = ("", "Package not found", 1)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_services()
        assert stage.status == STATUS_FAILED
        assert "broken-service" in stage.message

    @patch("tools.deploy.pipeline._ssh_cmd")
    def test_services_multiple(self, mock_ssh, base_config):
        base_config.services = ["svc1", "svc2"]
        mock_ssh.return_value = ("", "", 0)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_services()
        assert stage.status == STATUS_SUCCESS
        assert "2 service" in stage.message

    def test_services_dry_run(self, base_config):
        base_config.services = ["shairport-sync", "snapclient"]
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_services(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert len(stage.substeps) == 2
        assert all("dry-run" in s for s in stage.substeps)


# ---------------------------------------------------------------------------
# Verify stage tests
# ---------------------------------------------------------------------------


class TestVerifyStage:
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_verify_success(self, mock_dc_cls, mock_ssh, base_config):
        mock_dc_cls.return_value = _mock_connection_ok()
        mock_ssh.return_value = (" 0 [card0]: IMX - IMX\n", "", 0)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_verify()
        assert stage.status == STATUS_SUCCESS

    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_verify_device_unreachable(self, mock_dc_cls, base_config):
        mock_dc_cls.return_value = _mock_connection_fail()
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_verify()
        assert stage.status == STATUS_FAILED
        assert "not reachable" in stage.message.lower()

    def test_verify_dry_run(self, base_config):
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_verify(dry_run=True)
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)

    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_verify_checks_services(self, mock_dc_cls, mock_ssh, base_config):
        base_config.services = ["shairport-sync"]
        mock_conn = _mock_connection_ok()
        mock_dc_cls.return_value = mock_conn
        mock_ssh.return_value = ("[card0]\n", "", 0)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_verify()
        assert stage.status == STATUS_SUCCESS
        assert any("shairport-sync" in s for s in stage.substeps)

    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_verify_high_memory(self, mock_dc_cls, mock_ssh, base_config):
        mock_conn = _mock_connection_ok()
        mock_conn.get_memory_usage.return_value = {
            "MemTotal": 65536,
            "MemFree": 3000,
        }
        mock_dc_cls.return_value = mock_conn
        mock_ssh.return_value = ("[card0]\n", "", 0)
        pipeline = DeployPipeline(base_config)
        stage = pipeline._stage_verify()
        assert stage.status == STATUS_SUCCESS
        assert any("90%" in s for s in stage.substeps)


# ---------------------------------------------------------------------------
# Full pipeline execution tests
# ---------------------------------------------------------------------------


class TestFullPipeline:
    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_minimal_pipeline(self, mock_dc_cls, mock_ssh, mock_deploy, base_config):
        """Pipeline with all optional stages skipped."""
        mock_dc_cls.return_value = _mock_connection_ok()
        mock_ssh.return_value = ("[card0]\n", "", 0)
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf", success=True
        )

        pipeline = DeployPipeline(base_config)
        stages = pipeline.run()

        names = [s.name for s in stages]
        assert "preflight" in names
        assert "audio" in names
        assert "verify" in names
        assert "firmware" not in names
        assert "provision" not in names
        assert "services" not in names

    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_failure_skips_subsequent(self, mock_dc_cls, mock_ssh, mock_deploy, base_config):
        """If preflight fails, all subsequent stages are skipped."""
        mock_dc_cls.return_value = _mock_connection_fail()

        pipeline = DeployPipeline(base_config)
        stages = pipeline.run()

        assert stages[0].name == "preflight"
        assert stages[0].status == STATUS_FAILED
        for s in stages[1:]:
            assert s.status == STATUS_SKIPPED

    def test_dry_run_full_pipeline(self):
        cfg = DeployPipelineConfig(
            host="10.0.0.1",
            firmware_path="/fake/fw.bin",
            services=["svc1"],
            dry_run=True,
        )
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()

        names = [s.name for s in stages]
        assert "preflight" in names
        assert "firmware" in names
        assert "provision" in names
        assert "audio" in names
        assert "services" in names
        assert "verify" in names

        for s in stages:
            assert s.status == STATUS_SUCCESS

    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_audio_failure_skips_verify(self, mock_dc_cls, mock_ssh, mock_deploy, base_config):
        mock_dc_cls.return_value = _mock_connection_ok()
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf",
            success=False,
            error="Write failed",
        )

        pipeline = DeployPipeline(base_config)
        stages = pipeline.run()

        audio_stage = [s for s in stages if s.name == "audio"][0]
        assert audio_stage.status == STATUS_FAILED

        verify_stage = [s for s in stages if s.name == "verify"][0]
        assert verify_stage.status == STATUS_SKIPPED

    @patch("tools.deploy.pipeline.deploy_config")
    @patch("tools.deploy.pipeline._ssh_cmd")
    @patch("tools.deploy.pipeline.DeviceConnection")
    def test_stages_have_timing(self, mock_dc_cls, mock_ssh, mock_deploy, base_config):
        mock_dc_cls.return_value = _mock_connection_ok()
        mock_ssh.return_value = ("[card0]\n", "", 0)
        mock_deploy.return_value = DeployResult(
            remote_path="/etc/asound.conf", success=True
        )

        pipeline = DeployPipeline(base_config)
        stages = pipeline.run()

        for s in stages:
            assert isinstance(s.duration_seconds, float)
            assert s.duration_seconds >= 0.0


# ---------------------------------------------------------------------------
# Skip flags tests
# ---------------------------------------------------------------------------


class TestSkipFlags:
    def test_skip_firmware(self):
        cfg = DeployPipelineConfig(host="x", skip_firmware=True, dry_run=True)
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()
        names = [s.name for s in stages]
        assert "firmware" not in names

    def test_skip_provision(self):
        cfg = DeployPipelineConfig(host="x", skip_provision=True, dry_run=True)
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()
        names = [s.name for s in stages]
        assert "provision" not in names

    def test_skip_services(self):
        cfg = DeployPipelineConfig(host="x", skip_services=True, dry_run=True)
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()
        names = [s.name for s in stages]
        assert "services" not in names

    def test_no_skips(self):
        cfg = DeployPipelineConfig(
            host="x",
            firmware_path="/fake",
            services=["svc"],
            skip_firmware=False,
            skip_provision=False,
            skip_services=False,
            dry_run=True,
        )
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()
        names = [s.name for s in stages]
        assert "firmware" in names
        assert "provision" in names
        assert "services" in names

    def test_all_skips(self):
        cfg = DeployPipelineConfig(
            host="x",
            skip_firmware=True,
            skip_provision=True,
            skip_services=True,
            dry_run=True,
        )
        pipeline = DeployPipeline(cfg)
        stages = pipeline.run()
        names = [s.name for s in stages]
        assert names == ["preflight", "audio", "verify"]


# ---------------------------------------------------------------------------
# Rollback tests
# ---------------------------------------------------------------------------


class TestRollback:
    def test_rollback_no_previous_partition(self, base_config):
        pipeline = DeployPipeline(base_config)
        stage = pipeline.rollback()
        assert stage.status == STATUS_FAILED
        assert "No previous partition" in stage.message

    @patch("tools.deploy.pipeline.wait_for_device", return_value=True)
    @patch("tools.deploy.pipeline._ssh_cmd")
    def test_rollback_success(self, mock_ssh, mock_wait, base_config):
        mock_ssh.side_effect = [
            ("", "", 0),  # fw_setenv
            ("", "", 0),  # reboot
        ]
        pipeline = DeployPipeline(base_config)
        pipeline._previous_partition = "A"
        stage = pipeline.rollback()
        assert stage.status == STATUS_SUCCESS
        assert any("partition" in s.lower() for s in stage.substeps)

    @patch("tools.deploy.pipeline._ssh_cmd")
    def test_rollback_fw_setenv_fails(self, mock_ssh, base_config):
        mock_ssh.return_value = ("", "fw_setenv: not found", 127)
        pipeline = DeployPipeline(base_config)
        pipeline._previous_partition = "B"
        stage = pipeline.rollback()
        assert stage.status == STATUS_FAILED
        assert "switch boot" in stage.message.lower() or "failed" in stage.message.lower()

    @patch("tools.deploy.pipeline.wait_for_device", return_value=False)
    @patch("tools.deploy.pipeline._ssh_cmd", return_value=("", "", 0))
    def test_rollback_reboot_timeout(self, mock_ssh, mock_wait, base_config):
        pipeline = DeployPipeline(base_config)
        pipeline._previous_partition = "A"
        stage = pipeline.rollback()
        assert stage.status == STATUS_FAILED
        assert "timed out" in stage.message.lower()

    def test_rollback_dry_run(self, base_config):
        base_config.dry_run = True
        pipeline = DeployPipeline(base_config)
        pipeline._previous_partition = "B"
        stage = pipeline.rollback()
        assert stage.status == STATUS_SUCCESS
        assert any("dry-run" in s for s in stage.substeps)


# ---------------------------------------------------------------------------
# Report formatting tests
# ---------------------------------------------------------------------------


class TestFormatReport:
    def test_empty_stages(self):
        report = format_pipeline_report([])
        assert "DEPLOYMENT PIPELINE REPORT" in report
        assert "Total: 0" in report

    def test_all_success(self):
        stages = [
            PipelineStage(name="preflight", status=STATUS_SUCCESS, duration_seconds=0.5, message="OK"),
            PipelineStage(name="audio", status=STATUS_SUCCESS, duration_seconds=1.2, message="Done"),
        ]
        report = format_pipeline_report(stages)
        assert "[OK]" in report
        assert "Success: 2" in report
        assert "Failed: 0" in report
        assert "Result: SUCCESS" in report

    def test_with_failure(self):
        stages = [
            PipelineStage(name="preflight", status=STATUS_SUCCESS, duration_seconds=0.3),
            PipelineStage(name="audio", status=STATUS_FAILED, duration_seconds=0.1, message="Write error"),
            PipelineStage(name="verify", status=STATUS_SKIPPED, message="Skipped"),
        ]
        report = format_pipeline_report(stages)
        assert "[FAIL]" in report
        assert "[SKIP]" in report
        assert "Result: FAILED" in report
        assert "Failed: 1" in report
        assert "Skipped: 1" in report

    def test_substeps_shown(self):
        stages = [
            PipelineStage(
                name="preflight",
                status=STATUS_SUCCESS,
                substeps=["Device reachable", "Firmware v1.0"],
            ),
        ]
        report = format_pipeline_report(stages)
        assert "Device reachable" in report
        assert "Firmware v1.0" in report

    def test_timing_shown(self):
        stages = [
            PipelineStage(name="test", status=STATUS_SUCCESS, duration_seconds=3.7),
        ]
        report = format_pipeline_report(stages)
        assert "3.7s" in report

    def test_total_time(self):
        stages = [
            PipelineStage(name="a", status=STATUS_SUCCESS, duration_seconds=1.0),
            PipelineStage(name="b", status=STATUS_SUCCESS, duration_seconds=2.0),
        ]
        report = format_pipeline_report(stages)
        assert "Time: 3.0s" in report
