"""Unified SSH-based config deployment for Squeezebox Touch.

Deploys generated configuration files (ALSA, logrotate, tmpfs fstab, etc.)
to the target device over SSH, with backup, diff, rollback and dry-run support.
"""

from __future__ import annotations

import difflib
import re
import shlex
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from tools.deploy.alsa_config import DEFAULT_DEVICES, generate_asoundrc
from tools.device.connector import DeviceConfig
from tools.storage.flash_manager import generate_logrotate_config, generate_tmpfs_fstab

# Backwards-compatible alias -- prefer DeviceConfig for new code.
# Deprecated: SSHConfig is an alias for DeviceConfig and may be removed in a
# future release.
SSHConfig = DeviceConfig


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class DeployResult:
    """Result of a single config deployment."""
    remote_path: str
    success: bool
    backup_path: Optional[str] = None
    diff: str = ""
    error: Optional[str] = None


@dataclass
class DeployTarget:
    """A configuration file to deploy to the device."""
    name: str
    local_content: str
    remote_path: str
    service_to_restart: Optional[str] = None
    file_mode: str = "0644"


# ---------------------------------------------------------------------------
# Default deploy targets
# ---------------------------------------------------------------------------

def _build_deploy_targets() -> Dict[str, DeployTarget]:
    """Build the default set of deploy targets from config generators."""
    return {
        "alsa": DeployTarget(
            name="alsa",
            local_content=generate_asoundrc(DEFAULT_DEVICES),
            remote_path="/etc/asound.conf",
            service_to_restart="alsactl",
            file_mode="0644",
        ),
        "logrotate": DeployTarget(
            name="logrotate",
            local_content=generate_logrotate_config(),
            remote_path="/etc/logrotate.conf",
            service_to_restart=None,
            file_mode="0644",
        ),
        "tmpfs": DeployTarget(
            name="tmpfs",
            local_content=generate_tmpfs_fstab(),
            remote_path="/etc/fstab.d/tmpfs.conf",
            service_to_restart=None,
            file_mode="0644",
        ),
    }


DEPLOY_TARGETS: Dict[str, DeployTarget] = _build_deploy_targets()


# ---------------------------------------------------------------------------
# SSH helpers
# ---------------------------------------------------------------------------

def _build_ssh_args(config: SSHConfig) -> List[str]:
    """Build the common SSH command-line arguments."""
    args = [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", f"ConnectTimeout={config.timeout}",
        "-p", str(config.port),
    ]
    if config.key_path:
        args += ["-i", config.key_path]
    args.append(f"{config.user}@{config.host}")
    return args


def run_ssh_command(
    config: SSHConfig, command: str
) -> Tuple[str, str, int]:
    """Execute a command on the remote device via SSH.

    Args:
        config: SSH connection parameters.
        command: Shell command to run on the remote host.

    Returns:
        Tuple of (stdout, stderr, returncode).
    """
    args = _build_ssh_args(config) + [command]
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=config.timeout,
        )
        return result.stdout, result.stderr, result.returncode
    except subprocess.TimeoutExpired:
        return "", "SSH command timed out", -1
    except OSError as exc:
        return "", str(exc), -1


def read_remote_file(config: SSHConfig, path: str) -> Optional[str]:
    """Read a file from the remote device.

    Returns:
        File contents as a string, or None if the file does not exist or
        an error occurred.
    """
    stdout, stderr, rc = run_ssh_command(config, f"cat {shlex.quote(path)}")
    if rc != 0:
        return None
    return stdout


# ---------------------------------------------------------------------------
# Diff / backup / rollback
# ---------------------------------------------------------------------------

def diff_config(config: SSHConfig, target: DeployTarget) -> str:
    """Generate a unified diff between the current remote file and proposed content.

    Returns an empty string when both sides are identical.
    """
    remote_content = read_remote_file(config, target.remote_path)
    if remote_content is None:
        remote_content = ""

    if remote_content == target.local_content:
        return ""

    diff_lines = difflib.unified_diff(
        remote_content.splitlines(keepends=True),
        target.local_content.splitlines(keepends=True),
        fromfile=f"remote:{target.remote_path}",
        tofile=f"local:{target.name}",
    )
    return "".join(diff_lines)


def backup_config(config: SSHConfig, remote_path: str) -> str:
    """Create a .bak backup of the remote file.

    Returns:
        The backup file path on the remote device.
    """
    backup_path = f"{remote_path}.bak"
    run_ssh_command(config, f"cp {shlex.quote(remote_path)} {shlex.quote(backup_path)}")
    return backup_path


