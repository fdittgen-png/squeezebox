"""Service lifecycle management for Squeezebox Touch custom firmware.

Provides tools to manage services, resolve dependencies, generate init scripts,
and monitor memory budgets on the resource-constrained Squeezebox Touch (128MB RAM).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ServiceState(Enum):
    """Possible states of a managed service."""
    RUNNING = "running"
    STOPPED = "stopped"
    DISABLED = "disabled"
    FAILED = "failed"
    UNKNOWN = "unknown"


@dataclass
class ServiceConfig:
    """Configuration for a managed service."""
    name: str
    binary_path: str
    init_script: str
    depends_on: list[str] = field(default_factory=list)
    memory_limit_mb: int = 10
    priority: int = 50
    enabled: bool = True
    auto_restart: bool = True


# Default service configurations for the Squeezebox Touch custom firmware
DEFAULT_SERVICES: dict[str, ServiceConfig] = {
    "squeezeplay": ServiceConfig(
        name="squeezeplay",
        binary_path="/usr/bin/squeezeplay",
        init_script="/etc/init.d/squeezeplay",
        depends_on=[],
        memory_limit_mb=40,
        priority=10,
        enabled=True,
        auto_restart=True,
    ),
    "shairport-sync": ServiceConfig(
        name="shairport-sync",
        binary_path="/usr/bin/shairport-sync",
        init_script="/etc/init.d/shairport-sync",
        depends_on=["avahi-daemon"],
        memory_limit_mb=15,
        priority=20,
        enabled=True,
        auto_restart=True,
    ),
    "bluos-facade": ServiceConfig(
        name="bluos-facade",
        binary_path="/usr/bin/bluos-facade",
        init_script="/etc/init.d/bluos-facade",
        depends_on=["avahi-daemon", "squeezeplay"],
        memory_limit_mb=10,
        priority=30,
        enabled=True,
        auto_restart=True,
    ),
    "snapclient": ServiceConfig(
        name="snapclient",
        binary_path="/usr/bin/snapclient",
        init_script="/etc/init.d/snapclient",
        depends_on=[],
        memory_limit_mb=10,
        priority=40,
        enabled=True,
        auto_restart=True,
    ),
    "upnp-renderer": ServiceConfig(
        name="upnp-renderer",
        binary_path="/usr/bin/upnp-renderer",
        init_script="/etc/init.d/upnp-renderer",
        depends_on=[],
        memory_limit_mb=10,
        priority=50,
        enabled=True,
        auto_restart=True,
    ),
    "avahi-daemon": ServiceConfig(
        name="avahi-daemon",
        binary_path="/usr/sbin/avahi-daemon",
        init_script="/etc/init.d/avahi-daemon",
        depends_on=[],
        memory_limit_mb=5,
        priority=5,
        enabled=True,
        auto_restart=True,
    ),
    "dropbear": ServiceConfig(
        name="dropbear",
        binary_path="/usr/sbin/dropbear",
        init_script="/etc/init.d/dropbear",
        depends_on=[],
        memory_limit_mb=3,
        priority=5,
        enabled=True,
        auto_restart=False,
    ),
}


def resolve_start_order(services: list[ServiceConfig]) -> list[ServiceConfig]:
    """Topologically sort services so dependencies start first.

    Args:
        services: List of service configurations.

    Returns:
        Ordered list where each service appears after its dependencies.

    Raises:
        ValueError: If circular dependencies are detected.
    """
    service_map = {s.name: s for s in services}
    visited: set[str] = set()
    in_stack: set[str] = set()
    order: list[str] = []

    def visit(name: str) -> None:
        if name in in_stack:
            raise ValueError(f"Circular dependency detected involving: {name}")
        if name in visited:
            return
        in_stack.add(name)
        svc = service_map.get(name)
        if svc:
            for dep in svc.depends_on:
                if dep in service_map:
                    visit(dep)
        visited.add(name)
        in_stack.discard(name)
        order.append(name)

    for svc in services:
        visit(svc.name)

    return [service_map[name] for name in order]


def resolve_stop_order(services: list[ServiceConfig]) -> list[ServiceConfig]:
    """Return services in reverse dependency order for stopping.

    Args:
        services: List of service configurations.

    Returns:
        Ordered list where dependents are stopped before their dependencies.
    """
    return list(reversed(resolve_start_order(services)))


def generate_init_script(config: ServiceConfig) -> str:
    """Generate a SysV-style init script for a service.

    Args:
        config: Service configuration.

    Returns:
        Shell init script content with start/stop/restart/status commands.
    """
    lines = [
        "#!/bin/sh",
        f"# Init script for {config.name}",
        f"# Priority: {config.priority}",
        f"# Memory limit: {config.memory_limit_mb}MB",
        "",
        f'NAME="{config.name}"',
        f'BINARY="{config.binary_path}"',
        f'PIDFILE="/var/run/$NAME.pid"',
        "",
        "start() {",
        '    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then',
        '        echo "$NAME is already running"',
        "        return 0",
        "    fi",
        '    echo "Starting $NAME..."',
        f'    ulimit -v $(({config.memory_limit_mb} * 1024))',
        '    start-stop-daemon -S -b -m -p "$PIDFILE" -x "$BINARY"',
        '    echo "$NAME started"',
        "}",
        "",
        "stop() {",
        '    if [ ! -f "$PIDFILE" ]; then',
        '        echo "$NAME is not running"',
        "        return 0",
        "    fi",
        '    echo "Stopping $NAME..."',
        '    start-stop-daemon -K -p "$PIDFILE"',
        '    rm -f "$PIDFILE"',
        '    echo "$NAME stopped"',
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
    ]
    return "\n".join(lines) + "\n"


def generate_watchdog_script(services: list[ServiceConfig]) -> str:
    """Generate a watchdog script that monitors and restarts crashed services.

    Args:
        services: List of service configurations to monitor.

    Returns:
        Shell script content for a watchdog daemon.
    """
    lines = [
        "#!/bin/sh",
        "# Watchdog script - monitors services and restarts if crashed",
        "# Run via cron every 60 seconds",
        "",
        'LOG="/var/log/watchdog.log"',
        "",
        "check_service() {",
        '    local name="$1"',
        '    local init_script="$2"',
        '    local pidfile="/var/run/$name.pid"',
        "",
        '    if [ ! -f "$pidfile" ]; then',
        "        return 1",
        "    fi",
        "",
        '    if ! kill -0 "$(cat "$pidfile")" 2>/dev/null; then',
        "        return 1",
        "    fi",
        "",
        "    return 0",
        "}",
        "",
    ]

    auto_restart_services = [s for s in services if s.auto_restart and s.enabled]

    for svc in auto_restart_services:
        lines.extend([
            f"# Check {svc.name}",
            f'if ! check_service "{svc.name}" "{svc.init_script}"; then',
            f'    echo "$(date): {svc.name} is down, restarting" >> "$LOG"',
            f'    {svc.init_script} restart',
            f"fi",
            "",
        ])

    return "\n".join(lines) + "\n"


def check_memory_budget(
    services: list[ServiceConfig],
    total_ram_mb: int = 128,
) -> tuple[bool, dict[str, int], float]:
    """Check whether the given services fit within the memory budget.

    Args:
        services: List of service configurations.
        total_ram_mb: Total available RAM in MB.

    Returns:
        Tuple of (fits, breakdown, headroom_mb):
            fits: Whether all services fit within the budget.
            breakdown: Dict mapping service name to memory limit in MB.
            headroom_mb: Remaining MB after all services (can be negative).
    """
    # Reserve memory for kernel and OS overhead
    os_overhead_mb = 30
    available_mb = total_ram_mb - os_overhead_mb

    breakdown = {svc.name: svc.memory_limit_mb for svc in services if svc.enabled}
    total_used = sum(breakdown.values())
    headroom = available_mb - total_used

    return (headroom >= 0, breakdown, headroom)


def format_service_status(
    services_with_state: list[tuple[ServiceConfig, ServiceState]],
) -> str:
    """Format service status as a human-readable table.

    Args:
        services_with_state: List of (config, state) tuples.

    Returns:
        Formatted table string.
    """
    lines = [
        f"{'Service':<20} {'State':<10} {'Memory':<10} {'Priority':<10} {'Auto-restart':<12}",
        "-" * 62,
    ]

    for config, state in services_with_state:
        auto = "yes" if config.auto_restart else "no"
        lines.append(
            f"{config.name:<20} {state.value:<10} {config.memory_limit_mb:<10} "
            f"{config.priority:<10} {auto:<12}"
        )

    return "\n".join(lines)


def validate_dependencies(
    services: list[ServiceConfig],
) -> dict[str, object]:
    """Validate service dependencies for correctness.

    Checks for:
        - Circular dependencies
        - Missing dependencies (services that depend on unknown services)

    Args:
        services: List of service configurations.

    Returns:
        Dict with keys:
            'valid' (bool): Whether all dependencies are valid.
            'circular' (list[str]): Services involved in circular deps.
            'missing' (dict[str, list[str]]): Map of service -> missing deps.
    """
    service_names = {s.name for s in services}
    result: dict[str, object] = {
        "valid": True,
        "circular": [],
        "missing": {},
    }
    circular: list[str] = result["circular"]  # type: ignore
    missing: dict[str, list[str]] = result["missing"]  # type: ignore

    # Check for missing dependencies
    for svc in services:
        missing_deps = [d for d in svc.depends_on if d not in service_names]
        if missing_deps:
            missing[svc.name] = missing_deps
            result["valid"] = False

    # Check for circular dependencies using DFS
    service_map = {s.name: s for s in services}
    visited: set[str] = set()
    in_stack: set[str] = set()

    def has_cycle(name: str) -> bool:
        if name in in_stack:
            return True
        if name in visited:
            return False
        in_stack.add(name)
        svc = service_map.get(name)
        if svc:
            for dep in svc.depends_on:
                if dep in service_map and has_cycle(dep):
                    circular.append(name)
                    in_stack.discard(name)
                    visited.add(name)
                    return True
        in_stack.discard(name)
        visited.add(name)
        return False

    for svc in services:
        if svc.name not in visited:
            if has_cycle(svc.name):
                result["valid"] = False

    return result
