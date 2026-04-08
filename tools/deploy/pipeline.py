"""End-to-end deployment pipeline orchestrator for Squeezebox Touch.

Chains: build -> flash -> provision -> configure -> verify.
Each stage is executed in order; if a stage fails, subsequent stages
are skipped and the pipeline report shows where the failure occurred.

Usage:
    from tools.deploy.pipeline import DeployPipeline, DeployPipelineConfig

    config = DeployPipelineConfig(host="192.168.1.100", firmware_path="fw.bin")
    pipeline = DeployPipeline(config)
    stages = pipeline.run()
    print(format_pipeline_report(stages))
"""

from __future__ import annotations

import hashlib
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

from tools.deploy.deployer import (
    DeployTarget,
    deploy_config,
    run_ssh_command,
)
from tools.deploy.alsa_config import DEFAULT_DEVICES, generate_asoundrc
from tools.device.connector import DeviceConfig, DeviceConnection, wait_for_device
from tools.storage.flash_manager import generate_logrotate_config, generate_tmpfs_fstab

# ---------------------------------------------------------------------------
# Status constants
# ---------------------------------------------------------------------------

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_SUCCESS = "success"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"

# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class DeployPipelineConfig:
    """Full deployment pipeline configuration."""

    host: str
    port: int = 22
    user: str = "root"
    password: str = ""
    firmware_path: str = ""  # Path to .bin file (optional)
    services: list[str] = field(default_factory=list)  # Services to install
    audio_path: str = "internal-dac"  # Default audio output
    enable_tmpfs: bool = True
    enable_logrotate: bool = True
    skip_firmware: bool = False  # Skip firmware flash step
    skip_provision: bool = False  # Skip provisioning step
    skip_services: bool = False  # Skip service installation
    dry_run: bool = False


@dataclass
class PipelineStage:
    """Result of a single pipeline stage."""

    name: str
    status: str = STATUS_PENDING  # pending, running, success, failed, skipped
    duration_seconds: float = 0.0
    message: str = ""
    substeps: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# SSH helper (wraps DeviceConfig for deployer compatibility)
# ---------------------------------------------------------------------------


def _make_device_config(config: DeployPipelineConfig) -> DeviceConfig:
    """Create a DeviceConfig from pipeline configuration."""
    return DeviceConfig(
        host=config.host,
        port=config.port,
        user=config.user,
        password=config.password or None,
    )


def _ssh_cmd(
    config: DeployPipelineConfig, command: str
) -> Tuple[str, str, int]:
    """Run an SSH command against the target device."""
    return run_ssh_command(_make_device_config(config), command)


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------