def rollback_config(config: SSHConfig, remote_path: str) -> bool:
    """Restore a remote file from its .bak backup.

    Returns:
        True if the rollback command succeeded.
    """
    backup_path = f"{remote_path}.bak"
    _, _, rc = run_ssh_command(config, f"cp {shlex.quote(backup_path)} {shlex.quote(remote_path)}")
    return rc == 0


# ---------------------------------------------------------------------------
# Deploy
# ---------------------------------------------------------------------------

def deploy_config(
    config: SSHConfig,
    target: DeployTarget,
    dry_run: bool = False,
) -> DeployResult:
    """Deploy a single configuration file to the remote device.

    When *dry_run* is True the diff is computed but no files are written.

    Steps (non-dry-run):
        1. Compute diff between remote and local content.
        2. Backup current remote file.
        3. Write new content.
        4. Set file permissions.
        5. Restart associated service (if any).
    """
    try:
        config_diff = diff_config(config, target)

        if dry_run:
            return DeployResult(
                remote_path=target.remote_path,
                success=True,
                diff=config_diff,
            )

        # Backup
        bak_path = backup_config(config, target.remote_path)

        # Write new content — use heredoc via stdin to avoid shell quoting issues
        escaped = target.local_content.replace("'", "'\\''")
        write_cmd = f"printf '%s' '{escaped}' > {shlex.quote(target.remote_path)}"
        _, stderr, rc = run_ssh_command(config, write_cmd)
        if rc != 0:
            return DeployResult(
                remote_path=target.remote_path,
                success=False,
                backup_path=bak_path,
                diff=config_diff,
                error=f"Failed to write file: {stderr}",
            )

        # Set permissions
        _, stderr, rc = run_ssh_command(
            config, f"chmod {target.file_mode} {shlex.quote(target.remote_path)}"
        )
        if rc != 0:
            return DeployResult(
                remote_path=target.remote_path,
                success=False,
                backup_path=bak_path,
                diff=config_diff,
                error=f"Failed to set permissions: {stderr}",
            )

        # Restart service
        if target.service_to_restart:
            # Validate service name to prevent shell injection — only
            # alphanumeric characters, hyphens, and underscores allowed.
            if not re.match(r'^[a-zA-Z0-9_\-]+$', target.service_to_restart):
                return DeployResult(
                    remote_path=target.remote_path,
                    success=False,
                    backup_path=bak_path,
                    diff=config_diff,
                    error=f"Invalid service name: {target.service_to_restart!r}",
                )
            _, stderr, rc = run_ssh_command(
                config,
                f"/etc/init.d/{shlex.quote(target.service_to_restart)} restart",
            )
            if rc != 0:
                return DeployResult(
                    remote_path=target.remote_path,
                    success=False,
                    backup_path=bak_path,
                    diff=config_diff,
                    error=f"Service restart failed: {stderr}",
                )

        return DeployResult(
            remote_path=target.remote_path,
            success=True,
            backup_path=bak_path,
            diff=config_diff,
        )

    except Exception as exc:  # pragma: no cover – defensive
        return DeployResult(
            remote_path=target.remote_path,
            success=False,
            diff="",
            error=str(exc),
        )


def deploy_all(
    config: SSHConfig,
    targets: Optional[Dict[str, DeployTarget]] = None,
    dry_run: bool = False,
) -> List[DeployResult]:
    """Deploy all targets (or a custom subset) to the remote device."""
    if targets is None:
        targets = DEPLOY_TARGETS
    return [deploy_config(config, t, dry_run=dry_run) for t in targets.values()]


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------

def format_deploy_report(results: List[DeployResult]) -> str:
    """Produce a human-readable deployment report."""
    lines: List[str] = ["Deploy Report", "=" * 60]
    for r in results:
        status = "OK" if r.success else "FAILED"
        lines.append(f"\n[{status}] {r.remote_path}")
        if r.backup_path:
            lines.append(f"  Backup: {r.backup_path}")
        if r.error:
            lines.append(f"  Error:  {r.error}")
        if r.diff:
            lines.append("  Diff:")
            for dl in r.diff.splitlines():
                lines.append(f"    {dl}")
        elif r.success:
            lines.append("  (no changes)")
    lines.append("\n" + "=" * 60)
    total = len(results)
    ok = sum(1 for r in results if r.success)
    lines.append(f"Total: {total}  Succeeded: {ok}  Failed: {total - ok}")
    return "\n".join(lines)
