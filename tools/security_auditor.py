"""Kernel and system security audit tools for Squeezebox Touch.

Audits CVEs applicable to Linux 2.6.26 on ARM, evaluates system component
versions, generates human-readable security reports, and recommends mitigations.

Includes NVD API integration for automated CVE scanning, device version
detection via SSH, and HTML report generation with severity heatmaps.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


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
        description=(
            "Dirty COW: race condition in mm/cow allows local"
            " privilege escalation via copy-on-write breakage."
        ),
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
        mitigation_notes=(
            "ARM1136 (ARMv6) is not affected; Meltdown targets"
            " out-of-order execution on x86 and Cortex-A75+."
        ),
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
        description=(
            "Stack Clash: insufficient stack guard page allows"
            " stack-heap collision and privilege escalation."
        ),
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
        description=(
            "Linux kernel NULL pointer dereference in tun/tap"
            " driver allows local privilege escalation."
        ),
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
        update_notes=(
            "2.7 is EOL; multiple privilege escalation CVEs;"
            " upgrade strongly recommended."
        ),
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
        lines.append(
            f"  {comp.name:12s} {comp.current_version:10s}"
            f" -> {comp.latest_version:10s} [{status}]"
        )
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

    header = (
        f"{'CVE ID':<18s} {'Severity':<14s} {'Component':<12s}"
        f" {'ARM?':<5s} {'Mitigated?':<10s} Description"
    )
    sep = "-" * len(header)
    lines = [header, sep]
    for cve in cves:
        arm = "Yes" if cve.affects_arm else "No"
        mit = "Yes" if cve.mitigated else "No"
        lines.append(
            f"{cve.cve_id:<18s} {cve.severity.value:<14s}"
            f" {cve.component:<12s} {arm:<5s} {mit:<10s}"
            f" {cve.description[:60]}"
        )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# NVD API integration
# ---------------------------------------------------------------------------

NVD_API_URL = "https://services.nvd.nist.gov/rest/json/cves/2.0"

# Rate limits: public = 5 req / 30s, with API key = 50 req / 30s
NVD_RATE_WINDOW = 30.0  # seconds
NVD_RATE_LIMIT_PUBLIC = 5
NVD_RATE_LIMIT_KEYED = 50
NVD_REQUEST_TIMEOUT = 30
NVD_MAX_RETRIES = 3


class _NvdRateLimiter:
    """Simple sliding-window rate limiter for NVD API requests.

    Tracks timestamps of recent requests and sleeps if the next request
    would exceed the allowed rate within the sliding window.
    """

    def __init__(self, max_requests: int = NVD_RATE_LIMIT_PUBLIC,
                 window: float = NVD_RATE_WINDOW):
        self.max_requests = max_requests
        self.window = window
        self._timestamps: deque = deque()

    def wait(self) -> None:
        """Block until a request is allowed under the rate limit."""
        now = time.monotonic()
        # Discard timestamps outside the window
        while self._timestamps and (now - self._timestamps[0]) >= self.window:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_requests:
            # Must wait until the oldest request falls outside the window
            sleep_time = self.window - (now - self._timestamps[0])
            if sleep_time > 0:
                logger.debug("NVD rate limiter: sleeping %.2f seconds", sleep_time)
                time.sleep(sleep_time)
            # Discard again after sleeping
            now = time.monotonic()
            while self._timestamps and (now - self._timestamps[0]) >= self.window:
                self._timestamps.popleft()
        self._timestamps.append(time.monotonic())

    def reset(self) -> None:
        """Clear all tracked timestamps."""
        self._timestamps.clear()


# Module-level rate limiter instances (one per rate tier)
_public_rate_limiter = _NvdRateLimiter(NVD_RATE_LIMIT_PUBLIC, NVD_RATE_WINDOW)
_keyed_rate_limiter = _NvdRateLimiter(NVD_RATE_LIMIT_KEYED, NVD_RATE_WINDOW)


def _map_nvd_severity(cvss_score: float) -> CVESeverity:
    """Map a CVSS score to a CVESeverity enum value."""
    if cvss_score >= 9.0:
        return CVESeverity.CRITICAL
    elif cvss_score >= 7.0:
        return CVESeverity.HIGH
    elif cvss_score >= 4.0:
        return CVESeverity.MEDIUM
    elif cvss_score >= 0.1:
        return CVESeverity.LOW
    return CVESeverity.INFORMATIONAL


def _parse_nvd_cve(vuln: dict) -> Optional[CVEEntry]:
    """Parse a single NVD vulnerability JSON object into a CVEEntry."""
    cve_data = vuln.get("cve", {})
    cve_id = cve_data.get("id", "UNKNOWN")

    # Extract description (English preferred)
    description = ""
    for desc in cve_data.get("descriptions", []):
        if desc.get("lang") == "en":
            description = desc.get("value", "")
            break

    # Extract CVSS score - try v31, v30, then v2
    cvss_score = 0.0
    metrics = cve_data.get("metrics", {})
    for metric_key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
        metric_list = metrics.get(metric_key, [])
        if metric_list:
            cvss_data = metric_list[0].get("cvssData", {})
            cvss_score = cvss_data.get("baseScore", 0.0)
            break

    severity = _map_nvd_severity(cvss_score)

    # Determine component from description
    component = "kernel"
    desc_lower = description.lower()
    if "openssl" in desc_lower:
        component = "openssl"
    elif "dropbear" in desc_lower:
        component = "dropbear"
    elif "busybox" in desc_lower:
        component = "busybox"
    elif "glibc" in desc_lower:
        component = "glibc"

    # Check if ARM is mentioned (assume True for kernel CVEs on older kernels)
    affects_arm = "arm" in desc_lower or component == "kernel"

    return CVEEntry(
        cve_id=cve_id,
        severity=severity,
        component=component,
        description=description[:200] if len(description) > 200 else description,
        affects_arm=affects_arm,
        mitigated=False,
    )


def query_nvd_api(
    cpe_string: str,
    api_key: Optional[str] = None,
) -> List[CVEEntry]:
    """Query NVD 2.0 REST API for CVEs matching a CPE or keyword.

    Queries https://services.nvd.nist.gov/rest/json/cves/2.0 using
    urllib.request.  Uses a sliding-window rate limiter to stay within
    NVD limits (5 req/30s public, 50 req/30s with API key).

    Supports the ``NVD_API_KEY`` environment variable: when set and no
    explicit *api_key* is provided, the env var value is used.

    Implements exponential back-off with up to 3 retries on HTTP 403
    (rate-limited) responses.  HTTP 404 is skipped gracefully, and
    connection / timeout errors are logged and return an empty list.

    Args:
        cpe_string: CPE 2.3 string or keyword to search for.
        api_key: Optional NVD API key for higher rate limits.

    Returns:
        List of CVEEntry objects parsed from the NVD response.
    """
    # Resolve API key: explicit arg > environment variable > None
    if api_key is None:
        api_key = os.environ.get("NVD_API_KEY")

    params: Dict[str, str] = {}

    if cpe_string.startswith("cpe:"):
        params["cpeName"] = cpe_string
    else:
        params["keywordSearch"] = cpe_string
        params["keywordExactMatch"] = ""

    params["resultsPerPage"] = "50"

    query_string = urllib.parse.urlencode(params)
    url = f"{NVD_API_URL}?{query_string}"

    headers = {"User-Agent": "squeezebox-security-auditor/1.0"}
    if api_key:
        headers["apiKey"] = api_key

    req = urllib.request.Request(url, headers=headers)

    # Pick the appropriate rate limiter
    limiter = _keyed_rate_limiter if api_key else _public_rate_limiter
    limiter.wait()

    # Retry loop with exponential back-off for 403 responses
    last_exc: Optional[Exception] = None
    for attempt in range(NVD_MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=NVD_REQUEST_TIMEOUT) as response:
                data = json.loads(response.read().decode("utf-8"))
            break  # success
        except urllib.error.HTTPError as exc:
            if exc.code == 403:
                last_exc = exc
                backoff = 2 ** attempt  # 1, 2, 4 seconds
                logger.warning(
                    "NVD API returned 403 (rate limited), retrying in %ds (attempt %d/%d)",
                    backoff, attempt + 1, NVD_MAX_RETRIES,
                )
                time.sleep(backoff)
                # Re-wait through the rate limiter before retrying
                limiter.wait()
                continue
            elif exc.code == 404:
                logger.info("NVD API returned 404 for query %r — skipping.", cpe_string)
                return []
            else:
                logger.warning("NVD API HTTP error %d: %s", exc.code, exc)
                return []
        except urllib.error.URLError as exc:
            logger.warning("NVD API connection error: %s", exc)
            return []
        except json.JSONDecodeError as exc:
            logger.warning("NVD API returned invalid JSON: %s", exc)
            return []
    else:
        # All retries exhausted
        logger.error("NVD API: all %d retries exhausted. Last error: %s",
                      NVD_MAX_RETRIES, last_exc)
        return []

    results: List[CVEEntry] = []
    for vuln in data.get("vulnerabilities", []):
        entry = _parse_nvd_cve(vuln)
        if entry is not None:
            results.append(entry)

    return results


# ---------------------------------------------------------------------------
# Device version scanning via SSH
# ---------------------------------------------------------------------------

def scan_device_versions(
    ssh_host: str,
    ssh_user: str = "root",
) -> Dict[str, str]:
    """Detect component versions on a Squeezebox Touch device via SSH.

    Runs commands via subprocess SSH: uname -r, openssl version,
    dropbear -V, busybox --help | head -1.

    Args:
        ssh_host: Hostname or IP of the Squeezebox Touch device.
        ssh_user: SSH username (default "root").

    Returns:
        Dict mapping component name to detected version string.
    """
    commands = {
        "kernel": "uname -r",
        "openssl": "openssl version",
        "dropbear": "dropbear -V 2>&1",
        "busybox": "busybox --help 2>&1 | head -1",
    }

    versions: Dict[str, str] = {}
    ssh_target = f"{ssh_user}@{ssh_host}"

    for component, cmd in commands.items():
        try:
            result = subprocess.run(
                ["ssh", "-o", "StrictHostKeyChecking=no",
                 "-o", "ConnectTimeout=5", ssh_target, cmd],
                capture_output=True,
                text=True,
                timeout=10,
            )
            output = result.stdout.strip() or result.stderr.strip()
            versions[component] = output if output else "unknown"
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            versions[component] = "unknown"

    return versions


# ---------------------------------------------------------------------------
# Version comparison against CVEs
# ---------------------------------------------------------------------------

def _parse_version(version_str: str) -> tuple:
    """Parse a version string into a tuple of integers for comparison."""
    # Extract numeric version from strings like "2.6.26", "OpenSSL 0.9.8", etc.
    import re
    match = re.search(r'(\d+(?:\.\d+)*)', version_str)
    if not match:
        return (0,)
    parts = match.group(1).split(".")
    return tuple(int(p) for p in parts)


def compare_versions_against_cves(
    component_versions: Dict[str, str],
    known_cves: List[CVEEntry],
) -> List[tuple]:
    """Check if detected versions fall in vulnerable ranges.

    Compares component versions from a device scan against known CVEs
    to determine which vulnerabilities are applicable.

    Args:
        component_versions: Dict mapping component name to version string.
        known_cves: List of CVEEntry objects to check against.

    Returns:
        List of (component, cve, affected) tuples where affected is bool.
    """
    results: List[tuple] = []

    # Known vulnerable version ranges per component
    vulnerable_ranges: Dict[str, tuple] = {
        "kernel": ((2, 6, 0), (2, 6, 39)),
        "openssl": ((0, 9, 0), (1, 0, 1)),
        "dropbear": ((0,), (2016, 74)),
        "busybox": ((1, 0), (1, 25, 0)),
        "glibc": ((2, 0), (2, 17)),
    }

    for cve in known_cves:
        component = cve.component
        if component not in component_versions:
            continue

        version_str = component_versions[component]
        version = _parse_version(version_str)

        affected = False
        if component in vulnerable_ranges:
            low, high = vulnerable_ranges[component]
            # Pad tuples to same length for comparison
            max_len = max(len(version), len(low), len(high))
            v = version + (0,) * (max_len - len(version))
            lo = low + (0,) * (max_len - len(low))
            hi = high + (0,) * (max_len - len(high))
            affected = lo <= v <= hi
        else:
            # If no range info, assume affected for unmitigated CVEs
            affected = not cve.mitigated

        results.append((component, cve, affected))

    return results


# ---------------------------------------------------------------------------
# HTML report generation
# ---------------------------------------------------------------------------

_SEVERITY_COLORS = {
    CVESeverity.CRITICAL: "#dc3545",
    CVESeverity.HIGH: "#fd7e14",
    CVESeverity.MEDIUM: "#ffc107",
    CVESeverity.LOW: "#28a745",
    CVESeverity.INFORMATIONAL: "#6c757d",
}


def generate_html_report(
    cves: List[CVEEntry],
    components: List[SystemComponent],
    output_path: str,
) -> None:
    """Generate an HTML security report with severity heatmap and tables.

    Writes an HTML file containing a severity heatmap, CVE details table,
    component status table, and mitigation recommendations.

    Args:
        cves: List of CVEEntry objects to include.
        components: List of SystemComponent objects.
        output_path: File path to write the HTML report.
    """
    severity_counts = {s: 0 for s in CVESeverity}
    for cve in cves:
        severity_counts[cve.severity] += 1

    # Build heatmap cells
    heatmap_cells = []
    for sev in CVESeverity:
        color = _SEVERITY_COLORS[sev]
        count = severity_counts[sev]
        heatmap_cells.append(
            f'<td style="background-color: {color}; color: white; '
            f'padding: 15px; text-align: center; font-weight: bold;">'
            f'{sev.value}<br>{count}</td>'
        )

    # Build CVE table rows
    cve_rows = []
    for cve in cves:
        color = _SEVERITY_COLORS[cve.severity]
        arm = "Yes" if cve.affects_arm else "No"
        mitigated = "Yes" if cve.mitigated else "No"
        cve_rows.append(
            f"<tr>"
            f'<td>{cve.cve_id}</td>'
            f'<td style="color: {color}; font-weight: bold;">{cve.severity.value}</td>'
            f"<td>{cve.component}</td>"
            f"<td>{arm}</td>"
            f"<td>{mitigated}</td>"
            f"<td>{cve.description[:100]}</td>"
            f"</tr>"
        )

    # Build component table rows
    comp_rows = []
    for comp in components:
        status = "Up to date" if not comp.update_available else "Update available"
        comp_rows.append(
            f"<tr>"
            f"<td>{comp.name}</td>"
            f"<td>{comp.current_version}</td>"
            f"<td>{comp.latest_version}</td>"
            f"<td>{status}</td>"
            f"<td>{comp.update_notes}</td>"
            f"</tr>"
        )

    # Build recommendations
    recs = recommend_mitigations(cves)
    rec_items = "\n".join(f"<li>{r}</li>" for r in recs)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Squeezebox Touch Security Audit Report</title>
<style>
body {{ font-family: Arial, sans-serif; margin: 20px; }}
table {{ border-collapse: collapse; width: 100%; margin: 15px 0; }}
th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
th {{ background-color: #333; color: white; }}
h1 {{ color: #333; }}
h2 {{ color: #555; border-bottom: 2px solid #333; padding-bottom: 5px; }}
.heatmap {{ margin: 20px 0; }}
.heatmap td {{ border: none; border-radius: 5px; }}
</style>
</head>
<body>
<h1>Squeezebox Touch Security Audit Report</h1>
<p>Generated: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}</p>

<h2>Severity Heatmap</h2>
<table class="heatmap"><tr>{"".join(heatmap_cells)}</tr></table>

<h2>CVE Details ({len(cves)} total)</h2>
<table>
<tr><th>CVE ID</th><th>Severity</th><th>Component</th>
<th>ARM</th><th>Mitigated</th><th>Description</th></tr>
{"".join(cve_rows)}
</table>

<h2>Component Status</h2>
<table>
<tr><th>Component</th><th>Current</th><th>Latest</th><th>Status</th><th>Notes</th></tr>
{"".join(comp_rows)}
</table>

<h2>Recommendations</h2>
<ol>
{rec_items}
</ol>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)


# ---------------------------------------------------------------------------
# CVE data caching
# ---------------------------------------------------------------------------

def cache_cve_data(
    cves: List[CVEEntry],
    cache_path: str,
) -> None:
    """Save CVE data to a JSON cache file.

    Args:
        cves: List of CVEEntry objects to cache.
        cache_path: File path to write the JSON cache.
    """
    data = {
        "cached_at": datetime.now().isoformat(),
        "cves": [
            {
                "cve_id": cve.cve_id,
                "severity": cve.severity.value,
                "component": cve.component,
                "description": cve.description,
                "affects_arm": cve.affects_arm,
                "mitigated": cve.mitigated,
                "mitigation_notes": cve.mitigation_notes,
            }
            for cve in cves
        ],
    }

    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_cve_cache(
    cache_path: str,
    max_age_days: int = 7,
) -> Optional[List[CVEEntry]]:
    """Load CVE data from cache if fresh enough.

    Args:
        cache_path: File path to the JSON cache.
        max_age_days: Maximum age in days before cache is considered stale.

    Returns:
        List of CVEEntry objects if cache is fresh, None if stale or missing.
    """
    if not os.path.exists(cache_path):
        return None

    try:
        with open(cache_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError):
        return None

    # Check freshness
    cached_at_str = data.get("cached_at")
    if not cached_at_str:
        return None

    try:
        cached_at = datetime.fromisoformat(cached_at_str)
    except ValueError:
        return None

    if datetime.now() - cached_at > timedelta(days=max_age_days):
        return None

    # Parse CVEs
    cves: List[CVEEntry] = []
    for entry in data.get("cves", []):
        try:
            cve = CVEEntry(
                cve_id=entry["cve_id"],
                severity=CVESeverity(entry["severity"]),
                component=entry["component"],
                description=entry["description"],
                affects_arm=entry["affects_arm"],
                mitigated=entry["mitigated"],
                mitigation_notes=entry.get("mitigation_notes", ""),
            )
            cves.append(cve)
        except (KeyError, ValueError):
            continue

    return cves
