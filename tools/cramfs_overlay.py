"""CramFS + UBIFS overlay manager for Squeezebox Touch custom firmware.

Manages the placement of custom packages across read-only CramFS (in firmware
image) and writable UBIFS (overlay) partitions, generates BitBake recipes and
SysV init scripts, and validates space budgets.

Related: Issue #15 - Custom CramFS root filesystem overlay
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


# ---------------------------------------------------------------------------
# Enums and data classes
# ---------------------------------------------------------------------------

class OverlayPlacement(Enum):
    """Where a package is installed on the device."""
    CRAMFS = "cramfs"   # Read-only, baked into firmware image
    UBIFS = "ubifs"     # Writable, survives firmware updates


@dataclass
class PackageConfig:
    """Configuration for a firmware overlay package."""
    name: str
    placement: OverlayPlacement
    size_estimate_kb: int
    init_priority: int
    depends_on: List[str] = field(default_factory=list)
    enabled_by_default: bool = True


@dataclass
class SpaceBudget:
    """Tracks storage space budget for a partition."""
    total_mb: float
    used_mb: float

    @property
    def available_mb(self) -> float:
        return self.total_mb - self.used_mb

    @property
    def usage_percent(self) -> float:
        if self.total_mb == 0:
            return 0.0
        return (self.used_mb / self.total_mb) * 100.0


# ---------------------------------------------------------------------------
# Default packages
# ---------------------------------------------------------------------------

DEFAULT_PACKAGES: Dict[str, PackageConfig] = {
    "shairport-sync": PackageConfig(
        name="shairport-sync",
        placement=OverlayPlacement.CRAMFS,
        size_estimate_kb=800,
        init_priority=80,
        depends_on=["avahi"],
        enabled_by_default=True,
    ),
    "bluos-facade": PackageConfig(
        name="bluos-facade",
        placement=OverlayPlacement.CRAMFS,
        size_estimate_kb=200,
        init_priority=85,
        depends_on=["avahi", "squeezeplay"],
        enabled_by_default=True,
    ),
    "snapclient": PackageConfig(
        name="snapclient",
        placement=OverlayPlacement.UBIFS,
        size_estimate_kb=600,
        init_priority=90,
        depends_on=[],
        enabled_by_default=False,
    ),
    "upnp-renderer": PackageConfig(
        name="upnp-renderer",
        placement=OverlayPlacement.UBIFS,
        size_estimate_kb=400,
        init_priority=90,
        depends_on=[],
        enabled_by_default=False,
    ),
    "avahi": PackageConfig(
        name="avahi",
        placement=OverlayPlacement.CRAMFS,
        size_estimate_kb=300,
        init_priority=50,
        depends_on=[],
        enabled_by_default=True,
    ),
}

# ---------------------------------------------------------------------------
# Space budgets
# ---------------------------------------------------------------------------

CRAMFS_BUDGET = SpaceBudget(total_mb=22.0, used_mb=18.0)  # 4MB available
UBIFS_BUDGET = SpaceBudget(total_mb=20.0, used_mb=5.0)    # 15MB available


# ---------------------------------------------------------------------------
# Space calculation
# ---------------------------------------------------------------------------

def calculate_space_usage(
    packages: List[PackageConfig],
) -> Dict:
    """Calculate space usage for a set of packages.

    Args:
        packages: List of packages to install.

    Returns:
        Dict with keys:
            cramfs_budget: SpaceBudget after adding CRAMFS packages
            ubifs_budget: SpaceBudget after adding UBIFS packages
            fits: Whether everything fits
            breakdown: Dict mapping package name to (placement, size_kb)
    """
    cramfs_added_kb = 0
    ubifs_added_kb = 0
    breakdown: Dict[str, tuple] = {}

    for pkg in packages:
        breakdown[pkg.name] = (pkg.placement.value, pkg.size_estimate_kb)
        if pkg.placement == OverlayPlacement.CRAMFS:
            cramfs_added_kb += pkg.size_estimate_kb
        else:
            ubifs_added_kb += pkg.size_estimate_kb

    cramfs = SpaceBudget(
        total_mb=CRAMFS_BUDGET.total_mb,
        used_mb=CRAMFS_BUDGET.used_mb + cramfs_added_kb / 1024.0,
    )
    ubifs = SpaceBudget(
        total_mb=UBIFS_BUDGET.total_mb,
        used_mb=UBIFS_BUDGET.used_mb + ubifs_added_kb / 1024.0,
    )

    fits = cramfs.available_mb >= 0 and ubifs.available_mb >= 0

    return {
        "cramfs_budget": cramfs,
        "ubifs_budget": ubifs,
        "fits": fits,
        "breakdown": breakdown,
    }


# ---------------------------------------------------------------------------
# BitBake recipe generation
# ---------------------------------------------------------------------------

def generate_bitbake_recipe(package: PackageConfig) -> str:
    """Generate a BitBake .bb recipe template for a package.

    Args:
        package: Package configuration.

    Returns:
        BitBake recipe content as a string.
    """
    deps = " ".join(package.depends_on) if package.depends_on else ""
    placement_comment = (
        "# Installed to read-only CramFS partition"
        if package.placement == OverlayPlacement.CRAMFS
        else "# Installed to writable UBIFS overlay"
    )

    lines = [
        f'SUMMARY = "{package.name} for Squeezebox Touch"',
        f'DESCRIPTION = "Custom firmware package: {package.name}"',
        f'LICENSE = "MIT"',
        f'LIC_FILES_CHKSUM = "file://LICENSE;md5=placeholder"',
        f"",
        f"{placement_comment}",
        f'SQUEEZEBOX_PLACEMENT = "{package.placement.value}"',
        f"",
        f'SRC_URI = "file://{package.name}.tar.gz"',
        f"",
    ]

    if deps:
        lines.append(f'DEPENDS = "{deps}"')
        lines.append(f'RDEPENDS_${{PN}} = "{deps}"')
        lines.append("")

    lines.extend([
        f"do_install() {{",
        f'    install -d ${{D}}${{bindir}}',
        f'    install -m 0755 ${{WORKDIR}}/{package.name} ${{D}}${{bindir}}/{package.name}',
        f"",
        f'    install -d ${{D}}${{sysconfdir}}/init.d',
        f'    install -m 0755 ${{WORKDIR}}/{package.name}.init ${{D}}${{sysconfdir}}/init.d/{package.name}',
        f"}}",
        f"",
        f'INITSCRIPT_NAME = "{package.name}"',
        f'INITSCRIPT_PARAMS = "defaults {package.init_priority}"',
        f"",
        f"inherit update-rc.d",
        f"",
    ])

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Init script generation
# ---------------------------------------------------------------------------

def generate_init_script(package: PackageConfig) -> str:
    """Generate a SysV init script for a package.

    Args:
        package: Package configuration.

    Returns:
        Shell init script content.
    """
    lines = [
        "#!/bin/sh",
        f"### BEGIN INIT INFO",
        f"# Provides:          {package.name}",
        f"# Required-Start:    {' '.join(package.depends_on) if package.depends_on else '$local_fs'}",
        f"# Default-Start:     2 3 4 5",
        f"# Default-Stop:      0 1 6",
        f"# Short-Description: {package.name} service",
        f"### END INIT INFO",
        f"",
        f'NAME="{package.name}"',
        f'BINARY="/usr/bin/{package.name}"',
        f'PIDFILE="/var/run/$NAME.pid"',
        f"",
        f"start() {{",
        f'    if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then',
        f'        echo "$NAME is already running"',
        f"        return 0",
        f"    fi",
        f'    echo "Starting $NAME..."',
        f'    start-stop-daemon -S -b -m -p "$PIDFILE" -x "$BINARY"',
        f'    echo "$NAME started"',
        f"}}",
        f"",
        f"stop() {{",
        f'    if [ ! -f "$PIDFILE" ]; then',
        f'        echo "$NAME is not running"',
        f"        return 0",
        f"    fi",
        f'    echo "Stopping $NAME..."',
        f'    start-stop-daemon -K -p "$PIDFILE"',
        f'    rm -f "$PIDFILE"',
        f'    echo "$NAME stopped"',
        f"}}",
        f"",
        f'case "$1" in',
        f"    start)   start ;;",
        f"    stop)    stop ;;",
        f"    restart) stop; start ;;",
        f"    *)       echo \"Usage: $0 {{start|stop|restart}}\" ; exit 1 ;;",
        f"esac",
        f"",
    ]

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Dependency resolution (topological sort)
# ---------------------------------------------------------------------------

def resolve_install_order(packages: List[PackageConfig]) -> List[PackageConfig]:
    """Topologically sort packages by their dependencies.

    Dependencies that are not in the package list are ignored.

    Args:
        packages: List of packages to sort.

    Returns:
        Sorted list where dependencies come before dependents.

    Raises:
        ValueError: If circular dependencies are detected.
    """
    pkg_map = {p.name: p for p in packages}
    visited: set = set()
    in_stack: set = set()
    order: List[str] = []

    def visit(name: str) -> None:
        if name in in_stack:
            raise ValueError(f"Circular dependency detected involving: {name}")
        if name in visited:
            return
        in_stack.add(name)
        pkg = pkg_map.get(name)
        if pkg:
            for dep in pkg.depends_on:
                if dep in pkg_map:
                    visit(dep)
        visited.add(name)
        in_stack.discard(name)
        order.append(name)

    for pkg in packages:
        visit(pkg.name)

    return [pkg_map[name] for name in order]


# ---------------------------------------------------------------------------
# Plan formatting
# ---------------------------------------------------------------------------

def format_overlay_plan(packages: List[PackageConfig]) -> str:
    """Format an overlay installation plan as a human-readable report.

    Args:
        packages: List of packages to include in the plan.

    Returns:
        Formatted plan string.
    """
    lines = [
        "=" * 65,
        "OVERLAY INSTALLATION PLAN",
        "=" * 65,
        "",
    ]

    # Space usage
    usage = calculate_space_usage(packages)
    cramfs: SpaceBudget = usage["cramfs_budget"]
    ubifs: SpaceBudget = usage["ubifs_budget"]

    lines.extend([
        "Space Budget:",
        f"  CramFS: {cramfs.used_mb:.1f}/{cramfs.total_mb:.1f} MB "
        f"({cramfs.usage_percent:.0f}% used, "
        f"{cramfs.available_mb:.1f} MB free)",
        f"  UBIFS:  {ubifs.used_mb:.1f}/{ubifs.total_mb:.1f} MB "
        f"({ubifs.usage_percent:.0f}% used, "
        f"{ubifs.available_mb:.1f} MB free)",
        f"  Fits: {'YES' if usage['fits'] else 'NO - SPACE EXCEEDED'}",
        "",
    ])

    # Install order
    try:
        ordered = resolve_install_order(packages)
        lines.append("Install Order:")
        for i, pkg in enumerate(ordered, 1):
            enabled = "enabled" if pkg.enabled_by_default else "disabled"
            deps = ", ".join(pkg.depends_on) if pkg.depends_on else "none"
            lines.append(
                f"  {i}. {pkg.name:<20} "
                f"{pkg.placement.value:<8} "
                f"{pkg.size_estimate_kb:>5} KB  "
                f"priority={pkg.init_priority}  "
                f"deps=[{deps}]  "
                f"({enabled})"
            )
    except ValueError as exc:
        lines.append(f"Install Order: ERROR - {exc}")

    lines.extend(["", "=" * 65])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_overlay_config(
    packages: List[PackageConfig],
) -> List[str]:
    """Validate an overlay configuration for errors.

    Checks:
        - Circular dependencies
        - Space overflow (CramFS and UBIFS)
        - Duplicate package names
        - Dependencies on packages not in the list (warning)

    Args:
        packages: List of packages to validate.

    Returns:
        List of error/warning strings. Empty list means valid.
    """
    errors: List[str] = []

    # Check for duplicate names
    names = [p.name for p in packages]
    seen: set = set()
    for name in names:
        if name in seen:
            errors.append(f"Duplicate package name: {name}")
        seen.add(name)

    # Check for circular dependencies
    try:
        resolve_install_order(packages)
    except ValueError as exc:
        errors.append(str(exc))

    # Check space budgets
    usage = calculate_space_usage(packages)
    cramfs: SpaceBudget = usage["cramfs_budget"]
    ubifs: SpaceBudget = usage["ubifs_budget"]

    if cramfs.available_mb < 0:
        errors.append(
            f"CramFS space exceeded: need {cramfs.used_mb:.1f} MB "
            f"but only {cramfs.total_mb:.1f} MB available"
        )
    if ubifs.available_mb < 0:
        errors.append(
            f"UBIFS space exceeded: need {ubifs.used_mb:.1f} MB "
            f"but only {ubifs.total_mb:.1f} MB available"
        )

    # Check for missing dependencies (warning level)
    pkg_names = set(names)
    for pkg in packages:
        for dep in pkg.depends_on:
            if dep not in pkg_names:
                errors.append(
                    f"Package '{pkg.name}' depends on '{dep}' "
                    f"which is not in the package list"
                )

    return errors