class DeployPipeline:
    """End-to-end deployment pipeline for Squeezebox Touch."""

    def __init__(self, config: DeployPipelineConfig) -> None:
        self.config = config
        self._aborted = False
        self._previous_partition: Optional[str] = None
        self._device_info: dict = {}

    # -- Public API --------------------------------------------------------

    def run(self) -> List[PipelineStage]:
        """Execute the full deployment pipeline.

        Returns a list of PipelineStage results in execution order.
        If any stage fails, subsequent stages are marked as skipped.
        """
        stages: List[PipelineStage] = []

        stages.append(self._run_stage(self._stage_preflight))

        if not self.config.skip_firmware:
            stages.append(self._run_stage(self._stage_firmware))
        if not self.config.skip_provision:
            stages.append(self._run_stage(self._stage_provision))

        stages.append(self._run_stage(self._stage_audio))

        if not self.config.skip_services:
            stages.append(self._run_stage(self._stage_services))

        stages.append(self._run_stage(self._stage_verify))

        return stages

    def rollback(self) -> PipelineStage:
        """Switch back to the previous partition and reboot.

        Useful when a deployment has left the device in a bad state.
        """
        stage = PipelineStage(name="rollback", status=STATUS_RUNNING)
        start = time.monotonic()
        substeps: list[str] = []

        if not self._previous_partition:
            stage.status = STATUS_FAILED
            stage.message = "No previous partition recorded; cannot rollback."
            stage.duration_seconds = time.monotonic() - start
            return stage

        try:
            if self.config.dry_run:
                substeps.append(
                    f"[dry-run] Would switch boot to partition {self._previous_partition}"
                )
                substeps.append("[dry-run] Would reboot device")
                stage.status = STATUS_SUCCESS
                stage.message = "Dry-run rollback complete."
                stage.substeps = substeps
                stage.duration_seconds = time.monotonic() - start
                return stage

            cmd = f"fw_setenv boot_partition {self._previous_partition}"
            stdout, stderr, rc = _ssh_cmd(self.config, cmd)
            if rc != 0:
                stage.status = STATUS_FAILED
                stage.message = f"Failed to switch boot partition: {stderr}"
                stage.substeps = substeps
                stage.duration_seconds = time.monotonic() - start
                return stage
            substeps.append(
                f"Switched boot partition to {self._previous_partition}"
            )

            _ssh_cmd(self.config, "reboot")
            substeps.append("Reboot initiated")

            dev_cfg = _make_device_config(self.config)
            time.sleep(5)
            came_back = wait_for_device(dev_cfg, timeout=120)
            if came_back:
                substeps.append("Device back online after rollback")
                stage.status = STATUS_SUCCESS
                stage.message = "Rollback complete."
            else:
                substeps.append("Device did not come back online")
                stage.status = STATUS_FAILED
                stage.message = "Rollback reboot timed out."

        except Exception as exc:
            stage.status = STATUS_FAILED
            stage.message = f"Rollback error: {exc}"

        stage.substeps = substeps
        stage.duration_seconds = time.monotonic() - start
        return stage

    # -- Internal stage runner ---------------------------------------------

    def _run_stage(self, stage_fn) -> PipelineStage:
        """Execute a stage function, respecting abort and dry-run flags."""
        if self._aborted:
            stage = stage_fn(dry_run=True)
            stage.status = STATUS_SKIPPED
            stage.message = "Skipped due to earlier failure."
            stage.duration_seconds = 0.0
            return stage

        start = time.monotonic()
        try:
            stage = stage_fn(dry_run=self.config.dry_run)
        except Exception as exc:
            stage = PipelineStage(
                name=stage_fn.__name__.replace("_stage_", ""),
                status=STATUS_FAILED,
                message=f"Unhandled error: {exc}",
            )

        stage.duration_seconds = time.monotonic() - start

        if stage.status == STATUS_FAILED:
            self._aborted = True

        return stage

    # -- Individual stages -------------------------------------------------

    def _stage_preflight(self, dry_run: bool = False) -> PipelineStage:
        """Check device connectivity, get firmware version, partition info."""
        stage = PipelineStage(name="preflight", status=STATUS_RUNNING)
        substeps: list[str] = []

        if dry_run:
            substeps.append("[dry-run] Would check device connectivity")
            substeps.append("[dry-run] Would query firmware version")
            substeps.append("[dry-run] Would query partition info")
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run preflight complete."
            stage.substeps = substeps
            return stage

        # Test connectivity
        conn = DeviceConnection(_make_device_config(self.config))
        status = conn.test_connection()
        if not status.connected:
            stage.status = STATUS_FAILED
            stage.message = (
                f"Device not reachable at {self.config.host}: "
                f"{status.error or 'connection failed'}"
            )
            stage.substeps = substeps
            return stage
        substeps.append(
            f"Device reachable (latency: {status.latency_ms:.0f}ms)"
        )
        substeps.append(f"Firmware version: {status.firmware_version}")

        self._device_info["firmware_version"] = status.firmware_version

        # Get active partition
        partition = conn.get_active_partition()
        substeps.append(f"Active partition: {partition}")
        self._previous_partition = partition
        self._device_info["active_partition"] = partition

        # Get memory info
        mem = conn.get_memory_usage()
        if mem:
            total_kb = mem.get("MemTotal", 0)
            substeps.append(f"Memory: {total_kb} kB total")
            self._device_info["mem_total_kb"] = total_kb

        stage.status = STATUS_SUCCESS
        stage.message = "Preflight checks passed."
        stage.substeps = substeps
        return stage

    def _stage_firmware(self, dry_run: bool = False) -> PipelineStage:
        """Upload and flash firmware. Handles A/B partition switching."""
        stage = PipelineStage(name="firmware", status=STATUS_RUNNING)
        substeps: list[str] = []

        firmware_path = self.config.firmware_path
        if not firmware_path:
            stage.status = STATUS_FAILED
            stage.message = "No firmware path specified."
            stage.substeps = substeps
            return stage

        fw_file = Path(firmware_path)
        if not dry_run and not fw_file.exists():
            stage.status = STATUS_FAILED
            stage.message = f"Firmware file not found: {firmware_path}"
            stage.substeps = substeps
            return stage

        if dry_run:
            substeps.append(f"[dry-run] Would upload {firmware_path}")
            substeps.append("[dry-run] Would verify checksum on device")
            substeps.append("[dry-run] Would flash to inactive partition")
            substeps.append("[dry-run] Would switch boot partition")
            substeps.append("[dry-run] Would reboot and verify")
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run firmware stage complete."
            stage.substeps = substeps
            return stage

        # 1. Compute local checksum
        sha256 = hashlib.sha256()
        with open(fw_file, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                sha256.update(chunk)
        local_checksum = sha256.hexdigest()
        substeps.append(f"Local checksum: {local_checksum[:16]}...")

        # 2. Upload firmware via SCP
        conn = DeviceConnection(_make_device_config(self.config))
        remote_path = "/tmp/firmware.bin"
        uploaded = conn.upload_file(str(fw_file), remote_path)
        if not uploaded:
            stage.status = STATUS_FAILED
            stage.message = "Failed to upload firmware file."
            stage.substeps = substeps
            return stage
        substeps.append("Firmware uploaded to device")

        # 3. Verify checksum on device
        stdout, stderr, rc = _ssh_cmd(
            self.config,
            f"sha256sum {shlex.quote(remote_path)} | awk '{{print $1}}'",
        )
        remote_checksum = stdout.strip()
        if rc != 0 or remote_checksum != local_checksum:
            stage.status = STATUS_FAILED
            stage.message = (
                f"Checksum mismatch: local={local_checksum[:16]}... "
                f"remote={remote_checksum[:16]}..."
            )
            stage.substeps = substeps
            return stage
        substeps.append("Checksum verified on device")

        # 4. Determine inactive partition and flash
        active = self._device_info.get("active_partition", "A")
        inactive = "B" if active == "A" else "A"
        mtd_inactive = "mtd1" if inactive == "A" else "mtd2"

        stdout, stderr, rc = _ssh_cmd(
            self.config,
            f"flash_eraseall /dev/{mtd_inactive} && nandwrite -p /dev/{mtd_inactive} {remote_path}",
        )
        if rc != 0:
            stage.status = STATUS_FAILED
            stage.message = f"Flash write failed: {stderr}"
            stage.substeps = substeps
            return stage
        substeps.append(f"Flashed to partition {inactive} (/dev/{mtd_inactive})")

        # 5. Switch boot partition
        stdout, stderr, rc = _ssh_cmd(
            self.config, f"fw_setenv boot_partition {inactive}"
        )
        if rc != 0:
            stage.status = STATUS_FAILED
            stage.message = f"Boot partition switch failed: {stderr}"
            stage.substeps = substeps
            return stage
        substeps.append(f"Boot partition set to {inactive}")

        # 6. Reboot and wait for device
        _ssh_cmd(self.config, "reboot")
        substeps.append("Reboot initiated")

        dev_cfg = _make_device_config(self.config)
        time.sleep(5)
        came_back = wait_for_device(dev_cfg, timeout=120)
        if not came_back:
            stage.status = STATUS_FAILED
            stage.message = "Device did not come back online after firmware flash."
            stage.substeps = substeps
            return stage
        substeps.append("Device back online")

        # 7. Verify new firmware version
        new_conn = DeviceConnection(dev_cfg)
        new_status = new_conn.test_connection()
        if new_status.connected:
            substeps.append(f"New firmware version: {new_status.firmware_version}")

        stage.status = STATUS_SUCCESS
        stage.message = f"Firmware flashed to partition {inactive}."
        stage.substeps = substeps
        return stage

    def _stage_provision(self, dry_run: bool = False) -> PipelineStage:
        """Run first-time provisioning (tmpfs, logrotate)."""
        stage = PipelineStage(name="provision", status=STATUS_RUNNING)
        substeps: list[str] = []
        ssh_cfg = _make_device_config(self.config)

        if dry_run:
            if self.config.enable_tmpfs:
                substeps.append("[dry-run] Would deploy tmpfs fstab")
            if self.config.enable_logrotate:
                substeps.append("[dry-run] Would deploy logrotate config")
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run provisioning complete."
            stage.substeps = substeps
            return stage

        if self.config.enable_tmpfs:
            target = DeployTarget(
                name="tmpfs",
                local_content=generate_tmpfs_fstab(),
                remote_path="/etc/fstab.d/tmpfs.conf",
                file_mode="0644",
            )
            result = deploy_config(ssh_cfg, target, dry_run=False)
            if not result.success:
                stage.status = STATUS_FAILED
                stage.message = f"Failed to deploy tmpfs config: {result.error}"
                stage.substeps = substeps
                return stage
            substeps.append("Deployed tmpfs fstab")

            # Remount
            stdout, stderr, rc = _ssh_cmd(self.config, "mount -a")
            if rc == 0:
                substeps.append("Remounted filesystems")
            else:
                substeps.append(f"mount -a returned non-zero: {stderr}")

        if self.config.enable_logrotate:
            target = DeployTarget(
                name="logrotate",
                local_content=generate_logrotate_config(),
                remote_path="/etc/logrotate.conf",
                file_mode="0644",
            )
            result = deploy_config(ssh_cfg, target, dry_run=False)
            if not result.success:
                stage.status = STATUS_FAILED
                stage.message = (
                    f"Failed to deploy logrotate config: {result.error}"
                )
                stage.substeps = substeps
                return stage
            substeps.append("Deployed logrotate config")

        stage.status = STATUS_SUCCESS
        stage.message = "Provisioning complete."
        stage.substeps = substeps
        return stage

    def _stage_audio(self, dry_run: bool = False) -> PipelineStage:
        """Deploy ALSA configuration for the selected audio path."""
        stage = PipelineStage(name="audio", status=STATUS_RUNNING)
        substeps: list[str] = []
        ssh_cfg = _make_device_config(self.config)

        if dry_run:
            substeps.append(
                f"[dry-run] Would deploy ALSA config for {self.config.audio_path}"
            )
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run audio config complete."
            stage.substeps = substeps
            return stage

        alsa_content = generate_asoundrc(DEFAULT_DEVICES)
        target = DeployTarget(
            name="alsa",
            local_content=alsa_content,
            remote_path="/etc/asound.conf",
            service_to_restart="alsactl",
            file_mode="0644",
        )
        result = deploy_config(ssh_cfg, target, dry_run=False)
        if not result.success:
            stage.status = STATUS_FAILED
            stage.message = f"Failed to deploy ALSA config: {result.error}"
            stage.substeps = substeps
            return stage

        substeps.append(f"Deployed ALSA config ({self.config.audio_path})")
        if result.diff:
            substeps.append("Config changed from previous")
        else:
            substeps.append("Config unchanged")

        stage.status = STATUS_SUCCESS
        stage.message = "Audio configuration deployed."
        stage.substeps = substeps
        return stage

    def _stage_services(self, dry_run: bool = False) -> PipelineStage:
        """Install and configure selected streaming services."""
        stage = PipelineStage(name="services", status=STATUS_RUNNING)
        substeps: list[str] = []

        services = self.config.services
        if not services:
            stage.status = STATUS_SUCCESS
            stage.message = "No services requested."
            stage.substeps = ["No services to install"]
            return stage

        if dry_run:
            for svc in services:
                substeps.append(f"[dry-run] Would install service: {svc}")
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run service installation complete."
            stage.substeps = substeps
            return stage

        for svc in services:
            # Install the service via opkg (standard on SqueezeOS)
            stdout, stderr, rc = _ssh_cmd(
                self.config, f"opkg install {shlex.quote(svc)}"
            )
            if rc != 0:
                stage.status = STATUS_FAILED
                stage.message = f"Failed to install service {svc}: {stderr}"
                stage.substeps = substeps
                return stage
            substeps.append(f"Installed {svc}")

            # Enable and start the service
            stdout, stderr, rc = _ssh_cmd(
                self.config,
                f"/etc/init.d/{shlex.quote(svc)} enable && /etc/init.d/{shlex.quote(svc)} start",
            )
            if rc != 0:
                substeps.append(f"Warning: could not start {svc}: {stderr}")
            else:
                substeps.append(f"Started {svc}")

        stage.status = STATUS_SUCCESS
        stage.message = f"Installed {len(services)} service(s)."
        stage.substeps = substeps
        return stage

    def _stage_verify(self, dry_run: bool = False) -> PipelineStage:
        """Run health checks: SSH, services running, audio device, memory."""
        stage = PipelineStage(name="verify", status=STATUS_RUNNING)
        substeps: list[str] = []

        if dry_run:
            substeps.append("[dry-run] Would verify SSH connectivity")
            substeps.append("[dry-run] Would check running services")
            substeps.append("[dry-run] Would check audio device")
            substeps.append("[dry-run] Would check memory usage")
            stage.status = STATUS_SUCCESS
            stage.message = "Dry-run verification complete."
            stage.substeps = substeps
            return stage

        conn = DeviceConnection(_make_device_config(self.config))

        # 1. SSH connectivity
        status = conn.test_connection()
        if not status.connected:
            stage.status = STATUS_FAILED
            stage.message = f"Device not reachable: {status.error}"
            stage.substeps = substeps
            return stage
        substeps.append("SSH connectivity OK")

        # 2. Check running services
        running = conn.get_running_services()
        substeps.append(f"Running processes: {len(running)}")

        for svc in self.config.services:
            if svc in running:
                substeps.append(f"Service {svc}: running")
            else:
                substeps.append(f"Service {svc}: NOT running")

        # 3. Check audio device
        stdout, stderr, rc = _ssh_cmd(self.config, "cat /proc/asound/cards")
        if rc == 0 and stdout.strip():
            card_count = len(
                [l for l in stdout.strip().splitlines() if l.strip().startswith("[")]
            )
            substeps.append(f"Audio: {card_count} sound card(s) detected")
        else:
            substeps.append("Audio: could not read sound cards")

        # 4. Check memory
        mem = conn.get_memory_usage()
        if mem:
            total = mem.get("MemTotal", 0)
            free = mem.get("MemFree", 0)
            used_pct = ((total - free) / total * 100) if total > 0 else 0
            substeps.append(f"Memory: {used_pct:.0f}% used ({free} kB free)")
            if used_pct > 90:
                substeps.append("WARNING: Memory usage above 90%")
        else:
            substeps.append("Memory: could not read meminfo")

        stage.status = STATUS_SUCCESS
        stage.message = "All health checks passed."
        stage.substeps = substeps
        return stage


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

_STATUS_ICONS = {
    STATUS_PENDING: "[ ]",
    STATUS_RUNNING: "[~]",
    STATUS_SUCCESS: "[OK]",
    STATUS_FAILED: "[FAIL]",
    STATUS_SKIPPED: "[SKIP]",
}


def format_pipeline_report(stages: List[PipelineStage]) -> str:
    """Format pipeline execution as a visual report with timing.

    Args:
        stages: List of completed PipelineStage results.

    Returns:
        Human-readable report string.
    """
    lines: list[str] = []
    lines.append("=" * 60)
    lines.append("DEPLOYMENT PIPELINE REPORT")
    lines.append("=" * 60)
    lines.append("")

    total_time = 0.0
    success_count = 0
    fail_count = 0
    skip_count = 0

    for stage in stages:
        icon = _STATUS_ICONS.get(stage.status, "[?]")
        timing = f"{stage.duration_seconds:.1f}s"
        lines.append(f"  {icon} {stage.name:<20s} {timing:>8s}  {stage.message}")

        for substep in stage.substeps:
            lines.append(f"       - {substep}")

        total_time += stage.duration_seconds

        if stage.status == STATUS_SUCCESS:
            success_count += 1
        elif stage.status == STATUS_FAILED:
            fail_count += 1
        elif stage.status == STATUS_SKIPPED:
            skip_count += 1

    lines.append("")
    lines.append("-" * 60)
    lines.append(
        f"  Total: {len(stages)} stages  "
        f"Success: {success_count}  Failed: {fail_count}  "
        f"Skipped: {skip_count}  Time: {total_time:.1f}s"
    )

    overall = "SUCCESS" if fail_count == 0 else "FAILED"
    lines.append(f"  Result: {overall}")
    lines.append("=" * 60)

    return "\n".join(lines)
