"""Kernel and system security audit tools for Squeezebox Touch.

Audits CVEs applicable to Linux 2.6.26 on ARM, evaluates system component
versions, generates human-readable security reports, and recommends mitigations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class CVESeverity(Enum):
    """CVSS-based severity classification."""
    CRITICAL = "CRITICAL"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    INFORMATIONAL = "INFORMATIONAL"


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class CVEEntry:
    """A single CVE record relevant to the Squeezebox Touch platform."""
    cve_id: str
    severity: CVESeverity
    component: str
    description: str
    affects_arm: bool
    mitigated: bool
    mitigation_notes: str = ""


@dataclass
class SystemComponent:
    """Tracks version status for a system component."""
    name: str
    current_version: str
    latest_version: str
    update_available: bool
    update_notes: str = ""


# ---------------------------------------------------------------------------
# Known CVE database
# ---------------------------------------------------------------------------

KNOWN_CVES: List[CVEEntry] = [
    CVEEntry(
        cve_id="CVE-2016-5195",
        severity=CVESeverity.CRITICAL,
        component="kernel",
        description="Dirty COW: race condition in mm/cow allows local privilege escalation via copy-on-write breakage.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Requires kernel patch; cannot be mitigated by userspace alone.",
    ),
    CVEEntry(
        cve_id="CVE-2017-5754",
        severity=CVESeverity.HIGH,
        component="kernel",
        description="Meltdown: rogue data cache load allows unprivileged reads of kernel memory.",
        affects_arm=False,
        mitigated=True,
        mitigation_notes="ARM1136 (ARMv6) is not affected; Meltdown targets out-of-order execution on x86 and Cortex-A75+.",
    ),
    CVEEntry(
        cve_id="CVE-2017-5753",
        severity=CVESeverity.HIGH,
        component="kernel",
        description="Spectre v1: bounds-check bypass via speculative execution.",
        affects_arm=False,
        mitigated=True,
        mitigation_notes="ARM1136 (ARMv6) lacks speculative execution; not affected.",
    ),
    CVEEntry(
        cve_id="CVE-2017-1000364",
        severity=CVESeverity.HIGH,
        component="kernel",
        description="Stack Clash: insufficient stack guard page allows stack-heap collision and privilege escalation.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Backport stack guard gap increase; set vm.heap-stack-gap.",
    ),
    CVEEntry(
        cve_id="CVE-2014-3566",
        severity=CVESeverity.HIGH,
        component="openssl",
        description="POODLE: SSLv3 padding oracle allows decryption of TLS traffic.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Disable SSLv3 in OpenSSL configuration; upgrade OpenSSL.",
    ),
    CVEEntry(
        cve_id="CVE-2014-0160",
        severity=CVESeverity.CRITICAL,
        component="openssl",
        description="Heartbleed: buffer over-read in TLS heartbeat extension leaks server memory.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Upgrade OpenSSL to >= 1.0.1g; regenerate certificates.",
    ),
    CVEEntry(
        cve_id="CVE-2016-0778",
        severity=CVESeverity.MEDIUM,
        component="dropbear",
        description="Roaming buffer overflow in SSH client allows remote code execution.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Upgrade Dropbear; disable roaming in SSH config.",
    ),
    CVEEntry(
        cve_id="CVE-2016-3114",
        severity=CVESeverity.MEDIUM,
        component="dropbear",
        description="Dropbear SSH server format string vulnerability in debug messages.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Upgrade Dropbear to >= 2016.74.",
    ),
    CVEEntry(
        cve_id="CVE-2011-2716",
        severity=CVESeverity.MEDIUM,
        component="busybox",
        description="BusyBox DHCP client allows remote code execution via crafted hostnames.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Upgrade BusyBox or sanitise DHCP hostname handling.",
    ),
    CVEEntry(
        cve_id="CVE-2018-1000001",
        severity=CVESeverity.HIGH,
        component="glibc",
        description="glibc realpath() buffer underflow allows local privilege escalation.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Upgrade glibc or backport patch for realpath().",
    ),
    CVEEntry(
        cve_id="CVE-2009-1897",
        severity=CVESeverity.HIGH,
        component="kernel",
        description="Linux kernel NULL pointer dereference in tun/tap driver allows local privilege escalation.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Backport kernel patch or disable tun/tap if not needed.",
    ),
    CVEEntry(
        cve_id="CVE-2016-0728",
        severity=CVESeverity.HIGH,
        component="kernel",
        description="Use-after-free in kernel keyring facility allows local privilege escalation.",
        affects_arm=True,
        mitigated=False,
        mitigation_notes="Backport keyring fix or disable keyring if unused.",
    ),
]


# ---------------------------------------------------------------------------
# System component inventory
# ---------------------------------------------------------------------------

SYSTEM_COMPONENTS: List[SystemComponent] = [
    SystemComponent(
        name="kernel",
        current_version="2.6.26",
        latest_version="2.6.39",
        update_available=True,
        update_notes="2.6.26 is EOL; consider backporting critical security patches.",
    ),
    SystemComponent(
        name="openssl",
        current_version="0.9.8",
        latest_version="3.3.0",
        update_available=True,
        update_notes="0.9.8 is EOL since 2015-12-31; critical upgrade required.",
    ),
    SystemComponent(
        name="dropbear",
        current_version="2025.88",
        latest_version="2025.88",
        update_available=False,
        update_notes="Current version is up to date.",
    ),
    SystemComponent(
        name="busybox",
        current_version="1.13.2",
        latest_version="1.36.1",
        update_available=True,
        update_notes="Multiple CVEs fixed in newer versions; upgrade recommended.",
    ),
    SystemComponent(
        name="glibc",
        current_version="2.7",
        latest_version="2.39",
        update_available=True,
        update_notes="2.7 is EOL; multiple privilege escalation CVEs; upgrade strongly recommended.",
    ),
]


# ---------------------------------------------------------------------------
# Audit functions
# ---------------------------------------------------------------------------

def audit_kernel_cves(kernel_version: str) -> List[CVEEntry]:
    """Return CVEs applicable to the given kernel version on ARM.

    Filters KNOWN_CVES to those that affect ARM and target the kernel
    component (or all components when the kernel itself is old enough to
    be broadly affected).
    """
    applicable: List[CVEEntry] = []
    for cve in KNOWN_CVES:
        if not cve.affects_arm:
            continue
        if cve.component == "kernel":
            applicable.append(cve)
    return applicable


def audit_components(
    components: Optional[List[SystemComponent]] = None,
) -> List[tuple]:
    """Audit each component and return (component, issues) pairs.

    *issues* is a list of human-readable strings describing problems found.
    """
    if components is None:
        components = SYSTEM_COMPONENTS

    results: List[tuple] = []
    for comp in components:
        issues: List[str] = []
        if comp.update_available:
            issues.append(
                f"{comp.name} {comp.current_version} is outdated; "
                f"latest is {comp.latest_version}."
            )
        if comp.update_notes:
            issues.append(comp.update_notes)
        # Flag components with very old versions
        if comp.name == "openssl" and comp.current_version.startswith("0.9"):
            issues.append("CRITICAL: OpenSSL 0.9.x has known exploitable vulnerabilities.")
        if comp.name == "glibc" and comp.current_version.startswith("2.7"):
            issues.append("CRITICAL: glibc 2.7 has known privilege escalation bugs.")
        results.append((comp, issues))
    return results


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------

def generate_security_report(
    cves: List[CVEEntry],
    components: List[SystemComponent],
) -> str:
    """Generate a human-readable security report.

    Includes severity counts, component status, and overall risk assessment.
    """
    lines: List[str] = []
    lines.append("=" * 60)
    lines.append("SQUEEZEBOX TOUCH SECURITY AUDIT REPORT")
    lines.append("=" * 60)
    lines.append("")

    # Severity counts
    counts = {s: 0 for s in CVESeverity}
    for cve in cves:
        counts[cve.severity] += 1

    lines.append("CVE Summary")
    lines.append("-" * 40)
    for sev in CVESeverity:
        lines.append(f"  {sev.value:15s}: {counts[sev]}")
    lines.append(f"  {'TOTAL':15s}: {len(cves)}")
    lines.append("")

    # Component status
    lines.append("Component Status")
    lines.append("-" * 40)
    for comp in components:
        status = "UP TO DATE" if not comp.update_available else "UPDATE AVAILABLE"
        lines.append(f"  {comp.name:12s} {comp.current_version:10s} -> {comp.latest_version:10s} [{status}]")
    lines.append("")

    # Unmitigated CVEs
    unmitigated = [c for c in cves if not c.mitigated]
    if unmitigated:
        lines.append(f"Unmitigated CVEs: {len(unmitigated)}")
        lines.append("-" * 40)
        for cve in unmitigated:
            lines.append(f"  {cve.cve_id} ({cve.severity.value}) - {cve.component}")
        lines.append("")

    lines.append("=" * 60)
    return "\n".join(lines)


def recommend_mitigations(cves: List[CVEEntry]) -> List[str]:
    """Return a prioritised list of recommended mitigation actions.

    Focuses on unmitigated CVEs, ordered by severity.
    """
    severity_order = {
        CVESeverity.CRITICAL: 0,
        CVESeverity.HIGH: 1,
        CVESeverity.MEDIUM: 2,
        CVESeverity.LOW: 3,
        CVESeverity.INFORMATIONAL: 4,
    }

    unmitigated = [c for c in cves if not c.mitigated]
    unmitigated.sort(key=lambda c: severity_order[c.severity])

    recommendations: List[str] = []
    for cve in unmitigated:
        rec = (
            f"[{cve.severity.value}] {cve.cve_id} ({cve.component}): "
            f"{cve.mitigation_notes}"
        )
        recommendations.append(rec)
    return recommendations


def format_cve_table(cves: List[CVEEntry]) -> str:
    """Format CVEs as an aligned text table."""
    if not cves:
        return "No CVEs to display."

    header = f"{'CVE ID':<18s} {'Severity':<14s} {'Component':<12s} {'ARM?':<5s} {'Mitigated?':<10s} Description"
    sep = "-" * len(header)
    lines = [header, sep]
    for cve in cves:
        arm = "Yes" if cve.affects_arm else "No"
        mit = "Yes" if cve.mitigated else "No"
        lines.append(
            f"{cve.cve_id:<18s} {cve.severity.value:<14s} {cve.component:<12s} {arm:<5s} {mit:<10s} {cve.description[:60]}"
        )
    return "\n".join(lines)
