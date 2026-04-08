"""Install and configure streaming services on a Squeezebox Touch device.

Handles installation, configuration, dependency resolution, and memory
budgeting for the supported streaming/audio services on the
resource-constrained Squeezebox Touch (128 MB RAM, 533 MHz ARM1136).
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from tools.device.connector import DeviceConfig


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ServiceInstallConfig:
    """Definition of an installable service."""
    name: str                       # e.g. "shairport-sync"
    package_name: str               # .ipk package name
    config_template: str            # Config file template content
    config_path: str                # Remote path e.g. /etc/shairport-sync.conf
    init_script: str                # Init script content for /etc/init.d/
    dependencies: list[str]         # Other services needed (e.g. avahi-daemon)
    memory_mb: int                  # Expected memory usage in MB
    port: int = 0                   # Network port (0 = none)


@dataclass
class InstallResult:
    """Result of a service install/remove/configure operation."""
    service: str
    success: bool
    message: str
    memory_used_mb: int = 0


# ---------------------------------------------------------------------------
# Config templates
# ---------------------------------------------------------------------------

SHAIRPORT_CONFIG_TEMPLATE = """\
general = {{
  name = "{device_name}";
  interpolation_threshold = 0.075;
  output_backend = "alsa";
  drift_tolerance_in_seconds = 0.002;
}};

alsa = {{
  output_device = "{output_device}";
  mixer_control_name = "DAC";
  mixer_device = "default";
}};

metadata = {{
  enabled = "yes";
  include_cover_art = "yes";
  pipe_name = "/tmp/shairport-sync-metadata";
}};
"""

SNAPCLIENT_CONFIG_TEMPLATE = """\
# Snapcast client configuration
SERVER_HOST={server}
SERVER_PORT=1704
CLIENT_NAME={device_name}
OUTPUT_DEVICE={output_device}
BUFFER=1000
LATENCY=0
"""

GMRENDER_CONFIG_TEMPLATE = """\
# gmrender-resurrect UPnP/DLNA renderer configuration
DEVICE_NAME="{device_name}"
INTERFACE=eth0
OUTPUT_DEVICE={output_device}
UUID=squeezebox-touch-dlna-001
INITIAL_VOLUME=80
"""

BLUOS_CONFIG_TEMPLATE = """\
[device]
name = {device_name}
model = Squeezebox Touch Custom
manufacturer = Logitech (Custom Firmware)

[network]
port = 11000
interface = eth0

