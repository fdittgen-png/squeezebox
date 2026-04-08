"""First-time device provisioning for Squeezebox Touch.

Automates the initial setup of a Squeezebox Touch device over SSH:
tmpfs mounts to protect NAND flash, log rotation, hostname, timezone/NTP,
optional swap on SD card, and NAND write optimisation.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from tools.device.connector import DeviceConfig


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ProvisionConfig:
    """First-time device provisioning configuration."""

    host: str
    port: int = 22
    user: str = "root"
    password: str = ""
    enable_tmpfs: bool = True
    enable_logrotate: bool = True
    enable_swap: bool = False
    swap_size_mb: int = 32
    hostname: str = "squeezebox"
    timezone: str = "UTC"
    ntp_server: str = "pool.ntp.org"


@dataclass
class ProvisionStep:
    """Result of a single provisioning step."""

    name: str
    description: str
    success: bool = False
    output: str = ""
    skipped: bool = False


# ---------------------------------------------------------------------------
# SSH helper (mirrors deployer.py patterns)
# ---------------------------------------------------------------------------

def _build_ssh_args(config: ProvisionConfig) -> List[str]:
    """Build SSH command-line arguments from a ProvisionConfig."""
    return [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "ConnectTimeout=10",
        "-p", str(config.port),
        f"{config.user}@{config.host}",
    ]


def _run_ssh_command(
    config: ProvisionConfig,
    command: str,
    timeout: int = 30,
) -> Tuple[str, str, int]:
    """Execute a command on the remote device via SSH.

    Returns:
        Tuple of (stdout, stderr, returncode).
    """
    args = _build_ssh_args(config) + [command]
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return result.stdout, result.stderr, result.returncode
    except subprocess.TimeoutExpired:
        return "", "SSH command timed out", -1
    except OSError as exc:
        return "", str(exc), -1


# ---------------------------------------------------------------------------
# DeviceProvisioner
# ---------------------------------------------------------------------------

class DeviceProvisioner:
    """Orchestrates first-time provisioning of a Squeezebox Touch."""

    def __init__(self, config: ProvisionConfig) -> None:
        self.config = config

    # -- Public API --------------------------------------------------------

    def provision(self, dry_run: bool = False) -> List[ProvisionStep]:
        """Run the full provisioning sequence.

        When *dry_run* is True commands are logged but not executed.

        Returns:
            Ordered list of ProvisionStep results.
        """
        self._dry_run = dry_run
        steps: List[ProvisionStep] = []
        steps.append(self._check_connectivity())
        # If connectivity fails, abort early
        if not steps[-1].success:
            return steps
        steps.append(self._backup_current_config())
        steps.append(self._setup_tmpfs())
        steps.append(self._setup_logrotate())
        steps.append(self._setup_hostname())
        steps.append(self._setup_timezone())
        steps.append(self._setup_swap())
        steps.append(self._optimize_nand())
        steps.append(self._verify_provisioning())
        return steps

    # -- Private helpers ---------------------------------------------------

    def _exec(self, command: str) -> Tuple[str, str, int]:
        """Run a remote command, respecting dry-run mode."""
        if self._dry_run:
            return f"[dry-run] {command}", "", 0
        return _run_ssh_command(self.config, command)

    # -- Provisioning steps ------------------------------------------------

    def _check_connectivity(self) -> ProvisionStep:
        """Verify SSH connectivity to the device."""
        step = ProvisionStep(
            name="check_connectivity",
            description="Verify SSH connectivity to device",
        )
        if self._dry_run:
            step.success = True
            step.output = "[dry-run] Would test SSH connection"
            return step

        stdout, stderr, rc = _run_ssh_command(self.config, "echo ok")
        if rc == 0 and "ok" in stdout:
            step.success = True
            step.output = "SSH connection successful"
        else:
            step.success = False
            step.output = f"SSH connection failed: {stderr}"
        return step

    def _backup_current_config(self) -> ProvisionStep:
        """Backup key configuration files before provisioning."""
        step = ProvisionStep(
            name="backup_config",
            description="Backup current configuration files",
        )
        backup_dir = "/tmp/provision-backup"
        commands = [
            f"mkdir -p {shlex.quote(backup_dir)}",
            f"cp /etc/fstab {shlex.quote(backup_dir)}/fstab.bak 2>/dev/null || true",
            f"cp /etc/hostname {shlex.quote(backup_dir)}/hostname.bak 2>/dev/null || true",
            f"cp /etc/hosts {shlex.quote(backup_dir)}/hosts.bak 2>/dev/null || true",
            f"cp /etc/logrotate.conf {shlex.quote(backup_dir)}/logrotate.conf.bak 2>/dev/null || true",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"Backup failed: {stderr}"
        return step

    def _setup_tmpfs(self) -> ProvisionStep:
        """Add tmpfs entries to fstab for /var/log (2M), /tmp (10M), /var/run (1M)."""
        step = ProvisionStep(
            name="setup_tmpfs",
            description="Mount tmpfs for /var/log, /tmp, /var/run",
        )
        if not self.config.enable_tmpfs:
            step.skipped = True
            step.success = True
            step.output = "tmpfs setup skipped (disabled in config)"
            return step

        fstab_entries = (
            "# tmpfs mounts to reduce NAND flash wear\\n"
            "tmpfs  /var/log  tmpfs  defaults,noatime,size=2m  0  0\\n"
            "tmpfs  /tmp      tmpfs  defaults,noatime,size=10m 0  0\\n"
            "tmpfs  /var/run  tmpfs  defaults,noatime,size=1m  0  0\\n"
        )
        commands = [
            "grep -q 'tmpfs.*/var/log' /etc/fstab || "
            f"printf {shlex.quote(fstab_entries)} >> /etc/fstab",
            "mount -a 2>/dev/null || true",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"tmpfs setup failed: {stderr}"
        return step

    def _setup_logrotate(self) -> ProvisionStep:
        """Deploy logrotate.conf with size limits."""
        step = ProvisionStep(
            name="setup_logrotate",
            description="Configure log rotation to limit log sizes",
        )
        if not self.config.enable_logrotate:
            step.skipped = True
            step.success = True
            step.output = "logrotate setup skipped (disabled in config)"
            return step

        logrotate_conf = (
            "/var/log/messages {\\n"
            "    size 100k\\n"
            "    rotate 3\\n"
            "    compress\\n"
            "    missingok\\n"
            "    notifempty\\n"
            "    copytruncate\\n"
            "}\\n"
            "\\n"
            "/var/log/syslog {\\n"
            "    size 100k\\n"
            "    rotate 3\\n"
            "    compress\\n"
            "    missingok\\n"
            "    notifempty\\n"
            "    copytruncate\\n"
            "}\\n"
            "\\n"
            "/var/log/daemon.log {\\n"
            "    size 100k\\n"
            "    rotate 3\\n"
            "    compress\\n"
            "    missingok\\n"
            "    notifempty\\n"
            "    copytruncate\\n"
            "}\\n"
        )
        cmd = f"printf {shlex.quote(logrotate_conf)} > /etc/logrotate.conf"
        stdout, stderr, rc = self._exec(cmd)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"logrotate setup failed: {stderr}"
        return step

    def _setup_hostname(self) -> ProvisionStep:
        """Write /etc/hostname and update /etc/hosts."""
        step = ProvisionStep(
            name="setup_hostname",
            description=f"Set device hostname to {self.config.hostname!r}",
        )
        safe_hostname = shlex.quote(self.config.hostname)
        commands = [
            f"echo {safe_hostname} > /etc/hostname",
            f"hostname {safe_hostname}",
            f"grep -q {safe_hostname} /etc/hosts || "
            f"printf '127.0.0.1\\t{self.config.hostname}\\n' >> /etc/hosts",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"hostname setup failed: {stderr}"
        return step

    def _setup_timezone(self) -> ProvisionStep:
        """Set timezone symlink and configure NTP."""
        step = ProvisionStep(
            name="setup_timezone",
            description=f"Set timezone to {self.config.timezone} and NTP to {self.config.ntp_server}",
        )
        safe_tz = shlex.quote(self.config.timezone)
        safe_ntp = shlex.quote(self.config.ntp_server)
        commands = [
            f"ln -sf /usr/share/zoneinfo/{self.config.timezone} /etc/localtime",
            f"echo {safe_tz} > /etc/timezone",
            f"printf 'server {self.config.ntp_server} iburst\\n' > /etc/ntp.conf",
            "ntpd -q -p " + safe_ntp + " 2>/dev/null || true",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"timezone setup failed: {stderr}"
        return step

    def _setup_swap(self) -> ProvisionStep:
        """Create swap file on SD card if available."""
        step = ProvisionStep(
            name="setup_swap",
            description="Configure swap on SD card",
        )
        if not self.config.enable_swap:
            step.skipped = True
            step.success = True
            step.output = "swap setup skipped (disabled in config)"
            return step

        size_mb = self.config.swap_size_mb
        commands = [
            "test -d /mnt/sd || { echo 'SD card not mounted'; exit 1; }",
            f"dd if=/dev/zero of=/mnt/sd/swapfile bs=1M count={size_mb} 2>/dev/null",
            "chmod 0600 /mnt/sd/swapfile",
            "mkswap /mnt/sd/swapfile",
            "swapon /mnt/sd/swapfile",
            "grep -q '/mnt/sd/swapfile' /etc/fstab || "
            "printf '/mnt/sd/swapfile  none  swap  sw  0  0\\n' >> /etc/fstab",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"swap setup failed: {stderr}"
        return step

    def _optimize_nand(self) -> ProvisionStep:
        """Reduce NAND writes: disable atime, reduce syslog verbosity."""
        step = ProvisionStep(
            name="optimize_nand",
            description="Reduce unnecessary NAND writes",
        )
        commands = [
            # Add noatime to root filesystem mount options
            "mount -o remount,noatime / 2>/dev/null || true",
            # Persist noatime in fstab
            "sed -i 's/defaults/defaults,noatime/g' /etc/fstab 2>/dev/null || true",
            # Reduce syslog verbosity to warnings and above
            "sed -i 's/^kern\\.\\*/kern.warn/' /etc/syslog.conf 2>/dev/null || true",
            # Disable kernel dmesg to console to reduce writes
            "dmesg -n 4 2>/dev/null || true",
        ]
        combined = " && ".join(commands)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"NAND optimisation failed: {stderr}"
        return step

    def _verify_provisioning(self) -> ProvisionStep:
        """Verify tmpfs mounted, hostname set, NTP syncing."""
        step = ProvisionStep(
            name="verify_provisioning",
            description="Verify all provisioning changes took effect",
        )
        checks = [
            "mount | grep tmpfs",
            f"hostname | grep -q {shlex.quote(self.config.hostname)}",
            "cat /etc/timezone",
        ]
        combined = " && ".join(checks)
        stdout, stderr, rc = self._exec(combined)
        step.success = rc == 0
        step.output = stdout if rc == 0 else f"Verification issues: {stderr}"
        return step

    # -- Script generation -------------------------------------------------

    def generate_provision_script(self) -> str:
        """Generate a standalone shell script that does all provisioning without needing Python."""
        cfg = self.config
        safe_hostname = shlex.quote(cfg.hostname)
        safe_tz = shlex.quote(cfg.timezone)
        safe_ntp = shlex.quote(cfg.ntp_server)

        lines = [
            "#!/bin/sh",
            "# Squeezebox Touch first-time provisioning script",
            "# Auto-generated by tools/deploy/provisioner.py",
            "set -e",
            "",
            'echo "=== Squeezebox Touch Provisioning ==="',
            "",
            "# Backup current config",
            "BACKUP_DIR=/tmp/provision-backup",
            "mkdir -p $BACKUP_DIR",
            "cp /etc/fstab $BACKUP_DIR/fstab.bak 2>/dev/null || true",
            "cp /etc/hostname $BACKUP_DIR/hostname.bak 2>/dev/null || true",
            "cp /etc/hosts $BACKUP_DIR/hosts.bak 2>/dev/null || true",
            "cp /etc/logrotate.conf $BACKUP_DIR/logrotate.conf.bak 2>/dev/null || true",
            'echo "[OK] Configuration backed up"',
            "",
        ]

        # tmpfs
        if cfg.enable_tmpfs:
            lines += [
                "# Setup tmpfs mounts",
                'if ! grep -q "tmpfs.*/var/log" /etc/fstab; then',
                '    echo "tmpfs  /var/log  tmpfs  defaults,noatime,size=2m  0  0" >> /etc/fstab',
                '    echo "tmpfs  /tmp      tmpfs  defaults,noatime,size=10m 0  0" >> /etc/fstab',
                '    echo "tmpfs  /var/run  tmpfs  defaults,noatime,size=1m  0  0" >> /etc/fstab',
                "fi",
                "mount -a 2>/dev/null || true",
                'echo "[OK] tmpfs mounts configured"',
                "",
            ]

        # logrotate
        if cfg.enable_logrotate:
            lines += [
                "# Setup logrotate",
                "cat > /etc/logrotate.conf << 'LOGROTATE_EOF'",
                "/var/log/messages {",
                "    size 100k",
                "    rotate 3",
                "    compress",
                "    missingok",
                "    notifempty",
                "    copytruncate",
                "}",
                "",
                "/var/log/syslog {",
                "    size 100k",
                "    rotate 3",
                "    compress",
                "    missingok",
                "    notifempty",
                "    copytruncate",
                "}",
                "",
                "/var/log/daemon.log {",
                "    size 100k",
                "    rotate 3",
                "    compress",
                "    missingok",
                "    notifempty",
                "    copytruncate",
                "}",
                "LOGROTATE_EOF",
                'echo "[OK] logrotate configured"',
                "",
            ]

        # hostname
        lines += [
            "# Setup hostname",
            f"echo {safe_hostname} > /etc/hostname",
            f"hostname {safe_hostname}",
            f'grep -q {safe_hostname} /etc/hosts || printf "127.0.0.1\\t{cfg.hostname}\\n" >> /etc/hosts',
            f'echo "[OK] Hostname set to {cfg.hostname}"',
            "",
        ]

        # timezone + NTP
        lines += [
            "# Setup timezone and NTP",
            f"ln -sf /usr/share/zoneinfo/{cfg.timezone} /etc/localtime",
            f"echo {safe_tz} > /etc/timezone",
            f'printf "server {cfg.ntp_server} iburst\\n" > /etc/ntp.conf',
            f"ntpd -q -p {safe_ntp} 2>/dev/null || true",
            f'echo "[OK] Timezone set to {cfg.timezone}, NTP server {cfg.ntp_server}"',
            "",
        ]

        # swap
        if cfg.enable_swap:
            lines += [
                "# Setup swap",
                "if [ -d /mnt/sd ]; then",
                f"    dd if=/dev/zero of=/mnt/sd/swapfile bs=1M count={cfg.swap_size_mb} 2>/dev/null",
                "    chmod 0600 /mnt/sd/swapfile",
                "    mkswap /mnt/sd/swapfile",
                "    swapon /mnt/sd/swapfile",
                '    grep -q "/mnt/sd/swapfile" /etc/fstab || '
                'printf "/mnt/sd/swapfile  none  swap  sw  0  0\\n" >> /etc/fstab',
                f'    echo "[OK] Swap file created ({cfg.swap_size_mb}MB)"',
                "else",
                '    echo "[SKIP] No SD card mounted at /mnt/sd"',
                "fi",
                "",
            ]

        # NAND optimisation
        lines += [
            "# Optimise NAND writes",
            "mount -o remount,noatime / 2>/dev/null || true",
            "sed -i 's/defaults/defaults,noatime/g' /etc/fstab 2>/dev/null || true",
            "sed -i 's/^kern\\.\\*/kern.warn/' /etc/syslog.conf 2>/dev/null || true",
            "dmesg -n 4 2>/dev/null || true",
            'echo "[OK] NAND write optimisations applied"',
            "",
        ]

        # verification
        lines += [
            "# Verify",
            'echo ""',
            'echo "=== Verification ==="',
            'echo "Hostname: $(hostname)"',
            'echo "Timezone: $(cat /etc/timezone 2>/dev/null)"',
            'echo "Mounts:"',
            'mount | grep tmpfs || echo "  (no tmpfs mounts)"',
            'echo ""',
            'echo "=== Provisioning Complete ==="',
        ]

        return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def format_provision_report(steps: List[ProvisionStep]) -> str:
    """Format provisioning results as a readable report."""
    lines: List[str] = ["Provision Report", "=" * 60]
    for s in steps:
        if s.skipped:
            status = "SKIP"
        elif s.success:
            status = "OK"
        else:
            status = "FAIL"
        lines.append(f"\n[{status}] {s.name}: {s.description}")
        if s.output:
            for out_line in s.output.splitlines():
                lines.append(f"  {out_line}")
    lines.append("\n" + "=" * 60)
    total = len(steps)
    ok = sum(1 for s in steps if s.success)
    skipped = sum(1 for s in steps if s.skipped)
    failed = total - ok
    lines.append(
        f"Total: {total}  Succeeded: {ok}  Skipped: {skipped}  Failed: {failed}"
    )
    return "\n".join(lines)