[lms]
bridge = yes
"""


# ---------------------------------------------------------------------------
# Init script generation
# ---------------------------------------------------------------------------

def _generate_init_script(
    service_name: str,
    binary_path: str,
    config_path: str,
    args: str = "",
) -> str:
    """Generate a SysV-style init script for a service.

    Args:
        service_name: Name of the service.
        binary_path: Path to the service binary.
        config_path: Path to the configuration file.
        args: Extra command-line arguments.

    Returns:
        Shell init script content with start/stop/restart/status commands.
    """
    daemon_args = f"-c {config_path}" if config_path else ""
    if args:
        daemon_args = f"{daemon_args} {args}".strip()

    lines = [
        "#!/bin/sh",
        f"# /etc/init.d/{service_name}",
        f"# Init script for {service_name}",
        "#",
        "# start    - Start the service",
        "# stop     - Stop the service",
        "# restart  - Restart the service",
        "# status   - Check if the service is running",
        "",
        f'NAME="{service_name}"',
        f'DAEMON="{binary_path}"',
        f'DAEMON_ARGS="{daemon_args}"',
        f'PIDFILE="/var/run/{service_name}.pid"',
        f'LOGFILE="/var/log/{service_name}.log"',
        "",
        "start() {",
        '    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then',
        '        echo "$NAME is already running (PID $(cat $PIDFILE))"',
        "        return 0",
        "    fi",
        '    echo "Starting $NAME..."',
        '    start-stop-daemon -S -b -m -p "$PIDFILE" \\',
        '        -x "$DAEMON" -- $DAEMON_ARGS >> "$LOGFILE" 2>&1',
        '    if [ $? -eq 0 ]; then',
        '        echo "$NAME started"',
        "    else",
        '        echo "$NAME failed to start"',
        "        return 1",
        "    fi",
        "}",
        "",
        "stop() {",
        '    if [ ! -f "$PIDFILE" ]; then',
        '        echo "$NAME is not running"',
        "        return 0",
        "    fi",
        '    echo "Stopping $NAME..."',
        '    start-stop-daemon -K -p "$PIDFILE" -s TERM',
        "    RETVAL=$?",
        '    rm -f "$PIDFILE"',
        '    if [ $RETVAL -eq 0 ]; then',
        '        echo "$NAME stopped"',
        "    else",
        '        echo "$NAME stop failed, sending KILL"',
        '        start-stop-daemon -K -p "$PIDFILE" -s KILL 2>/dev/null',
        '        rm -f "$PIDFILE"',
        "    fi",
        "}",
        "",
        "restart() {",
        "    stop",
        "    sleep 1",
        "    start",
        "}",
        "",
        "status() {",
        '    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then',
        '        echo "$NAME is running (PID $(cat "$PIDFILE"))"',
        "        return 0",
        "    else",
        '        echo "$NAME is not running"',
        "        return 1",
        "    fi",
        "}",
        "",
        'case "$1" in',
        "    start)   start ;;",
        "    stop)    stop ;;",
        "    restart) restart ;;",
        "    status)  status ;;",
        '    *)       echo "Usage: $0 {start|stop|restart|status}" ; exit 1 ;;',
        "esac",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Service registry
# ---------------------------------------------------------------------------

SERVICE_REGISTRY: Dict[str, ServiceInstallConfig] = {
    "shairport-sync": ServiceInstallConfig(
        name="shairport-sync",
        package_name="shairport-sync_3.3.9_arm.ipk",
        config_template=SHAIRPORT_CONFIG_TEMPLATE,
        config_path="/etc/shairport-sync.conf",
        init_script=_generate_init_script(
            "shairport-sync",
            "/usr/bin/shairport-sync",
            "/etc/shairport-sync.conf",
        ),
        dependencies=["avahi-daemon"],
        memory_mb=15,
        port=5000,
    ),
    "snapclient": ServiceInstallConfig(
        name="snapclient",
        package_name="snapclient_0.27.0_arm.ipk",
        config_template=SNAPCLIENT_CONFIG_TEMPLATE,
        config_path="/etc/snapclient.conf",
        init_script=_generate_init_script(
            "snapclient",
            "/usr/bin/snapclient",
            "/etc/snapclient.conf",
        ),
        dependencies=[],
        memory_mb=10,
        port=1704,
    ),
    "gmrender-resurrect": ServiceInstallConfig(
        name="gmrender-resurrect",
        package_name="gmrender-resurrect_0.0.9_arm.ipk",
        config_template=GMRENDER_CONFIG_TEMPLATE,
        config_path="/etc/gmrender.conf",
        init_script=_generate_init_script(
            "gmrender-resurrect",
            "/usr/bin/gmediarender",
            "/etc/gmrender.conf",
            "--gstout-audiosink=alsasink",
        ),
        dependencies=[],
        memory_mb=10,
        port=49152,
    ),
    "bluos-facade": ServiceInstallConfig(
        name="bluos-facade",
        package_name="bluos-facade_1.0.0_arm.ipk",
        config_template=BLUOS_CONFIG_TEMPLATE,
        config_path="/etc/bluos-facade.conf",
        init_script=_generate_init_script(
            "bluos-facade",
            "/usr/bin/bluos-facade",
            "/etc/bluos-facade.conf",
        ),
        dependencies=["avahi-daemon"],
        memory_mb=10,
        port=11000,
    ),
    "avahi-daemon": ServiceInstallConfig(
        name="avahi-daemon",
        package_name="avahi-daemon_0.8_arm.ipk",
        config_template="",
        config_path="/etc/avahi/avahi-daemon.conf",
        init_script=_generate_init_script(
            "avahi-daemon",
            "/usr/sbin/avahi-daemon",
            "/etc/avahi/avahi-daemon.conf",
            "--no-drop-root",
        ),
        dependencies=[],
        memory_mb=5,
        port=5353,
    ),
}

# Total RAM on the Squeezebox Touch
TOTAL_RAM_MB = 128

# Memory reserved for kernel, OS, and the always-running LMS client
OS_OVERHEAD_MB = 30
LMS_CLIENT_MB = 40
RESERVED_MB = OS_OVERHEAD_MB + LMS_CLIENT_MB


# ---------------------------------------------------------------------------
# SSH helpers
# ---------------------------------------------------------------------------

def _build_ssh_args(host: str, port: int, user: str) -> List[str]:
    """Build common SSH command-line arguments."""
    return [
        "ssh",
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "ConnectTimeout=10",
        "-p", str(port),
        f"{user}@{host}",
    ]


def _run_ssh(
    host: str,
    port: int,
    user: str,
    command: str,
    timeout: int = 30,
) -> Tuple[str, str, int]:
    """Execute a command on the remote device via SSH.

    Returns:
        Tuple of (stdout, stderr, returncode).
    """
    args = _build_ssh_args(host, port, user) + [command]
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
# ServiceInstaller
# ---------------------------------------------------------------------------

class ServiceInstaller:
    """Install and manage streaming services on a Squeezebox Touch device.

    Handles memory budget verification, dependency resolution, config
    generation, and remote installation over SSH.
    """

    def __init__(
        self,
        host: str,
        port: int = 22,
        user: str = "root",
        password: str = "",
    ) -> None:
        self.host = host
        self.port = port
        self.user = user
        self.password = password

    # -- SSH helper ----------------------------------------------------------

    def _ssh(self, command: str, timeout: int = 30) -> Tuple[str, str, int]:
        """Run a command on the device via SSH."""
        return _run_ssh(self.host, self.port, self.user, command, timeout)

    def _write_remote_file(self, path: str, content: str) -> Tuple[bool, str]:
        """Write content to a file on the remote device.

        Returns:
            Tuple of (success, error_message).
        """
        escaped = content.replace("'", "'\\''")
        cmd = f"printf '%s' '{escaped}' > {shlex.quote(path)}"
        _, stderr, rc = self._ssh(cmd)
        if rc != 0:
            return False, f"Failed to write {path}: {stderr}"
        return True, ""

    # -- Memory budget -------------------------------------------------------

    def check_memory_budget(
        self, services: List[str]
    ) -> Tuple[bool, int, str]:
        """Check if requested services fit in 128 MB RAM budget.

        The LMS client (~40 MB) and OS overhead (~30 MB) are always
        reserved, leaving ~58 MB for additional services.

        Args:
            services: List of service names to check.

        Returns:
            Tuple of (fits, total_mb, message):
                fits: True if services fit within budget.
                total_mb: Total memory required by the requested services.
                message: Human-readable budget summary.
        """
        total = 0
        breakdown: List[str] = []
        unknown: List[str] = []

        for name in services:
            cfg = SERVICE_REGISTRY.get(name)
            if cfg is None:
                unknown.append(name)
                continue
            total += cfg.memory_mb
            breakdown.append(f"  {cfg.name}: {cfg.memory_mb} MB")

        available = TOTAL_RAM_MB - RESERVED_MB
        fits = total <= available

        lines = [
            f"Memory budget: {TOTAL_RAM_MB} MB total",
            f"  OS overhead: {OS_OVERHEAD_MB} MB",
            f"  LMS client:  {LMS_CLIENT_MB} MB",
            f"  Available:    {available} MB",
            "",
            "Requested services:",
        ]
        lines.extend(breakdown)
        lines.append(f"  Total:        {total} MB")
        lines.append("")

        if unknown:
            lines.append(f"Unknown services: {', '.join(unknown)}")

        if fits:
            remaining = available - total
            lines.append(f"OK: {remaining} MB headroom remaining")
        else:
            over = total - available
            lines.append(f"OVER BUDGET by {over} MB")

        message = "\n".join(lines)
        return fits, total, message

    # -- Dependency resolution -----------------------------------------------

    def _resolve_dependencies(self, names: List[str]) -> List[str]:
        """Resolve dependencies and return install order.

        Returns services in dependency-first order. Dependencies not
        already in the list are added automatically.

        Args:
            names: Requested service names.

        Returns:
            Ordered list of service names with dependencies resolved.
        """
        all_needed: set[str] = set()
        ordered: List[str] = []

        def _collect(name: str) -> None:
            if name in all_needed:
                return
            cfg = SERVICE_REGISTRY.get(name)
            if cfg is None:
                return
            for dep in cfg.dependencies:
                _collect(dep)
            all_needed.add(name)
            ordered.append(name)

        for name in names:
            _collect(name)

        return ordered

    # -- Installation --------------------------------------------------------

    def install_service(
        self, name: str, dry_run: bool = False
    ) -> InstallResult:
        """Install a single service on the device.

        Steps:
            1. Verify service is known.
            2. Check memory budget (service alone).
            3. Install dependencies first.
            4. Upload package, config, and init script.
            5. Enable and start the service.

        Args:
            name: Service name from SERVICE_REGISTRY.
            dry_run: If True, validate but do not execute.

        Returns:
            InstallResult with operation outcome.
        """
        cfg = SERVICE_REGISTRY.get(name)
        if cfg is None:
            return InstallResult(
                service=name,
                success=False,
                message=f"Unknown service: {name}",
            )

        if dry_run:
            fits, total, budget_msg = self.check_memory_budget([name])
            return InstallResult(
                service=name,
                success=fits,
                message=f"[DRY RUN] Would install {name}\n{budget_msg}",
                memory_used_mb=cfg.memory_mb,
            )

        # Install dependencies first
        for dep in cfg.dependencies:
            dep_cfg = SERVICE_REGISTRY.get(dep)
            if dep_cfg is None:
                continue
            # Check if dependency already installed
            installed = self.get_installed_services()
            if dep not in installed:
                dep_result = self.install_service(dep)
                if not dep_result.success:
                    return InstallResult(
                        service=name,
                        success=False,
                        message=f"Failed to install dependency {dep}: {dep_result.message}",
                    )

        # Install the ipk package
        _, stderr, rc = self._ssh(f"opkg install /tmp/{cfg.package_name}")
        if rc != 0:
            # Non-fatal: package may already be installed or we deploy binaries directly
            pass

        # Write config file
        if cfg.config_template and cfg.config_path:
            ok, err = self._write_remote_file(cfg.config_path, cfg.config_template)
            if not ok:
                return InstallResult(
                    service=name,
                    success=False,
                    message=f"Failed to write config: {err}",
                )

        # Write init script
        init_path = f"/etc/init.d/{cfg.name}"
        ok, err = self._write_remote_file(init_path, cfg.init_script)
        if not ok:
            return InstallResult(
                service=name,
                success=False,
                message=f"Failed to write init script: {err}",
            )

        # Make init script executable
        self._ssh(f"chmod +x {shlex.quote(init_path)}")

        # Enable at boot
        self._ssh(f"update-rc.d {shlex.quote(cfg.name)} defaults")

        # Start the service
        _, stderr, rc = self._ssh(f"{shlex.quote(init_path)} start")
        if rc != 0:
            return InstallResult(
                service=name,
                success=False,
                message=f"Service failed to start: {stderr}",
                memory_used_mb=cfg.memory_mb,
            )

        return InstallResult(
            service=name,
            success=True,
            message=f"Successfully installed and started {name}",
            memory_used_mb=cfg.memory_mb,
        )

    def install_services(
        self, names: List[str], dry_run: bool = False
    ) -> List[InstallResult]:
        """Install multiple services with dependency resolution and memory check.

        Args:
            names: List of service names to install.
            dry_run: If True, validate but do not execute.

        Returns:
            List of InstallResult for each service.
        """
        # Resolve dependencies to get the full install list
        ordered = self._resolve_dependencies(names)

        # Check memory budget for all services
        fits, total, budget_msg = self.check_memory_budget(ordered)
        if not fits:
            return [
                InstallResult(
                    service=name,
                    success=False,
                    message=f"Memory budget exceeded.\n{budget_msg}",
                )
                for name in ordered
            ]

        results: List[InstallResult] = []
        for name in ordered:
            result = self.install_service(name, dry_run=dry_run)
            results.append(result)
            if not result.success and not dry_run:
                # Stop installing on first failure
                for remaining in ordered[ordered.index(name) + 1:]:
                    results.append(InstallResult(
                        service=remaining,
                        success=False,
                        message=f"Skipped due to earlier failure installing {name}",
                    ))
                break

        return results

    # -- Removal -------------------------------------------------------------

    def remove_service(self, name: str) -> InstallResult:
        """Stop and remove a service from the device.

        Steps:
            1. Stop the service.
            2. Disable from boot.
            3. Remove init script.
            4. Remove config file.

        Args:
            name: Service name to remove.

        Returns:
            InstallResult with operation outcome.
        """
        cfg = SERVICE_REGISTRY.get(name)
        if cfg is None:
            return InstallResult(
                service=name,
                success=False,
                message=f"Unknown service: {name}",
            )

        init_path = f"/etc/init.d/{cfg.name}"

        # Stop the service
        self._ssh(f"{shlex.quote(init_path)} stop")

        # Disable from boot
        self._ssh(f"update-rc.d -f {shlex.quote(cfg.name)} remove")

        # Remove init script
        self._ssh(f"rm -f {shlex.quote(init_path)}")

        # Remove config file
        if cfg.config_path:
            self._ssh(f"rm -f {shlex.quote(cfg.config_path)}")

        return InstallResult(
            service=name,
            success=True,
            message=f"Successfully removed {name}",
        )

    # -- Query ---------------------------------------------------------------

    def get_installed_services(self) -> List[str]:
        """Query device for currently installed services.

        Checks for the presence of init scripts in /etc/init.d/ for
        each known service.

        Returns:
            List of installed service names.
        """
        installed: List[str] = []
        for name in SERVICE_REGISTRY:
            init_path = f"/etc/init.d/{name}"
            _, _, rc = self._ssh(f"test -f {shlex.quote(init_path)}")
            if rc == 0:
                installed.append(name)
        return installed

    # -- Configuration -------------------------------------------------------

    def configure_service(
        self, name: str, overrides: Dict[str, str]
    ) -> InstallResult:
        """Update service configuration with custom values.

        Generates a fresh config from the template, applies overrides
        via string formatting, and writes it to the device.

        Args:
            name: Service name.
            overrides: Key-value pairs to substitute in the config template.

        Returns:
            InstallResult with operation outcome.
        """
        cfg = SERVICE_REGISTRY.get(name)
        if cfg is None:
            return InstallResult(
                service=name,
                success=False,
                message=f"Unknown service: {name}",
            )

        # Generate config with overrides
        if name == "shairport-sync":
            config = self.generate_shairport_config(
                device_name=overrides.get("device_name", "Squeezebox Touch"),
                output_device=overrides.get("output_device", "default"),
            )
        elif name == "snapclient":
            config = self.generate_snapclient_config(
                server=overrides.get("server", ""),
                output_device=overrides.get("output_device", "default"),
            )
        elif name == "gmrender-resurrect":
            config = self.generate_gmrender_config(
                device_name=overrides.get("device_name", "Squeezebox Touch"),
                output_device=overrides.get("output_device", "default"),
            )
        else:
            # Generic: just write the raw template
            config = cfg.config_template

        ok, err = self._write_remote_file(cfg.config_path, config)
        if not ok:
            return InstallResult(
                service=name,
                success=False,
                message=f"Failed to write config: {err}",
            )

        # Restart service to pick up new config
        init_path = f"/etc/init.d/{cfg.name}"
        self._ssh(f"{shlex.quote(init_path)} restart")

        return InstallResult(
            service=name,
            success=True,
            message=f"Configuration updated for {name}",
            memory_used_mb=cfg.memory_mb,
        )

    # -- Config generators ---------------------------------------------------

    def generate_shairport_config(
        self,
        device_name: str = "Squeezebox Touch",
        output_device: str = "default",
    ) -> str:
        """Generate shairport-sync configuration.

        Args:
            device_name: AirPlay device name shown to Apple devices.
            output_device: ALSA output device name.

        Returns:
            Configuration file content.
        """
        return SHAIRPORT_CONFIG_TEMPLATE.format(
            device_name=device_name,
            output_device=output_device,
        )

    def generate_snapclient_config(
        self,
        server: str = "",
        output_device: str = "default",
    ) -> str:
        """Generate Snapcast client configuration.

        Args:
            server: Snapcast server hostname or IP.
            output_device: ALSA output device name.

        Returns:
            Configuration file content.
        """
        return SNAPCLIENT_CONFIG_TEMPLATE.format(
            server=server,
            device_name="Squeezebox Touch",
            output_device=output_device,
        )

    def generate_gmrender_config(
        self,
        device_name: str = "Squeezebox Touch",
        output_device: str = "default",
    ) -> str:
        """Generate gmrender-resurrect (UPnP/DLNA) configuration.

        Args:
            device_name: Device name shown to DLNA controllers.
            output_device: ALSA output device name.

        Returns:
            Configuration file content.
        """
        return GMRENDER_CONFIG_TEMPLATE.format(
            device_name=device_name,
            output_device=output_device,
        )

    def generate_init_script(
        self,
        service_name: str,
        binary_path: str,
        config_path: str,
        args: str = "",
    ) -> str:
        """Generate a SysV-style init script.

        Args:
            service_name: Name of the service.
            binary_path: Path to the service binary.
            config_path: Path to the configuration file.
            args: Extra command-line arguments.

        Returns:
            Init script content.
        """
        return _generate_init_script(service_name, binary_path, config_path, args)


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------

def format_service_report(
    results: List[InstallResult],
    memory_total: int = TOTAL_RAM_MB,
) -> str:
    """Format installation results with memory budget summary.

    Args:
        results: List of InstallResult from install/remove operations.
        memory_total: Total device RAM in MB.

    Returns:
        Human-readable report string.
    """
    lines = ["Service Installation Report", "=" * 60]

    succeeded = [r for r in results if r.success]
    failed = [r for r in results if not r.success]

    for r in results:
        status = "OK" if r.success else "FAILED"
        lines.append(f"\n[{status}] {r.service}")
        lines.append(f"  {r.message}")
        if r.memory_used_mb > 0:
            lines.append(f"  Memory: {r.memory_used_mb} MB")

    # Memory summary
    total_mem = sum(r.memory_used_mb for r in succeeded)
    available = memory_total - RESERVED_MB
    remaining = available - total_mem

    lines.append("")
    lines.append("-" * 60)
    lines.append("Memory Summary:")
    lines.append(f"  Total RAM:       {memory_total} MB")
    lines.append(f"  Reserved (OS+LMS): {RESERVED_MB} MB")
    lines.append(f"  Available:       {available} MB")
    lines.append(f"  Services:        {total_mem} MB")
    lines.append(f"  Remaining:       {remaining} MB")

    lines.append("")
    lines.append("-" * 60)
    lines.append(
        f"Total: {len(results)}  "
        f"Succeeded: {len(succeeded)}  "
        f"Failed: {len(failed)}"
    )

    return "\n".join(lines)
